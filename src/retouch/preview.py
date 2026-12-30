"""Stills for the interface: exact frames, thumbnails and single-frame previews."""

import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from pathlib import Path

import cv2
import numpy as np

from .color import to_linear, to_preview
from .frame import EXPOSURE, FrameRetoucher, SkinReference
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
    """A normal-color JPEG, exposed the same way for every still so they can be compared."""
    image = to_preview(to_linear(frame, hlg), EXPOSURE if hlg else 1.0)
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

    def strip(self):
        """Small stills through the video, side by side: (JPEG, how many)."""
        step = self.info.duration / THUMBS
        pick = f"select=isnan(prev_selected_t)+gte(t-prev_selected_t\\,{step:.4f})"
        stills = list(read_small(self.info, 200, pick, only_key=True))
        if not stills:
            stills = [read_frame(self.info, 0)[::8, ::8]]
        return picture(np.hstack(stills), self.info.is_hlg, 85), len(stills)


class Previewer:
    def __init__(self):
        # The models stay on one thread, and one preview at a time is fastest anyway.
        self._engine = ThreadPoolExecutor(1)
        self._frames, self._stills, self._looks = Recent(3), Recent(40), Recent(5)
        self._retoucher = None
        self._engine.submit(self._load)  # get the slow part over with early

    def _load(self):
        if self._retoucher is None:
            self._retoucher = FrameRetoucher(True)
            self._retoucher.hints(np.zeros((1024, 1024, 3), np.float32))
        return self._retoucher

    def frame(self, clip: Clip, number: int) -> np.ndarray:
        return self._frames.get((clip.key, number), lambda: clip.read(number))

    def still(self, clip: Clip, number: int) -> bytes:
        return self._stills.get((clip.key, number),
                                lambda: picture(self.frame(clip, number), clip.info.is_hlg))

    def retouched(self, clip: Clip, number: int, settings: Settings):
        """The corrected part of a frame: (box, JPEG), or None if there is no face."""
        return self._engine.submit(self._retouch, clip, number, settings).result()

    def _retouch(self, clip, number, settings):
        retoucher = self._load()
        retoucher.hlg = clip.info.is_hlg
        retoucher.exposure = EXPOSURE if clip.info.is_hlg else 1.0
        look = self._looks.get((clip.key, number), lambda: self._look(clip, number))
        if look is None:
            return None
        frame, seen, shift = look
        retoucher.settings = settings
        found = retoucher.correct(seen, shift)
        box, pixels = retoucher.apply_crop(frame, seen.crop, found.gain + found.teeth)
        return box, picture(pixels, clip.info.is_hlg)

    def _look(self, clip, number):
        """Everything about a frame that doesn't depend on the settings."""
        frame = self.frame(clip, number)
        seen = self._retoucher.look_at(frame)
        if seen is None:
            return None
        # The finished video judges normal skin tone from the last two seconds, so do the same.
        # Looking for the face in a few of those frames is enough, but every one is compared
        # with the next, because a scene cut starts the judging over.
        reference, now = SkinReference(4), clip.seek(number)
        start, before = max(0.0, now - 2), None
        every = max(1, round(float(clip.info.fps) / 4))
        if now > start:
            for i, earlier in enumerate(read_small(clip.info, 1280, "", start, now - start)):
                glance = self._retoucher.glance(earlier)
                if before is not None and np.abs(glance - before).mean() > reference.CUT:
                    reference = SkinReference(4)
                before = glance
                view = self._retoucher.look_at(earlier) if i % every == 0 else None
                if view is not None:
                    view.glance = 0  # cuts are already handled above
                    reference.shift(view)
        if before is not None and np.abs(seen.glance - before).mean() > reference.CUT:
            reference = SkinReference(4)
        glance, seen.glance = seen.glance, 0
        shift = reference.shift(seen)
        seen.glance = glance
        seen.hints = self._retoucher.hints(seen.image)
        return frame, seen, shift
