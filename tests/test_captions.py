import numpy as np
import pytest

from retouch.captions import STYLES, Caption, CaptionSettings, Word, group, srt
from retouch.lettering import Lettering
from retouch.speech import RATE, pieces
from retouch.transcript import Transcript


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


LINES = "I have uh a lot of stained teeth. If you look at me, I got really dry skin today."


def texts(transcript, style="clean"):
    return [c.text for c in transcript.captions(CaptionSettings(style))]


def ordered(transcript):
    return all(a.start <= b.start + 1e-6 for a, b in zip(transcript.words, transcript.words[1:]))


def test_fixing_words_leaves_the_other_captions_alone():
    t = Transcript(said(LINES))
    before = texts(t)
    at = before.index("If you look at me,")
    caption = t.captions(CaptionSettings())[at]
    t.retype(caption, "If you look over here at me,")
    after = texts(t)
    assert after[at] == "If you look over here at me," and ordered(t)
    assert after[:at] == before[:at] and after[at + 1:] == before[at + 1:]
    kept = t.captions(CaptionSettings())[at]
    assert kept.words[0].start == caption.words[0].start  # words that stay keep their time
    assert kept.words[-1].start == caption.words[-1].start
    assert "OVER" in " ".join(texts(t, "bold")).upper()
    t.undo()
    assert texts(t) == before


def test_emptying_splitting_and_joining():
    t = Transcript(said(LINES))
    before = texts(t)
    first = t.captions(CaptionSettings())[0]
    assert first.words[2].text == "a"  # after a hidden "uh"
    t.split(first, 2)
    assert texts(t)[:2] == ["I have", first.text.removeprefix("I have ")]
    t.join(*t.captions(CaptionSettings())[:2])
    assert texts(t) == before
    now = t.captions(CaptionSettings())
    t.join(now[0], now[1])  # longer than usual, but it was asked for
    assert texts(t)[0] == f"{before[0]} {before[1]}"
    t.retype(t.captions(CaptionSettings())[0], "  ")
    assert before[0] not in texts(t)
    t.reset()
    assert texts(t) == before and not t.edited
    t.undo()
    assert t.edited


def test_typed_fillers_are_kept_and_typing_does_not_split():
    t = Transcript(said("Well that was fun."))
    place = t.retype(t.captions(CaptionSettings())[0], "Um, that was a very long day full of fun and games.")
    assert len(t.captions(CaptionSettings(), place)) == 1
    assert texts(t)[0].startswith("Um, that")


def test_changes_are_remembered_with_the_video(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from retouch import speech, transcript
    monkeypatch.setattr(transcript, "FOLDER", tmp_path / "captions")
    heard = []
    monkeypatch.setattr(speech, "transcribe", lambda info, progress: heard.append(1) or said(LINES))
    video = tmp_path / "a.mov"
    video.write_bytes(b"video" * 1000)
    t = Transcript.of(SimpleNamespace(path=video))
    t.retype(t.captions(CaptionSettings())[0], "Something else.")
    t.move((0.5, 0.2))
    video = video.rename(tmp_path / "renamed.mov")
    again = Transcript.of(SimpleNamespace(path=video))
    assert texts(again) == texts(t) and again.position == (0.5, 0.2) and len(heard) == 1
    again.reset()
    assert texts(again) == texts(Transcript(said(LINES)))


def test_spelled_letters_become_one_word():
    from types import SimpleNamespace

    from retouch.speech import _words

    said = " the| T| V's| on| and| I| B| C| know| U| S| A|.| O| K".split("|")
    n = range(len(said))
    result = SimpleNamespace(tokens=said, timestamps=[i / 2 for i in n], logprobs=[0] * len(said),
                             end_timestamps=[i / 2 + .4 for i in n])
    words = _words(result, 0)
    assert [w.text for w in words] == ["the", "TV's", "on", "and", "I", "BC", "know", "USA.", "OK"]
    assert (words[1].start, words[1].end) == (.5, 1.4)


def test_no_caption_flashes_by():
    text = "this is a quick test of the captions,"
    times = [1.36, 1.5, 1.7, 1.8, 2.16, 2.4, 2.6, 2.75, 3.36]
    words = [Word(t, a, b, 1) for t, a, b in zip(text.split(), times, times[1:])]
    shown = group(words, CaptionSettings("bold"))
    assert len(shown) > 1 and all(c.end - c.start > .5 for c in shown)
