import numpy as np
import pytest

from retouch.grade import grade
from retouch.scene import BACKLIT, LIFT, POP, ROOM, Moment


def moment(height, width, subject=255, **needs):
    values = np.zeros(10, np.float32)
    values[ROOM] = 1
    for name, value in needs.items():
        values[{"lift": LIFT, "backlit": BACKLIT, "pop": POP}[name]] = value
    return Moment(np.full((height, width), subject, np.uint8), np.zeros((height, width), np.uint8),
                  values)


@pytest.mark.parametrize("hlg", [True, False])
@pytest.mark.parametrize("backlit", [0, 1])
def test_brighter_stays_brighter(hlg, backlit):
    """At the strongest setting, no shade may overtake a brighter one."""
    ramp = np.linspace(0, 65535, 512).astype(np.uint16)
    frame = np.repeat(np.tile(ramp, (32, 1))[..., None], 3, axis=2)
    out = grade(frame, hlg, moment(32, 512, lift=0.6, backlit=backlit, pop=1), 2.2, 2.2, 2.2)
    assert (np.diff(out[16, :, 1].astype(int)) >= -40).all()


@pytest.mark.parametrize("hlg", [True, False])
def test_zero_changes_nothing(hlg):
    frame = np.random.default_rng(0).integers(9000, 40000, (64, 64, 3), np.uint16)
    out = grade(frame, hlg, moment(64, 64, lift=0.5, pop=1), 0, 0, 0)
    assert np.abs(out.astype(int) - frame).max() < 250


@pytest.mark.parametrize("size", [(720, 1280), (1280, 720), (500, 500), (1081, 607)])
def test_any_shape(size):
    frame = np.full((*size, 3), 20000, np.uint16)
    out = grade(frame, True, moment(size[0] // 2, size[1] // 2, pop=1), 2.2, 2.2, 2.2)
    assert out.shape == frame.shape and out.dtype == np.uint16
