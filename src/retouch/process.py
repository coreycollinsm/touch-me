"""Retouching a whole video as a stream, with the steps overlapping."""

import tempfile
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .frame import FrameRetoucher
from .track import Tracker
from .video import VideoInfo, VideoWriter, finish, read_frames

WORKERS = 3  # frames analyzed at once; each frame in progress holds about 50 MB at 4K


def retouch_video(info: VideoInfo, output: Path, progress=lambda done, touched: None):
    local = threading.local()

    def retoucher():
        if not hasattr(local, "retoucher"):
            local.retoucher = FrameRetoucher(info.is_hlg)
        return local.retoucher

    def analyze(frame):
        return retoucher().analyze(frame)

    main = FrameRetoucher(info.is_hlg, look="simple")  # for tracking and applying only
    tracker = Tracker(main, float(info.fps))
    done = touched = 0
    with tempfile.TemporaryDirectory(prefix=".retouch-", dir=output.parent) as folder:
        encoded = Path(folder) / "encoded.mov"
        writer = VideoWriter(encoded, info, info.width, info.height, info.fps,
                             mbps=max(10, round(info.mbps * 1.3)))
        frames = read_frames(info)
        try:
            with ThreadPoolExecutor(WORKERS) as analyzers, ThreadPoolExecutor(2) as appliers:
                analyzing, applying = deque(), deque()

                def write_one():
                    nonlocal done, touched
                    changed, result = applying.popleft()
                    writer.write(result.result())
                    done += 1
                    touched += changed
                    progress(done, touched)

                def track_one():
                    frame, result = analyzing.popleft()
                    steady = tracker.step(frame, result.result())
                    if steady is None:
                        applying.append((False, appliers.submit(lambda f=frame: f)))
                    else:
                        applying.append(
                            (True, appliers.submit(main.apply, frame, steady.crop, steady.gain)))
                    if len(applying) > 2:
                        write_one()

                for frame in frames:
                    analyzing.append((frame, analyzers.submit(analyze, frame)))
                    if len(analyzing) > WORKERS:
                        track_one()
                while analyzing:
                    track_one()
                while applying:
                    write_one()
            writer.close()
        except BaseException:
            writer.abort()
            raise
        finally:
            frames.close()
        finish(info, encoded, output)
    return done, touched
