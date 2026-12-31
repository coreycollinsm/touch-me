"""Telling the faces in a video apart, so each keeps its own corrections and skin tone."""

import numpy as np

from .frame import SkinReference
from .track import Tracker

SAME = 0.8  # how far a face can be from where it was, in face sizes
FORGET = 5  # seconds after which someone who left counts as new


class Person:
    def __init__(self, retoucher, fps, strength):
        self.reference = SkinReference(fps)
        self.tracker = Tracker(retoucher, fps)
        self.tracker.strength = strength
        self.crop = None
        self.missed = 0


def apart(a, b):
    """Distance between two face crops, in face sizes. Infinite if the sizes don't match."""
    small, large = sorted((a.size, b.size))
    if small < 0.4 * large:
        return np.inf
    return np.hypot(a.x + a.size / 2 - b.x - b.size / 2, a.y + a.size / 2 - b.y - b.size / 2) / large


class People:
    def __init__(self, retoucher, fps):
        self._retoucher, self._fps = retoucher, fps
        self._everyone: list[Person] = []
        self._glance, self._first = None, True

    def begin(self):
        """Whoever is in the next frame starts fully corrected instead of fading in."""
        self._first, self._glance = True, None
        for person in self._everyone:
            person.reference.restart()

    def match(self, views):
        """For one frame's Views, in order: (person, their View or None) for everyone known."""
        everyone, pairs = self._everyone, {}
        options = sorted((apart(p.crop, v.crop), i, j) for i, p in enumerate(everyone)
                         for j, v in enumerate(views))
        for gap, i, j in options:
            if gap < SAME and i not in pairs and j not in pairs.values():
                pairs[i] = j
        if len(everyone) == len(views) == 1:
            pairs = {0: 0}
        cut = bool(views) and self._glance is not None \
            and np.abs(views[0].glance - self._glance).mean() > SkinReference.CUT
        fresh, self._first = self._first or cut, False
        self._glance = views[0].glance if views else self._glance

        result = []
        for i, person in enumerate(everyone):
            view = views[pairs[i]] if i in pairs else None
            person.missed = 0 if view else person.missed + 1
            if view:
                person.crop = view.crop
            result.append((person, view))
        for j, view in enumerate(views):
            if j not in pairs.values():
                person = Person(self._retoucher, self._fps, 1.0 if fresh else 0.0)
                person.crop = view.crop
                result.append((person, view))
        self._everyone = [p for p, _ in result if p.missed < FORGET * self._fps]
        return result
