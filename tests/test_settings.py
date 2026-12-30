import pytest

from retouch.settings import NATURAL, NO_PICTURE, RANGES, Profiles, Settings


def test_natural():
    assert Settings() == Settings(light=50, color=50, pop=50, redness=25, blemishes=42, evening=37, whitening=50, stains=50)


def test_all_at_50_is_the_look_from_0_1():
    middle = Settings(**dict.fromkeys(RANGES, 50))
    assert {n: middle.strength(n) for n in RANGES if n not in NO_PICTURE} == {
        "redness": 0.55, "blemishes": 0.8, "evening": 0.6, "whitening": 0.42, "stains": 0.7}


def test_sliders_run_from_off_to_the_top():
    for name, (_, top) in RANGES.items():
        assert Settings(**{name: 0}).strength(name) == 0
        assert Settings(**{name: 100}).strength(name) == pytest.approx(top)
        steps = [Settings(**{name: x}).strength(name) for x in range(101)]
        assert steps == sorted(steps)
    for bad in (-1, 101, "50", None, True, float("nan")):
        with pytest.raises(ValueError):
            Settings(redness=bad)


def test_profiles_survive_a_restart(tmp_path):
    path = tmp_path / "touch-me" / "profiles.json"
    bold = Settings(redness=90, whitening=0)
    profiles = Profiles(path)
    assert profiles.get() == Settings()
    profiles.save("Bold é", bold)
    profiles.set_default("bold É")
    again = Profiles(path)
    assert again.default == "Bold é" and again.get() == bold and again.names() == [NATURAL, "Bold é"]
    again.save("BOLD É", Settings(redness=10))
    assert again.names() == [NATURAL, "Bold é"] and again.get().redness == 10
    again.delete("Bold é")
    assert Profiles(path).default == NATURAL
    assert [p.name for p in path.parent.iterdir()] == ["profiles.json"]


def test_natural_cannot_be_changed(tmp_path):
    profiles = Profiles(tmp_path / "p.json")
    for change in (lambda: profiles.save("natural", Settings()), lambda: profiles.delete(NATURAL)):
        with pytest.raises(ValueError):
            change()


def test_a_damaged_file_is_reported_and_kept(tmp_path):
    path = tmp_path / "p.json"
    for text in ("{oops", "[]", '{"default": "Gone", "profiles": {}}',
                 '{"default": "Natural", "profiles": {"A": {"redness": 900}}}'):
        path.write_text(text)
        with pytest.raises(ValueError, match="can't be read"):
            Profiles(path)
        assert path.read_text() == text


def test_profiles_from_before_color_correction_keep_their_look(tmp_path):
    path = tmp_path / "p.json"
    path.write_text('{"default": "Mine", "profiles": {"Mine": {"redness": 80, "stains": 10}}}')
    mine = Profiles(path).get()
    assert not mine.picture and mine.redness == 80 and mine.stains == 10
    assert Settings().picture and not Settings().without_color().picture
