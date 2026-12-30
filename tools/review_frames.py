"""Save before/after stills: review_frames.py VIDEO OUTPUT_DIR SECONDS..."""

import sys
from pathlib import Path

import cv2
import numpy as np

from retouch.color import to_linear, to_preview
from retouch.frame import LOOKS, FrameRetoucher
from retouch.video import probe, read_frame

video, out = probe(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
retouchers = {look: FrameRetoucher(video.is_hlg, look) for look in LOOKS}


def label(image, text):
    image = np.ascontiguousarray(image)
    scale = image.shape[1] / 700
    cv2.rectangle(image, (0, 0), (image.shape[1], int(48 * scale)), (0, 0, 0), -1)
    cv2.putText(image, text, (int(14 * scale), int(34 * scale)), cv2.FONT_HERSHEY_SIMPLEX,
                scale, (255, 255, 255), max(1, int(2 * scale)), cv2.LINE_AA)
    return image


for seconds in sys.argv[3:]:
    frame = read_frame(video, float(seconds))
    images = {"Original": frame}
    for look, retoucher in retouchers.items():
        found = next(iter(retoucher.analyze(frame)), None)  # the largest face
        if found is None:
            sys.exit(f"No face at {seconds}s")
        crop, gain = found.crop, found.gain + found.teeth
        images[look.capitalize()] = retoucher.apply(frame, [(crop, gain)])
    changed = (images["Combined"] != frame).any(axis=2)
    print(f"{seconds}s: {changed.mean():.1%} of the frame changed")

    x, y = max(crop.x, 0), max(crop.y, 0)
    end_x, end_y = min(crop.x + crop.size, video.width), min(crop.y + crop.size, video.height)
    # Close-up around the reddest-corrected area, at actual pixels.
    weight = cv2.GaussianBlur(gain[..., 1] - gain[..., 0], (0, 0), 60)
    cy, cx = np.unravel_index(weight.argmax(), weight.shape)
    cx, cy = crop.x + cx * crop.size // len(gain), crop.y + cy * crop.size // len(gain)
    cx, cy = np.clip(cx, 350, video.width - 350), np.clip(cy, 350, video.height - 350)

    faces, details = [], []
    for name, image in images.items():
        view = (to_preview(to_linear(image, video.is_hlg), retoucher.exposure) * 255).astype(np.uint8)
        view = view[..., ::-1]
        faces.append(label(view[y:end_y, x:end_x], name))
        details.append(label(view[cy - 350:cy + 350, cx - 350:cx + 350], name))
    quality = [cv2.IMWRITE_JPEG_QUALITY, 95]
    cv2.imwrite(str(out / f"{seconds}s_all.jpg"),
                np.vstack([np.hstack(faces[:2]), np.hstack(faces[2:])]), quality)
    cv2.imwrite(str(out / f"{seconds}s_closeup.jpg"),
                np.vstack([np.hstack(details[:2]), np.hstack(details[2:])]), quality)
    cv2.imwrite(str(out / f"{seconds}s_before_after.jpg"), np.hstack([faces[0], faces[3]]), quality)
