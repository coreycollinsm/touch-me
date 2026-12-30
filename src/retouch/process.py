"""Retouching a whole video as a stream, with the steps overlapping."""

import tempfile
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .frame import FrameRetoucher, SkinReference
from .settings import Settings
from .track import Tracker
from .video import VideoInfo, VideoWriter, finish, read_frames

WORKERS = 3  # frames analyzed at once; each frame in progress holds about 50 MB at 4K


def retouch_video(info: VideoInfo, output: Path, progress=lambda done, touched: None,
                  settings: Settings = Settings()):
    """Saves to `output` only once everything succeeded and a face was found."""
    local = threading.local()

    def retoucher():
        if not hasattr(local, "retoucher"):
            local.retoucher = FrameRetoucher(info.is_hlg, settings=settings)
        return local.retoucher

    def look_at(frame):
        return retoucher().look_at(frame)

    def correct(seen, shift):
        return retoucher().correct(seen, shift)

    main = FrameRetoucher(info.is_hlg, look="simple")  # for tracking and applying only
    reference = SkinReference(float(info.fps))
    tracker = Tracker(main, float(info.fps))
    done = touched = 0
    with tempfile.TemporaryDirectory(prefix=".retouch-", dir=output.parent) as folder:
        encoded = Path(folder) / "encoded.mov"
        writer = VideoWriter(encoded, info, info.width, info.height, info.fps,
                             mbps=max(10, round(info.mbps * 1.3)))
        frames = read_frames(info)
        try:
            with ThreadPoolExecutor(WORKERS) as analyzers, ThreadPoolExecutor(2) as appliers:
                looking, analyzing, applying = deque(), deque(), deque()

                def write_one():
                    nonlocal done, touched
                    changed, result = applying.popleft()
                    writer.write(result.result())
                    done += 1
                    touched += changed
                    progress(done, touched)

                def correct_one():
                    frame, result = looking.popleft()
                    seen = result.result()
                    job = None if seen is None else analyzers.submit(
                        correct, seen, reference.shift(seen))
                    analyzing.append((frame, job))
                    if len(analyzing) > WORKERS:
                        track_one()

                def track_one():
                    frame, job = analyzing.popleft()
                    steady = tracker.step(frame, job and job.result())
                    if steady is None:
                        applying.append((False, appliers.submit(lambda f=frame: f)))
                    else:
                        applying.append(
                            (True, appliers.submit(main.apply, frame, steady.crop, steady.gain)))
                    if len(applying) > 2:
                        write_one()

                for frame in frames:
                    looking.append((frame, analyzers.submit(look_at, frame)))
                    if len(looking) > 1:
                        correct_one()
                while looking:
                    correct_one()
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
        if touched:
            finished = Path(folder) / "finished.mov"
            finish(info, encoded, finished)
            finished.rename(output)
    return done, touched
