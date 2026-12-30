"""Finding the face and the skin on it."""

from dataclasses import dataclass
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

MODELS = Path(__file__).resolve().parents[2] / "models"
WORK = 1024  # analysis size of the square face crop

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
                base_options=BaseOptions(model_asset_path=str(MODELS / "face_landmarker.task"))))
        self._segmenter = vision.ImageSegmenter.create_from_options(
            vision.ImageSegmenterOptions(
                base_options=BaseOptions(model_asset_path=str(MODELS / "selfie_multiclass.tflite")),
                output_confidence_masks=True))

    def landmarks(self, preview8):
        """Landmarks in pixels of the given RGB image, or None."""
        found = self._landmarks.detect(mp.Image(mp.ImageFormat.SRGB, preview8)).face_landmarks
        if not found:
            return None
        h, w = preview8.shape[:2]
        return np.float32([[p.x * w, p.y * h] for p in found[0]])

    def skin_masks(self, crop8, points):
        """Soft 0-1 masks on the analysis crop: (all skin, face only without the neck)."""
        result = self._segmenter.segment(mp.Image(mp.ImageFormat.SRGB, crop8))
        conf = [m.numpy_view().squeeze() for m in result.confidence_masks]
        mask = np.clip(conf[_FACE] + conf[_BODY], 0, 1)
        mask = cv2.erode(mask, np.ones((7, 7)))
        other = cv2.dilate(conf[_OTHER], cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))
        mask *= 1 - np.clip(other * 2, 0, 1)

        unit = np.ptp(points, axis=0).max() / 100  # 1% of face size
        block = np.zeros(crop8.shape[:2], np.uint8)
        for ids, grow in [(_EYES[0], 2), (_EYES[1], 2), (_BROWS[0], 1.5), (_BROWS[1], 1.5),
                          (_LIPS, 1.5), (_NOSTRILS[0], 0.5), (_NOSTRILS[1], 0.5)]:
            shape = np.zeros_like(block)
            cv2.fillConvexPoly(shape, cv2.convexHull(points[ids].astype(np.int32)), 255)
            k = 2 * int(grow * unit) + 1
            block |= cv2.dilate(shape, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        mask *= 1 - block / 255.0
        mask = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 0.6 * unit)
        share = conf[_FACE] / np.maximum(conf[_FACE] + conf[_BODY], 1e-3)
        share = cv2.GaussianBlur(share.astype(np.float32), (0, 0), 1.5 * unit)
        return mask, mask * share


def crop_around(points, width, height) -> Crop:
    low, high = points.min(0), points.max(0)
    size = int((high - low).max() * 1.5)
    cx, cy = (low + high) / 2
    return Crop(int(cx - size / 2), int(cy - size / 2), size)
