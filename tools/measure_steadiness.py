"""Measure flicker and sliding: measure_steadiness.py VIDEO START SECONDS

Flicker: how much the correction on a given bit of skin changes per frame, in percent
brightness. Sliding: how far the tracked correction sits from a fresh one, in 4K pixels.
"""

import sys
import time

import cv2
import numpy as np

from retouch import track
from retouch.frame import FrameRetoucher
from retouch.track import FLOW, Motion, Tracker
from retouch.video import probe, read_frames

video = probe(sys.argv[1])
retoucher = FrameRetoucher(video.is_hlg)
found = []
began = time.time()
for frame in read_frames(video, float(sys.argv[2]), float(sys.argv[3])):
    result = next(iter(retoucher.analyze(frame)), None)  # the largest face
    if result is not None:
        found.append(result)
print(f"{len(found)} frames analyzed at {len(found) / (time.time() - began):.1f} per second")

# A different flow setting from the tracker's, so it isn't marking its own homework.
judge = Motion()
judge._dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
links = [judge.between(track._gray(a.image), track._gray(b.image)) for a, b in zip(found, found[1:])]


def detail(gain):
    return cv2.GaussianBlur(gain[..., 1], (0, 0), 2) - cv2.GaussianBlur(gain[..., 1], (0, 0), 14)


def report(name, gains):
    changes = []
    for (where, trust, _), before, after, item in zip(links, gains, gains[1:], found[1:]):
        moved = cv2.remap(before, where, None, cv2.INTER_LINEAR)
        area = (item.skin > 0.5) & (trust > 0.5)
        changes.append(np.abs(after - moved)[area].mean() * 100)
    window = cv2.createHanningWindow((track.WORK, track.WORK), cv2.CV_32F)
    slides, kept = [], []
    for item, gain in zip(found, gains):
        fresh, ours = detail(item.gain), detail(gain)
        (dx, dy), _ = cv2.phaseCorrelate(fresh, ours, window)
        slides.append(np.hypot(dx, dy) * item.crop.size / track.WORK)
        kept.append(ours[item.skin > 0.5].std() / fresh[item.skin > 0.5].std())
    print(f"{name:14} flicker {np.mean(changes):.2f}% (worst {np.max(changes):.2f}%)  "
          f"sliding {np.mean(slides):.2f}px (worst {np.max(slides):.2f}px)  spot strength {np.mean(kept):.0%}")


report("fresh", [f.gain for f in found])
for memory in (0.06, 0.12, 0.25):
    track.MEMORY = memory
    tracker = Tracker(retoucher, float(video.fps))
    began = time.time()
    gains = [tracker.smooth(f).gain for f in found]
    cost = (time.time() - began) / len(found) * 1000
    report(f"memory {memory}s", gains)
    print(f"{'':14} resets {tracker.resets}, tracking cost {cost:.0f} ms per frame")
