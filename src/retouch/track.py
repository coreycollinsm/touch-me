"""Keeping corrections attached to the skin from frame to frame.

Each frame gets a fresh correction map, but it is blended with the previous map after
moving that map along with the skin. Real blemishes persist and random flicker averages out.
"""

from dataclasses import replace

import cv2
import numpy as np

from .face import WORK
from .frame import Analysis, FrameRetoucher

FLOW = 512
MEMORY = 0.12  # seconds over which corrections are averaged
TEETH_MEMORY = 0.04  # shorter: lips move over teeth quickly when talking
HOLD = 0.1  # seconds to keep full strength when the face is briefly missed
FADE = 0.3  # seconds to fade out after that
APPEAR = 0.1  # seconds to fade in when a face comes into view
CUT = 0.12  # average mismatch after motion tracking that means a new shot


def _gray(image):
    small = cv2.resize(image, (FLOW, FLOW), interpolation=cv2.INTER_AREA)
    return (cv2.cvtColor(small, cv2.COLOR_RGB2GRAY) * 255).astype(np.uint8)


_GRID = np.dstack(np.meshgrid(np.arange(FLOW), np.arange(FLOW))).astype(np.float32)


class Motion:
    """Where each pixel of the current crop was in the previous crop."""

    def __init__(self):
        self._dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)

    def between(self, previous, current, align=None):
        """Returns (map into previous at crop size, 0-1 trust, mismatch).

        `align` maps current crop pixels to previous ones when the two crops sit
        differently on the frame, so only real motion is left to measure.
        """
        if align is not None:
            turn, shift = align[:, :2], align[:, 2]
            shift = (turn @ np.float32([0.5, 0.5]) + shift + 0.5) / 2 - 0.5  # to FLOW size
            previous = cv2.warpAffine(
                previous, np.column_stack([turn, shift]), (FLOW, FLOW),
                flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        back = self._dis.calc(current, previous, None)
        forth = self._dis.calc(previous, current, None)
        where = _GRID + back
        returned = cv2.remap(forth, where, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        loop = np.linalg.norm(back + returned, axis=2)
        moved = cv2.remap(previous, where, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        off = cv2.GaussianBlur(cv2.absdiff(moved, current).astype(np.float32) / 255, (0, 0), 2)
        trust = np.exp(-((loop / 1.5) ** 2) - (off / 0.08) ** 2)
        if align is not None:
            where = where @ turn.T + shift
        trust *= ((where >= 0) & (where <= FLOW - 1)).all(axis=2)
        scale = WORK / FLOW
        full = cv2.resize(where.astype(np.float32), (WORK, WORK), interpolation=cv2.INTER_LINEAR)
        full = (full + 0.5) * scale - 0.5
        return full, cv2.resize(trust.astype(np.float32), (WORK, WORK)), off


def _align(current, previous):
    """Matrix taking analysis-crop pixels of `current` to those of `previous`."""
    ratio = current.size / previous.size
    return np.float32([[ratio, 0, (current.x - previous.x) * WORK / previous.size],
                       [0, ratio, (current.y - previous.y) * WORK / previous.size]])


class Tracker:
    """Feed frames in order; get a steady Analysis for each, or None to leave it alone."""

    def __init__(self, retoucher: FrameRetoucher, fps: float):
        self.retoucher = retoucher
        self.keep = float(np.exp(-1 / (fps * MEMORY)))
        self.keep_teeth = float(np.exp(-1 / (fps * TEETH_MEMORY)))
        self.hold = HOLD * fps
        self.fade = 1 / max(FADE * fps, 1)
        self.appear = 1 / max(APPEAR * fps, 1)
        self.motion = Motion()
        self.resets = 0
        self.strength = 1.0  # a video that opens on a face starts fully corrected
        self.reset()

    def reset(self):
        self._gray = self._last = None
        self._missed = 0

    def _follow(self, crop, gray, skin):
        """The previous correction moved onto this frame, or None after a scene cut."""
        where, trust, off = self.motion.between(self._gray, gray, _align(crop, self._last.crop))
        small = cv2.resize(skin, (FLOW, FLOW))
        if (off * small).sum() / max(small.sum(), 1) > CUT:
            self.resets += 1
            return None
        return cv2.remap(self._last.gain, where, None, cv2.INTER_CUBIC), trust, where

    def step(self, frame, found: Analysis | None) -> Analysis | None:
        steady = self.smooth(found) if found is not None else self._carry(frame)
        if steady is None or self.strength <= 0:
            return None
        return replace(steady, gain=(steady.gain + steady.teeth) * self.strength)

    def smooth(self, found: Analysis) -> Analysis:
        gray, gain, teeth = _gray(found.image), found.gain, found.teeth
        features = found.features
        self._missed = 0
        if self._last is None:
            self.strength = min(1.0, self.strength + self.appear)
        else:
            followed = self._follow(found.crop, gray, found.skin)
            if followed is None:
                self.strength = 1.0
            else:
                moved, trust, where = followed
                if features is None and self._last.features is not None:
                    # Turned away: keep the lips and eyes protected where they moved to.
                    features = cv2.remap(self._last.features, where, None, cv2.INTER_LINEAR)
                    gain = gain * (1 - features[..., None])
                weight = (self.keep * trust)[..., None]
                gain = weight * moved + (1 - weight) * gain
                weight = (self.keep_teeth * trust)[..., None]
                moved = cv2.remap(self._last.teeth, where, None, cv2.INTER_LINEAR)
                # Never reach past the teeth visible now, so lips aren't whitened.
                visible = np.clip(cv2.dilate(found.tooth_mask, np.ones((3, 3))) * 2, 0, 1)
                teeth = (weight * moved + (1 - weight) * teeth) * visible[..., None]
                self.strength = min(1.0, self.strength + self.appear)
        self._gray, self._last = gray, replace(found, gain=gain, teeth=teeth, features=features)
        return self._last

    def _carry(self, frame) -> Analysis | None:
        """No skin found: move the last correction along while it fades out."""
        if self._last is None:
            self.strength = 0.0
            return None
        self._missed += 1
        if self._missed > self.hold:
            self.strength -= self.fade
        if self.strength <= 0:
            self.strength = 0.0
            self.reset()
            return None
        crop = self._last.crop
        half = cv2.resize(frame, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        image = self.retoucher.view(half, crop, 2)
        gray = _gray(image)
        followed = self._follow(crop, gray, self._last.skin)
        if followed is None:
            self.strength = 0.0
            self.reset()
            return None
        gain, trust, where = followed
        skin = cv2.remap(self._last.skin, where, None, cv2.INTER_LINEAR)
        teeth = cv2.remap(self._last.teeth, where, None, cv2.INTER_LINEAR) * trust[..., None] * 0.6
        self._gray = gray
        self._last = Analysis(crop, image, gain * trust[..., None], skin, teeth,
                              self._last.tooth_mask, self._last.features)
        return self._last
