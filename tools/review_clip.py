"""Before/after clips: review_clip.py VIDEO OUTPUT_DIR START SECONDS

Saves the face side by side (original left, retouched right) at normal and quarter speed.
"""

import sys
import time
from pathlib import Path

import cv2
import numpy as np

from retouch.frame import FrameRetoucher, SkinReference
from retouch.track import Tracker
from retouch.video import VideoWriter, probe, read_frames

video, out = probe(sys.argv[1]), Path(sys.argv[2])
start, seconds = float(sys.argv[3]), float(sys.argv[4])
out.mkdir(parents=True, exist_ok=True)
retoucher = FrameRetoucher(video.is_hlg)
tracker = Tracker(retoucher, float(video.fps))
reference = SkinReference(float(video.fps))
SIDE = 1440
spent = dict.fromkeys(["read", "analyze", "track", "apply"], 0.0)
pairs, box = [], None


def lap(name):
    global clock
    now = time.perf_counter()
    spent[name] += now - clock
    clock = now


clock = time.perf_counter()
for frame in read_frames(video, start, seconds):
    lap("read")
    seen = next(iter(retoucher.look_at(frame)), None)  # the largest face
    found = seen and retoucher.correct(seen, reference.shift(seen))
    lap("analyze")
    steady = tracker.step(frame, found)
    lap("track")
    done = frame if steady is None else retoucher.apply(frame, [(steady.crop, steady.gain)])
    lap("apply")
    if box is None:
        side = min(video.width, video.height)
        middle = steady.crop.y + steady.crop.size // 2 if steady else video.height // 2
        y = int(np.clip(middle - side // 2, 0, video.height - side))
        x = (video.width - side) // 2
        box = slice(y, y + side), slice(x, x + side)
    pairs.append(np.hstack([cv2.resize(f[box], (SIDE, SIDE), interpolation=cv2.INTER_AREA)
                            for f in (frame, done)]))
    clock = time.perf_counter()

for name, fps in (("normal", float(video.fps)), ("slow", float(video.fps) / 4)):
    writer = VideoWriter(out / f"{start}s_{name}_speed.mov", video, 2 * SIDE, SIDE, fps)
    for pair in pairs:
        writer.write(pair)
    writer.close()
total = sum(spent.values())
print(f"{len(pairs)} frames, {len(pairs) / total:.2f} per second:",
      ", ".join(f"{k} {v / len(pairs) * 1000:.0f} ms" for k, v in spent.items()))
