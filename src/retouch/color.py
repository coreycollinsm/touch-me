"""Color handling.

Analysis happens on a normal (sRGB) copy. Corrections are expressed as linear-light
gains, so they can be applied to the original HDR pixels: a gain of 1 changes nothing.
"""

import numpy as np

_A, _B, _C = 0.17883277, 0.28466892, 0.55991073  # HLG constants, BT.2100
_GAMMA = 1.2
_REF_WHITE = 0.203  # HLG signal 0.75 on a 1000-nit display
_LUMA_2020 = np.array([0.2627, 0.6780, 0.0593], np.float32)
_TO_709 = np.array([[1.660491, -0.587641, -0.072850],
                    [-0.124550, 1.132900, -0.008349],
                    [-0.018151, -0.100579, 1.118730]], np.float32)
_TO_2020 = np.linalg.inv(_TO_709).astype(np.float32)


def _hlg_to_linear(rgb16):
    """HLG signal to display light in BT.709 primaries, 1.0 = diffuse white."""
    e = rgb16.astype(np.float32) / 65535
    scene = np.where(e <= 0.5, e * e / 3, (np.exp((e - _C) / _A) + _B) / 12)
    luma = np.maximum(scene @ _LUMA_2020, 1e-7)[..., None]
    return (scene * luma ** (_GAMMA - 1) / _REF_WHITE) @ _TO_709.T


def _linear_to_hlg(linear):
    display = np.maximum(linear @ _TO_2020.T, 0) * _REF_WHITE
    luma = np.maximum(display @ _LUMA_2020, 1e-7)[..., None]
    scene = display * luma ** ((1 - _GAMMA) / _GAMMA)
    e = np.where(scene <= 1 / 12, np.sqrt(3 * scene),
                 _A * np.log(np.maximum(12 * scene - _B, 1e-6)) + _C)
    return (np.clip(e, 0, 1) * 65535 + 0.5).astype(np.uint16)


def srgb_encode(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)


def srgb_decode(x):
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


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
    x = np.maximum(linear * exposure, 0)
    knee = 0.6
    rolled = knee + (1 - knee) * (1 - np.exp(-(x - knee) / (1 - knee)))
    return srgb_encode(np.where(x > knee, rolled, x)).astype(np.float32)
