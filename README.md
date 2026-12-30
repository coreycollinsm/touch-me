# touch-me

Natural-looking face retouching for video. It calms redness, fades blemishes and cleans up teeth, while keeping pores, stubble and face shape. Everything runs on your Mac: no account, no uploads.

```
touchme video.mov
```

## Requirements

| | Minimum | Recommended |
|---|---|---|
| Mac | Apple silicon (M1 or newer) | M5 or similar |
| macOS | 15 (Sequoia) | Latest version |
| Memory | 8 GB | 16 GB |
| Free space | 5 GB, plus room for your videos | 10 GB or more |

You also need [Homebrew](https://brew.sh), and an internet connection for the install. After that it works offline.

It has only been tested on an M5 with 16 GB of memory, where a 9-second 4K clip used about 3.5 GB of memory at its peak. The minimums are based on that and on what the libraries support. Older Macs should work, but more slowly. Intel Macs and Windows aren't supported.

## Install

1. [Download touch-me.zip](https://github.com/coreycollinsm/touch-me/releases/latest/download/touch-me.zip) and unzip it, or clone this repository.
2. Put the folder wherever you want to keep it.
3. In Terminal, type `sh `, drag `install.sh` into the window, and press Return.
4. Open a new Terminal window.

If FFmpeg or uv (which manages the Python libraries) is missing, the installer offers to add it with Homebrew.

It then downloads about 300 MB of AI models plus the libraries it needs. Those stay in this folder, apart from uv, FFmpeg, Python and uv's download cache. It also adds one line, marked `# touchme`, to your shell profile. If you move the folder later, run `install.sh` again.

## Use

```
touchme video.mov
```

Tip: type `touchme ` and drag the video into the window.

This saves `video_retouched.mov` next to the original. The original is never changed, and earlier results are never overwritten.

| Option | What it does |
|---|---|
| `touchme one.mov two.mov` | Retouch several videos |
| `--output FOLDER` | Save somewhere else |
| `--no-teeth` | Leave teeth as they are |
| `--help` | Show all options |

Press Ctrl-C to stop. Nothing is saved for a video that didn't finish.

On an M5 with 16 GB of memory, one minute of 4K video at 30 fps takes roughly 6 to 7 minutes.

## Good to know

- Resolution, frame timing, audio and iPhone HDR are kept. Dolby Vision data and the GPS location are not.
- Works with most videos FFmpeg can read. Results are saved as 10-bit HEVC `.mov` files.
- Made for one face at a time.
- Neck moles are kept. A pinkish mole on the face can be mistaken for a blemish.
- HDR10 (PQ) video isn't supported yet.

## How it works

1. MediaPipe finds the face and skin in each frame.
2. ABPN, a retouching model, suggests a soft color map that evens out bumps. A second correction calms redness and fades spots. No new skin is generated.
3. Teeth are found by color inside the lips, then cleaned up.
4. Motion tracking keeps each correction attached to the skin, so it doesn't flicker or slide.
5. The corrections are applied to the original full-resolution frames.

## Uninstall

Delete this folder and the line ending in `# touchme` in `~/.zshrc` (or `~/.bash_profile`).

## Author and license

Built by Corey Collins. Licensed under [Apache 2.0](LICENSE).

## Credits

- Skin model: [ABPN](https://modelscope.cn/models/iic/cv_unet_skin_retouching_torch) by Alibaba DAMO Academy, listed as Apache 2.0. Network code in `tools/abpn` is from [ModelScope](https://github.com/modelscope/modelscope), Apache 2.0.
- Face and skin detection: [MediaPipe](https://github.com/google-ai-edge/mediapipe), Apache 2.0.
