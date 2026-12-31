import numpy as np
import pytest

from retouch.captions import STYLES, Caption, CaptionSettings, group, srt
from retouch.lettering import Lettering
from retouch.speech import RATE, Word, pieces


def said(text, gap=0.3, start=0.0):
    return [Word(w, start + i * gap, start + i * gap + 0.25) for i, w in enumerate(text.split())]


def test_captions_keep_every_word_in_order():
    words = said("Hey, do you have problems with your face or teeth and you want to make videos? "
                 "If you look at me, I got really dry skin.")
    for style in STYLES:
        for length in (0, 1, 2):
            captions = group(words, CaptionSettings(style, length=length))
            assert [w.text for c in captions for w in c.words] == [w.text for w in words]
            assert all(a.end <= b.start + 1e-6 for a, b in zip(captions, captions[1:]))
            assert all(len(c.text) <= STYLES[style].chars[length] or len(c.words) == 1
                       for c in captions)
            assert not any("? " in c.text for c in captions)


def test_fillers_are_hidden_and_capitals_move_on():
    words = said("Um, it's free. I have uh a lot.")
    assert " ".join(c.text for c in group(words)) == "It's free. I have a lot."
    assert "Um," in group(words, CaptionSettings(fillers=True))[0].text
    assert group(said("Um, uh")) == [] and group([]) == []


def test_a_long_pause_starts_a_new_caption():
    words = said("one two") + said("three four", start=5)
    captions = group(words)
    assert [c.text for c in captions] == ["one two", "three four"]
    assert captions[0].end < 2


def test_caption_file():
    assert srt([Caption(said("Hello there."), 3661.5, 3662.25)]) == \
        "1\n01:01:01,500 --> 01:01:02,250\nHello there.\n"


def test_long_sound_is_cut_at_the_quiet_moments():
    sound = (np.random.default_rng(0).normal(0, 3000, RATE * 60)).astype(np.int16)
    sound[RATE * 20:RATE * 21] = 0
    cuts = pieces(sound)
    assert cuts[0][0] == 0 and cuts[-1][1] == len(sound)
    assert all(a[1] == b[0] for a, b in zip(cuts, cuts[1:]))
    assert 20 * RATE <= cuts[0][1] <= 21 * RATE
    assert pieces(np.zeros(100, np.int16)) == [(0, 100)]


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("hlg", [True, False])
@pytest.mark.parametrize("size", [(720, 1280), (1280, 720), (500, 500)])
def test_drawing(style, hlg, size):
    height, width = size
    captions = [Caption(said("Žluťoučký kůň, Ελλάδα и Київ, with several more words to wrap"), 1, 3)]
    frame = np.full((height, width, 3), 20000, np.uint16)
    before = frame.copy()
    for position in (None, (0, 0), (1, 1)):
        letters = Lettering(captions, CaptionSettings(style), width, height, hlg, position)
        assert letters.draw(frame, 0.5) is frame and letters.draw(frame, 3.5) is frame
        out = letters.draw(frame, 1.5)
        assert (frame == before).all() and out.shape == frame.shape and out.dtype == np.uint16
        rows, cols = np.nonzero((out != frame).any(axis=2))
        assert len(rows) and out.max() > 40000
        bright = np.argwhere(out.max(axis=2) > 40000)
        assert bright.min() > 0 and (bright.max(axis=0) < (height - 1, width - 1)).all()


def test_bad_settings_are_refused():
    for bad in (dict(style="x"), dict(size=101), dict(color="red"), dict(length=5)):
        with pytest.raises(ValueError):
            CaptionSettings(**bad)
