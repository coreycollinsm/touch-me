"""Finding the people, or the main subject, in a shrunken frame."""

import cv2
import numpy as np

from .skin import _session

_MEAN = np.float32([0.485, 0.456, 0.406])
_SPREAD = np.float32([0.229, 0.224, 0.225])
PRESENT = 0.02  # a person smaller than this share of the picture is part of the background


def prepare():
    """Have the Mac prepare the model now, so the first video doesn't wait for it."""
    _session("subject.onnx", keep=True)


class SubjectFinder:
    def __init__(self, segment):
        """`segment` is FaceFinder's body-part model: it knows what is a person."""
        self._segment = segment
        self._session = _session("subject.onnx", keep=True)

    def find(self, preview):
        """(subject 0-1, skin 0-1, is it a person) for a normal-color float image."""
        height, width = preview.shape[:2]
        x = cv2.resize(preview, (512, 512), interpolation=cv2.INTER_AREA)
        x = ((x - _MEAN) / _SPREAD).transpose(2, 0, 1)[None].astype(np.float32)
        subject = self._session.run(None, {"image": x})[0].squeeze()
        subject = cv2.resize(subject, (width, height)).astype(np.float32)

        parts = self._segment((preview * 255).astype(np.uint8))
        nothing, body, face = (cv2.resize(parts[i], (width, height)) for i in (0, 2, 3))
        person = 1 - nothing
        subject = _with_people(subject, person)
        is_person = float((person * subject).mean()) > PRESENT
        return subject, np.clip(body + face, 0, 1) * subject, is_person


def _with_people(subject, person):
    """When people are in the subject, drop separate pieces that aren't touching one."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats((subject > 0.5).astype(np.uint8))
    if count < 3:
        return subject
    share = np.bincount(labels.ravel(), (person > 0.5).ravel(), count) / stats[:, cv2.CC_STAT_AREA]
    share[0] = 0
    if share.max() < 0.3:
        return subject
    other = np.isin(labels, np.flatnonzero(share < 0.1)[1:]).astype(np.uint8)
    return subject * (1 - cv2.dilate(other, np.ones((9, 9), np.uint8)))
