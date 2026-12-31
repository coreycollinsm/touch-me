"""The words of one video, the person's changes to them, and where the captions sit."""

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, replace
from difflib import SequenceMatcher
from pathlib import Path

from .captions import Caption, CaptionSettings, Word, group
from .settings import PROFILES

FOLDER = PROFILES.with_name("captions")


def _file(path: Path) -> Path:
    """Changes stay with a video even if it is renamed or moved."""
    stat = path.stat()
    with path.open("rb") as file:
        start = file.read(1 << 16)
    name = hashlib.sha256(start + f"{stat.st_size}".encode()).hexdigest()[:24]
    return FOLDER / f"{name}.json"


class Transcript:
    def __init__(self, heard: list[Word], file: Path | None = None):
        self.heard, self.file = heard, file
        self.words = [replace(w) for w in heard]
        self.position: tuple[float, float] | None = None
        self.version = 0
        self._before = []

    @classmethod
    def of(cls, info, progress=lambda share: None) -> "Transcript":
        """What was saved for this video. If there is nothing yet, listen to it."""
        file = _file(info.path)
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            found = cls([Word(**w) for w in data["heard"]], file)
            found.words = [Word(**w) for w in data["words"]]
            found.position = data["position"] and tuple(map(float, data["position"]))
            return found
        except (OSError, ValueError, TypeError, KeyError):
            pass
        from .speech import transcribe
        found = cls(transcribe(info, progress), file)
        found._save()
        return found

    @property
    def edited(self) -> bool:
        return self.words != self.heard

    @property
    def mark(self) -> str:
        """Tells whether a saved video still has the current words and position."""
        data = json.dumps([[asdict(w) for w in self.words], self.position])
        return hashlib.sha256(data.encode()).hexdigest()[:16]

    def captions(self, settings: CaptionSettings, whole=None) -> list[Caption]:
        return group(self.words, settings, whole)

    def _save(self):
        self.version += 1
        if self.file is None:
            return
        self.file.parent.mkdir(parents=True, exist_ok=True)
        data = {"heard": [asdict(w) for w in self.heard], "words": [asdict(w) for w in self.words],
                "position": self.position}
        handle, temporary = tempfile.mkstemp(dir=self.file.parent, prefix=".captions-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False)
            os.replace(temporary, self.file)
        except BaseException:
            os.unlink(temporary)
            raise

    def _remember(self):
        self._before = [*self._before[-49:], [replace(w) for w in self.words]]

    def _check(self, first, last):
        if not 0 <= first < last <= len(self.words):
            raise ValueError("Those words aren't there anymore.")

    def _fence(self, first, last):
        """Keep the captions on either side as they are."""
        for at in (first, last):
            if at < len(self.words):
                self.words[at].mark = 1

    def retype(self, shown: Caption, text: str) -> tuple[int, int]:
        """Change what one caption says. Words that stay keep their times, and new ones share
        the time in between. Returns where its words are now."""
        first, last = shown.first, shown.last
        self._check(first, last)
        new, old = text.split(), shown.words
        if new == [w.text for w in old]:
            return first, last
        self._remember()
        made: list[Word] = []
        for kind, a, b, c, d in SequenceMatcher(None, [w.text for w in old], new, False).get_opcodes():
            if kind == "equal":
                made += [replace(w, mark=0) for w in old[a:b]]
            elif b - a == d - c:
                made += [replace(w, text=t, mark=0, mine=True, sure=1.0)
                         for w, t in zip(old[a:b], new[c:d])]
            elif d > c:
                start = old[a].start if a < len(old) else old[-1].end
                end = old[b - 1].end if b > a else start
                if b == a and a < len(old):  # only added: squeeze in before the next word
                    start, end = (old[a - 1].end if a else old[a].start), old[a].start
                step = max(0, end - start) / (d - c)
                made += [Word(t, start + i * step, start + (i + 1) * step, 1.0, 0, True)
                         for i, t in enumerate(new[c:d])]
        self.words[first:last] = made
        self._fence(first, first + len(made))
        self._save()
        return first, first + len(made)

    def split(self, shown: Caption, word: int):
        """Start a new caption at the caption's `word`th word."""
        self._check(shown.first, shown.last)
        if not 0 < word < len(shown.words):
            return
        self._remember()
        self._fence(shown.first, shown.last)
        # The matching place in the full list, which may also have hidden "um"s in it.
        start = shown.words[word].start
        at = next(i for i in range(shown.first + 1, shown.last) if self.words[i].start >= start
                  and i - shown.first >= word)
        self.words[at].mark = 1
        self._save()

    def join(self, before: Caption, shown: Caption):
        """Put a caption on the end of the one before it."""
        self._check(before.first, shown.last)
        self._remember()
        self._fence(before.first, shown.last)
        for at in range(before.first + 1, shown.last):
            self.words[at].mark = -1
        self._save()

    def move(self, position: tuple[float, float] | None):
        if position is not None:
            x, y = map(float, position)
            if not (0 <= x <= 1 and 0 <= y <= 1):
                raise ValueError("The position must be inside the picture.")
            position = x, y
        self.position = position
        self._save()

    def reset(self):
        self._remember()
        self.words = [replace(w) for w in self.heard]
        self._save()

    def undo(self):
        if self._before:
            self.words = self._before.pop()
            self._save()
