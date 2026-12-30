import struct

import numpy as np

from retouch.cli import clock
from retouch.color import from_linear, to_linear, to_screen
from retouch.face import Crop
from retouch.frame import SkinReference, View
from retouch.output import output_path
from retouch.spatial import repair
from retouch.track import _align


def test_output_never_overwrites(tmp_path):
    source = tmp_path / "clip.MOV"
    assert output_path(source).name == "clip_retouched.MOV"
    (tmp_path / "clip_retouched.MOV").touch()
    assert output_path(source).name == "clip_retouched_2.MOV"
    assert output_path(tmp_path / "other.mp4").name == "other_retouched.mov"


def test_clock():
    assert clock(5) == "0:05"
    assert clock(125) == "2:05"


def test_color_round_trip():
    frame = np.random.default_rng(0).integers(8000, 45000, (64, 64, 3), dtype=np.uint16)
    grey = np.repeat(frame[..., :1], 3, axis=2)
    for hlg in (True, False):
        back = from_linear(to_linear(grey, hlg), hlg)
        assert np.abs(back.astype(int) - grey).max() < 80  # about one step of 10-bit video


def test_screen_view_is_smooth_and_keeps_grey_grey():
    ramp = np.repeat(np.arange(0, 65536, 16, dtype=np.uint16)[None, :, None], 3, axis=2)
    for hlg in (True, False):
        shown = to_screen(ramp, hlg)[0]
        assert shown.min() >= 0 and shown.max() <= 1 and shown[-1].min() > 0.98
        assert np.ptp(shown, axis=1).max() < 0.01
        steps = np.diff(shown[:, 1])
        assert steps.min() > -1e-4 and steps[4:].max() < 0.01


def test_align_maps_between_crops():
    now, before = Crop(100, 200, 2048), Crop(60, 180, 1024)
    spot = np.float32([500, 700, 1])  # full-frame position
    here, there = now.warp() @ spot, before.warp() @ spot
    assert np.allclose(_align(now, before) @ np.append(here, 1), there, atol=0.01)


def view(calm, facing=True):
    return View(None, None, None, None, None, np.zeros(1) if facing else None, calm,
                np.zeros((32, 32, 3), np.float32))


def test_skin_reference_survives_profile_and_hands():
    reference = SkinReference(30)
    for _ in range(60):
        assert reference.shift(view(16)) == 0
    assert reference.shift(view(21, facing=False)) == -5  # only the red cheek in view
    for _ in range(10):
        assert reference.shift(view(8)) == 8  # pale hand in view


def test_repair_ignores_files_without_spatial_audio(tmp_path):
    path = tmp_path / "a.mov"
    path.write_bytes(struct.pack(">I4s", 16, b"moov") + b"\0" * 8)
    assert repair(path, path)
