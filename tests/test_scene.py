"""What a scene is judged to need. Both cases went wrong in the first trial."""

import numpy as np

from retouch.color import srgb_decode
from retouch.scene import LIFT, ROOM, SKIN, TINT, measure

TAN = (0.80, 0.62, 0.51)


def needs(background, skin=TAN):
    """A person's skin in the middle of a plain background."""
    screen = np.empty((180, 320, 3), np.float32)
    screen[:] = background
    subject = np.zeros((180, 320), np.float32)
    subject[40:140, 110:210] = 1
    screen[subject > 0] = skin
    return measure(srgb_decode(screen).astype(np.float32), screen, subject, subject, True)


def test_a_blue_set_does_not_turn_skin_orange():
    found = needs((0.10, 0.25, 0.75))
    assert np.abs(found[TINT]).max() < 0.02  # the color is the set's, not the light's
    assert np.abs(found[SKIN]).max() < 0.15


def test_a_tinted_gray_room_is_neutralized():
    warm, cool = needs((0.60, 0.52, 0.42))[TINT], needs((0.46, 0.50, 0.58))[TINT]
    assert warm[2] > warm[0] + 0.05
    assert cool[0] >= cool[2]


def test_well_lit_people_are_not_brightened():
    bright = needs((0.08, 0.08, 0.08), (0.93, 0.78, 0.68))
    assert bright[ROOM] < 0.05 and bright[LIFT] < 0.03
    dim = needs((0.75, 0.75, 0.75), (0.35, 0.25, 0.20))
    assert dim[ROOM] > 0.9
