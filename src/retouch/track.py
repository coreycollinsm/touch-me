"""Keeping corrections attached to the skin from frame to frame.

Each frame gets a fresh correction map, but it is blended with the previous map after
moving that map along with the skin. Real blemishes persist and random flicker averages out.
"""

import cv2
import numpy as np

from .face import WORK
from .frame import Analysis, FrameRetoucher

FLOW = 512
MEMORY = 0.12  # seconds over which corrections are averaged
CUT = 0.12  # average mismatch after motion tracking that means a new shot


def _gray(image):
    small = cv2.resize(image, (FLOW, FLOW), interpolation=cv2.INTER_AREA)
    return (cv2.cvtColor(small, cv2.COLOR_RGB2GRAY) * 255).astype(np.uint8)


_GRID = np.dstack(np.meshgrid(np.arange(FLOW), np.arange(FLOW))).astype(np.float32)


class Motion:
    """Where each pixel of the current crop was in the previous crop."""

    def __init__(self):
        self._dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)

    def between(self, previous, current):
        """Returns (map into previous at crop size, 0-1 trust, mismatch)."""
        back = self._dis.calc(current, previous, None)
        forth = self._dis.calc(previous, current, None)
        where = _GRID + back
        returned = cv2.remap(forth, where, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        loop = np.linalg.norm(back + returned, axis=2)
        moved = cv2.remap(previous, where, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        off = cv2.GaussianBlur(cv2.absdiff(moved, current).astype(np.float32) / 255, (0, 0), 2)
        trust = np.exp(-((loop / 1.5) ** 2) - (off / 0.08) ** 2)
        trust *= ((where >= 0) & (where <= FLOW - 1)).all(axis=2)
        scale = WORK / FLOW
        full = cv2.resize(where, (WORK, WORK), interpolation=cv2.INTER_LINEAR)
        full = (full + 0.5) * scale - 0.5
        return full, cv2.resize(trust.astype(np.float32), (WORK, WORK)), off


class Tracker:
    """Feed frames in order; get a steady Analysis for each."""

    def __init__(self, retoucher: FrameRetoucher, fps: float):
        self.retoucher = retoucher
        self.keep = float(np.exp(-1 / (fps * MEMORY)))
        self.motion = Motion()
        self.resets = 0
        self.reset()

    def reset(self):
        self._gray = self._gain = None

    def step(self, frame) -> Analysis | None:
        return self.smooth(self.retoucher.analyze(frame))

    def smooth(self, found: Analysis | None) -> Analysis | None:
        if found is None:
            self.reset()
            return None
        gray, gain = _gray(found.image), found.gain
        if self._gray is not None:
            where, trust, off = self.motion.between(self._gray, gray)
            skin = cv2.resize(found.skin, (FLOW, FLOW))
            if (off * skin).sum() / max(skin.sum(), 1) > CUT:
                self.resets += 1
            else:
                moved = cv2.remap(self._gain, where, None, cv2.INTER_CUBIC)
                weight = (self.keep * trust)[..., None]
                gain = weight * moved + (1 - weight) * gain
        self._gray, self._gain = gray, gain
        return Analysis(found.crop, found.image, gain, found.skin)
