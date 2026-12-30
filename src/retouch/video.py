"""Reading videos through FFmpeg."""

import json
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class VideoInfo:
    path: Path
    width: int  # as displayed, after rotation
    height: int
    fps: Fraction
    frames: int
    duration: float
    codec: str
    pix_fmt: str
    transfer: str
    primaries: str
    matrix: str
    color_range: str
    audio: tuple[str, ...]

    @property
    def is_hlg(self) -> bool:
        return self.transfer == "arib-std-b67"


def probe(path: str | Path) -> VideoInfo:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"No such file: {path}")
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    data = json.loads(out)
    video = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    if video is None:
        raise ValueError(f"No video track in {path}")
    rotation = next(
        (int(d["rotation"]) for d in video.get("side_data_list", []) if "rotation" in d), 0
    )
    width, height = video["width"], video["height"]
    if rotation % 180:
        width, height = height, width
    return VideoInfo(
        path=path,
        width=width,
        height=height,
        fps=Fraction(video["avg_frame_rate"]),
        frames=int(video.get("nb_frames", 0)),
        duration=float(data["format"]["duration"]),
        codec=video["codec_name"],
        pix_fmt=video["pix_fmt"],
        transfer=video.get("color_transfer", "unknown"),
        primaries=video.get("color_primaries", "unknown"),
        matrix=video.get("color_space", "unknown"),
        color_range=video.get("color_range", "unknown"),
        audio=tuple(s["codec_name"] for s in data["streams"] if s["codec_type"] == "audio"),
    )


def read_frame(info: VideoInfo, seconds: float) -> np.ndarray:
    """One frame at `seconds`, as 16-bit RGB in the video's own color space."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(info.path),
         "-map", "0:v:0", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb48le", "-"],
        check=True, capture_output=True,
    ).stdout
    if not raw:
        raise ValueError(f"No frame at {seconds}s in {info.path}")
    return np.frombuffer(raw, np.uint16).reshape(info.height, info.width, 3)
