"""Correcting a whole video as a stream, with the steps overlapping.

The scene is studied first, in a pass of its own. Then every frame gets its light and color,
and after that the retouching, so retouching judges the picture people will see.
"""

import os
import shutil
import tempfile
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .captions import srt
from .face import FaceFinder
from .frame import FrameRetoucher
from .grade import grade
from .lettering import Lettering
from .output import output_path
from .people import People
from .problem import Problem
from .scene import LOOKS, Scene
from .settings import Settings
from .skin import Abpn
from .subject import SubjectFinder
from .transcript import Transcript
from .video import VideoInfo, VideoWriter, finish, open_video, read_frames, timestamps

WORKERS = 3  # frames analyzed at once; each frame in progress holds about 50 MB at 4K
STUDY = 0.15  # the first pass, as a share of the whole job


def study(info: VideoInfo, start: float = 0, seconds: float | None = None,
          progress=lambda done: None, looks: float = LOOKS,
          see=lambda number, small: None) -> Scene:
    """The first pass. Its large model is out of memory again when this returns."""
    return Scene(info, SubjectFinder(FaceFinder()._segment), start, seconds, progress, looks, see)


def grade_with(frame, info, scene, number, settings: Settings):
    return grade(frame, info.is_hlg, scene.moment(number, frame),
                 *(settings.strength(name) for name in ("light", "color", "pop")))


def graded(info: VideoInfo, frames, scene: Scene, settings: Settings, first=0):
    """Yield frames with their light and color corrected. `first` is where in the scene they start."""
    with ThreadPoolExecutor(2) as pool:
        waiting = deque()
        for number, frame in enumerate(frames, first):
            waiting.append(pool.submit(grade_with, frame, info, scene, number, settings))
            if len(waiting) > 2:
                yield waiting.popleft().result()
        while waiting:
            yield waiting.popleft().result()


def corrected(info: VideoInfo, frames, settings: Settings, render, people=None, abpn=None,
              shrink=2):
    """Yield (was it retouched, render(retoucher, frame, [(crop, gain), ...])) for each frame."""
    local = threading.local()
    abpn = abpn or Abpn()  # safe to share, and each copy would take over 800 MB

    def retoucher():
        if not hasattr(local, "retoucher"):
            local.retoucher = FrameRetoucher(info.is_hlg, settings=settings, abpn=abpn,
                                             shrink=shrink)
        return local.retoucher

    def look_at(frame):
        return retoucher().look_at(frame)

    def correct(seen, shift):
        return retoucher().correct(seen, shift)

    main = FrameRetoucher(info.is_hlg, look="simple", shrink=shrink)  # for tracking and applying only
    people = people or People(main, float(info.fps))
    with ThreadPoolExecutor(WORKERS) as analyzers, ThreadPoolExecutor(2) as appliers:
        looking, analyzing, applying = deque(), deque(), deque()

        def correct_one():
            frame, result = looking.popleft()
            jobs = [(person, seen and analyzers.submit(correct, seen, person.reference.shift(seen)))
                    for person, seen in people.match(result.result())]
            analyzing.append((frame, jobs))

        def track_one():
            frame, jobs = analyzing.popleft()
            steady = [person.tracker.step(frame, job and job.result()) for person, job in jobs]
            found = [(s.crop, s.gain) for s in steady if s is not None]
            applying.append((bool(found), appliers.submit(render, main, frame, found)))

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


def captioned(info: VideoInfo, frames, lettering):
    """Draw captions last, so color and retouching don't change them."""
    ticks, unit = timestamps(info)
    for number, (changed, frame) in enumerate(frames):
        seconds = float(ticks[min(number, len(ticks) - 1)] * unit) - info.start
        yield changed, lettering.draw(frame, seconds)


def _apply(retoucher, frame, found):
    return retoucher.apply(frame, found) if found else frame


def retouch_video(info: VideoInfo, output: Path, progress=lambda done, touched: None,
                  settings: Settings = Settings(), lettering=None):
    """Saves to `output` only once everything succeeded and there was something to correct.

    `lettering` draws captions, if there are any.
    `progress` gets the work done so far, counted in frames. It can raise an exception to
    stop early; nothing is saved then.
    """
    done = touched = 0
    before = STUDY if settings.picture else 0
    scene = study(info, progress=lambda n: progress(n * before, 0)) if settings.picture else None
    with tempfile.TemporaryDirectory(prefix=".retouch-", dir=output.parent) as folder:
        encoded = Path(folder) / "encoded.mov"
        writer = VideoWriter(encoded, info, info.width, info.height, info.fps,
                             mbps=max(10, round(info.mbps * 1.3)))
        steps = [read_frames(info)]
        if scene:
            steps.append(graded(info, steps[-1], scene, settings))
        if settings.skin or settings.teeth:
            steps.append(corrected(info, steps[-1], settings, _apply))
        else:
            steps.append((False, frame) for frame in steps[-1])
        if lettering:
            steps.append(captioned(info, steps[-1], lettering))
        try:
            for changed, frame in steps[-1]:
                writer.write(frame)
                done += 1
                touched += changed or bool(scene) or bool(lettering)
                progress((scene.frames if scene else 0) * before + done * (1 - before), touched)
            writer.close()
        except BaseException:
            writer.abort()
            raise
        finally:
            for step in reversed(steps):
                step.close()
        if touched:
            finished = Path(folder) / "finished.mov"
            finish(info, encoded, finished)
            finished.rename(output)
    return done, touched


def retouch_file(source: Path, folder: Path | None, settings: Settings, progress) -> Path:
    """Check everything, retouch, and return where the result was saved."""
    wanted = settings.captions
    if not (settings.picture or settings.skin or settings.teeth or wanted.on):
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
    output = output_path(source, folder, wanted.on and wanted.file)
    lettering, captions = None, []
    if wanted.on:
        # Listening comes first, so its model is gone from memory before retouching starts.
        transcript = Transcript.of(info, lambda share: progress(0, 0))
        captions = transcript.captions(wanted)
        if captions:
            lettering = Lettering(captions, wanted, info.width, info.height, info.is_hlg,
                                  transcript.position)
        elif not (settings.picture or settings.skin or settings.teeth):
            raise Problem("No speech was found, so there is nothing to caption.")
    _, touched = retouch_video(info, output, progress, settings, lettering)
    if touched and captions and wanted.file:
        output.with_suffix(".srt").write_text(srt(captions), encoding="utf-8")
    if not touched:
        raise NoFace("No face was found, so no new video was saved.")
    return output


class NoFace(Problem):
    pass
