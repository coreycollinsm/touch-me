"""Reading videos through FFmpeg."""

import json
import queue
import subprocess
import threading
import sys
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np

from .problem import Problem
from .spatial import repair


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
    mbps: float
    start: float = 0.0  # when the file's own clock begins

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
        mbps=float(video.get("bit_rate") or data["format"].get("bit_rate") or 40e6) / 1e6,
        start=float(data["format"].get("start_time") or 0),
    )


def open_video(path: Path) -> VideoInfo:
    """Like probe, but explains what's wrong with a file that can't be used."""
    if not path.exists():
        raise Problem("There is no file here. Check the path, or drag the video into the window.")
    if not path.is_file():
        raise Problem("That is a folder, not a video.")
    try:
        info = probe(path)
    except (subprocess.CalledProcessError, ValueError, KeyError, ZeroDivisionError):
        raise Problem("This doesn't look like a video that can be read.") from None
    if info.transfer == "smpte2084":
        raise Problem("This kind of HDR (HDR10/PQ) isn't supported yet. iPhone HDR is.")
    return info


def _from(seconds: float):
    # Seeking to 0 isn't harmless: in some trimmed videos it skips the first few frames.
    return ["-ss", str(seconds)] if seconds else []


def ahead(frames, most=6):
    """The same frames, with the next few read in the background while one is being used."""
    ready, room, stop = queue.Queue(), threading.Semaphore(most), threading.Event()

    def read():
        try:
            for frame in frames:
                ready.put((frame, None))
                room.acquire()
                if stop.is_set():
                    break
            ready.put((None, None))
        except BaseException as problem:
            ready.put((None, problem))
        finally:
            frames.close()

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        while True:
            frame, problem = ready.get()
            if problem:
                raise problem
            if frame is None:
                return
            room.release()
            yield frame
    finally:
        stop.set()
        room.release()
        reader.join()


def read_small(info: VideoInfo, longest: int, filters: str = "", start: float = 0,
               seconds: float | None = None, only_key: bool = False):
    """Yield shrunken frames, as 16-bit RGB in the video's own color space."""
    scale = min(1, longest / max(info.width, info.height))
    width, height = (max(2, round(x * scale / 2) * 2) for x in (info.width, info.height))
    process = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-hwaccel", "videotoolbox",
         *(["-skip_frame", "nokey"] if only_key else []),
         *_from(start), *([] if seconds is None else ["-t", str(seconds)]),
         "-i", str(info.path), "-map", "0:v:0",
         "-vf", f"{filters + ',' if filters else ''}scale={width}:{height}:flags=area",
         "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb48le", "-"],
        stdout=subprocess.PIPE, start_new_session=True)
    size = width * height * 6
    try:
        while len(raw := process.stdout.read(size)) == size:
            yield np.frombuffer(raw, np.uint16).reshape(height, width, 3)
    finally:
        process.stdout.close()
        process.wait()


def read_frame(info: VideoInfo, seconds: float) -> np.ndarray:
    """One frame at `seconds`, as 16-bit RGB in the video's own color space."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", *_from(seconds), "-i", str(info.path),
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
        ["ffmpeg", "-v", "error", *_from(start), *limit, "-i", str(info.path),
         "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb48le", "-"],
        stdout=subprocess.PIPE, start_new_session=True)  # so Ctrl-C reaches us, not FFmpeg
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
             # No reordered frames, so exact timestamps can be put back afterwards.
             "-c:v", "hevc_videotoolbox", "-profile:v", "main10", "-b:v", f"{mbps}M", "-bf", "0",
             "-tag:v", "hvc1", str(path)],
            stdin=subprocess.PIPE, start_new_session=True)

    def write(self, frame):
        self._process.stdin.write(np.ascontiguousarray(frame).data)

    def close(self):
        self._process.stdin.close()
        if self._process.wait():
            raise RuntimeError("FFmpeg could not save the video")

    def abort(self):
        self._process.kill()
        self._process.wait()


def timestamps(info: VideoInfo) -> tuple[list[int], Fraction]:
    """Display time of every frame, and the unit those times are in."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "packet=pts,flags:stream=time_base", "-of", "json", str(info.path)],
        check=True, capture_output=True, text=True).stdout
    data = json.loads(out)
    shown = [p["pts"] for p in data["packets"] if "D" not in p["flags"]]
    unit = Fraction(data["streams"][0]["time_base"])
    if unit.numerator != 1:
        raise ValueError(f"Unusual time unit {unit} in {info.path}")
    return sorted(shown), unit


def finish(info: VideoInfo, encoded: Path, output: Path):
    """Put the original frame times back and copy the original audio across untouched."""
    times, unit = timestamps(info)
    timed = encoded.with_name("timed.mov")
    # In its own process: PyAV and OpenCV each bundle FFmpeg and shouldn't be loaded together.
    subprocess.run([sys.executable, "-m", "retouch.retime", str(encoded), str(timed)],
                   input=json.dumps({"times": times, "unit": unit.denominator}),
                   text=True, check=True)
    try:
        _combine(info, timed, output, "1:a?")
    except subprocess.CalledProcessError:
        # Some audio can't be copied into a .mov file; convert it instead.
        _combine(info, timed, output, "1:a:0?", ["-c:a", "aac", "-b:a", "256k"])
    if not repair(info.path, output):
        _combine(info, timed, output, "1:a:0?")  # keep just the main audio


def _combine(info: VideoInfo, timed: Path, output: Path, audio: str, encode=()):
    # Capture date and camera are kept. The GPS location is left out on purpose.
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(timed), "-i", str(info.path),
         "-map", "0:v:0", "-map", audio, "-c", "copy", *encode, "-map_metadata", "1",
         "-metadata", "com.apple.quicktime.location.ISO6709=",
         "-metadata", "com.apple.quicktime.location.accuracy.horizontal=",
         "-metadata", "location=", "-metadata", "location-eng=",
         "-movflags", "use_metadata_tags", "-tag:v", "hvc1", "-f", "mov", str(output)],
        check=True)
