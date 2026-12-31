# Working on touch-me

Notes for picking the project back up. To use the app, see the [README](README.md).

## Where things stand

0.4.0 is released: light and color, face retouching and captions, in the interface and in Terminal.

### Next: 0.4.1, "Tidy up" for captions

A small, optional addition. Captions keep working fully without it.

- A **Tidy up** button in Captions > Words suggests fixes for misheard words, names and punctuation. A box for names and special words helps it.
- It uses [Ollama](https://ollama.com), a free app that runs language models on the Mac. No account, and nothing leaves the computer.
- Ollama isn't installed or required by touch-me. If it's missing, a short note says how to get it. If it's there without a model, a **Download** button shows the size first (about 3.3 GB).
- Suggestions are shown for approval. It may only correct words, never rewrite what was said, and the timing doesn't move.
- The model leaves memory before retouching starts.

To decide while building: `qwen3.5:4b` or the larger `qwen3.5:9b`, compared on real captions, and whether the fixes are good enough to ship at all.

### After that

Audio cleanup, then a way for other software and AI agents to use touch-me. Neither is planned in detail yet.

### Not tested yet

- Videos longer than 5 minutes
- Macs other than an M5 with 16 GB of memory
- Captions in languages other than English, or with people talking over each other

## Run it from source

Run `sh install.sh` once for the AI models. It also points the `touchme` command at this folder. Then:

```
PYTHONPATH=src uv run python -m retouch     # opens the interface
uv run python -m pytest -q                  # tests
```

## Where things are

| | |
|---|---|
| `src/retouch/process.py` | Corrects a whole video, start to finish |
| `scene.py`, `grade.py`, `subject.py` | Light, color and subject pop |
| `face.py`, `people.py`, `skin.py`, `teeth.py`, `track.py`, `frame.py` | Faces |
| `speech.py` | Turns speech into words with times |
| `captions.py` | Groups words into captions, and holds the caption styles |
| `transcript.py` | The person's corrections, remembered for each video |
| `lettering.py` | Draws captions, for both the preview and the saved video |
| `server.py`, `queue.py`, `preview.py`, `play.py` | The local server behind the interface |
| `src/retouch/ui/` | The interface: plain HTML, CSS and JavaScript, no build step |
| `tools/` | Downloads, checks and converts the AI models |

Good to know:

- Captions go on last, after color and retouching, so neither changes them.
- Speech is transcribed first, and that model leaves memory before retouching starts.
- On HDR video, caption white is about three times as bright as normal white. Plain white looked gray.
- Model downloads are checked against `tools/models.sha256`. Hugging Face models also use one exact version.

## Branches and releases

`main` is what's released, `next` is lined up for release, and `dev` is where finished features come together. Features branch off `dev`.

1. Raise the version in `pyproject.toml` and `src/retouch/cli.py`, then run `uv lock`.
2. Run the tests, and try a clean install from a zip of `dev`.
3. Merge `dev` into `next`, then `next` into `main`, and tag it.
4. Attach the zip to the GitHub release as `touch-me.zip`. The README's download link depends on that name:
   `git archive --prefix=touch-me/ -o touch-me.zip v0.4.1`

Never commit footage or pictures of real people. README pictures use illustrations.
