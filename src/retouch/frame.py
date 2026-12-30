"""Retouching one frame."""

import cv2
import numpy as np

from .color import from_linear, to_linear, to_preview
from .face import WORK, FaceFinder, crop_around
from .skin import Abpn, correct

EXPOSURE = 0.55  # HLG is exposed for bright displays; bring faces to normal levels
LOOKS = ("simple", "abpn", "combined")


class FrameRetoucher:
    def __init__(self, hlg, look="combined"):
        self.hlg = hlg
        self.look = look
        self.exposure = EXPOSURE if hlg else 1.0
        self.finder = FaceFinder()
        self.abpn = None if look == "simple" else Abpn()

    def analyze(self, frame):
        """Returns (crop, gain map, skin mask), or None when there is no face."""
        height, width = frame.shape[:2]
        half = cv2.resize(frame, (width // 2, height // 2), interpolation=cv2.INTER_AREA)
        preview = to_preview(to_linear(half, self.hlg), self.exposure)
        points = self.finder.landmarks((preview * 255).astype(np.uint8))
        if points is None:
            return None
        points *= 2
        crop = crop_around(points, width, height)
        to_crop = crop.warp()
        from_half = to_crop @ np.float32([[2, 0, 0], [0, 2, 0], [0, 0, 1]])
        face = cv2.warpAffine(preview, from_half, (WORK, WORK), flags=cv2.INTER_AREA,
                              borderMode=cv2.BORDER_REPLICATE)
        points = points @ to_crop[:, :2].T + to_crop[:, 2]
        skin, face_only = self.finder.skin_masks((face * 255).astype(np.uint8), points)
        return crop, self._gain(face, skin, face_only), skin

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
        changed = from_linear(to_linear(region, self.hlg) * np.exp(full), self.hlg)
        out = frame.copy()
        touched = np.abs(full).max(axis=2, keepdims=True) > 1e-3
        out[y0:y1, x0:x1] = np.where(touched, changed, region)
        return out
