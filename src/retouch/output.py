"""Where results go."""

from pathlib import Path


def output_path(source: Path, folder: Path | None = None, captions=False) -> Path:
    """video.mov -> video_retouched.mov, or _retouched_2 and so on if that exists.

    With `captions`, the name must also be free for a caption file."""
    suffix = source.suffix if source.suffix.lower() == ".mov" else ".mov"
    folder = folder or source.parent
    number = 1
    while True:
        extra = "" if number == 1 else f"_{number}"
        path = folder / f"{source.stem}_retouched{extra}{suffix}"
        if not path.exists() and not (captions and path.with_suffix(".srt").exists()):
            return path
        number += 1
