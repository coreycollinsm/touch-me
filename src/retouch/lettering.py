"""Drawing captions onto frames. Previews and saved videos both use this, so they match."""

from bisect import bisect_right
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
import threading

import cv2
import numpy as np
import uharfbuzz as hb
from PIL import Image, ImageDraw, ImageFont

from .captions import EARLY, LOW, STYLES, Caption, CaptionSettings
from .color import from_linear, srgb_decode, to_screen

FONTS = Path(__file__).parent / "fonts"
# White text on HDR video, where 1.0 is white paper. Brighter glares on an HDR screen, and
# darker looks gray on a normal one.
HDR_WHITE = 3.2


@dataclass(frozen=True)
class _Look:
    font: str
    weight: int
    line: float  # line height; this and the rest are in letter heights
    tracking: float = 0.0
    outline: float = 0.0
    shadows: tuple = ()  # (down, softness, strength)
    box: tuple | None = None  # (sideways, above, below, corner, strength)
    capitals: bool = False
    strength: float = 1.0


_LOOKS = {
    "clean": _Look("Inter", 600, 1.22, -0.005, shadows=((0.03, 0.03, 0.55), (0.06, 0.17, 0.6))),
    "boxed": _Look("Inter", 600, 1.3, box=(0.75, 0.42, 0.46, 0.42, 0.78)),
    "bold": _Look("Montserrat", 900, 1.04, -0.01, 0.08, ((0.05, 0.03, 0.45),), capitals=True),
    "highlight": _Look("Inter", 800, 1.16, -0.015, 0.05, ((0.04, 0.05, 0.5),)),
    "quiet": _Look("Inter", 500, 1.3, shadows=((0, 0.07, 0.8), (0.04, 0.2, 0.7)), strength=0.94),
}


class _Font:
    """A font at one size. HarfBuzz places the letters, which Pillow can't do well by itself."""

    def __init__(self, name, weight, size):
        self.size, path = size, FONTS / f"{name}.ttf"
        axes = {"wght": weight, "opsz": 32} if name == "Inter" else {"wght": weight}
        self.font = ImageFont.truetype(str(path), size, layout_engine=ImageFont.Layout.BASIC)
        order = {"optical size": axes.get("opsz"), "weight": weight}
        self.font.set_variation_by_axes([
            order[(a["name"].decode() if isinstance(a["name"], bytes) else a["name"]).lower()]
            for a in self.font.get_variation_axes()])
        face = hb.Face(path.read_bytes())
        self._shaper, self._unit = hb.Font(face), size / face.upem
        self._shaper.set_variations(axes)
        self.ascent, self.descent = self.font.getmetrics()

    def has(self, text) -> bool:
        return all(self._shaper.get_nominal_glyph(ord(c)) for c in text if not c.isspace())

    def place(self, text, tracking) -> tuple[list[tuple[str, float]], float]:
        """([(letter, where it starts)], total width)"""
        run = hb.Buffer()
        run.add_str(text)
        run.guess_segment_properties()
        hb.shape(self._shaper, run, {"liga": False, "clig": False, "calt": False})
        spots, x = [], 0.0
        starts = [info.cluster for info in run.glyph_infos] + [len(text)]
        for i, at in enumerate(run.glyph_positions):
            letters = text[starts[i]:starts[i + 1]]
            if letters:
                spots.append((letters, x + at.x_offset * self._unit))
            x += at.x_advance * self._unit + tracking * self.size
        return spots, x - tracking * self.size


@dataclass
class _Picture:
    """A drawn caption, ready to go onto frames."""
    x: int
    y: int
    color: np.ndarray  # in the video's own 16-bit colors, already multiplied by `through`
    through: np.ndarray  # 0-1


class Lettering:
    """Draws the captions of one video. `position` is (middle, bottom), each 0 to 1."""

    def __init__(self, captions: list[Caption], settings: CaptionSettings, width: int,
                 height: int, hlg: bool, position: tuple[float, float] | None = None):
        self.captions, self.settings = captions, settings
        self.width, self.height, self.hlg = width, height, hlg
        self._style, self._look = STYLES[settings.style], _LOOKS[settings.style]
        self.position = position or (0.5, LOW if width > height else self._style.bottom)
        self._starts = [c.start for c in captions]
        size = min(width, height) * self._style.size / 100 * (0.6 + settings.size / 125)
        self._size = max(8, round(size))
        self._font = _Font(self._look.font, self._look.weight, self._size)
        self._spare = _Font("Inter", self._look.weight, self._size)  # knows more alphabets
        self._drawn, self._lock = OrderedDict(), threading.Lock()

    def showing(self, seconds: float) -> tuple[int, int] | None:
        """(which caption, which word is being said) at a moment, if any."""
        at = bisect_right(self._starts, seconds + EARLY) - 1
        if at < 0 or seconds >= self.captions[at].end - EARLY:
            return None
        said = self.captions[at].saying(seconds) if self.settings.style == "highlight" else 0
        return at, said

    def sticker(self, at: int, said: int = 0) -> tuple[np.ndarray, int]:
        """A caption by itself as a see-through picture, for the page to lay over a video.
        Returns red, green, blue and alpha from 0 to 255, and how wide its empty edge is."""
        color, through, edge = self._sheet(at, said)
        shown = to_screen((color / np.maximum(through, 1e-4) + 0.5).clip(0, 65535)
                          .astype(np.uint16), self.hlg)
        both = np.concatenate([shown, through], axis=2)
        return (both.clip(0, 1) * 255 + 0.5).astype(np.uint8), edge

    def draw(self, frame: np.ndarray, seconds: float) -> np.ndarray:
        """The frame with its caption. The given frame isn't changed."""
        now = self.showing(seconds)
        if now is None:
            return frame
        with self._lock:
            if now not in self._drawn:
                self._drawn[now] = self._picture(*now)
                if len(self._drawn) > 4:
                    self._drawn.popitem(last=False)
            picture = self._drawn[now]
        frame = frame.copy()
        height, width = picture.through.shape[:2]
        part = frame[picture.y:picture.y + height, picture.x:picture.x + width]
        part[:] = (part * (1 - picture.through) + picture.color + 0.5).astype(np.uint16)
        return frame

    def _lines(self, words, room):
        """Split into as few lines as fit, as even as possible. Returns lists of word numbers."""
        space = self._font.place(" ", self._look.tracking)[1] + self._look.tracking * self._size
        widths = [self._place(word)[1] for word in words]

        def length(first, end):
            return sum(widths[first:end]) + space * (end - first - 1)

        def fit(limit):
            lines, first = [], 0
            for end in range(1, len(words) + 1):
                if end == len(words) or length(first, end + 1) > limit:
                    lines.append(list(range(first, end)))
                    first = end
            return lines

        lines = fit(room)
        for share in np.linspace(0.3, 1, 29):  # the narrowest that needs no extra line
            even = fit(room * share)
            if len(even) == len(lines):
                lines = even
                break
        return lines, widths, space, [length(line[0], line[-1] + 1) for line in lines]

    def _place(self, word):
        font = self._font if self._font.has(word) else self._spare
        spots, width = font.place(word, self._look.tracking)
        return (font, spots), width

    def _sheet(self, at, said) -> tuple[np.ndarray, np.ndarray, int]:
        """(colors, how solid they are, width of the empty edge)"""
        look, size = self._look, self._size
        words = [w.text.upper() if look.capitals else w.text for w in self.captions[at].words]
        room = min(self.width * 0.88, self._style.wrap * size)
        lines, widths, space, lengths = self._lines(words, room)
        step = look.line * size
        edge = round(size * (0.75 if look.shadows or look.outline else 0.1))
        side, above, below, corner, dark = look.box or (0, 0, 0, 0, 0)
        inside = max(lengths), step * len(lines)
        wide = round(inside[0] + 2 * side * size) + 2 * edge
        tall = round(inside[1] + (above + below) * size) + 2 * edge

        # Letters, their outline, and the spoken word, each as its own mask.
        masks = {name: Image.new("L", (wide, tall)) for name in ("fill", "line", "said")}
        pens = {name: ImageDraw.Draw(mask) for name, mask in masks.items()}
        text = self._font.ascent + self._font.descent
        for row, (line, length) in enumerate(zip(lines, lengths)):
            x = (wide - length) / 2
            y = edge + above * size + row * step + (step - text) / 2 + self._font.ascent
            for number in line:
                (font, spots), _ = self._place(words[number])
                for letters, offset in spots:
                    where = x + offset, y
                    if look.outline:
                        pens["line"].text(where, letters, 255, font.font, anchor="ls",
                                          stroke_width=look.outline * size)
                    kind = "said" if self.settings.style == "highlight" and number == said else "fill"
                    pens[kind].text(where, letters, 255, font.font, anchor="ls")
                x += widths[number] + space
        fill, line, spoken = (np.asarray(masks[n], np.float32) / 255 for n in ("fill", "line", "said"))

        chosen = self.settings.color or self._style.color
        main = "#ffffff" if self.settings.style == "highlight" else chosen
        color, through = np.zeros((tall, wide, 3), np.float32), np.zeros((tall, wide, 1), np.float32)

        def lay(mask, paint, strength=1.0):
            nonlocal color, through
            mask = (mask * strength)[..., None]
            color = color * (1 - mask) + self._paint(paint) * mask
            through = through * (1 - mask) + mask

        solid = np.maximum(np.maximum(fill, spoken), line)
        for down, soft, strength in look.shadows:
            moved = cv2.warpAffine(solid, np.float32([[1, 0, 0], [0, 1, down * size]]), (wide, tall))
            lay(cv2.GaussianBlur(moved, (0, 0), max(0.3, soft * size)), "#000000", strength)
        if look.box:
            panel = Image.new("L", (wide * 4, tall * 4))
            ImageDraw.Draw(panel).rounded_rectangle(
                [4 * edge, 4 * edge, 4 * (wide - edge) - 1, 4 * (tall - edge) - 1],
                corner * size * 4, 255)
            smooth = panel.resize((wide, tall), Image.Resampling.BOX)
            lay(np.asarray(smooth, np.float32) / 255, "#0c0c0c", dark)
        if look.outline:
            lay(line, "#000000")
        lay(fill, main, look.strength)
        if spoken.any():
            lay(spoken, chosen)
        return color, through, edge

    def _picture(self, at, said) -> _Picture:
        color, through, edge = self._sheet(at, said)
        tall, wide = through.shape[:2]
        # Keep the caption itself inside the picture; its soft shadow may run off the edge.
        middle, bottom = self.position
        x, y = round(middle * self.width - wide / 2), round(bottom * self.height - tall + edge)
        margin = round(0.02 * min(self.width, self.height)) - edge
        x = max(margin, min(x, self.width - wide - margin))
        y = max(margin, min(y, self.height - tall - margin))
        left, top = max(0, -x), max(0, -y)
        right, low = min(wide, self.width - x), min(tall, self.height - y)
        return _Picture(x + left, y + top, color[top:low, left:right], through[top:low, left:right])

    def _paint(self, color) -> np.ndarray:
        """A #rrggbb color as 16-bit values in the video's own colors."""
        rgb = np.float32([[[int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]]])
        linear = srgb_decode(rgb) * (HDR_WHITE if self.hlg else 1)
        return from_linear(linear.astype(np.float32), self.hlg)[0, 0].astype(np.float32)
