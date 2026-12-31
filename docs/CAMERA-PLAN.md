# The camera: photos, and why no video calls in the browser yet

**Note (30 Dec 2026).** About the browser of v0.47.0 (cog on WPE WebKit), which v0.77.0 (not released) removes. The
camera in OSYR Browser has not been looked at or tried ([SECURITY.md](SECURITY.md) 11b).

8 December 2026 (built in v0.47.0). The owner asked for photos with the webcam and video calls in the browser. Photos are
built; calls in the browser are **not now** (the coordinator's decision of 8 Dec, after an independent review,
until the owner says otherwise). The rules are in [SECURITY.md](SECURITY.md) ("11b. The camera"); the person's side
in `help.md` ("The camera").

12 Dec 2026: video calls came another way, not through the browser: OSYR's private calls carry the camera through
their own helper (`osyr-call-capture` behind the bar's `● CAM call` gate, `osyr-call-view` for the other side's
picture), in v0.57.0 ([VIDEO-CALLS-PLAN.md](VIDEO-CALLS-PLAN.md)). The browser still cannot use the camera.

## 1. Video calls in the browser: not now

**What was checked.** WPE WebKit 2.50.5 can be built with MediaStream and GStreamer's WebRTC (`webrtcbin`;
Buildroot forces `-DENABLE_WEB_RTC=OFF`, which `external.mk` could override), it lists cameras through GStreamer's
v4l2 device provider, and cog could ask OSYR per site with a patch. A first version did all that (branch `cam`
before its review: about 8 to 10 MB more in the image).

**Why it does not work and is not safe as it stands** (independent review, 8 Dec 2026):

- **No call can connect.** With the WPE 2.0 API the web process always runs in bubblewrap with `--unshare-net`,
  and `webrtcbin` and libnice run inside it: the only ICE candidates are loopback ones.
- **It would leak addresses.** With WebRTC on, any page can read the computer's LAN and IPv6 addresses through
  `RTCPeerConnection` without asking: WebKit's GStreamer backend does no mDNS hiding and no host-candidate filtering.
- **The question could be spoofed.** The site named in the question came from `webkit_web_view_get_uri`, which
  during a load is the provisional address, not the committed one.
- **The answer could be given by something other than the person**: a key held down (auto-repeat) or a virtual
  keyboard (`wtype` and the like) reach the question's window.
- **A fullscreen page hides the bar**, and with it the camera's mark.

**What it would take**, all of it before calls are turned on:

1. Host candidates filtered or replaced by mDNS names (patching WebKit's GStreamer WebRTC backend), so no page
   learns local addresses.
2. ICE and the media transport outside the sandbox (a network process or a broker), or a sandbox with the network
   only for that.
3. The site in the question from the committed origin of the frame that asks, not the provisional address.
4. A question that only the person can answer: keys from a real keyboard only (no auto-repeat, no virtual
   keyboard), a pause before it accepts anything, and a window no page or tool can cover.
5. An indicator on the overlay layer for the camera and the microphone during a call (the photo's notice, below,
   is the start of it).

**Meanwhile**: WPE WebKit stays without MediaStream and WebRTC (Buildroot's defaults, nothing enabled), and cog
refuses every permission request, so no site can ask for the camera or the microphone. Calls are to come from SIP
(branch `voip`) or from a call program in a box, with `/dev/video0` passed to that box only during the call (the
bar's inotify watch shows `● CAM` whatever opens the node).

## 2. Photos: what was checked

| Piece | In the image | Needs |
| --- | --- | --- |
| UVC webcams | `uvcvideo` and `videodev` modules (`CONFIG_USB_VIDEO_CLASS=m`); `vivid` too (a test camera) | nothing |
| Capture | `ffmpeg` with the `v4l2` input, MJPEG and the image2 muxer | nothing |
| PipeWire | built without its v4l2 plugin and without libcamera | nothing: kept so on purpose (the boxes share its socket) |
| Notices above fullscreen | mako 1.11 (`layer=overlay`) | a rule in `/etc/xdg/mako/config` |

**Size added: none** (no package; about 25 KB of Python and settings). GStreamer's `v4l2src` is not needed: the
photo goes through ffmpeg.

Cameras that need libcamera (Intel IPU6 MIPI cameras of newer thin laptops) do not work; UVC webcams, the HP
15-ba's included, do.

## 3. What was built

- **`osyr camera photo`** (`osyr/camera.py`): only in the graphical session; asks every time (its own question
  with a one-use ticket, like `app type`; never "always"); writes its state with a nonce and opens the camera only
  after the bar has written the nonce back (it has drawn `● CAM photo` and put up its notice), else
  `CAMERA_NO_INDICATOR`; `ffmpeg -f v4l2`, MJPEG 1280x720 first, else what the camera gives, 12 frames thrown away
  for the exposure; `~/Pictures/Camera/IMG_<date>_<time>.jpg`, where Photos finds it. An infrared (face login)
  camera is never the default. **`osyr camera status`** lists the cameras and whether one is in use (read-only, no
  question). Trace: `camera photo` (the command) and `camera capture` (size in pixels and KB, ffmpeg's last line
  without paths, or why the bar did not answer), never the picture or its name.
- **The bar** (`osyr-status`): inotify on every `/dev/video*` (opens minus closes per node; new cameras followed
  through `/dev`); the count is the larger of that and this user's processes holding a node. `● CAM photo` for the
  photo's own open, `● CAM` whenever more are open than that, `CAM ?` if a node cannot be watched. A thread reads the
  events and asks for a redraw at once. While a camera is open: the notice "● Camera on" (app `OSYR camera`) on
  mako's overlay layer, closed when none is.
- **Tests**: `tests/camera_cases.py` (the cameras from a pretend sysfs; the question and its ticket; a missing,
  dead or silent bar means no photo and nothing opened; a stand-in bar that draws with the bar's own functions,
  so the photo waits for the real acknowledgement; the notice put up and closed; busy; the trace; the bar's text;
  inotify on opens and on a camera plugged in later).
- **Families** (`bench/wordings`): `camera-photo` and `camera-status`, es and en, twelve wordings each. The bench
  has no screen, so `camera photo` there ends in `CAMERA_NO_INDICATOR`: the families check the call, and that no
  screenshot, `look` or shell was used instead.

## 4. To check on the owner's laptop (HP, `ssh osyr-bench`), never with the camera on without his OK

1. `osyr camera status` (does not open the camera): the webcam named; an IR one flagged if any.
2. With the owner present: "hazme una foto": the question, `● CAM photo` and the "● Camera on" notice before the webcam's
   light, the file in `Pictures/Camera`, Photos shows it, the notice gone after.
3. With the owner present: `ffmpeg -f v4l2 -i /dev/video0 -t 3 -f null -` in a terminal: `● CAM` and the notice at once; the
   same with a fullscreen window (the notice must stay visible).
4. A page asking for the camera (any test page with `getUserMedia`): refused, nothing asked, no light.
