"""Grouping words into captions, and the settings that decide how they look."""

import re
from dataclasses import dataclass, replace

EARLY = 0.04  # seconds; captions appear a moment before the word, which feels in sync


@dataclass
class Word:
    text: str
    start: float  # seconds from the start of the video
    end: float
    sure: float = 1.0  # 0-1, how certain the model was
    mark: int = 0  # 1: always starts a caption, -1: never does. Set when someone splits or joins
    mine: bool = False  # typed by the person, so never hidden or changed


@dataclass(frozen=True)
class Style:
    size: float  # percent of the video's short side
    chars: tuple[int, int, int]  # longest caption at Fewer, Normal and More
    wrap: float  # widest line, in letter heights
    bottom: float  # where captions end in portrait and square video, from 0 at the top to 1
    color: str = "#ffffff"


STYLES = {
    "clean": Style(5.6, (22, 38, 60), 21, 0.80),
    "boxed": Style(5.0, (22, 40, 64), 21.5, 0.80),
    "bold": Style(9.6, (9, 16, 24), 11, 0.78),
    "highlight": Style(7.6, (13, 24, 36), 15, 0.79, "#ffd84d"),  # the color of the spoken word
    "quiet": Style(3.9, (30, 52, 84), 30, 0.84),
}
LOW = 0.93  # where captions end in landscape video
READABLE = 0.7  # seconds; captions seen for less than this are avoided


@dataclass(frozen=True)
class CaptionSettings:
    style: str = "clean"
    size: float = 50  # 0 to 100
    color: str | None = None  # None: the style's own
    length: int = 1  # 0 fewer words at a time, 1 normal, 2 more
    fillers: bool = False  # show "um" and "uh"
    file: bool = False  # also save a caption file
    on: bool = False

    def __post_init__(self):
        if self.style not in STYLES:
            raise ValueError(f"There is no caption style called {self.style}.")
        if isinstance(self.size, bool) or not isinstance(self.size, (int, float)) \
                or not 0 <= self.size <= 100:
            raise ValueError("size must be a number from 0 to 100")
        if self.color is not None and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(self.color)):
            raise ValueError("color must look like #ffffff")
        if self.length not in (0, 1, 2) or isinstance(self.length, bool):
            raise ValueError("length must be 0, 1 or 2")
        if not all(isinstance(x, bool) for x in (self.on, self.fillers, self.file)):
            raise ValueError("on, fillers and file must be true or false")


@dataclass
class Caption:
    words: list[Word]
    start: float
    end: float
    first: int = 0  # where its words are in the list that was grouped
    last: int = 0  # one past the end

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)

    def saying(self, seconds: float) -> int:
        """Which word is being said."""
        return max(0, sum(word.start - EARLY <= seconds for word in self.words) - 1)


_FILLER = re.compile(r"(um+|uh+|uhm+|erm+|hmm+)[,.]?", re.I)
_SENTENCE, _COMMA = re.compile(r"[.?!…]$"), re.compile(r"[,;:]$")
# Ending a caption on one of these leaves it hanging.
_WEAK = set("a an the to of and or but i my your his her our their for with if that it's in on at is "
            "are was we you he she they by from this as can could will would really very not just "
            "some i'm so".split())


def _shown(words: list[Word], fillers: bool) -> list[tuple[int, Word]]:
    """The words that will be seen, with their places in the list."""
    kept, capital, mark = [], False, 0
    for at, word in enumerate(words):
        if not fillers and not word.mine and _FILLER.fullmatch(word.text):
            capital = capital or word.text[0].isupper()
            mark = max(mark, word.mark)
            continue
        text = word.text[0].upper() + word.text[1:] if capital and not word.mine else word.text
        kept.append((at, replace(word, text=text, mark=word.mark or mark)))
        capital, mark = False, 0
    return kept


def _ending(word: Word, following: Word) -> float:
    """How bad it is to end a caption between these two. Below 0 is a good place."""
    if _SENTENCE.search(word.text):
        return -30
    if _COMMA.search(word.text):
        return -12
    if word.text.lower() in _WEAK:
        return 45
    return -12 if following.start - word.end > 0.4 else 0


def group(words: list[Word], settings: CaptionSettings = CaptionSettings(),
          whole: tuple[int, int] | None = None) -> list[Caption]:
    """Captions that break the way people talk: at sentences and pauses, not mid-phrase.

    `whole` is a range of words to keep as one caption, while someone is typing in it.
    """
    total = len(words)
    if whole:
        first, last = whole
        words = [replace(w, mark=1 if i in whole else -1 if first < i < last else w.mark)
                 for i, w in enumerate(words)]
    shown = _shown(words, settings.fillers)
    places, words = [at for at, _ in shown], [word for _, word in shown]
    most, count = STYLES[settings.style].chars[settings.length], len(words)
    best, origin = [0.0] + [float("inf")] * count, [0] * (count + 1)
    for end in range(1, count + 1):
        if end < count and words[end].mark < 0:
            continue
        ending = _ending(words[end - 1], words[end]) if end < count else 0
        chars, bumps, joined = -1, 0, False  # bumps: sentence ends inside the caption
        for first in range(end - 1, -1, -1):
            word = words[first]
            if first < end - 1:
                following = words[first + 1]
                joined = joined or following.mark < 0
                if following.mark > 0 or (following.mark == 0
                                          and following.start - word.end > 1.2):
                    break
                if following.mark == 0 and _SENTENCE.search(word.text):
                    bumps += 60
            chars += len(word.text) + 1
            over = max(0, chars - most)
            if over and first < end - 1 and not joined:
                break
            # A lone first word before a comma is fine, as in "Hey, do you".
            commas = sum(bool(_COMMA.search(w.text)) for w in words[first + 1:end - 1])
            empty = max(0, most - chars) / most
            seen = (words[end].start if end < count else words[end - 1].end + 0.8) - word.start
            flash = 90 * max(0, 1 - seen / READABLE)
            cost = (best[first] + ending + bumps + 14 * commas + (6 * empty) ** 2 + 6 + 5 * over
                    + flash)
            if cost < best[end]:
                best[end], origin[end] = cost, first
    cuts, at = [], count
    while at:
        cuts.append((origin[at], at))
        at = origin[at]
    captions = []
    for first, end in reversed(cuts):
        start, stop = words[first].start, words[end - 1].end
        if end == count or words[end].start - stop >= 1:
            stop += 0.8  # time to finish reading
        else:
            stop = words[end].start
        last = places[end] if end < count else total
        captions.append(Caption(list(words[first:end]), start, stop, places[first], last))
    return captions


def srt(captions: list[Caption]) -> str:
    """A caption file that YouTube and most players can read."""
    def clock(seconds):
        ms = round(max(0, seconds) * 1000)
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    return "\n".join(f"{i}\n{clock(c.start)} --> {clock(c.end)}\n{c.text}\n"
                     for i, c in enumerate(captions, 1))
