"""Finding the face and the skin on it."""

from dataclasses import dataclass
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

MODELS = Path(__file__).resolve().parents[2] / "models"
WORK = 1024  # analysis size of the square face crop
MOST = 10  # faces retouched in one frame, largest first

_HAIR, _BODY, _FACE, _OTHER = 1, 2, 3, 5
_C = vision.FaceLandmarksConnections


def _ids(connections):
    return sorted({i for c in connections for i in (c.start, c.end)})


_EYES = [_ids(_C.FACE_LANDMARKS_LEFT_EYE), _ids(_C.FACE_LANDMARKS_RIGHT_EYE)]
_BROWS = [_ids(_C.FACE_LANDMARKS_LEFT_EYEBROW), _ids(_C.FACE_LANDMARKS_RIGHT_EYEBROW)]
_LIPS = _ids(_C.FACE_LANDMARKS_LIPS)
_NOSTRILS = [[2, 97, 98, 64, 240, 75, 60], [2, 326, 327, 294, 460, 305, 290]]


@dataclass
class Crop:
    x: int
    y: int
    size: int

    def warp(self) -> np.ndarray:
        """Affine matrix from full-frame pixels to the analysis crop."""
        s = WORK / self.size
        return np.float32([[s, 0, -self.x * s], [0, s, -self.y * s]])


class FaceFinder:
    def __init__(self):
        self._landmarks = vision.FaceLandmarker.create_from_options(
            vision.FaceLandmarkerOptions(
                base_options=BaseOptions(model_asset_path=str(MODELS / "face_landmarker.task")),
                num_faces=MOST))
        self._segmenter = vision.ImageSegmenter.create_from_options(
            vision.ImageSegmenterOptions(
                base_options=BaseOptions(model_asset_path=str(MODELS / "selfie_multiclass.tflite")),
                output_confidence_masks=True))

    def landmarks(self, preview8):
        """Landmarks of every face, in pixels of the given RGB image."""
        found = self._landmarks.detect(mp.Image(mp.ImageFormat.SRGB, preview8)).face_landmarks
        h, w = preview8.shape[:2]
        return [np.float32([[p.x * w, p.y * h] for p in face]) for face in found]

    def _segment(self, image8):
        result = self._segmenter.segment(mp.Image(mp.ImageFormat.SRGB, image8))
        return [m.numpy_view().squeeze() for m in result.confidence_masks]

    def locate(self, small8, width, height):
        """Find every head in a shrunken frame: a list of (landmarks or None, crop).

        Landmarks need a mostly visible face. In profile, or half out of frame, the
        visible skin is enough to keep correcting.
        """
        scale = width / small8.shape[1]
        kind = np.argmax(self._segment(small8), axis=0)
        count, patches, stats, middles = cv2.connectedComponentsWithStats(
            (kind == _FACE).astype(np.uint8))
        faces = {}  # by the patch of skin they are on; 0 is none
        for points in self.landmarks(small8):
            x, y, w, h = cv2.boundingRect(points)
            box = slice(max(y, 0), y + h), slice(max(x, 0), x + w)
            skin = np.bincount(patches[box].ravel(), minlength=count)
            skin[0] = 0
            faces.setdefault(int(skin.argmax()) if skin.any() else 0, []).append((points, box))

        found, turned = [], []
        for patch in range(count):
            here = faces.get(patch, [])
            if patch:
                # Real faces fill a good part of the skin; an ear mistaken for one doesn't.
                inside = np.zeros(patches.shape, bool)
                for _, box in here:
                    inside[box] = True
                if (inside & (patches == patch)).sum() <= 0.5 * stats[patch, cv2.CC_STAT_AREA]:
                    turned.append(patch)
                    continue
            found += [(points * scale, crop_around(points * scale, width, height))
                      for points, _ in here]

        heads = cv2.connectedComponents(((kind == _FACE) | (kind == _HAIR)).astype(np.uint8))[1]
        turned = sorted((p for p in turned if stats[p, cv2.CC_STAT_AREA] >= 0.004 * patches.size),
                        key=lambda p: -stats[p, cv2.CC_STAT_AREA])
        for patch in turned:
            x, y, w, h, _ = stats[patch]
            if any(crop.x < mx < crop.x + crop.size and crop.y < my < crop.y + crop.size
                   for mx, my in [middles[patch] * scale] for _, crop in found):
                continue  # an ear or neck of someone already found
            head = heads == np.bincount(heads[patches == patch]).argmax()
            size = max(cv2.boundingRect(head.astype(np.uint8))[2:]) * 1.15
            if len(faces) + len(turned) > 1:  # hair of people side by side can run together
                size = min(size, max(w, h) * 2.2)
            size = int(size * scale)
            found.append((None, Crop(int((x + w / 2) * scale - size / 2),
                                     int((y + h / 2) * scale - size / 2), size)))
        return sorted(found, key=lambda f: -f[1].size)[:MOST]

    def skin_masks(self, crop8, points):
        """Soft 0-1 masks on the analysis crop: (all skin, face without the neck, features).

        Features are the eyes, brows, lips and nostrils. Without landmarks they can't be
        found here, so that map is empty and the tracker supplies it.
        """
        conf = self._segment(crop8)
        mask = np.clip(conf[_FACE] + conf[_BODY], 0, 1)
        mask = cv2.erode(mask, np.ones((7, 7)))
        other = cv2.dilate(conf[_OTHER], cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))
        mask *= 1 - np.clip(other * 2, 0, 1)

        unit = WORK / 150 if points is None else np.ptp(points, axis=0).max() / 100
        block = np.zeros(crop8.shape[:2], np.uint8)
        if points is not None:
            for ids, grow in [(_EYES[0], 2), (_EYES[1], 2), (_BROWS[0], 1.5), (_BROWS[1], 1.5),
                              (_LIPS, 1.5), (_NOSTRILS[0], 0.5), (_NOSTRILS[1], 0.5)]:
                shape = np.zeros_like(block)
                cv2.fillConvexPoly(shape, cv2.convexHull(points[ids].astype(np.int32)), 255)
                k = 2 * int(grow * unit) + 1
                block |= cv2.dilate(shape, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        features = block.astype(np.float32) / 255
        mask = cv2.GaussianBlur((mask * (1 - features)).astype(np.float32), (0, 0), 0.6 * unit)
        share = conf[_FACE] / np.maximum(conf[_FACE] + conf[_BODY], 1e-3)
        share = cv2.GaussianBlur(share.astype(np.float32), (0, 0), 1.5 * unit)
        return mask, mask * share, cv2.GaussianBlur(features, (0, 0), 0.6 * unit)


def ownership(crops, which):
    """0-1 map over one analysis crop: how much each spot belongs to that face, not another."""
    mine = crops[which]
    along = (np.arange(WORK, dtype=np.float32) + 0.5) * mine.size / WORK
    near = []
    for crop in crops:
        half = crop.size / 2
        dx, dy = (along + mine.x - crop.x - half) / half, (along + mine.y - crop.y - half) / half
        near.append(-(dx[None] ** 2 + dy[:, None] ** 2) * 10)
    near = np.stack(near)
    near = np.exp(near - near.max(axis=0))
    return near[which] / near.sum(axis=0)


def crop_around(points, width, height) -> Crop:
    low, high = points.min(0), points.max(0)
    size = int((high - low).max() * 1.5)
    cx, cy = (low + high) / 2
    return Crop(int(cx - size / 2), int(cy - size / 2), size)
