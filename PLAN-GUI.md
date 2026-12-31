# touch-me 0.2.0: interface plan

**Status:** Released as 0.2.0. Not yet tried on videos longer than 5 minutes. Version 0.3.0 later added the Light, Color and Subject pop sliders, whole-frame previews and retouching for every face, which changed the speeds below. Version 0.4.0 added the Captions tab.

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

| Slider | Engine control | Value at 50 (0.1.1) | Natural |
|---|---|---|---|
| Redness | `correct(redness=)` | 0.55 | 25 |
| Blemishes | `correct(spots=)` | 0.8 | 42 |
| Skin evening | `Abpn.gain(strength=)` | 0.6 | 37 |
| Teeth whitening | `clean_teeth(whiten=)` | 0.42 | 50 |
| Stain evening | `clean_teeth(even=)` | 0.7 | 50 |

Each slider runs 0 to 100. 0 is off and 50 is the look of 0.1.1. The top end was tuned on real footage so it stays believable.

**Profiles:** "Natural" is built in and can't be changed. Its skin settings are gentler than 0.1.1, chosen by the user on real footage. Users can save, update and delete their own, and choose which one new sessions start with.

**Queue:** videos run one after another, because one already uses most of the Mac's power. Settings lock and previews pause while the queue runs. One failed video doesn't stop the rest.

## Steps

### 1. Clickable design
- [x] The full interface with illustrated videos and pretend processing
- [x] Output folder button, added after review
- [x] **Pause: user reviews and approves the design**

### 2. Engine settings
- [x] One settings object passed through the engine in place of the fixed values
- [x] Check that every slider at 50 gives the same result as 0.1.1 (identical frames on an illustrated face)
- [x] Tune the top end of each slider on real footage
- [x] Profiles saved in `~/Library/Application Support/touch-me`
- [x] `touchme video.mov --profile NAME`; without it, the default profile is used

### 3. Real videos and single-frame previews
- [x] `touchme` starts the local server and opens the page
- [x] Add videos through the normal Mac file picker (a browser hides where a dropped file lives)
- [x] Output folder through the normal Mac folder picker
- [x] Timeline and exact-frame stills made by Python, so both sides have matching color, including HDR
- [x] Single-frame preview that reads nearby frames first, so it matches the finished video
- [x] Reuse the face analysis when a slider moves
- [x] Show HDR the way macOS does. The first version used the brightened analysis picture and looked washed out
- [x] **Pause: user tries it on real footage**

### 4. Moving previews and the queue
- [x] Play the original live, and the original next to the saved video once it is done
- [x] Preview 2 seconds
- [x] Retouch the queue with progress, time left and stop
- [x] Handle no face found, missing files, unsupported HDR, a full disk and a closed browser tab
- [x] **Pause: user retouches a real batch**

### 5. Release 0.2.0
- [x] Test Safari and Chrome, and a clean install from the zip
- [x] Say in the release notes that the default skin look is gentler than 0.1.1
- [x] README: how to use the interface step by step, with screenshots of adding videos, previewing, adjusting settings and running the queue. Screenshots use an illustrated or licensed face, never the user's footage
- [x] Let the README screenshots past `.gitignore`, which blocks all images
- [x] Update the version number and the README's command list
- [x] Publish 0.2.0

## Measured on the M5 (4K, 30 fps)

- Opening a 31-second clip: about 1.5 seconds.
- First preview of a frame: about 2 seconds. After a slider change: about 0.4 seconds.
- Previews differ from the finished video by about 1 color step (Lab), and by about 2 where the light changes suddenly, because motion smoothing isn't included.
- Playback starts in under a second. "Preview 2 seconds" takes about 20 seconds.
- Still to measure: opening long 4K videos, and memory use.

## Fixed along the way, for the release notes

- Some trimmed videos could not be saved.
- Small, very red spots could stay pink at high strength.

## Not in 0.2.0

Settings that change partway through a video, more than one face, trimming or other editing, and a standalone app.
