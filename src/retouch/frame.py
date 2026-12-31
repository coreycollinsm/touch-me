"""Retouching one frame."""

from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np

from .color import from_linear, to_linear, to_preview
from .face import WORK, Crop, FaceFinder, ownership
from .settings import Settings
from .skin import Abpn, calm_level, correct
from .teeth import clean_teeth

EXPOSURE = 0.55  # HLG is exposed for bright displays; bring faces to normal levels
LOOKS = ("simple", "abpn", "combined")


@dataclass
class Analysis:
    crop: Crop
    image: np.ndarray  # normal-color face crop, 0-1
    gain: np.ndarray  # log color gain per crop pixel
    skin: np.ndarray
    teeth: np.ndarray  # log color gain for the teeth, kept apart from the skin's
    tooth_mask: np.ndarray
    features: np.ndarray | None  # eyes, brows, lips, nostrils; None without landmarks


@dataclass
class View:
    crop: Crop
    image: np.ndarray
    skin: np.ndarray
    face: np.ndarray
    features: np.ndarray
    points: np.ndarray | None
    calm: float | None  # redness of the calmer skin in view
    glance: np.ndarray  # tiny copy of the whole frame, for noticing cuts
    hints: tuple | None = None  # what the models said, kept so settings can change quickly


class SkinReference:
    """Remembers the person's normal skin tone from frames where they face the camera.

    In profile, or behind a hand, the skin in view may be mostly red, so judging
    "normal" from that frame alone would leave the redness in. The middle value of the last
    two seconds is used, so a pale hand passing by doesn't count as the new normal.
    """

    CUT = 0.15  # how different two frames in a row must be to count as a new scene

    def __init__(self, fps):
        self._recent = deque(maxlen=max(1, round(fps * 2)))
        self._glance = None

    def restart(self):
        """The next frame doesn't directly follow the last one, so don't compare them."""
        self._glance = None

    def shift(self, seen):
        """How much to move this frame's own estimate. Call once per frame, in order."""
        if seen.calm is None:
            return 0.0
        facing = seen.points is not None
        cut = self._glance is not None and np.abs(seen.glance - self._glance).mean() > self.CUT
        self._glance = seen.glance
        if cut and facing:
            self._recent.clear()
        if facing or not self._recent:
            self._recent.append(seen.calm)
        return float(np.clip(np.median(self._recent) - seen.calm, -10, 10))


class FrameRetoucher:
    def __init__(self, hlg, look="combined", settings=Settings(), abpn=None, shrink=2):
        """`shrink` is how much smaller than the given frames faces are judged at."""
        self.shrink = shrink
        self.hlg = hlg
        self.look = look
        self.settings = settings
        self.exposure = EXPOSURE if hlg else 1.0
        self.finder = FaceFinder()
        self.abpn = None if look == "simple" else abpn or Abpn()

    def look_at(self, frame):
        """Find the faces and their skin. Returns a View for each; none without facial skin."""
        height, width = frame.shape[:2]
        half, by = self.shrunk(frame), 2 * self.shrink
        quarter = cv2.resize(half, (width // by, height // by), interpolation=cv2.INTER_AREA)
        small = self._preview8(quarter)
        found, glance = self.finder.locate(small, width, height), _glance(small)
        crops = [crop for _, crop in found]
        return [self._view_of(half, points, crops, i, glance)
                for i, (points, _) in enumerate(found)]

    def shrunk(self, frame):
        if self.shrink == 1:
            return frame
        height, width = frame.shape[:2]
        return cv2.resize(frame, (width // self.shrink, height // self.shrink),
                          interpolation=cv2.INTER_AREA)

    def _view_of(self, half, points, crops, which, glance):
        crop = crops[which]
        image = self.view(half, crop, self.shrink)
        if points is not None:
            to_crop = crop.warp()
            points = points @ to_crop[:, :2].T + to_crop[:, 2]
        skin, face, features = self.finder.skin_masks((image * 255).astype(np.uint8), points)
        if len(crops) > 1:  # so skin inside two crops isn't corrected twice
            mine = ownership(crops, which)
            skin, face = skin * mine, face * mine
        return View(crop, image, skin, face, features, points, calm_level(image, skin), glance)

    def correct(self, seen, shift=0.0):
        """Work out the corrections for a View."""
        gain = self._gain(seen, shift)
        if seen.points is None or not self.settings.teeth:
            features = None if seen.points is None else seen.features
            return Analysis(seen.crop, seen.image, gain, seen.skin,
                            np.zeros_like(seen.image), np.zeros_like(seen.skin), features)
        return Analysis(seen.crop, seen.image, gain, seen.skin,
                        *clean_teeth(seen.image, seen.points,
                                     self.settings.strength("whitening"),
                                     self.settings.strength("stains")),
                        seen.features)

    def analyze(self, frame):
        """Both steps at once, for a single frame. Returns an Analysis for each face."""
        return [self.correct(seen) for seen in self.look_at(frame)]

    def view(self, reduced, crop, factor):
        """Normal-color analysis crop, taken from a frame already shrunk by `factor`."""
        matrix = crop.warp() @ np.float32([[factor, 0, 0], [0, factor, 0], [0, 0, 1]])
        cut = cv2.warpAffine(reduced, matrix, (WORK, WORK), flags=cv2.INTER_LINEAR,
                             borderMode=cv2.BORDER_REPLICATE)
        return to_preview(to_linear(cut, self.hlg), self.exposure)

    def _preview8(self, image):
        return (to_preview(to_linear(image, self.hlg), self.exposure) * 255).astype(np.uint8)

    def hints(self, image):
        return self.abpn.blend(image), self.abpn.blemishes(image)

    def _gain(self, seen, shift):
        image, skin, face = seen.image, seen.skin, seen.face
        if self.look == "simple":
            return correct(image, skin, face, redness=0.65, shift=shift)
        if self.look == "abpn":
            return self.abpn.gain(image, skin)
        settings = self.settings
        if not settings.skin:
            return np.zeros_like(image)
        blend, blemish = seen.hints or self.hints(image)
        base = self.abpn.gain(image, np.ones_like(skin), settings.strength("evening"), blend)
        return correct(image, skin, face, blemish, base,
                       settings.strength("redness"), settings.strength("blemishes"), shift)

    def apply(self, frame, found):
        """Apply (crop, gain map) pairs to the full-resolution frame."""
        out = frame.copy()
        for crop, gain in found:
            (x0, y0, x1, y1), changed = self.apply_crop(out, crop, gain)
            out[y0:y1, x0:x1] = changed
        return out

    def apply_crop(self, frame, crop, gain):
        """Just the part of the frame around the face: its box, and the corrected pixels."""
        height, width = frame.shape[:2]
        x0, y0 = max(crop.x, 0), max(crop.y, 0)
        x1, y1 = min(crop.x + crop.size, width), min(crop.y + crop.size, height)
        matrix = crop.warp()
        matrix[:, 2] += matrix[:, :2] @ np.float32([x0, y0])
        full = cv2.warpAffine(gain, matrix, (x1 - x0, y1 - y0),
                              flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        region = frame[y0:y1, x0:x1]
        changed = from_linear(to_linear(region, self.hlg) * cv2.exp(full), self.hlg)
        touched = np.abs(full).max(axis=2, keepdims=True) > 1e-3
        return (x0, y0, x1, y1), np.where(touched, changed, region)


def glance(frame, hlg):
    """The same tiny copy that a View has."""
    small = cv2.resize(frame, (128, 128), interpolation=cv2.INTER_AREA)
    view = to_preview(to_linear(small, hlg), EXPOSURE if hlg else 1.0)
    return _glance((view * 255).astype(np.uint8))


def _glance(small8):
    return cv2.resize(small8, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
