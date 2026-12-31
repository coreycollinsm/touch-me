"""How strong each correction is, and the profiles people save."""

import json
import os
import tempfile
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from .captions import CaptionSettings

PROFILES = Path.home() / "Library" / "Application Support" / "touch-me" / "profiles.json"

# Engine strength at 50 and at 100. 0 is always off. For skin and teeth, 50 is the only look
# there was before 0.2.0. The top ends were chosen on real footage: past these, skin turns flat,
# teeth turn blue and light turns harsh.
RANGES = {
    "light": (1.4, 2.2),
    "color": (1.4, 2.2),
    "pop": (1.4, 2.2),
    "redness": (0.55, 0.85),
    "blemishes": (0.8, 1.0),
    "evening": (0.6, 1.0),
    "whitening": (0.42, 0.62),
    "stains": (0.7, 1.0),
}


@dataclass(frozen=True)
class Settings:
    """Slider positions from 0 to 100. The defaults are the Natural profile."""

    light: float = 24
    color: float = 39
    pop: float = 50
    redness: float = 25
    blemishes: float = 42
    evening: float = 37
    whitening: float = 50
    stains: float = 50
    captions: CaptionSettings = CaptionSettings()

    def __post_init__(self):
        if isinstance(self.captions, dict):  # as saved in a file or sent by the page
            object.__setattr__(self, "captions", CaptionSettings(**self.captions))
        if not isinstance(self.captions, CaptionSettings):
            raise ValueError("captions must be a group of settings")
        for field in fields(self):
            if field.name == "captions":
                continue
            value = getattr(self, field.name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or not 0 <= value <= 100:
                raise ValueError(f"{field.name} must be a number from 0 to 100")

    def strength(self, name: str) -> float:
        value, (middle, top) = getattr(self, name), RANGES[name]
        if value <= 50:
            return middle * (value / 50)
        return middle + (top - middle) * (value - 50) / 50

    @property
    def picture(self) -> bool:
        """Is there anything to correct outside the face?"""
        return bool(self.light or self.color or self.pop)

    @property
    def skin(self) -> bool:
        return bool(self.redness or self.blemishes or self.evening)

    @property
    def teeth(self) -> bool:
        return bool(self.whitening or self.stains)

    def without_teeth(self) -> "Settings":
        return replace(self, whitening=0, stains=0)

    def without_color(self) -> "Settings":
        return replace(self, **NO_PICTURE)


# Profiles saved before 0.3.0 don't mention these, and should keep looking the way they did.
NO_PICTURE = {"light": 0, "color": 0, "pop": 0}


NATURAL = "Natural"


class Profiles:
    """Saved settings by name. "Natural" is built in and can't be changed."""

    def __init__(self, path: Path = PROFILES):
        self.path = path
        self.saved: dict[str, Settings] = {}
        self.default = NATURAL
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self.saved = {self._name(n): Settings(**{**NO_PICTURE, **v}) for n, v in data["profiles"].items()}
                self.default = self.find(data["default"])
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                raise ValueError(f"The profiles file can't be read: {path}") from error

    @staticmethod
    def _name(name: str) -> str:
        name = name.strip()
        if not name:
            raise ValueError("Give the profile a name.")
        if name.lower() == NATURAL.lower():
            raise ValueError(f"{NATURAL} is built in and can't be changed.")
        return name

    def names(self) -> list[str]:
        return [NATURAL, *self.saved]

    def find(self, name: str) -> str:
        """The profile's exact name, ignoring capitals. KeyError if there is none."""
        for known in self.names():
            if known.lower() == name.strip().lower():
                return known
        raise KeyError(name)

    def get(self, name: str | None = None) -> Settings:
        name = self.find(name or self.default)
        return Settings() if name == NATURAL else self.saved[name]

    def save(self, name: str, settings: Settings):
        """Add a profile, or update the one with this name."""
        name = self._name(name)
        try:
            name = self.find(name)
        except KeyError:
            pass
        self._store({**self.saved, name: settings}, self.default)

    def delete(self, name: str):
        name = self._name(self.find(name))
        rest = {n: s for n, s in self.saved.items() if n != name}
        self._store(rest, NATURAL if self.default == name else self.default)

    def set_default(self, name: str):
        self._store(self.saved, self.find(name))

    def _store(self, saved, default):
        """Write a whole new file first, so a crash can't leave half of one."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"default": default, "profiles": {n: asdict(s) for n, s in saved.items()}}
        handle, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".profiles-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(data, file, indent=2, ensure_ascii=False)
            os.replace(temporary, self.path)
        except BaseException:
            os.unlink(temporary)
            raise
        self.saved, self.default = saved, default
