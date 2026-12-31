# touch-me: build plan

**Status:** The first version (0.1.0) is built. This is the working plan it was made from, kept for reference. Later versions changed some of it: 0.2.0 added an interface, and 0.3.0 added light and color for the whole picture and retouching for every face, and 0.4.0 added captions. See the [README](README.md) for how to use it.

## Goal

One command that takes a video and saves a cleaned-up copy:

```
touchme video.mov      # writes video_retouched.mov
```

The look is "good skin day," not "beauty filter": calm redness and fade blemishes, but keep pores, stubble, moles, freckles and face shape.

## Ground rules

- Everything runs locally. Open source tools only, no account signups.
- The original video is never modified.
- No GUI and no required settings.
- Pixels outside the retouched skin are not deliberately changed (re-saving the video still compresses it slightly).
- Videos, extracted frames and model files stay out of git.

## Starting point

- **Mac:** M5, 16 GB memory. FFmpeg and uv are not installed. System Python is 3.15, so the project will use 3.12.
- **Sample:** `test_footage_001.MOV` (originally `IMG_0093.MOV`), 9.15 seconds, 2160x3840 portrait, about 60 fps (about 550 frames), HEVC, HDR (BT.2020 HLG), stereo audio plus a spatial audio track.
- **Hard parts of the sample:** glasses, stubble, turned head, HDR color.
- **Typical future input:** 4K at 30 fps.

## Stack

| Job | Tool |
|---|---|
| Project setup | uv, Python 3.12 |
| Video in and out | FFmpeg |
| Face location | MediaPipe |
| Skin movement, masks, blending | OpenCV, NumPy |
| Running AI models | ONNX Runtime |
| Retouching model | ABPN (passed the Phase 1 checks), plus our own redness correction |

## How we work through it

Each phase ends at a **safe stop**: the work runs, is committed to git, and the progress log below is updated. If interrupted mid-phase, resume from the last safe stop.

**Pause for the user's review at the end of every phase that produces samples to look at (Phases 1, 2, 3 and 4).** Phase 0 has nothing to review, so it runs straight into Phase 1.

Also pause if something needs an account, a payment, or a change to the ground rules.

---

## Phase 0: Setup

- [x] Create the git repository, with `.gitignore` covering videos, frames, models and outputs
- [x] Install uv and FFmpeg (through Homebrew)
- [x] Create the Python project and confirm every library loads
- [x] Read the sample's exact frame timing, color and audio details

**Done when:** a script can read the sample and print its details.
**Safe stop 0:** a working, empty project.

## Phase 1: One good-looking frame

- [x] Extract several full-quality frames, covering different head angles
- [x] Settle how HDR is handled: a normal-color copy for analysis, with corrections applied to the original HDR frame
- [x] Build the skin mask, excluding glasses, eyes, brows, lips, nostrils and hair, and protecting stubble
- [x] Build the simple version: even out redness, fade small spots, keep fine texture
- [x] Check ABPN: license, download without a login, runs on this Mac
- [x] If it passes, run it on the same frames
- [x] Save side-by-side comparisons and choose the default look (combined, approved)

**Done when:** the result looks natural at full size on every test frame, with glasses and stubble untouched.
**If ABPN fails a check:** continue with the simple version. The rest of the plan does not depend on ABPN.
**Safe stop 1 (best place to review the look):** before/after images and a script that retouches a still.

## Phase 2: One steady second

- [x] Track the face through a one-second section with head movement
- [x] Follow actual skin movement between frames so fixes stay attached
- [x] Remember blemishes over time so they do not blink in and out
- [x] Smooth the mask and strength over time
- [x] Re-anchor when tracking drifts, and reset at scene cuts
- [x] Measure flicker against the original, and time each stage

**Done when:** no visible flicker, sliding or mask edges at normal speed or slowed down, and there is a measured frames-per-second figure.
**Safe stop 2 (best place to review motion):** a one-second before/after clip and a real time estimate for longer videos.

## Phase 3: The full sample

- [x] Process frames as a stream, so memory use stays flat and frames are not all saved to disk
- [x] Save as 10-bit HEVC, keeping HDR color, orientation, resolution and frame timing
- [x] Copy the main audio across unchanged; keep spatial audio if FFmpeg supports it, otherwise note the loss
- [x] No face in the frame, or head turned away: skip all the heavy work and pass the frame through untouched (this also makes those stretches much faster)
- [x] Fade the correction out and back in around those stretches, so it never snaps on or off
- [x] Bridge very short misses (a few frames) by carrying the correction along with the motion
- [x] Test this with a clip that has a stretch with no visible face
- [x] Check the output: frame count, duration, color tags, audio sync, memory use

**Done when:** the full 9-second clip plays correctly in QuickTime and matches the original apart from the skin.
**Safe stop 3:** a finished retouched version of the sample.

## Phase 3b: Teeth

Added at the user's request, tested on `test_footage_002.MOV` (talking, grinning, a hand over the mouth, head turn, camera pan; 4K, 30 fps).

- [x] Find visible teeth inside the lips, leaving gums, tongue, lips and gaps alone
- [x] Take out yellow, even out stains, brighten slightly; no change to tooth shape
- [x] Keep it steady while talking, and off hands that cover the mouth

**Safe stop 3b:** a finished retouched version of the second clip.

**Still to check:** `test_footage_003.MOV` (different scene and lighting).
- [x] Keep correcting in profile: use visible skin when the face can't be found, and remember normal skin tone from front-facing frames

**Known limit:** when a hand covers part of the face, the cheek right beside it can stay redder for a few frames.

## Phase 4: The simple command

- [x] Wrap it all in `touchme video.mov`, with progress and time remaining
- [x] Never overwrite an existing file, and clean up after a cancelled run
- [x] Clear messages for a missing file, no face or low disk space
- [x] Test 30 fps, standard (non-HDR) color and landscape, using converted copies of the sample
- [x] Add a few automated tests and a short README

**Done when:** a fresh setup following the README produces a retouched video.
**Safe stop 4:** version 1 complete.

## Before publishing

- [x] License: Apache 2.0
- [x] Use the GitHub relay email in the git history
- [ ] Try the ZIP download from GitHub itself
- [ ] Optional: host the converted models, so installing doesn't need the conversion step

## Later, only if needed

- Speed improvements, guided by the Phase 2 timings
- A single optional strength setting
- More than one face
- For long stretches with no face, copy the original video across without re-saving it (faster still, but joining the pieces cleanly is tricky)
- Generative fill for blemishes the simple approach cannot handle

## Main risks

| Risk | Response |
|---|---|
| Fixes flicker or slide | Phase 2 tackles this before any full-length work |
| Skin looks plastic | Keep fine texture, lower the strength, judge at full size |
| HDR colors shift | Settle it in Phase 1, check again in Phase 3 |
| ABPN license or download is unsuitable | Use the simple version |
| Too slow for long videos | Measure in Phase 2, then process only the face area and tune |

## Progress log

| Safe stop | Status | Notes |
|---|---|---|
| 0. Setup | Done | Python 3.12, FFmpeg 9.1. Sample is 549 frames, 10-bit HLG with Dolby Vision 8.4 metadata |
| 1. One frame | Approved (combined look) | ABPN is Apache 2.0, no login, runs locally. Three looks built: simple, ABPN, combined (recommended). Spot removal is face only, so neck moles stay; a pinkish mole on the face could still be mistaken for a pimple |
| 2. One second | Approved | Tested on 4.4-5.4s plus two half-second sections. Tracking cuts correction flicker from about 0.30% to 0.10% per frame; sliding stays within 1.3 px at 4K. Speed about 2.4 frames per second before saving. Scene-cut reset and no-face frames tested |
| 3. Full sample | Approved | 549 frames in 114 s (4.8 per second), 3.5 GB peak memory. Frame times and both audio tracks identical to the original. HLG HDR kept; Dolby Vision data and GPS location are not carried over. No-face frames skipped with fades, tested on a made-up clip where the face slides out of view |
| 3b. Teeth | Approved | 523 frames in 116 s. 34 frames with no visible face skipped. Frame times match the original |
| 4. Command | Approved | `touchme` command and `install.sh`. Clean install tested in a throwaway home folder. Tested HDR, standard color, landscape and rotated clips, bad files, no face, and cancelling. |
