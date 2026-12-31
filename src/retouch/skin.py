"""Deciding what to correct. Every method returns a small map of color gains."""

import cv2
import numpy as np
import onnxruntime as ort

from .color import srgb_decode, srgb_encode
from .face import MODELS, WORK
from .problem import Problem

LIMIT = 2.2  # largest log gain; only small, strong red spots come near it


def blur(x, sigma):
    by = 4 if sigma >= 12 else 2 if sigma >= 5 else 1
    height, width = x.shape[:2]
    if by == 1 or height % by or width % by:
        return cv2.GaussianBlur(x, (0, 0), sigma)
    # A wide blur leaves no fine detail, so a smaller copy gives the same result far sooner.
    # Shrinking and enlarging blur a little too, which is taken off.
    small = cv2.resize(x, (width // by, height // by), interpolation=cv2.INTER_AREA)
    rest = np.sqrt(sigma**2 - (by**2 - 1) / 12 - by**2 / 6) / by
    return cv2.resize(cv2.GaussianBlur(small, (0, 0), rest), (width, height),
                      interpolation=cv2.INTER_LINEAR)


def masked_blur(x, mask, sigma):
    """Blur that only averages skin, so hair or glasses don't bleed in."""
    weight = blur(mask, sigma)
    top = blur(x * (mask if x.ndim == 2 else mask[..., None]), sigma)
    return top / np.maximum(weight if x.ndim == 2 else weight[..., None], 1e-3)


def gain_between(before, after, mask):
    lin0, lin1 = srgb_decode(before), srgb_decode(np.clip(after, 0, 1))
    # The small offset keeps near-black pixels (stubble, creases) from swinging.
    log = np.log((lin1 + 0.01) / (lin0 + 0.01)) * mask[..., None]
    return np.clip(blur(log.astype(np.float32), 1.0), -LIMIT, LIMIT)


def _protected(lab, local):
    """Small dark features that aren't red: stubble, brows, brown moles, freckles."""
    diff = blur(lab, 1.5) - local
    dark = np.maximum(-diff[..., 0], 0)
    not_red = np.clip((0.75 - diff[..., 1] / np.maximum(dark, 1)) / 0.3, 0, 1)
    return blur((np.clip((dark - 3) / 3, 0, 1) * not_red).astype(np.float32), 1.5)


def calm_level(preview, skin):
    """How red this person's calmer skin is in this frame (Lab a)."""
    small = cv2.resize(preview, (256, 256), interpolation=cv2.INTER_AREA)
    core = cv2.resize(skin, (256, 256), interpolation=cv2.INTER_AREA)
    core = core * (core > 0.5)
    if (core > 0.5).sum() < 50:
        return None
    a = masked_blur(cv2.cvtColor(small, cv2.COLOR_RGB2Lab)[..., 1], core, 1.5)
    return float(np.percentile(a[core > 0.5], 30))


def correct(preview, skin, face, blemish=None, base=None, redness=0.55, spots=0.8, shift=0.0):
    """Even out redness everywhere on the skin; fade red spots on the face only.

    `blemish` is an optional 0-1 map that lets small, sharp spots be faded too.
    `base` is an optional gain map (from ABPN) applied first, also face only.
    `shift` moves the target when too little calm skin is in view to judge it from.
    """
    lab = cv2.cvtColor(preview, cv2.COLOR_RGB2Lab)
    core = skin * (skin > 0.5)
    keep = 1 - _protected(lab, masked_blur(lab, core, 22))
    out = lab
    if base is not None:
        eased = srgb_encode(srgb_decode(preview) * np.exp(base * keep[..., None]))
        out = cv2.cvtColor(eased.astype(np.float32), cv2.COLOR_RGB2Lab)
        out = lab + (out - lab) * face[..., None]

    # Spots: redder than the skin around them. Fine ones only where the model agrees.
    scales = [(2.5, None)] if blemish is None else [(2.5, None), (1.0, blemish)]
    for sigma, where in scales:
        local = masked_blur(out, core, 22)
        small = blur(out, sigma)
        amount = np.clip((small[..., 1] - local[..., 1] - 1.5) / 4, 0, 1) * spots
        if where is not None:
            amount = amount * np.clip((where - 0.3) / 0.3, 0, 1)
        amount = blur((amount * keep * face).astype(np.float32), sigma)
        out = out + (local - small) * amount[..., None]

    # Redness: pull areas redder than this person's calmer skin toward it.
    a = masked_blur(out[..., 1], core, 6)
    calm = np.percentile(a[core > 0.5], 30) if (core > 0.5).any() else 0
    calm += shift
    excess = np.maximum(a - calm, 0) * redness
    out[..., 1] -= excess
    out[..., 0] += excess * 0.25  # red skin is also slightly darker
    after = cv2.cvtColor(out.astype(np.float32), cv2.COLOR_Lab2RGB)
    return gain_between(preview, after, skin)


def _session(name, keep=False):
    """`keep` saves the version prepared for this Mac, for models that take long to prepare."""
    if not (MODELS / name).exists():
        raise Problem("Some AI models are missing. Run install.sh again to get them.")
    # Same results on the Mac's GPU as on the CPU, about four times faster.
    providers = ["CPUExecutionProvider"]
    if "CoreMLExecutionProvider" in ort.get_available_providers():
        options = {"ModelFormat": "MLProgram", "MLComputeUnits": "CPUAndGPU"}
        if keep:
            options["ModelCacheDirectory"] = str(MODELS / "prepared")
        providers.insert(0, ("CoreMLExecutionProvider", options))
    return ort.InferenceSession(str(MODELS / name), providers=providers)


class Abpn:
    def __init__(self):
        self._retouch = _session("abpn_retouch.onnx")
        self._blemish = _session("abpn_blemish.onnx")

    @staticmethod
    def _run(session, image, size):
        x = cv2.resize(image, (size, size), interpolation=cv2.INTER_AREA) * 2 - 1
        return session.run(None, {"image": x.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]

    def blemishes(self, preview):
        """0-1 map of where the model sees blemishes."""
        p = 1 / (1 + np.exp(-self._run(self._blemish, preview, 768)[0]))
        return cv2.resize(p, (WORK, WORK), interpolation=cv2.INTER_LINEAR)

    def blend(self, preview):
        """The model's suggested color map. 0.5 means no change."""
        blend = self._run(self._retouch, preview, 512).transpose(1, 2, 0)
        return cv2.resize(blend, (WORK, WORK), interpolation=cv2.INTER_LINEAR)

    def gain(self, preview, mask, strength=1.0, blend=None):
        blend = self.blend(preview) if blend is None else blend
        blend = (blend - 0.5) * strength + 0.5
        after = (1 - 2 * blend) * preview**2 + 2 * blend * preview
        return gain_between(preview, after, mask)
