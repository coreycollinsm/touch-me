"""Light, color and subject pop for a full-size frame, applied to the original HDR light."""

import cv2
import numpy as np

from .color import from_linear, to_linear, to_screen
from .scene import BACKLIT, LIFT, POP, ROOM, SKIN, TINT, Moment

_LUMA = np.array([[0.2126, 0.7152, 0.0722]], np.float32)
_STEPS = 4096
SKIN_CALM = 1 / 3
SKIN_WARMTH = 0.6
STRIP = 48  # rows
CONTRAST = 0.10  # more than this soon looks harsh on faces


def _tone_table(hlg, lift, contrast):
    """Log gain by brightness: the lift, plus a gentle S curve. Highlights are left alone."""
    top = 5.0 if hlg else 1.0
    light = (np.linspace(0, 1, _STEPS, dtype=np.float32) ** 2) * top
    gray = np.repeat(light[:, None, None], 3, axis=2)
    shown = to_screen(from_linear(gray, hlg), hlg)
    t = cv2.cvtColor(shown.astype(np.float32), cv2.COLOR_RGB2Lab)[:, 0, 0] / 100
    keep = 1 / (1 + (light / 3) ** 2) if hlg else 1 - np.clip(light, 0, 1) ** 1.5
    keep = keep * (1 - 0.65 * np.clip((t - 0.65) / 0.35, 0, 1))  # bright skin keeps its detail
    curve = np.sin(np.clip((t - 0.45) / 0.45, -1, 1) * np.pi) * np.where(t < 0.45, 0.7, 0.6)
    return ((lift + contrast * curve) * keep * np.log(2)).astype(np.float32), \
        (keep * np.log(2)).astype(np.float32), top


def grade(frame, hlg, moment: Moment, light=1.0, color=1.0, pop=1.0):
    """Correct one frame. Retouching comes after this, so it judges the picture people will see."""
    height, width = frame.shape[:2]
    needs = moment.needs
    tint = np.exp(needs[TINT] * 0.45 * color)
    tint /= float(_LUMA[0] @ tint)

    # Subject and background maps, softened so there is no edge to see.
    subject = moment.subject.astype(np.float32) / 255
    small = subject.shape[1], subject.shape[0]
    wide = cv2.resize(cv2.GaussianBlur(cv2.resize(subject, None, fx=0.125, fy=0.125,
                      interpolation=cv2.INTER_AREA), (0, 0), 5), small)
    soft = 0.75 * cv2.GaussianBlur(subject, (0, 0), 2) + 0.25 * wide
    skin = cv2.GaussianBlur(moment.skin.astype(np.float32) / 255, (0, 0), 3)
    pop = pop * float(needs[POP])
    up = pop * (0.24 * needs[ROOM] + 0.45 * needs[BACKLIT]) * soft
    down = -0.20 * np.log(2) * pop * (1 - soft)
    richer = 1 + pop * (0.07 * soft * (1 - skin) - 0.10 * (1 - soft))
    # Skin keeps most of its own warmth when the room around it is neutralized.
    tone = needs[SKIN] * 0.6 * color - np.log(tint) * SKIN_WARMTH
    maps = np.dstack([up, down, richer, skin]).astype(np.float32)
    maps = cv2.resize(maps, (width, height), interpolation=cv2.INTER_LINEAR)

    tables = _tone_table(hlg, needs[LIFT] * 0.6 * light, CONTRAST * light)
    out = np.empty_like(frame)
    for y in range(0, height, STRIP):  # small enough to stay in the processor's fast memory
        rows = slice(y, y + STRIP)
        out[rows] = _strip(frame[rows], hlg, maps[rows], tables, tint.astype(np.float32),
                           tone.astype(np.float32))
    return out


def _strip(frame, hlg, maps, tables, tint, tone):
    table, keep, top = tables
    linear = to_linear(frame, hlg) * tint  # vivid HDR colors go below zero here; that's fine
    up, down, richer, skin = cv2.split(maps)
    luma = np.maximum(cv2.transform(linear, _LUMA), 0)
    index = np.minimum(cv2.sqrt(luma / np.float32(top)) * (_STEPS - 1), _STEPS - 1).astype(np.uint16)
    brighter = table[index] + up * keep[index] + down
    amount = cv2.exp(brighter)
    # Saturation: move away from, or toward, gray of the same brightness. Brighter skin also
    # looks redder, by about the cube root, so that part is taken back out.
    richer = richer * cv2.exp(np.maximum(brighter, 0) * skin * -SKIN_CALM)
    out = linear * (richer * amount)[..., None] + (luma * (amount * (1 - richer)))[..., None]
    out *= cv2.exp(skin[..., None] * tone)
    return from_linear(out, hlg)
