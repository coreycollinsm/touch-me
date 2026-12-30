"""Retouching one frame."""

from dataclasses import dataclass

import cv2
import numpy as np

from .color import from_linear, to_linear, to_preview
from .face import WORK, Crop, FaceFinder, crop_around
from .skin import Abpn, correct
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


class FrameRetoucher:
    def __init__(self, hlg, look="combined"):
        self.hlg = hlg
        self.look = look
        self.exposure = EXPOSURE if hlg else 1.0
        self.finder = FaceFinder()
        self.abpn = None if look == "simple" else Abpn()

    def analyze(self, frame):
        """Returns an Analysis, or None when there is no face."""
        height, width = frame.shape[:2]
        half = cv2.resize(frame, (width // 2, height // 2), interpolation=cv2.INTER_AREA)
        quarter = cv2.resize(half, (width // 4, height // 4), interpolation=cv2.INTER_AREA)
        points = self.finder.landmarks(self._preview8(quarter))
        if points is None:
            return None
        points *= 4
        crop = crop_around(points, width, height)
        image = self.view(half, crop, 2)
        to_crop = crop.warp()
        points = points @ to_crop[:, :2].T + to_crop[:, 2]
        skin, face = self.finder.skin_masks((image * 255).astype(np.uint8), points)
        return Analysis(crop, image, self._gain(image, skin, face), skin, *clean_teeth(image, points))

    def view(self, reduced, crop, factor):
        """Normal-color analysis crop, taken from a frame already shrunk by `factor`."""
        matrix = crop.warp() @ np.float32([[factor, 0, 0], [0, factor, 0], [0, 0, 1]])
        cut = cv2.warpAffine(reduced, matrix, (WORK, WORK), flags=cv2.INTER_LINEAR,
                             borderMode=cv2.BORDER_REPLICATE)
        return to_preview(to_linear(cut, self.hlg), self.exposure)

    def _preview8(self, image):
        return (to_preview(to_linear(image, self.hlg), self.exposure) * 255).astype(np.uint8)

    def _gain(self, image, skin, face):
        if self.look == "simple":
            return correct(image, skin, face, redness=0.65)
        if self.look == "abpn":
            return self.abpn.gain(image, skin)
        base = self.abpn.gain(image, np.ones_like(skin), strength=0.6)
        return correct(image, skin, face, self.abpn.blemishes(image), base)

    def apply(self, frame, crop, gain):
        """Apply a gain map to the full-resolution frame."""
        height, width = frame.shape[:2]
        x0, y0 = max(crop.x, 0), max(crop.y, 0)
        x1, y1 = min(crop.x + crop.size, width), min(crop.y + crop.size, height)
        matrix = crop.warp()
        matrix[:, 2] += matrix[:, :2] @ np.float32([x0, y0])
        full = cv2.warpAffine(gain, matrix, (x1 - x0, y1 - y0),
                              flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        region = frame[y0:y1, x0:x1]
        changed = from_linear(to_linear(region, self.hlg) * cv2.exp(full), self.hlg)
        out = frame.copy()
        touched = np.abs(full).max(axis=2, keepdims=True) > 1e-3
        out[y0:y1, x0:x1] = np.where(touched, changed, region)
        return out
