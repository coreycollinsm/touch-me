# touchme

Natural-looking face retouching for video. It calms redness, fades blemishes and cleans up teeth, while keeping pores, stubble and face shape. Everything runs on your Mac: no account, no uploads.

## Install

You need a Mac with Apple silicon (M1 or newer) and [Homebrew](https://brew.sh).

1. Download this repository (green **Code** button, then **Download ZIP**) and unzip it, or clone it.
2. Put the folder wherever you want to keep it.
3. In Terminal, type `sh `, drag `install.sh` into the window, and press Return.
4. Open a new Terminal window.

The installer downloads about 300 MB of AI models plus the libraries it needs. Those stay in this folder, apart from uv, FFmpeg, Python and uv's download cache. It also adds one line, marked `# touchme`, to your shell profile. If you move the folder later, run `install.sh` again.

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

On an M5 with 16 GB of memory, one minute of 4K video at 30 fps takes roughly 6 to 7 minutes.

## Good to know

- Resolution, frame timing, audio and iPhone HDR are kept. Dolby Vision data and the GPS location are not.
- Made for one face at a time.
- Neck moles are kept. A pinkish mole on the face can be mistaken for a blemish.
- HDR10 (PQ) video isn't supported yet.

## Uninstall

Delete this folder and the line ending in `# touchme` in `~/.zshrc` (or `~/.bash_profile`).

## Credits

- Skin model: [ABPN](https://modelscope.cn/models/iic/cv_unet_skin_retouching_torch) by Alibaba DAMO Academy, listed as Apache 2.0. Network code in `tools/abpn` is from [ModelScope](https://github.com/modelscope/modelscope), Apache 2.0.
- Face and skin detection: [MediaPipe](https://github.com/google-ai-edge/mediapipe), Apache 2.0.
