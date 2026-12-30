import numpy as np

from retouch.face import WORK, Crop, ownership
from retouch.frame import View
from retouch.people import People


def view(x, y, size=200, calm=15.0, glance=0.5):
    return View(Crop(x, y, size), None, None, None, None, np.zeros(1), calm,
                np.full((32, 32, 3), glance, np.float32))


def people():
    class Retoucher:
        pass
    return People(Retoucher(), 30)


def test_faces_keep_their_own_memory_when_listed_in_another_order():
    everyone = people()
    (a, _), (b, _) = everyone.match([view(0, 0), view(1000, 0, calm=25)])
    for step in range(1, 40):
        right, left = view(1000 - step * 5, 0, calm=25), view(step * 5, 0)
        found = {id(person): seen for person, seen in everyone.match([right, left])}
        assert found[id(a)] is left and found[id(b)] is right
        assert a.reference.shift(left) == 0 and b.reference.shift(right) == 0


def test_someone_new_fades_in_but_an_opening_or_a_cut_starts_at_full_strength():
    everyone = people()
    first = everyone.match([view(0, 0)])[0][0]
    assert first.tracker.strength == 1
    pairs = everyone.match([view(5, 0), view(1000, 0)])
    assert pairs[0][0] is first and pairs[1][0].tracker.strength == 0
    after = everyone.match([view(500, 900, glance=0.9), view(1500, 900, glance=0.9),
                            view(2500, 900, glance=0.9)])
    assert [p.tracker.strength for p, seen in after if seen and p not in dict(pairs)] == [1, 1, 1]


def test_someone_hidden_for_a_moment_is_still_known_and_later_forgotten():
    everyone = people()
    a, b = (p for p, _ in everyone.match([view(0, 0), view(1000, 0)]))
    for _ in range(10):
        assert dict(everyone.match([view(0, 0)]))[b] is None
    back = view(1010, 0)
    assert dict(everyone.match([view(0, 0), back]))[b] is back
    for _ in range(200):
        known = everyone.match([view(0, 0)])
    assert [p for p, _ in known] == [a]


def test_skin_between_two_faces_is_shared_out_once():
    crops = [Crop(0, 0, WORK), Crop(600, 100, WORK)]
    one, two = ownership(crops, 0), ownership(crops, 1)
    assert np.allclose(one[100:, 600:] + two[:WORK - 100, :WORK - 600], 1, atol=0.01)
    assert one[512, 300] > 0.95 and two[512, 700] > 0.95
