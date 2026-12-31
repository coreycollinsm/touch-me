# touch-me

Natural-looking light, color and face retouching for video. It balances the picture, helps people stand out a little, calms redness, fades blemishes and cleans up teeth, while keeping pores, stubble and face shape. Everything runs on your Mac: no account, no uploads.

![The touch-me interface, comparing an original frame with its retouched version](docs/3-adjust.png)

Type `touchme` to open the interface, or `touchme video.mov` to retouch a video straight from Terminal.

## Requirements

| | Minimum | Recommended |
|---|---|---|
| Mac | Apple silicon (M1 or newer) | M5 or similar |
| macOS | 15 (Sequoia) | Latest version |
| Memory | 8 GB (slow with 4K) | 16 GB |
| Free space | 5 GB, plus room for your videos | 10 GB or more |

You also need [Homebrew](https://brew.sh), and an internet connection for the install. After that it works offline.

It has only been tested on an M5 with 16 GB of memory, where 4K clips used up to 6 GB of memory, not counting the browser. The minimums are estimates based on that and on what the libraries support. Older Macs should work, but more slowly. Intel Macs and Windows aren't supported.

## Install

1. [Download touch-me.zip](https://github.com/coreycollinsm/touch-me/releases/latest/download/touch-me.zip) and unzip it, or clone this repository.
2. Put the folder wherever you want to keep it.
3. In Terminal, type `sh `, drag `install.sh` into the window, and press Return.
4. Open a new Terminal window.

If FFmpeg or uv (which manages the Python libraries) is missing, the installer offers to add it with Homebrew.

It then downloads about 500 MB of AI models plus the libraries it needs, and gets the models ready for your Mac. Together they take up about 2 GB in this folder. Everything stays in this folder, apart from uv, FFmpeg, Python and uv's download cache. It also adds one line, marked `# touchme`, to your shell profile. If you move the folder later, run `install.sh` again.

## Use the interface

In Terminal, type:

```
touchme
```

It opens in your browser but runs entirely on your Mac. Keep the Terminal window open while you use it, and press Ctrl-C there to quit.

### 1. Add videos

Click **Add videos** and choose one or more. Results are saved next to each original, unless you pick an **Output folder**.

![The empty interface with an Add videos button](docs/1-add.png)

### 2. Preview

Drag along the timeline to find a good frame, then click **Preview this frame**. The original is on the left and the result is on the right. **Preview 2 seconds** shows how it looks in motion.

![An original frame next to its retouched preview](docs/2-preview.png)

### 3. Adjust

Move the sliders and the preview follows. Switch to **Divider** and zoom in for a closer look.

- **Picture** works on the whole frame. **Light** sets brightness and contrast, **Color** removes tints while keeping skin believable, and **Subject pop** lifts people, or the main object, from the background.
- **Skin** and **Teeth** work on every face.

- **Only this one** gives a video its own settings. **Use these for all videos** copies them to the rest.
- **Save as new** keeps your settings as a profile. **Make default** starts with that profile every time.
- **Natural** is the built-in profile. 0 turns a slider off.

![One video with its own settings, in the divider view](docs/3-adjust.png)

### 4. Retouch

Click **Retouch** to work through the list. Settings are locked and previews pause until it finishes. You can close the browser tab, but not the Terminal window. When a video is done, play it next to the original or click **Show in Finder**.

![The queue running, with one video saved](docs/4-queue.png)

The people in these pictures are illustrations.

## Use it from Terminal

```
touchme video.mov
```

Tip: type `touchme ` and drag the video into the window.

This saves `video_retouched.mov` next to the original. The original is never changed, and earlier results are never overwritten.

| Option | What it does |
|---|---|
| `touchme one.mov two.mov` | Retouch several videos |
| `--profile NAME` | Use a profile saved in the interface. Without this, your default is used |
| `--output FOLDER` | Save somewhere else |
| `--no-color` | Leave light and color as they are, and only retouch faces |
| `--no-teeth` | Leave teeth as they are |
| `--help` | Show all options |

Press Ctrl-C to stop. Nothing is saved for a video that didn't finish.

On an M5 with 16 GB of memory, one minute of 4K video at 30 fps takes roughly 8 minutes with one person, and about 13 with two.

## Good to know

- Resolution, frame timing, audio and iPhone HDR are kept. Dolby Vision data and the GPS location are not.
- Works with most videos FFmpeg can read. Results are saved as 10-bit HEVC `.mov` files.
- Up to 10 faces are retouched in each frame. More faces take longer.
- Videos without a face still get their light and color corrected.
- Profiles saved before 0.3.0 keep Light, Color and Subject pop off, so their look doesn't change.
- Neck moles are kept. A pinkish mole on the face can be mistaken for a blemish.
- HDR10 (PQ) video isn't supported yet.

## How it works

1. BiRefNet finds the people, or the main object, in a small copy of the video.
2. Light and color are measured, then corrected smoothly across each shot.
3. MediaPipe finds the faces and skin in each frame.
4. ABPN, a retouching model, suggests a soft color map that evens out bumps. A second correction calms redness and fades spots. No new skin is generated.
5. Teeth are found by color inside the lips, then cleaned up.
6. Motion tracking keeps each correction attached to the skin, so it doesn't flicker or slide.
7. The corrections are applied to the original full-resolution frames.

## Uninstall

Delete this folder and the line ending in `# touchme` in `~/.zshrc` (or `~/.bash_profile`). Your profiles are in `~/Library/Application Support/touch-me`.

## Author and license

Built by Corey Collins. Licensed under [Apache 2.0](LICENSE).

## Credits

- Skin model: [ABPN](https://modelscope.cn/models/iic/cv_unet_skin_retouching_torch) by Alibaba DAMO Academy, listed as Apache 2.0. Network code in `tools/abpn` is from [ModelScope](https://github.com/modelscope/modelscope), Apache 2.0.
- Subject detection: [BiRefNet](https://github.com/ZhengPeng7/BiRefNet) (lite version) by Peng Zheng and others, MIT.
- Face and skin detection: [MediaPipe](https://github.com/google-ai-edge/mediapipe), Apache 2.0.
