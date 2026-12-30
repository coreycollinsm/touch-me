"""Finding teeth inside the lips, and cleaning them up."""

import cv2
import numpy as np

from .skin import blur, gain_between, masked_blur

_INNER_LIPS = [78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308,
               324, 318, 402, 317, 14, 87, 178, 88, 95]
_OUTER_LIPS = [61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291,
               375, 321, 405, 314, 17, 84, 181, 91, 146]


def _ramp(x, low, high):
    return np.clip((x - low) / (high - low), 0, 1)


def _fill(shape, points):
    area = np.zeros(shape, np.uint8)
    cv2.fillPoly(area, [np.round(points * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
    return area.astype(np.float32) / 255


def teeth_mask(lab, points):
    """Soft 0-1 mask of visible teeth: bright and not red, inside the lips."""
    shape = lab.shape[:2]
    opening = _fill(shape, points[_INNER_LIPS])
    width = np.linalg.norm(points[78] - points[308])
    gap = opening.sum() / max(width, 1) ** 2
    if gap < 0.03:  # mouth closed
        return np.zeros(shape, np.float32)
    lips = _fill(shape, points[_OUTER_LIPS]) * (1 - opening) > 0.5
    if not lips.any():
        return np.zeros(shape, np.float32)
    lip_light, lip_red = np.median(lab[lips][:, 0]), np.median(lab[lips][:, 1])
    soft = blur(lab, 1.0)
    not_red = 1 - _ramp(soft[..., 1], lip_red * 0.45, lip_red * 0.7)
    bright = _ramp(soft[..., 0], lip_light * 0.42, lip_light * 0.68)
    mask = opening * not_red * bright * _ramp(gap, 0.03, 0.06)
    # Drop specks such as glints on the tongue or lips.
    _, labels, stats, _ = cv2.connectedComponentsWithStats((mask > 0.4).astype(np.uint8))
    small = stats[:, cv2.CC_STAT_AREA] < (width * 0.05) ** 2
    small[0] = False
    mask[small[labels]] = 0
    return blur(mask.astype(np.float32), 1.0)


def clean_teeth(preview, points, whiten=0.42, even=0.7):
    """Color gains that take out yellow, even out stains and brighten slightly."""
    lab = cv2.cvtColor(preview, cv2.COLOR_RGB2Lab)
    mask = teeth_mask(lab, points)
    core = mask * (mask > 0.5)
    if core.sum() < 50:
        return np.zeros_like(preview), mask
    out = lab.copy()
    light, yellow = lab[..., 0], np.maximum(lab[..., 2], 0)
    unit = np.linalg.norm(points[78] - points[308]) / 100

    # Stains: yellower or browner than the teeth around them. Gaps between teeth are
    # much darker, not yellower, so they keep their depth.
    around = masked_blur(lab, core, 5 * unit)
    fine = blur(lab, 0.5 * unit)
    stain = _ramp(fine[..., 2] - around[..., 2], 1, 6) * even
    dip = np.clip(around[..., 0] - fine[..., 0], 0, 10)
    out[..., 0] += dip * stain
    patchy = np.maximum(fine[..., 2] - around[..., 2], 0)
    yellow = np.maximum(yellow - patchy * even, 0)

    out[..., 2] = np.where(lab[..., 2] > 0, yellow * (1 - whiten), lab[..., 2])
    out[..., 1] *= 1 - 0.6 * whiten  # keeps the result from turning pink
    # A lift that fades out toward white, so highlights and shape survive.
    out[..., 0] += whiten * 12 * _ramp(light, 20, 60) * (1 - _ramp(light, 75, 97))
    after = cv2.cvtColor(out.astype(np.float32), cv2.COLOR_Lab2RGB)
    return gain_between(preview, after, mask), mask
