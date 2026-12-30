"""Color handling.

Analysis happens on a normal (sRGB) copy. Corrections are expressed as linear-light
gains, so they can be applied to the original HDR pixels: a gain of 1 changes nothing.
"""

import cv2
import numpy as np

_A, _B, _C = 0.17883277, 0.28466892, 0.55991073  # HLG constants, BT.2100
_GAMMA = 1.2
_REF_WHITE = 0.203  # HLG signal 0.75 on a 1000-nit display
_LUMA_2020 = np.array([0.2627, 0.6780, 0.0593], np.float32)
_TO_709 = np.array([[1.660491, -0.587641, -0.072850],
                    [-0.124550, 1.132900, -0.008349],
                    [-0.018151, -0.100579, 1.118730]], np.float32)
_TO_2020 = np.linalg.inv(_TO_709).astype(np.float32)


_signal = np.arange(65536, dtype=np.float64) / 65535
_HLG_DECODE = np.where(_signal <= 0.5, _signal**2 / 3,
                       (np.exp((_signal - _C) / _A) + _B) / 12).astype(np.float32)
_scene = _signal**2  # the encode table is indexed by square root, for precision in the darks
_HLG_ENCODE = (np.clip(np.where(_scene <= 1 / 12, np.sqrt(3 * _scene),
                                _A * np.log(np.maximum(12 * _scene - _B, 1e-6)) + _C),
                       0, 1) * 65535 + 0.5).astype(np.uint16)


def _scale_by_luma(rgb, power):
    luma = cv2.transform(rgb, _LUMA_2020[None])
    factor = cv2.pow(np.maximum(luma, 1e-7), power)
    return rgb * factor[..., None]


def _hlg_to_linear(rgb16):
    """HLG signal to display light in BT.709 primaries, 1.0 = diffuse white."""
    display = _scale_by_luma(_HLG_DECODE[rgb16], _GAMMA - 1)
    return cv2.transform(display, _TO_709 / np.float32(_REF_WHITE))


def _linear_to_hlg(linear):
    display = np.maximum(cv2.transform(linear, _TO_2020 * np.float32(_REF_WHITE)), 0)
    scene = np.clip(_scale_by_luma(display, (1 - _GAMMA) / _GAMMA), 0, 1)
    return _HLG_ENCODE[(cv2.sqrt(scene) * 65535 + 0.5).astype(np.uint16)]


def srgb_encode(x):
    x = np.clip(x, 0, 1).astype(np.float32)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * cv2.pow(x, 1 / 2.4) - 0.055)


def srgb_decode(x):
    x = np.asarray(x, np.float32)
    return np.where(x <= 0.04045, x / 12.92, cv2.pow((x + 0.055) / 1.055, 2.4))


def to_linear(rgb16, hlg):
    if hlg:
        return _hlg_to_linear(rgb16)
    return srgb_decode(rgb16.astype(np.float32) / 65535)


def from_linear(linear, hlg):
    if hlg:
        return _linear_to_hlg(linear)
    return (srgb_encode(linear) * 65535 + 0.5).astype(np.uint16)


def to_preview(linear, exposure=1.0):
    """Normal-color float image, 0-1, with highlights rolled off instead of clipped."""
    x = np.maximum(linear * np.float32(exposure), 0)
    knee = 0.6
    rolled = 1 - (1 - knee) * cv2.exp((knee - x) / (1 - knee))
    return srgb_encode(np.where(x > knee, rolled, x))
