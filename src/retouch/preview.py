"""Stills for the interface: exact frames, thumbnails and single-frame previews."""

import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from pathlib import Path

import cv2
import numpy as np

from .color import to_screen
from .frame import EXPOSURE, FrameRetoucher, SkinReference, glance
from .people import SAME, People, apart
from .process import grade_with, study
from .settings import Settings
from .video import open_video, read_frame, read_frames, read_small, timestamps

THUMBS = 60  # at most, per video


class Recent:
    """Keeps the last few results, and makes each one only once."""

    def __init__(self, size):
        self._size, self._items, self._lock = size, OrderedDict(), threading.Lock()
        self._making = {}

    def get(self, key, make):
        with self._lock:
            making = self._making.setdefault(key, threading.Lock())
        with making:
            with self._lock:
                if key in self._items:
                    self._items.move_to_end(key)
                    return self._items[key]
            value = make()
            with self._lock:
                self._items[key] = value
                while len(self._items) > self._size:
                    self._making.pop(self._items.popitem(last=False)[0], None)
            return value


def picture(frame, hlg, quality=92) -> bytes:
    """A normal-color JPEG that looks the way the video does in other Mac apps."""
    image = to_screen(frame, hlg)
    ok, data = cv2.imencode(".jpg", (image[..., ::-1] * 255 + 0.5).astype(np.uint8),
                            [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("Could not make a picture of this frame")
    return data.tobytes()


class Clip:
    """One video in the list."""

    def __init__(self, key: str, path: Path):
        self.key, self.path, self.info = key, path, open_video(path)
        self._lock = threading.Lock()
        self._times = None

    @property
    def times(self) -> np.ndarray:
        """Seconds from the start of the file at which each frame is shown."""
        with self._lock:
            if self._times is None:
                ticks, unit = timestamps(self.info)
                self._times = np.array(ticks, np.float64) * float(unit) - self.info.start
        return self._times

    def seek(self, number: int) -> float:
        """A moment just before a frame, so that FFmpeg's next frame is that one."""
        times = self.times
        gap = times[number] - times[number - 1] if number else 0
        return max(0.0, float(times[number] - gap / 2))

    def read(self, number: int) -> np.ndarray:
        if number < 8:  # jumping isn't exact at the very start of some trimmed videos
            frames = read_frames(self.info)
            try:
                return next(islice(frames, number, None))
            finally:
                frames.close()
        return read_frame(self.info, self.seek(number))

    def moment(self, number: int) -> float:
        """Where to start so that this frame comes first, or 0 for the start of the video."""
        return self.seek(number) if number else 0

    def strip(self):
        """Small stills through the video, side by side: (JPEG, how many)."""
        step = self.info.duration / THUMBS
        pick = f"select=isnan(prev_selected_t)+gte(t-prev_selected_t\\,{step:.4f})"
        stills = list(read_small(self.info, 200, pick, only_key=True))
        if not stills:
            stills = [read_frame(self.info, 0)[::8, ::8]]
        return picture(np.hstack(stills), self.info.is_hlg, 85), len(stills)


class Previewer:
    BEFORE, AFTER = 2.0, 1.2  # seconds around a frame that decide how it is corrected
    LOOKS = 2  # times a second the subject is found; less than for the finished video

    def __init__(self):
        # The models stay on one thread, and one preview at a time is fastest anyway.
        self._engine = ThreadPoolExecutor(1)
        self._frames, self._stills = Recent(3), Recent(40)
        self._scenes, self._looks, self._shifts = Recent(8), Recent(3), Recent(40)
        self._passed = None, []  # what the last scene went by: (start, end), [(moment, frame)]
        self._retoucher = None
        self._engine.submit(self._load)  # get the slow part over with early

    def _load(self):
        if self._retoucher is None:
            self._retoucher = FrameRetoucher(True)
            self._retoucher.hints(np.zeros((1024, 1024, 3), np.float32))
        return self._retoucher

    def _use(self, clip):
        retoucher = self._load()
        retoucher.hlg = clip.info.is_hlg
        retoucher.exposure = EXPOSURE if clip.info.is_hlg else 1.0
        return retoucher

    def forget(self):
        """Free the memory held for quick previews."""
        self._frames, self._scenes, self._looks = Recent(3), Recent(8), Recent(3)
        self._passed = None, []

    def frame(self, clip: Clip, number: int) -> np.ndarray:
        return self._frames.get((clip.key, number), lambda: clip.read(number))

    def still(self, clip: Clip, number: int) -> bytes:
        return self._stills.get((clip.key, number),
                                lambda: picture(self.frame(clip, number), clip.info.is_hlg))

    def retouched(self, clip: Clip, number: int, settings: Settings):
        """The corrected part of a frame: (box, JPEG), or None if nothing was corrected."""
        return self._engine.submit(self._retouch, clip, number, settings).result()

    def _retouch(self, clip, number, settings):
        retoucher = self._use(clip)
        look = (settings.light, settings.color, settings.pop) if settings.picture else None
        faces = settings.skin or settings.teeth
        frame, seen = self._looks.get((clip.key, number, look, bool(faces)),
                                      lambda: self._look(clip, number, settings))
        if not seen and not settings.picture:
            return None
        retoucher.settings = settings
        for view, shift in seen:
            found = retoucher.correct(view, shift)
            frame = retoucher.apply(frame, [(view.crop, found.gain + found.teeth)])
        height, width = frame.shape[:2]
        return (0, 0, width, height), picture(frame, clip.info.is_hlg)

    def _look(self, clip, number, settings):
        """Everything that doesn't depend on the skin and teeth settings:
        the frame with its light and color done, and what was seen of each face."""
        frame = self.frame(clip, number)
        scene, first = None, 0
        if settings.picture:
            scene, first = self._scenes.get((clip.key, number), lambda: self._scene(clip, number))
            frame = grade_with(frame, clip.info, scene, number - first, settings)
        if not (settings.skin or settings.teeth):
            return frame, []
        views = self._retoucher.look_at(frame)
        shifts = self._shifts.get((clip.key, number), list)
        if any(self._known(shifts, view) is None for view in views):
            shifts.clear()
            people = self._people_before(clip, number, 4, scene, first, settings)
            for person, view in people.match(views):
                if view is not None:
                    shifts.append((view.crop, person.reference.shift(view)))
        for view in views:
            view.hints = self._retoucher.hints(view.image)
        return frame, [(view, self._known(shifts, view)) for view in views]

    @staticmethod
    def _known(shifts, view):
        """How far this face's skin is from the person's usual tone, if an earlier look at
        this frame found out. It hardly depends on the light and color settings."""
        near = [(apart(crop, view.crop), shift) for crop, shift in shifts]
        gap, shift = min(near, default=(SAME, None))
        return shift if gap < SAME else None

    def _scene(self, clip, number):
        """(the scene around a frame, the frame it starts at)"""
        times = clip.times
        first = int(np.searchsorted(times, times[number] - self.BEFORE))
        length = self.AFTER + times[number] - times[first]
        return self.study(clip, first, number, length, self.LOOKS), first

    def study(self, clip, first, number, seconds, looks, progress=lambda done: None):
        """The scene from frame `first` on, noting what `_people_before(number)` will need."""
        every, passed = self._every(clip), []
        start = self._since(clip, number)

        def see(i, small):
            i += first - start
            if 0 <= i < number - start:
                passed.append((glance(small, clip.info.is_hlg), None if i % every else small))

        scene = study(clip.info, clip.moment(first), seconds, progress, looks, see)
        self._passed = (clip.key, number), passed
        return scene

    @staticmethod
    def _since(clip, number):
        return int(np.searchsorted(clip.times, clip.times[number] - 2))

    @staticmethod
    def _every(clip):
        """Looking for faces in a few of the earlier frames is enough."""
        return max(1, round(float(clip.info.fps) / 4))

    def _earlier(self, clip, number):
        """The last two seconds: (glance, small frame or None if skipped) for each frame."""
        key, passed = self._passed
        if key == (clip.key, number):
            self._passed = None, []  # it's a lot of memory, and only needed once
            return passed
        start, every = self._since(clip, number), self._every(clip)
        if number == start:
            return []
        moment = clip.moment(start)
        return [(glance(small, clip.info.is_hlg), None if i % every else small) for i, small in
                enumerate(read_small(clip.info, 1280, "", moment, clip.seek(number) - moment))]

    def abpn(self):
        """The loaded skin model, which is safe to share."""
        return self._engine.submit(lambda: self._load().abpn).result()

    def people_before(self, clip, number, fps, scene=None, first=0, settings=None):
        """Who the finished video would know by this frame, and their usual skin tone."""
        return self._engine.submit(self._people_before, clip, number, fps, scene, first,
                                   settings).result()

    def _people_before(self, clip, number, fps, scene, first, settings):
        """The finished video judges normal skin tone from the last two seconds, so do the same."""
        self._use(clip)
        people, before = People(self._retoucher, fps), None
        start = self._since(clip, number)
        for i, (now, earlier) in enumerate(self._earlier(clip, number), start):
            # Every frame is compared with the next: a scene cut starts the judging over.
            if before is not None and np.abs(now - before).mean() > SkinReference.CUT:
                people = People(self._retoucher, fps)
            before = now
            if earlier is None:
                continue
            if scene is not None and i >= first:
                earlier = grade_with(earlier, clip.info, scene, i - first, settings)
            for person, view in people.match(self._retoucher.look_at(earlier)):
                if view is not None:
                    view.glance = 0  # cuts are already handled above
                    for _ in range(max(1, round(fps / 4))):  # it stands for the skipped ones
                        person.reference.shift(view)
        if before is not None and np.abs(glance(self.frame(clip, number), clip.info.is_hlg)
                                         - before).mean() > SkinReference.CUT:
            people = People(self._retoucher, fps)
        people.begin()
        return people
