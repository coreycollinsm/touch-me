"""The shortcuts must not change the result."""

import cv2
import numpy as np
import pytest

from retouch.skin import blur
from retouch.video import ahead


def test_wide_blurs_match_the_exact_ones():
    noise = np.random.default_rng(1).random((256, 256, 3), np.float32)
    image = cv2.GaussianBlur(noise, (0, 0), 3) * 10
    for sigma in (6, 22):
        exact = cv2.GaussianBlur(image, (0, 0), sigma)
        assert np.abs(blur(image, sigma) - exact).max() < 0.02 * np.ptp(image)


def test_reading_ahead_keeps_order_and_closes():
    closed = []

    def frames():
        try:
            yield from range(50)
        finally:
            closed.append(True)

    assert list(ahead(frames())) == list(range(50))
    early = ahead(frames())
    assert next(early) == 0
    early.close()
    assert len(closed) == 2


def test_reading_ahead_passes_problems_on():
    def frames():
        yield 1
        raise ValueError("broken")

    with pytest.raises(ValueError):
        list(ahead(frames()))
