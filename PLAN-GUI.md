# touch-me 0.2.0: interface plan

**Status:** Step 1, design approved; step 2 is built except for tuning the slider maximums on real footage. Work happens on the `gui` branch; `main` stays as released.

## Goal

Type `touchme` with no video and an interface opens in the browser. Add videos, preview single frames, adjust the look, then retouch the whole queue. `touchme video.mov` keeps working as it does today.

## Decisions

- **A local page in the browser**, not an app. An app window can come later and reuse the same page.
- **Plain HTML, CSS and JavaScript** served by Python. No framework, no build step, no new downloads.
- **Everything stays on the Mac.** The page is only reachable from this computer, and other websites can't control it.
- **Originals are never changed.** Results are saved next to them, or in an output folder the user picks. The choice is remembered.

## How it works for the user

**Layout:** queue on the left, original and retouched previews in the middle, timeline below them, settings on the right.

**Preview:** nothing is retouched until asked. "Preview this frame" does one frame. "Preview 2 seconds" shows motion, because a still can't show flicker. Previewed frames are marked on the timeline and follow slider changes.

**Settings:** every video uses the shared settings unless it is switched to its own. A video's own settings can be applied to all. Settings cover the whole video.

| Slider | Engine control | Today's value |
|---|---|---|
| Redness | `correct(redness=)` | 0.55 |
| Blemishes | `correct(spots=)` | 0.8 |
| Skin evening | `Abpn.gain(strength=)` | 0.6 |
| Teeth whitening | `clean_teeth(whiten=)` | 0.42 |
| Stain evening | `clean_teeth(even=)` | 0.7 |

Each slider runs 0 to 100. 0 is off and 50 is today's look. The top end gets tuned on real footage so it stays believable.

**Profiles:** "Natural" is built in, holds today's look and can't be changed. Users can save, update and delete their own, and choose which one new sessions start with.

**Queue:** videos run one after another, because one already uses most of the Mac's power. Settings lock and previews pause while the queue runs. One failed video doesn't stop the rest.

## Steps

### 1. Clickable design
- [x] The full interface with illustrated videos and pretend processing
- [x] Output folder button, added after review
- [x] **Pause: user reviews and approves the design**

### 2. Engine settings
- [x] One settings object passed through the engine in place of the fixed values
- [x] Check that Natural gives exactly the same result as 0.1.1 (identical frames on an illustrated face)
- [ ] Tune the top end of each slider on real footage (provisional values are in `settings.py`)
- [x] Profiles saved in `~/Library/Application Support/touch-me`
- [x] `touchme video.mov --profile NAME`; without it, the default profile is used

### 3. Real videos and single-frame previews
- [ ] `touchme` starts the local server and opens the page
- [ ] Add videos through the normal Mac file picker (a browser hides where a dropped file lives)
- [ ] Output folder through the normal Mac folder picker
- [ ] Timeline and exact-frame stills made by Python, so both sides have matching color, including HDR
- [ ] Single-frame preview that reads nearby frames first, so it matches the finished video
- [ ] Reuse the face analysis when a slider moves
- [ ] **Pause: user tries it on real footage**

### 4. Moving previews and the queue
- [ ] Preview 2 seconds
- [ ] Retouch the queue with progress, time left and stop
- [ ] Handle no face found, missing files, unsupported HDR, a full disk and a closed browser tab
- [ ] **Pause: user retouches a real batch**

### 5. Release 0.2.0
- [ ] Test Safari and Chrome, and a clean install from the zip
- [ ] README: how to use the interface step by step, with screenshots of adding videos, previewing, adjusting settings and running the queue. Screenshots use an illustrated or licensed face, never the user's footage
- [ ] Let the README screenshots past `.gitignore`, which blocks all images
- [ ] Update the version number and the README's command list
- [ ] Publish 0.2.0

## To check early

- How quickly a slider change shows up on a 4K frame. If it's slow, update when the slider is released.
- How long opening a long 4K video takes, including timeline thumbnails.
- Memory use on an 8 GB Mac. We can only measure usage here, not test one.

## Not in 0.2.0

Settings that change partway through a video, more than one face, trimming or other editing, and a standalone app.
