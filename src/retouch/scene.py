"""What each moment of a video needs: where the subject is, and how its light and color sit.

This is worked out in a pass of its own over a small copy of the video. That way light changes
and cuts are known before they arrive, and the large subject model is gone from memory
before retouching starts.
"""

import threading
from bisect import bisect_right
from dataclasses import dataclass

import cv2
import numpy as np

from .color import srgb_decode, to_linear, to_preview, to_screen
from .frame import EXPOSURE
from .video import VideoInfo, ahead, read_small

SIZE = 1280  # longest side of the small copy
LOOKS = 4  # times a second the subject is found; it is followed in between
CUT = 0.15  # how different two frames in a row must be to count as a new scene
SMOOTH = 0.8  # seconds; light and color follow the scene about this quickly
_FLOW = 384


@dataclass
class Moment:
    subject: np.ndarray  # 0-255
    skin: np.ndarray  # 0-255
    needs: np.ndarray  # see measure()


# Order of the numbers in `needs`
TINT, LIFT, ROOM, BACKLIT, SKIN, POP = slice(0, 3), 3, 4, 5, slice(6, 9), 9


def _ramp(x, low, high):
    return float(np.clip((x - low) / (high - low), 0, 1))


def measure(linear, screen, subject, skin, is_person):
    """What this frame asks for, at full strength:

    tint: log gain per channel that makes the scene neutral
    lift: how much to brighten, in stops
    room: 1 if the subject can take more light, 0 if they are already well lit
    backlit: 1 when the subject is dark against something bright
    skin: log gain per channel that brings the skin's hue into the natural range
    pop: how much the subject should stand out; 1 for a person
    """
    lab = cv2.cvtColor(screen.astype(np.float32), cv2.COLOR_RGB2Lab)
    light = lab[..., 0]
    needs = np.zeros(10, np.float32)
    needs[POP] = is_person
    on_skin, behind = skin > 0.7, subject < 0.1
    has_skin = is_person and on_skin.sum() > 0.0004 * light.size

    hue = None
    if has_skin:
        # The calmer half, so facial redness doesn't count as the person's skin tone.
        tones = lab[on_skin]
        tones = np.median(tones[tones[:, 1] <= np.median(tones[:, 1])], axis=0)
        hue = np.degrees(np.arctan2(tones[2], tones[1]))
        turn = np.radians(np.clip(np.clip(hue, 47, 62) - hue, -12, 12))
        c, s = np.cos(turn), np.sin(turn)
        turned = np.float32([tones[0], tones[1] * c - tones[2] * s, tones[1] * s + tones[2] * c])
        pair = cv2.cvtColor(np.float32([[tones, turned]]), cv2.COLOR_Lab2RGB)[0]
        before, after = srgb_decode(np.clip(pair, 0.01, 1))
        needs[SKIN] = np.log(after / before)

    # Tint: judged from nearly gray parts of the scene. A colorful scene says little.
    grayish = ((light > 35) & (light < 93) & (np.hypot(lab[..., 1], lab[..., 2]) < 22)
               & (skin < 0.1)) * (1 - 0.7 * subject)
    trust = _ramp(grayish.sum() / max(0.8 * (1 - subject).sum(), 1), 0.15, 0.5)
    if trust:
        share = linear / np.maximum(linear.sum(axis=2, keepdims=True), 1e-4)
        tint = (share * grayish[..., None]).sum((0, 1)) / grayish.sum()
        gain = np.clip(tint.mean() / tint, 0.7, 1.4)
        if gain[2] < gain[0]:  # warming: shade and sky are meant to be a little blue
            trust *= 0.5 * (1 if hue is None else 1 - 0.8 * _ramp(hue, 42, 54))
        needs[TINT] = np.log(gain) * trust

    # Light: from the whole picture and the subject, unless the subject is already well lit.
    middle = np.median(light)
    main = np.median(light[subject > 0.5]) if (subject > 0.5).sum() > 500 else middle
    lift = np.clip((58 - (0.6 * middle + 0.4 * main)) / 20, -0.35, 0.6)
    room, backlit = 1.0, 0.0
    if has_skin and behind.sum() > 0.0005 * light.size:
        gap = np.median(light[behind]) - np.median(light[on_skin])
        dim = 1 - _ramp(np.percentile(light[on_skin], 90), 47, 62)
        room = max(_ramp(gap, -12, 8), dim)
        backlit = _ramp(gap, 18, 40) * dim
    needs[LIFT] = lift * room if lift > 0 else lift
    needs[ROOM], needs[BACKLIT] = room, backlit
    return needs


@dataclass
class Look:
    """What was seen in one of the frames that got a full look."""
    number: int
    shot: int
    gray: np.ndarray
    subject: bytes  # PNG, so hours of video fit in memory
    skin: bytes
    needs: np.ndarray


class Scene:
    """The first pass over a video. Afterwards, `moment` works for any frame, in any order."""

    def __init__(self, info: VideoInfo, finder, start: float = 0, seconds: float | None = None,
                 progress=lambda done: None, looks: float = LOOKS,
                 see=lambda number, small: None):
        """`see` is shown every small frame as it passes."""
        self.info, self.looks, self.cuts, self.frames = info, [], [], 0
        self._people = False  # seen in this shot so far
        self._local = threading.local()
        gap = max(1, round(float(info.fps) / looks))
        frames = ahead(read_small(info, SIZE, "", start, seconds))
        before = last = None
        try:
            for number, small in enumerate(frames):
                see(number, small)
                gray = _gray(small)
                tiny = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
                if before is not None and np.abs(tiny - before).mean() / 255 > CUT:
                    if self.looks[-1].number != number - 1:  # know the old shot to its end
                        self._look(finder, number - 1, last)
                    self.cuts.append(number)
                    self._people = False
                    self._look(finder, number, small)
                elif not self.looks or number - self.looks[-1].number >= gap:
                    self._look(finder, number, small)
                before, last = tiny, small
                self.frames = number + 1
                progress(self.frames)
            if last is not None and self.looks[-1].number != number:
                self._look(finder, number, last)
        finally:
            frames.close()
        self._numbers = [look.number for look in self.looks]

    def _look(self, finder, number, small):
        hlg = self.info.is_hlg
        linear = to_linear(small, hlg)
        subject, skin, is_person = finder.find(to_preview(linear, EXPOSURE if hlg else 1.0))
        needs = measure(linear, to_screen(small, hlg), subject, skin, is_person)
        self._people |= is_person
        # Things can be the subject too, but don't take over when a person walks away.
        if not self._people and 0.02 < subject.mean() < 0.6:
            needs[POP] = 0.6
        self.looks.append(Look(number, len(self.cuts), _gray(small), _pack(subject), _pack(skin),
                               needs))

    def moment(self, number: int, frame) -> Moment:
        """For frame `number`, which is also given at any size, to follow what moved."""
        number = min(number, self._numbers[-1])
        at = bisect_right(self._numbers, number) - 1
        earlier = self.looks[at]
        later = self.looks[min(at + (earlier.number != number), len(self.looks) - 1)]
        if later.shot != earlier.shot:
            later = earlier
        if earlier is later:
            maps = self._maps(earlier)
        else:
            share = (number - earlier.number) / (later.number - earlier.number)
            now = _gray(frame)
            maps = [cv2.addWeighted(x, 1 - share, y, share, 0)
                    for x, y in zip(self._follow(now, earlier), self._follow(now, later))]
        return Moment(*maps, self._needs(number, earlier.shot))

    def _needs(self, number, shot):
        """The average of what nearby looks at the same shot asked for."""
        sigma = SMOOTH * float(self.info.fps)
        low = bisect_right(self._numbers, number - 3 * sigma)
        high = bisect_right(self._numbers, number + 3 * sigma)
        near = [look for look in self.looks[low:high] if look.shot == shot]
        weights = np.exp(-0.5 * (np.float32([x.number - number for x in near]) / sigma) ** 2)
        return np.average([x.needs for x in near], axis=0, weights=weights).astype(np.float32)

    def _maps(self, look):
        """The unpacked maps. Each thread keeps the two it is using."""
        kept = self._local.__dict__.setdefault("maps", {})
        if look.number not in kept:
            if len(kept) > 1:
                kept.pop(next(iter(kept)))
            kept[look.number] = [cv2.imdecode(np.frombuffer(x, np.uint8), cv2.IMREAD_GRAYSCALE)
                                 for x in (look.subject, look.skin)]
        return kept[look.number]

    def _follow(self, now, look):
        """Move a look's maps to where things are now."""
        if not hasattr(self._local, "flow"):
            self._local.flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
        maps = self._maps(look)
        height, width = maps[0].shape
        flow = cv2.resize(self._local.flow.calc(now, look.gray, None), (width, height))
        x = np.arange(width, dtype=np.float32) + flow[..., 0] * (width / now.shape[1])
        y = np.arange(height, dtype=np.float32)[:, None] + flow[..., 1] * (height / now.shape[0])
        return [cv2.remap(m, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                for m in maps]


def _pack(image):
    return cv2.imencode(".png", (image * 255 + 0.5).astype(np.uint8))[1].tobytes()


def _gray(frame):
    height, width = frame.shape[:2]
    scale = _FLOW / max(height, width)
    tiny = cv2.resize(frame, (round(width * scale), round(height * scale)),
                      interpolation=cv2.INTER_AREA)
    return cv2.cvtColor((tiny >> 8).astype(np.uint8), cv2.COLOR_RGB2GRAY)
