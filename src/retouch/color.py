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


# How bright a normal screen should show HDR light: (light, shown), 1.0 = diffuse white.
# Fitted to what macOS itself does, so stills look like the video does in QuickTime.
_SHOWN = np.array([
    (0, 0), (0.0015, 0.0012), (0.0048, 0.0073), (0.0086, 0.0111), (0.018, 0.019),
    (0.0306, 0.0276), (0.0473, 0.0373), (0.0695, 0.049), (0.099, 0.0627), (0.1383, 0.0793),
    (0.1906, 0.0996), (0.2601, 0.1244), (0.3526, 0.1541), (0.4757, 0.1905), (0.6394, 0.2352),
    (0.8572, 0.2898), (1.1468, 0.3577), (1.5322, 0.4427), (2.0447, 0.5431), (2.7266, 0.665),
    (3.6336, 0.8169), (4.926, 0.98)])
_SHOWN_AT = np.linspace(0, 1, 4096) ** 2 * _SHOWN[-1, 0]  # squared, for precision in the darks
_SHOWN_RATIO = (np.interp(_SHOWN_AT, *_SHOWN.T) / np.maximum(_SHOWN_AT, 1e-9)).astype(np.float32)
_SHOWN_RATIO[0] = _SHOWN_RATIO[1]
_LUMA_709 = np.array([[0.2126, 0.7152, 0.0722]], np.float32)


def to_screen(rgb16, hlg):
    """How a frame looks on a normal screen, 0-1. For people; the models get to_preview."""
    if not hlg:
        return rgb16.astype(np.float32) / 65535
    linear = np.maximum(to_linear(rgb16, True), 0)
    light = cv2.sqrt(cv2.transform(linear, _LUMA_709) / np.float32(_SHOWN[-1, 0]))
    ratio = _SHOWN_RATIO[np.minimum(light * 4095 + 0.5, 4095).astype(np.uint16)]
    return srgb_encode(linear * ratio[..., None])
