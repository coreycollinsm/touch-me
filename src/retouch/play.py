"""Moving pictures for the interface: live playback and two-second previews."""

import subprocess
import tempfile
from collections import deque
from itertools import islice
from pathlib import Path

import cv2
import numpy as np

from .color import to_screen
from .face import Crop
from .preview import Clip, Previewer
from .process import corrected, graded
from .settings import Settings
from .video import read_frames, read_small

LONGEST = 1280  # size of each side while playing; stills stay full size
SECONDS = 2
_LABELS = ("scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=range=tv:"
           "colorspace=bt709:color_primaries=bt709:color_trc=iec61966-2-1")
_CODEC = ["-c:v", "h264_videotoolbox", "-profile:v", "high", "-level", "5.1", "-realtime", "1"]
VIDEO_CODEC, AUDIO_CODEC = "avc1.640033", "mp4a.40.2"


def shown_size(info) -> tuple[int, int]:
    scale = min(1, LONGEST / max(info.width, info.height))
    return tuple(max(2, round(x * scale / 2) * 2) for x in (info.width, info.height))


def write_look_table(path: Path):
    """to_screen as a table FFmpeg can apply while playing."""
    steps = np.round(np.linspace(0, 65535, 33)).astype(np.uint16)
    blue, green, red = np.meshgrid(steps, steps, steps, indexing="ij")
    shown = to_screen(np.stack([red, green, blue], -1).reshape(1, -1, 3), True)[0]
    rows = "\n".join("{:.5f} {:.5f} {:.5f}".format(*row) for row in shown)
    path.write_text(f"LUT_3D_SIZE {len(steps)}\n{rows}\n")


class Player:
    def __init__(self):
        self._folder = tempfile.TemporaryDirectory(prefix="touch-me-")
        self.folder = Path(self._folder.name)
        write_look_table(self.folder / "hlg.cube")

    def close(self):
        self._folder.cleanup()

    def stream(self, clip: Clip, number: int, saved: Clip | None = None):
        """Play from a frame on. With `saved`, the result is shown to the right.

        Returns the running FFmpeg, whose output is an MP4, and that MP4's codecs.
        """
        sources, parts = [], []
        width, height = shown_size(clip.info)
        for i, each in enumerate([clip, saved] if saved else [clip]):
            start = each.moment(number)
            sources += ["-hwaccel", "videotoolbox", *(["-ss", str(start)] if start else []),
                        "-i", str(each.path)]
            parts.append(f"[{i}:v:0]scale={width}:{height}:flags=bilinear[s{i}]")
        joined = "[s0][s1]hstack," if saved else "[s0]"
        look = "format=gbrp16le,lut3d=file=hlg.cube:interp=tetrahedral," if clip.info.is_hlg else ""
        known = [i for i, name in enumerate(clip.info.audio) if name not in ("unknown", "apple_apac")]
        sound = ["-map", f"0:a:{known[0]}", "-c:a", "aac", "-ac", "2", "-b:a", "160k"] if known else []
        process = subprocess.Popen(
            ["ffmpeg", "-v", "error", *sources,
             "-filter_complex", ";".join([*parts, f"{joined}{look}{_LABELS}[v]"]),
             "-map", "[v]", *_CODEC, "-b:v", "16M" if saved else "8M", "-g", "30", *sound,
             "-movflags", "frag_keyframe+empty_moov+default_base_moof", "-frag_duration", "500000",
             "-f", "mp4", "-"],
            stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, cwd=self.folder,
            start_new_session=True)
        return process, VIDEO_CODEC + (f",{AUDIO_CODEC}" if known else "")

    def two_seconds(self, clip: Clip, number: int, settings: Settings, preview: Previewer,
                    progress) -> tuple[Path, int, int, bool]:
        """Retouch about two seconds: (video with both sides, first frame, how many, any change)."""
        info, fps = clip.info, float(clip.info.fps)
        wanted = min(len(clip.times), max(2, round(SECONDS * fps)))
        first = min(number, len(clip.times) - wanted)
        lead = min(first, round(0.4 * fps))  # lets the motion smoothing settle in
        width, height = shown_size(info)
        # Faces are judged at half size anyway, and the preview is shown smaller still.
        longest = max(info.width, info.height)
        half = longest / 2 >= LONGEST
        scale = width / info.width * (2 if half else 1)

        originals = deque()

        def remember(frames):
            for frame in frames:
                originals.append(cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA))
                yield frame

        def render(retoucher, frame, found):
            after = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
            small = [(Crop(*(round(x * scale) for x in (crop.x, crop.y, crop.size))), gain)
                     for crop, gain in found]
            return retoucher.apply(after, small)

        def side_by_side(after):
            both = to_screen(np.hstack([originals.popleft(), after]), info.is_hlg)
            return (both * 255 + 0.5).astype(np.uint8)

        path = Path(tempfile.mkstemp(suffix=".mp4", dir=self.folder)[1])
        encoder = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
             "-s", f"{width * 2}x{height}", "-r", str(info.fps), "-i", "-", "-vf", _LABELS,
             *_CODEC, "-b:v", "24M", "-g", "5", "-movflags", "+faststart", str(path)],
            stdin=subprocess.PIPE, start_new_session=True)
        begin = first - lead
        steps = [read_small(info, longest // 2, "", clip.moment(begin)) if half
                 else read_frames(info, clip.moment(begin))]
        total, touched = lead + wanted, settings.picture
        try:
            scene = None
            if settings.picture:
                # As in the finished video, light changes are known a little ahead.
                early = int(np.searchsorted(clip.times, clip.times[begin] - preview.BEFORE))
                length = clip.times[begin] - clip.times[early] + total / fps + preview.AFTER
                around = length * fps
                scene = preview.study(clip, early, begin, length, preview.LOOKS,
                                      lambda n: progress(0.2 * min(1, n / around)))
            steps.append(remember(islice(steps[-1], total)))
            if scene:
                steps.append(graded(info, steps[-1], scene, settings, begin - early))
            if settings.skin or settings.teeth:
                people = preview.people_before(clip, begin, fps, scene, early if scene else 0,
                                               settings)
                steps.append(corrected(info, steps[-1], settings, render, people,
                                       preview.abpn(), 1 if half else 2))
            else:
                steps.append((False, cv2.resize(f, (width, height), interpolation=cv2.INTER_AREA))
                             for f in steps[-1])
            for i, (changed, after) in enumerate(steps[-1]):
                both = side_by_side(after)
                share = (i + 1) / total
                progress(0.2 + 0.8 * share if scene else share)
                if i >= lead:
                    touched |= changed
                    encoder.stdin.write(both.data)
            encoder.stdin.close()
            if encoder.wait():
                raise RuntimeError("FFmpeg could not make the preview")
        except BaseException:
            encoder.kill()
            encoder.wait()
            path.unlink(missing_ok=True)
            raise
        finally:
            for step in reversed(steps):
                step.close()
        return path, first, wanted, touched
