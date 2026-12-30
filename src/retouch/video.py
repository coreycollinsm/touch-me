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


def read_frames(info: VideoInfo, start: float = 0, seconds: float | None = None):
    """Yield frames in order, as 16-bit RGB in the video's own color space."""
    limit = [] if seconds is None else ["-t", str(seconds)]
    process = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-ss", str(start), *limit, "-i", str(info.path),
         "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb48le", "-"],
        stdout=subprocess.PIPE)
    size = info.width * info.height * 6
    try:
        while len(raw := process.stdout.read(size)) == size:
            yield np.frombuffer(raw, np.uint16).reshape(info.height, info.width, 3)
    finally:
        process.stdout.close()
        process.wait()


class VideoWriter:
    """Encode 16-bit RGB frames to 10-bit HEVC, keeping the source's color description."""

    def __init__(self, path, info: VideoInfo, width, height, fps, mbps=60):
        def known(value, fallback):
            return fallback if value in ("unknown", None) else value

        matrix = known(info.matrix, "bt709")
        primaries = known(info.primaries, "bt709")
        transfer = known(info.transfer, "bt709")
        # Labels must be set on the frames themselves; the encoder ignores plain flags.
        labels = (f"setparams=range=tv:colorspace={matrix}"
                  f":color_primaries={primaries}:color_trc={transfer}")
        self._process = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb48le",
             "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
             "-vf", f"scale=out_color_matrix={matrix}:out_range=tv,format=p010le,{labels}",
             "-c:v", "hevc_videotoolbox", "-profile:v", "main10", "-b:v", f"{mbps}M",
             "-tag:v", "hvc1", str(path)],
            stdin=subprocess.PIPE)

    def write(self, frame):
        self._process.stdin.write(np.ascontiguousarray(frame).data)

    def close(self):
        self._process.stdin.close()
        if self._process.wait():
            raise RuntimeError("FFmpeg could not save the video")
