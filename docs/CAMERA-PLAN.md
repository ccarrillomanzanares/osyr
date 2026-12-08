# The camera: photos and video calls

8 December 2026, branch `cam` (Falken: branch `cam`). Carlos: photos with the webcam, and video calls in the
browser. This is what was checked, what was built and what is still to be seen on a real laptop. The rules are in
[SECURITY.md](SECURITY.md) ("11b. The camera"); the person's side in `help.md` ("The camera", "Video calls").

## 1. Is it possible in this Buildroot?

Checked against the tree that builds v0.46.0 (Buildroot of 22 Oct 2026, its sources in `build/output/build`).

| Piece | Today | What it needs |
| --- | --- | --- |
| Kernel: UVC webcams | `uvcvideo` and `videodev` are already modules of the image (`CONFIG_USB_VIDEO_CLASS=m`); `vivid` too (a test camera) | nothing |
| Capture for a photo | `ffmpeg` is in the image with `v4l2` input, MJPEG and the image2 muxer | nothing |
| PipeWire and the camera | built without its v4l2 plugin and without libcamera | nothing: kept that way on purpose (the boxes share PipeWire's socket; without it they cannot reach the camera) |
| getUserMedia in WPE WebKit 2.50.5 | `BR2_PACKAGE_WPEWEBKIT_MEDIA_STREAM` exists, off | turn it on |
| WebRTC in WPE WebKit | Buildroot forces `-DENABLE_WEB_RTC=OFF` | turn it on from `external.mk` (cmake keeps the last `-D`); GStreamer's `webrtcbin` (`USE_GSTREAMER_WEBRTC`, WebKit's default), OpenSSL 3 (already in the image) |
| GStreamer for calls | vpx, pulse, libav present | v4l2 (good), jpeg, rtp, rtpmanager, videofilter (`autovideoflip`, which WebKit's encoder asks for), opus (base), webrtc with dtls, srtp, sctp and libnice (bad) |
| Camera list in WebKit | on WPE, WebKit's PipeWire camera path returns nothing (`#if PLATFORM(WPE)`); the list then comes from GStreamer's device monitor (`Video/Source`), which v4l2's provider fills | the v4l2 plugin |
| Asking the person | cog answers every permission with one fixed answer (`--set-permissions=all|none`) | a cog patch: `--media-permission-helper` (ask OSYR) and `--capture-state-file` (tell the bar) |

**The answer: photos, yes, with what is already in the image. Video calls, yes in principle**, with WPE WebKit's
own GStreamer WebRTC and one more cog patch. What is not known until it runs on the laptop:

- **Jitsi Meet** (meet.jit.si) uses VP8 and Opus, both built here, and supports Safari's engine. Starting a room
  on meet.jit.si needs a sign-in (Google, GitHub) since 2023; joining a room someone made does not. Most likely to
  work; first thing to try.
- **Google Meet** supports Safari; whether it accepts cog's user agent, and which codec it picks (VP8 or H.264: no
  H.264 *encoder* is built, decoding is gst-libav's), is not known. Sign-in to Google works in the plain cog window
  (BROWSER-PLAN, 7 Dec). Second thing to try.
- **Not possible:** sharing the screen (WPE has no window picker; always refused), bandwidth estimation
  (`rtpgccbwe` is in gst-plugins-rs, Rust, not in Buildroot: WebKit says so once and goes on), echo cancellation in
  the browser (WebKit only reports it; the person uses headphones, or later OSYR's PipeWire canceller as the
  default source during a call), cameras behind Intel IPU6 (MIPI, newer thin laptops: need libcamera and firmware;
  UVC webcams, the HP 15-ba's included, are fine).
- **Load:** VP8 encoding at 640x480 plus decoding the others, in software, on an old laptop's CPU, next to the
  local model. Expect it to be heavy; the model can be stopped during a call.

If WebRTC turns out not to work on the laptop, the plain alternative is a call program in the box (for example
`osyr box install` of a desktop Jitsi or a browser such as Chromium from Debian) with `/dev/video0` passed to that
box only during the call; that loses OSYR's per-site question and needs its own indicator rule (the bar's inotify
watch would still show ● CAM, since it watches the device node itself).

## 2. The size added

Measured from Ubuntu's builds of the same GStreamer and library versions (x86_64, stripped), since the image is not
built here:

| Part | MB (unpacked) |
| --- | --- |
| gst-plugins-good: v4l2 0.37, rtp 0.68, rtpmanager 0.53, jpeg 0.06, videofilter ~0.1 | 1.7 |
| gst-plugins-bad: webrtc 0.26 (+ its libraries 0.16), dtls 0.11, srtp 0.07, sctp 0.44 | 1.0 |
| libnice + its GStreamer plugin, libsrtp2, libgudev | 0.5 |
| Opus (libopus, Buildroot's own build, and its plugin) | ~0.5 |
| WPE WebKit with MediaStream and WebRTC (today 119 MB) | ~4 to 6 (estimate) |
| **Total** | **about 8 to 10 MB; about 3 MB in the xz download** |

The photo side adds nothing. The real number comes from the first build (`du` of the target before and after).

## 3. What was built

- **`osyr camera photo`** (`osyr/camera.py`): only in the graphical session with the bar running; asks every time
  (its own question with a one-use ticket, like `app type`; never "always"); writes its state and waits for the bar
  to show `● CAM photo` before opening the camera; `ffmpeg -f v4l2`, MJPEG 1280x720 first, else what the camera
  gives, 12 frames thrown away for the exposure; the photo in `~/Pictures/Camera/IMG_<date>_<time>.jpg`, where
  Photos finds it. An infrared (face login) camera is never the default. `osyr camera status` lists the cameras and
  says whether one is in use (read-only, no question). Trace: `camera photo` (the command) and `camera capture`
  (size in pixels and KB, or ffmpeg's last line without paths), never the picture or its name.
- **The bar** (`osyr-status`): `● CAM` from inotify on every `/dev/video*` (opens minus closes per node; new
  cameras followed through `/dev`), plus this user's processes holding one (`/proc`), plus what each user says:
  `● CAM photo`, `● CAM+MIC <site>`, `○ CAM <site> paused`; `CAM ?` if a node cannot be watched. A thread reads
  the events and asks for a redraw at once (SIGUSR1).
- **The browser** (cog patch `0002`, `package/falken-browser-ext/cog/`, checked to apply and to compile against the
  image's WPE headers): `--media-permission-helper=PATH` runs `PATH WHAT URI` without blocking for each camera or
  microphone request and allows only on exit 0; screen sharing refused; `--capture-state-file` writes
  `{pid, site, camera, microphone}` while either is used. Falken's `apps/browser` (branch `cam`) passes them, with
  `--enable-media-stream --enable-webrtc`, only when the helper exists; adds `browser.permissions` (read) and
  `browser.revoke` (modify, undoable by ticket; ends a call on that site by closing its tab).
- **The question** (`osyr-browser-media`, `osyr/browsermedia.py`): saved answers per origin in the profile's
  `media.json`; otherwise a floating window of its own (`falken-ask`, sway rule) with the site, `y` / `a` / `n` /
  `v`, deaf for its first 0.8 s, a no after a minute; https only (and http on this computer); never without the bar.
- **The image**: `configs/osyr_x86_64_defconfig` (the packages above), `external.mk` (WebRTC on, the order of its
  dependencies). cog must be rebuilt (`make cog-dirclean`) and so must wpewebkit (`make wpewebkit-dirclean`).
- **Tests**: `tests/camera_cases.py` (51 cases: the cameras from a pretend sysfs, the question and its ticket, the
  bar during a photo, busy, the trace, the bar's text for the browser, the helper's answers and the saved ones,
  inotify on opens and on a camera plugged in later); Falken's `tests/test_browser.py` (the cog options, permissions,
  revoke and its undo, a call ended).
- **Families** (`bench/wordings`): `camera-photo`, `camera-status`, `browser-camera-sites`, `browser-camera-revoke`,
  es and en, twelve wordings each.

## 4. To check on Carlos's laptop (HP, `ssh osyr-bench`), never with the camera on without his OK

1. After building: `du -sh` of the target before and after; `gst-inspect-1.0 webrtcbin v4l2src vp8enc opusenc
   nicesrc dtlssrtpenc` all found.
2. `osyr camera status` (does not open the camera): the HP's webcam named, an IR one flagged if any.
3. With Carlos there: "take a photo" in the chat: the question, `● CAM photo` in the bar before the webcam's light,
   the file in `Pictures/Camera`, Photos shows it.
4. The bar with another program: `ffmpeg -f v4l2 -i /dev/video0 -t 3 -f null -` in a terminal must show `● CAM`.
5. With Carlos: meet.jit.si, a room made by someone else: the `falken-ask` window, `y`, the picture both ways,
   `● CAM+MIC meet.jit.si`, the CPU use (`CPU` in the bar), the sound with and without headphones.
6. Google Meet the same, signed in.
7. "which sites can use my camera?", "stop letting meet.jit.si use the camera" during the call (the tab closes).

## 5. Open

- The browser's microphone use is shown in the bar from WebKit's own state; any other program using the microphone
  (a box's program through PipeWire) is not shown. A mark for every capture stream from PipeWire would cover it.
- An echo-cancelled source as the default during a call (PipeWire's canceller is already used by conversation mode).
- `osyr web` (the old WebDriver browser) gets no camera: it will be retired.
