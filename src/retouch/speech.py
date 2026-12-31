"""Turning speech into words with times, on this Mac."""

import subprocess
from dataclasses import dataclass

import numpy as np

from .face import MODELS
from .problem import Problem

RATE = 16000
LONGEST = 24  # seconds listened to at once; longer takes far more memory
SHORTEST = 12
_TICK = RATE // 50  # loudness is judged every 0.02 s
UNREADABLE = ("unknown", "apple_apac")  # FFmpeg can't decode these audio tracks


@dataclass
class Word:
    text: str
    start: float  # seconds from the start of the video
    end: float
    sure: float = 1.0  # 0-1, how certain the model was


def _sound(info) -> np.ndarray:
    """The first usable audio track, lined up with the video's own clock."""
    track = next((i for i, name in enumerate(info.audio) if name not in UNREADABLE), None)
    if track is None:
        raise Problem("This video has no sound, so there is nothing to caption.")
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(info.path), "-map", f"0:a:{track}",
         "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", str(RATE),
         "-f", "s16le", "-"], check=True, capture_output=True, start_new_session=True).stdout
    return np.frombuffer(raw, np.int16)


def pieces(sound: np.ndarray) -> list[tuple[int, int]]:
    """Cut long sound into (start, end) samples, at the quietest moments, so no word is split."""
    ticks = len(sound) // _TICK
    loud = np.abs(sound[:ticks * _TICK].astype(np.float32)).reshape(ticks, _TICK).mean(axis=1)
    calm = np.convolve(loud, np.ones(15) / 15, "same") if ticks > 15 else loud  # 0.3 s around
    out, start = [], 0
    while ticks - start > LONGEST * 50:
        low, high = start + SHORTEST * 50, start + LONGEST * 50
        cut = low + int(np.argmin(calm[low:high]))
        out.append((start * _TICK, cut * _TICK))
        start = cut
    out.append((start * _TICK, len(sound)))
    return out


def _words(result, offset: float) -> list[Word]:
    """Join the model's pieces of words into words."""
    words, sure = [], []
    ends = result.end_timestamps
    if ends is None:
        ends = [t + 0.08 for t in result.timestamps]
    for token, start, end, log in zip(result.tokens, result.timestamps, ends, result.logprobs):
        chance = float(np.exp(log))
        if token.startswith((" ", "\u2581")) or not words:
            words.append(Word(token.strip(" \u2581"), offset + float(start), offset + float(end)))
            sure.append([chance])
        else:
            words[-1].text += token
            words[-1].end = offset + float(end)
            sure[-1].append(chance)
    for word, chances in zip(words, sure):
        word.sure = min(chances)
    return [word for word in words if any(c.isalnum() for c in word.text)]


def transcribe(info, progress=lambda share: None) -> list[Word]:
    """Every word said in a video. The model is out of memory again when this returns."""
    import onnx_asr

    folder = MODELS / "speech"
    if not (folder / "encoder-model.int8.onnx").exists():
        raise Problem("Some AI models are missing. Run install.sh again to get them.")
    sound = _sound(info)
    model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", folder, quantization="int8",
                                providers=["CPUExecutionProvider"]).with_timestamps()
    words = []
    for start, end in pieces(sound):
        piece = sound[start:end].astype(np.float32) / 32768
        if len(piece) >= RATE // 4 and np.abs(piece).max() > 0.003:  # skip silence
            heard = _words(model.recognize(piece, sample_rate=RATE), start / RATE)
            # The model ends every piece like a sentence, even when the person kept going.
            if heard and words and heard[0].text[0].islower() and words[-1].text.endswith("."):
                words[-1].text = words[-1].text[:-1] + ","
            words += heard
        progress(end / len(sound))
    return words
