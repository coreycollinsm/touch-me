"""Where results go."""

from pathlib import Path


def output_path(source: Path, folder: Path | None = None) -> Path:
    """video.mov -> video_retouched.mov, or _retouched_2 and so on if that exists."""
    suffix = source.suffix if source.suffix.lower() == ".mov" else ".mov"
    folder = folder or source.parent
    number = 1
    while True:
        extra = "" if number == 1 else f"_{number}"
        path = folder / f"{source.stem}_retouched{extra}{suffix}"
        if not path.exists():
            return path
        number += 1
