"""Retouching a whole video as a stream, with the steps overlapping."""

import os
import shutil
import tempfile
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .frame import FrameRetoucher, SkinReference
from .output import output_path
from .problem import Problem
from .settings import Settings
from .skin import Abpn
from .track import Tracker
from .video import VideoInfo, VideoWriter, finish, open_video, read_frames

WORKERS = 3  # frames analyzed at once; each frame in progress holds about 50 MB at 4K


def corrected(info: VideoInfo, frames, settings: Settings, render, reference=None):
    """Yield (was it retouched, render(retoucher, frame, correction or None)) for each frame."""
    local = threading.local()
    abpn = Abpn()  # safe to share, and each copy would take over 800 MB

    def retoucher():
        if not hasattr(local, "retoucher"):
            local.retoucher = FrameRetoucher(info.is_hlg, settings=settings, abpn=abpn)
        return local.retoucher

    def look_at(frame):
        return retoucher().look_at(frame)

    def correct(seen, shift):
        return retoucher().correct(seen, shift)

    main = FrameRetoucher(info.is_hlg, look="simple")  # for tracking and applying only
    reference = reference or SkinReference(float(info.fps))
    tracker = Tracker(main, float(info.fps))
    with ThreadPoolExecutor(WORKERS) as analyzers, ThreadPoolExecutor(2) as appliers:
        looking, analyzing, applying = deque(), deque(), deque()

        def correct_one():
            frame, result = looking.popleft()
            seen = result.result()
            job = None if seen is None else analyzers.submit(correct, seen, reference.shift(seen))
            analyzing.append((frame, job))

        def track_one():
            frame, job = analyzing.popleft()
            steady = tracker.step(frame, job and job.result())
            applying.append((steady is not None, appliers.submit(render, main, frame, steady)))

        def done_one():
            changed, result = applying.popleft()
            return changed, result.result()

        for frame in frames:
            looking.append((frame, analyzers.submit(look_at, frame)))
            if len(looking) > 1:
                correct_one()
            if len(analyzing) > WORKERS:
                track_one()
            if len(applying) > 2:
                yield done_one()
        while looking:
            correct_one()
        while analyzing:
            track_one()
        while applying:
            yield done_one()


def _apply(retoucher, frame, steady):
    return frame if steady is None else retoucher.apply(frame, steady.crop, steady.gain)


def retouch_video(info: VideoInfo, output: Path, progress=lambda done, touched: None,
                  settings: Settings = Settings()):
    """Saves to `output` only once everything succeeded and a face was found.

    `progress` can raise an exception to stop early; nothing is saved then.
    """
    done = touched = 0
    with tempfile.TemporaryDirectory(prefix=".retouch-", dir=output.parent) as folder:
        encoded = Path(folder) / "encoded.mov"
        writer = VideoWriter(encoded, info, info.width, info.height, info.fps,
                             mbps=max(10, round(info.mbps * 1.3)))
        frames = read_frames(info)
        results = corrected(info, frames, settings, _apply)
        try:
            for changed, frame in results:
                writer.write(frame)
                done += 1
                touched += changed
                progress(done, touched)
            writer.close()
        except BaseException:
            writer.abort()
            raise
        finally:
            results.close()
            frames.close()
        if touched:
            finished = Path(folder) / "finished.mov"
            finish(info, encoded, finished)
            finished.rename(output)
    return done, touched


def retouch_file(source: Path, folder: Path | None, settings: Settings, progress) -> Path:
    """Check everything, retouch, and return where the result was saved."""
    if not (settings.skin or settings.teeth):
        raise Problem("Everything is turned off in these settings, so there is nothing to do.")
    info = open_video(source)
    folder = folder or source.parent
    if not folder.is_dir():
        raise Problem(f"There is no folder at {folder}.")
    if not os.access(folder, os.W_OK):
        raise Problem(f"Can't save into {folder}. Choose another folder.")
    needed = info.mbps * 1.3 / 8 * info.duration * 3 / 1000 + 0.5
    free = shutil.disk_usage(folder).free / 1e9
    if free < needed:
        raise Problem(f"Not enough disk space: about {needed:.1f} GB needed, {free:.1f} GB free.")
    output = output_path(source, folder)
    _, touched = retouch_video(info, output, progress, settings)
    if not touched:
        raise NoFace("No face was found, so no new video was saved.")
    return output


class NoFace(Problem):
    pass
