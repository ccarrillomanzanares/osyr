# Private video calls and screen sharing — plan (11 Dec 2026)

Status (12 Dec 2026): **built and merged for v0.57.0 (released 13 Dec 2026); the page, the forwarder's video, the
Permissions-Policy and the relay's higher caps (2 Mbit/s a connection, 100 Mbit/s in all) are live on call.ccmai.org
since 11 Dec 2026; the reconnect of CALLS-PLAN 5.8 is built too; the laptop test with a real camera is pending.**
First status: **built on branch `videocalls` (11 Dec 2026), not yet released or deployed; needs the laptop test.** What
exists: the frame format (V1, JS/Python/C++ with shared vectors), the page 1:1 (V2/V3) and in groups on the forwarder
(V6), the forwarder's video (V5), the helper's 1:1 video (V4), `osyr-call-capture` and `osyr-call-view` (V7), the
OSYR Python side (V8/V9: `osyr call camera|share|video`, the call window's `c`/`w` keys, `media.py`, the bar's
`● CAM call` gate and `● SHARE`, look/screenshot refusal). V0's question is answered: Chromium accepts the synthetic
VP8 prefix (the page tests pass colours both ways). Not built: OSYR group video in the helper (`sender_key` track keys,
`subscribe`): an OSYR member of a group stays voice-only and sees no tiles. Each section below says "as built" where
it differs from the plan. The owner approved video and screen sharing in OSYR's private calls, 1:1 and
groups, on 11 Dec 2026. It builds on [CALLS-PLAN.md](CALLS-PLAN.md) (1:1, the helper `osyr-call-rtc`) and
[GROUP-CALLS-PLAN.md](GROUP-CALLS-PLAN.md) (sender keys, the forwarder `osyr-sfu`), and on the camera rules of
[CAMERA-PLAN.md](CAMERA-PLAN.md) and SECURITY.md 11b. Reconnect-on-network-change (branch `reconnect`, in progress
while this was written) is assumed: a reconnected connection asks for a key frame (section 8.3). Choices marked
**rec.** are what the pieces assume until the owner decides (section 13).

## 1. Goals and non-goals

- In a private call (1:1 or group), anyone may turn on **their camera** or **share one window or the screen**,
  at any time, and turn it off again. Browser guests (any recent browser, phone or desktop) and OSYR (laptop; the
  Android app gets the page) alike.
- Video frames are sealed **end to end** with the same keys and SFrame-like layout as voice (AES-256-GCM, keys
  from X-Wing; group: per-sender keys of the epoch). Call server, relay and forwarder never see a picture.
- **Never automatic.** Every call starts with every camera off and nothing shared. A camera goes on, or a share
  starts, only after the person's own explicit yes at that moment; the assistant cannot do either by itself
  (section 7). While anything is sent, it is visibly on, on every screen involved.
- Works on the VPS as it is: the forwarder of G6/G7 carries group video; the relay carries 1:1 video that cannot go
  direct. Bounded by the VPS's upload and CPU (section 3).

Non-goals for now: recording video (meeting notes stay audio-only), background blur or effects, remote control of
a shared screen, more than one screen share at once in a group, video in groups above 8 (voice keeps its 25),
H.264 (licence and patents, decision of 8 Dec 2026: no x264/openh264 in the image), hardware encoders.

## 2. What the server, relay and forwarder see

| Who | Sees (new with video) | Does not see |
|---|---|---|
| Call server (call.ccmai.org) | nothing new: signalling is sealed (SDPs inside the pair channels) | pictures, keys, which window is shared, whether a camera is on (the m-lines travel sealed) |
| Relay (coturn) | for a relayed 1:1: packet sizes and times of the video stream, so **when** a camera is on and roughly how much moves | pictures, keys |
| Forwarder (`osyr-sfu`) | which slot sends video, on which track (camera or screen), packet and frame sizes and times, key frame or not (section 5.4), resolution only if the clear prefix carries it (it will not: 5.4) | pictures, keys, window titles, names |
| Other members | the pictures, of course; that someone's camera is on | — |
| Network in between | as relay | as relay |

**Traffic analysis is the honest limit.** Voice is hidden by constant bitrate and fixed-size frames. Video cannot be
made constant at a sane cost: a still face and a waving hand, or a static slide and a scrolling page, give
different frame sizes. The plan narrows it (fixed frame rate, frame sizes rounded to buckets, encoder in CBR mode,
section 5.3) but a forwarder or relay can still tell "camera on", "much movement now" and "the shared screen
changed". It cannot learn what is shown. Written as an accepted limit in SECURITY.md when built.

## 3. Bandwidth and cost

### 3.1 Per stream, by codec (rules of thumb for a talking head, not measured here; V0 measures VP8 and VP9)

| Resolution, fps | VP8 | VP9 | AV1 |
|---|---|---|---|
| 320x180, 15 | ~120 kbit/s | ~85 | ~70 |
| **640x360, 15 (rec. camera default)** | **~300** | ~200 | ~170 |
| 640x360, 30 | ~450 | ~300 | ~250 |
| 960x540, 30 | ~800 | ~550 | ~450 |
| 1280x720, 30 | ~1500 | ~1000 | ~800 |
| screen 1920x1080, 5 fps (text, slides) | 300-800 (peaks on scroll) | 150-500 | 120-400 |

On the wire add ~5 % (RTP 12 + SRTP 10 + UDP 8 + IPv4 20 bytes per ~1100-byte packet, VP8 descriptor 4-6, SFrame
header and tag ~26 per frame) and ~6 % average for the size buckets: a 300 kbit/s camera is **~335 kbit/s**.

**Codec (rec. VP8 first).** VP8 is encoded and decoded by every browser (Safari included), and libvpx 1.16 (VP8 and
VP9) is already in the image (for `wf-recorder`; ffmpeg 6.1.5 is built `--enable-libvpx`). VP9 saves ~30 % and is
better for text, at ~1.5-2x the encoding CPU; it is a later option for screen sharing. AV1 is not in the image
(ffmpeg built without dav1d/libaom), costs 2-4x VP8's CPU in software and not every browser encodes it: not now.
CPU on the laptop (VP8 realtime, 360p15 encode, plus decoding up to 7 tiles) is estimated at 10-25 % of one core;
V0 measures it on the test laptop next to the local model.

### 3.2 1:1

Direct calls do not touch the VPS. A relayed call crosses it four times: ~1.3 Mbit/s each way for two cameras
(~600 MB per hour). **coturn's caps block video today**: `max-bps=64000` (bytes/s per allocation, ~512 kbit/s) and
`bps-capacity=2000000` (~16 Mbit/s for the server, about 12 relayed video calls). Raising them is decision V-D7.

### 3.3 Groups through the forwarder

The forwarder sends every sender's stream to every other member: out = N x (N-1) x stream.

| Members | Each member up / down (cameras, 335 kbit/s) | Forwarder out per call | + one screen share (600 kbit/s) |
|---|---|---|---|
| 2 | 0.34 / 0.34 Mbit/s | 0.7 Mbit/s | +0.6 |
| 4 | 0.34 / 1.0 | 4.0 | +1.8 |
| 6 | 0.34 / 1.7 | 10.1 | +3.0 |
| 8 | 0.34 / 2.3 | 18.8 | +4.2 |

An 8-person call with every camera on is ~19 Mbit/s out of the VPS, ~8.5 GB per hour. Phones on mobile data
download 2.3 Mbit/s for 7 tiles: fine on 4G, too much at a cell edge (section 6, simulcast).

**Forwarder CPU, from the measured numbers (GROUP-CALLS-PLAN 7.6).** Voice only, one group of 8 cost 0.26-0.43 of
a core for ~2800 packets/s out (~50-80 µs per packet and leg, mostly one `sendto` each). A 335 kbit/s camera is
~36 packets/s, so a video call of 8 sends ~4800 packets/s: **~0.45-0.75 of a core per 8-person video call**. The
unit's cap of 4 cores (`CPUQuota=400%`) then carries ~5-8 such calls at once (~25 voice-only). Batching sends
(`sendmmsg`, UDP GSO) is the fix if it ever matters (estimated 3-5x; to measure in V5).

**The VPS's upload** has not been measured (Contabo advertises a shared port of several hundred Mbit/s up to
1 Gbit/s; the monthly traffic figure is in the panel, never read by the agents). V5 measures it with `iperf3` to the
test laptop. Rec.: the forwarder gets a global video cap (`--video-out-mbps 200`) and refuses new video tracks
("busy, video later") above it; voice is never refused for video's sake.

## 4. Topology

Unchanged: 1:1 is peer to peer (relay when needed), groups always go through the forwarder (decision of 11 Dec
2026). A mesh fallback (call server without forwarder) gets **no video** in groups: 3 cameras in a mesh are already
~1 Mbit/s up per phone, and the relayed mesh does not connect on ccmai.org anyway (GROUP-CALLS-PLAN 7.6).

## 5. End-to-end encryption of video frames

### 5.1 Keys: one more derivation, no new key exchange

Tracks: `t = 0` audio (today, unchanged bytes), `t = 1` camera, `t = 2` screen.

- **1:1**: `k_dir_t = HKDF(k_dir, "osyr-call track key v1" || u8(t), 32)`, `salt_dir_t = HKDF(k_dir, "osyr-call track
  salt v1" || u8(t), 12)` for `t > 0`; `k_ab`/`k_ba` themselves stay the audio keys. KID = `t * 2^32 + step`
  (step = ctr / 2^20 as today). An old peer never sees a video m-line, so nothing it reads changes.
- **Group**: from the same sender key `K_i,E` of the epoch: `base_t = HKDF(K, "osyr-group track key v1" || u8(t) ||
  u16(slot) || u16(E), 32)`, salt likewise, ratchet as audio. **KID = t * 2^48 + slot * 2^32 + E * 2^16 + step**
  (below 2^50, exact in JS numbers; RFC 9605 allows 64 bits; the header grows by one byte for video). The receiver
  still picks the key from the KID alone, in the forwarder as in the mesh.
- Because every track key derives from the epoch's sender key, a join, a removal or a host change rotates video
  keys with the voice, and the group code covers them. No new control message.
- One counter per sender, track and epoch (separate keys, so no nonce shared between tracks). At 30 fps the 2^20
  ratchet step is ~9.7 hours; `ctr < 2^36` as today.

### 5.2 Frame layout

`clear prefix (0, 3 or 10 bytes, section 5.4) || SFrame header (KID, ctr) || AES-256-GCM(key_step, salt XOR ctr,
aad = prefix || header, u32(len) || frame || zeros)`. A 32-bit length (video frames exceed 64 KB; key frames of
a 1080p screen reach 100-300 KB). Frames above 4 MB are dropped and counted. Padding must be canonical (zeros, to
the bucket below), else the frame is dropped, as audio.

### 5.3 Padding to hide content (rec.: buckets, fixed frame rate, CBR)

| Option | Hides | Cost |
|---|---|---|
| **Buckets (rec.)**: plaintext padded up to the next size of `256 * 2^(i/6)` (12 % steps, multiples of 16) | exact frame sizes: only the size class leaks (~25 classes from 256 B to 300 KB) | ~6 % average, 12 % worst |
| No padding | nothing | 0 |
| Constant frame size | almost everything except key frames | 2-4x traffic (every frame padded to the largest), key frames still stand out |

Plus: the encoder in CBR mode (`rc_end_usage = VPX_CBR`, frame dropping off), a **fixed frame rate** (a still screen
still sends a frame at the set rate, a small one padded to at least the 2nd bucket; browsers skip frames of a still
screen, so the page sends a repeat frame from a canvas track where it can, V0 checks), key frames only every 10 s
and on request (a request comes from a receiver, so it says nothing about content).

### 5.4 Encoded transforms and the clear prefix

- **Page**: `RTCRtpScriptTransform` or `createEncodedStreams` on the video senders and receivers too, in the same
  worker (`transform-worker.js`, `group-worker.js`) with the same sealer per track. The P4 guard of CALLS-PLAN 4.3.1
  applies per video track: the camera track stays `enabled = false` (black frames, still sealed) until the worker
  has sealed 5 video frames and opened one; a video track whose frames do not pass the transform within 3 s turns
  video off with "video cannot be private in this browser" and **the voice call goes on** (fail closed for the
  track, not the call). WebKitGTK's stub (4.3.1 item 2) is caught by this guard.
- **Why a clear prefix**: a browser's VP8 depacketizer reads the start of the frame (the 3-byte frame tag; on key
  frames 10 bytes with the start code and size) **before** the receive transform, to find key frames. Encrypted
  bytes there break playback in Chrome (what Jitsi and others hit; they leave 10 / 3 bytes clear). The real tag
  also carries `first_part_size` (19 bits, a content-dependent size) and the size of the picture.
- **Rec.: a synthetic prefix.** The sender writes a made-up tag: key frame or not, version 0, show_frame 1,
  `first_part_size` 0, and on key frames a fixed size (the call's nominal size, not the real one); the real frame,
  tag included, is inside the ciphertext, and the receiving worker gives the decoder the real bytes. The prefix
  leaks only "key frame or not", which every forwarder needs anyway. V0 checks that Chrome and Firefox accept it
  (fallback: the real 3/10 bytes clear, which leaks partition size and resolution: decision V-D4). VP9, later,
  probably needs no prefix (its key-frame bit is in the payload descriptor the packetizer writes); V0 checks.
- Codec-agnostic packetization (the IETF SFrame RTP payload draft) would remove the prefix; not in shipping
  browsers that V0 can rely on. Re-check yearly.

### 5.5 What the forwarder needs, without decrypting

Key frame or not: from the synthetic prefix (the VP8 descriptor's `S` bit and the frame tag's bit 0). Track kind:
from the m-line position (and the KID, which it does not need to read). Layer (only with simulcast, section 6):
from the RID of the stream. Nothing else.

## 6. Simulcast or not (rec.: not in the first version)

| | One layer per sender (rec. first) | Simulcast, 2 layers (180p + 360p) |
|---|---|---|
| Sender up | 335 kbit/s | ~460 kbit/s, 2 encoders (more laptop CPU) |
| A weak receiver | the sender lowers its rate for **everyone** to the worst leg (forwarder sends the lowest estimate back as REMB) | gets the low layer, others the high one |
| Forwarder | forward, NACK, key-frame requests | + layer choice per receiver: switch only at a key frame of the new layer (bit in the clear prefix), request one with PLI, rewrite sequence numbers |
| Header extensions | `transport-cc` only (below) | + `mid`/`rid` on video (a stream id, no content) |

With up to 8 people at 360p15, one layer is enough; a phone that cannot follow asks the forwarder to stop some
tiles (**receiver subscriptions**: the receiver says which slots' video it wants, at most 8 tiles; this is the
receiver's choice, never chosen by loudness, which stays hidden). Simulcast is milestone V12 if traces show weak
receivers dragging calls down.

**Header extensions for video**: the audio rule stays (none). Video legs may negotiate only
`transport-wide-cc` (packet sequence numbers for the browser's bandwidth estimate; per leg, terminated at the
forwarder, never forwarded: it rebuilds every header already) — decision V-D5. Never `audio-level`,
`abs-capture-time`, `video-orientation` (the sender rotates frames itself) or `dependency-descriptor`.

## 7. Consent, indicators and what the assistant may do

### 7.1 Rules (for every client)

1. **Every call starts with the camera off and nothing shared**, also a "video call", also an answered ring. A
   ring never turns a camera on; answering with video is a second yes.
2. **Camera on = the person's yes at that moment**, each time. No "always", no setting that turns it on by
   default, no remembered choice between calls.
3. **A share asks every time and the person picks what**: OSYR's own picker (a window list with titles, "whole
   screen", and **Cancel focused**), or the browser's own picker. The assistant cannot pre-select.
4. **Visibly on, all the time**: own camera preview tile always shown while the camera sends; OSYR's bar and an
   overlay notice above fullscreen windows (below); the other members see "Ana's camera is on" / "Ana is
   sharing" on their tiles.
5. **Off is always free**: anyone or anything (the assistant included) may turn a camera off or stop a share,
   without a question. Locking the screen, sleep, the shared window closing, or leaving the call stop it too.
6. Nothing is recorded, by OSYR or the forwarder. A remote member may of course film their own screen: the help
   says so.

### 7.2 OSYR indicators and gates

- **Camera**: as `osyr camera photo` (CAMERA-PLAN 3): the call writes its state with a nonce; the capture opens
  `/dev/video*` only after the bar has drawn `● CAM call` and mako's overlay notice "● Camera on: sent to the
  call", and written the nonce back; no answer = `CAMERA_NO_INDICATOR`, no camera. The inotify watch already shows
  `● CAM` for any other opener. **As built (13 Dec 2026):** the call's notice is short (6 s; it covered the video
  window and the check code for the whole call) and in the person's language, as are the bar's marks (`● CÁMARA
  llamada`, `● COMPARTIENDO`); the bar's mark is the lasting sign. A share alone no longer puts up the camera's
  notice.
- **Screen share**: the red band of screen recording (`osyr-recbar`, heartbeat) with "Sharing: <window title> /
  whole screen", plus an overlay notice; frames go out only while the band beats (6 s rule as meetings). mako goes
  to do-not-disturb during a whole-screen share (notifications are content). While a window with app id
  `osyr-secret`, the password vault or a terminal showing a password is visible, a **whole-screen share sends a
  black frame** ("paused: private window"); a window share refuses those windows outright.
  **As built (13 Dec 2026, after the first laptop test, where none of this showed and every whole-screen share
  arrived black):** the band is `osyr-recbar`'s, with "● Sharing the whole screen with the call" / "● Sharing one
  window with the call" in the person's language (never the window's title: the call's state file holds only
  `share_kind` screen|window and the share's band generation); the share starts only once `osyr-recbar` has drawn
  the band for that generation and written it back with a monotonic time (4 s, else `SHARE_NO_BAND`) and stops when
  that beat is missing for 6 s (`SHARE_NO_BAND`). While a call's camera is on or it shares, the band is in sway's
  **overlay** mode, above fullscreen windows (a docked band is hidden by one: checked under headless sway); it also
  says "your camera is on", the lasting sign the short camera notice no longer is. During a whole-screen share mako
  is in the `call-share` mode (others' notifications invisible, OSYR's overlay ones shown), set by `osyr-recbar`
  before it beats and removed when the share or its call process ends. Either share is black while `osyr passwords
  show` has a password in a terminal (`--private-markers`, fail closed); after any pause the capture session
  restarts so the picture comes back even when nothing on screen changed. The call's control window (`osyr-call`)
  is refused and never listed, like the video window, and does not black out a whole-screen share either. In a
  whole-screen share the band is part of the picture (it is
  a sway bar, a layer surface the output capture includes; it says only that the screen is shared, which the other
  side knows anyway); masking it was judged too fragile (its place depends on the look's bars and the output scale).
  A short overlay notice (6 s) says what is shared when it starts. A black-out for a private window is told, never
  silent: the capture's `{"ev":"private_window"}` reaches the session (media.py), which traces
  `SHARE_PAUSED_PRIVATE` / `SHARE_RESUMED`, shows a notice ("Screen share paused" / "resumed"), and the band and
  the call window say "Sharing paused: a private window is on screen, the call sees black". **The call's own video
  window (`osyr-call-video`) no longer blacks out a whole-screen share**: it shows only what the call's members
  already send (no new content for them); it stays out of window shares, the picker and the assistant's look. The
  video window closes once the other side sends nothing (both tracks stopped). The other side is not told of a
  pause (the page still says "is sharing"; it sees black).
- **The question** is OSYR's own window, answered only from a real keyboard (no auto-repeat, no virtual keyboard:
  CAMERA-PLAN 1 findings), with a pause before it accepts anything, on the overlay layer so no page or window
  covers it. In the call window, keys `c` (camera) and `w` (share a window; as built: not `s`, which is yes in Spanish and Portuguese) raise the same question; the person's own key
  in the call window counts as the yes, as for admit/remove (GROUP-CALLS-PLAN 7.5).
- **Browser guests**: the browser's own permission prompt and indicator, plus the page's own badge; `getDisplayMedia`
  needs a click anyway. The page's Permissions-Policy (CALLS-PLAN 7.3 item 4) gets `camera=(self)
  display-capture=(self)`; nothing else on ccmai.org gets them.

### 7.3 The assistant

| May | May not |
|---|---|
| start a call (existing questions) | turn a camera on or start a share without the person's fresh yes |
| ask for the camera: `osyr call camera on` returns `CONFIRM_REQUIRED`; a one-use token bound to the call's process and the operation; the question is shown to the person only | answer that question, type into it (`wtype` and virtual keyboards refused), or hold an "always" |
| open the share picker: `osyr call share` (the picker opens with Cancel focused; the result says only `shared window` / `shared screen` / `cancelled`) | choose the window, see window titles (they are content) or pass one as an argument |
| turn a camera off / stop a share: `osyr call camera off`, `osyr call share stop` (no question) | see any frame, own or others': no command returns pictures |
| report status in counts: camera on/off, sharing yes/no, number of video tiles | look at the screen while a call shows video or a share runs: `look`, `osyr ai look`, `osyr ui screenshot` refuse (the call's video window has app id `osyr-call-video`, treated as `osyr-secret`): other people's faces are not the person's to send to a remote model |
| | record video (no command exists), describe faces, or keep a picture |

Traces (`tools.log`): `call camera`, `call share` with codes only (`CAMERA_ON`, `CAMERA_OFF`, `SHARE_WINDOW`,
`SHARE_SCREEN`, `SHARE_CANCELLED`, `CAMERA_NO_INDICATOR`, `VIDEO_NOT_PRIVATE`, `VIDEO_BUSY`; since 13 Dec 2026
`SHARE_NO_BAND`, `SHARE_PAUSED_PRIVATE`, `SHARE_RESUMED`), never titles,
resolutions or names. Per the project rules, every new command and failure gets bench families (es, en; fr, ca, de,
it, pt measure-only): `call-camera-on`, `call-camera-off`, `call-share`, `call-share-stop`, `call-video-no-look`
(the call must not be followed by a look or screenshot).

## 8. Clients

### 8.1 Page (browser guests, Android WebView)

Video transceivers fixed at the start (one `sendonly` camera, one `sendonly` screen, inactive until used; receive
positions as in 8.4) so turning a camera on never renegotiates. VP8 only in `setCodecPreferences`, `cbr`, the
default 360p15 constraints; screen at 5 fps up to 1080p. Tiles, own preview, per-tile badges, "one share at a time"
(the forwarder refuses a second, the page says who is sharing). New `i18n.json` words in 7 languages. Pinned again
with `scripts/call-page-pin.py`.

### 8.2 The OSYR helper on Wayland (`osyr-call-rtc` and two small new processes)

WPE has no WebRTC (CALLS-PLAN 4.3.1), so video, like voice, goes through the helper. What it needs:

- **Camera: V4L2 directly, not PipeWire.** PipeWire is built without its v4l2 and libcamera plugins **on purpose**
  (the boxes share its socket: a camera in PipeWire is a camera for every box). The capture opens `/dev/video*`
  (the `osyr` user is in `video`), MJPEG or YUYV at 640x360/15 when offered, MJPEG decoded with libavcodec, scaled to
  I420 with libswscale (both in the image). The infrared camera is never picked. Cameras that need libcamera (IPU6)
  do not work, as for photos.
- **Screen: sway's own capture protocols, no portal.** sway 1.12 / wlroots 0.20 (read in `sway/server.c`) offer
  `ext-image-copy-capture-v1` with **output** sources and **toplevel (window)** sources
  (`ext-foreign-toplevel-image-capture-source`), plus `wlr-screencopy` as a fallback; all are "privileged" globals,
  so once boxes run under `wp_security_context_v1` (SECURITY.md, not applied yet) box programs lose them and the
  helper (outside boxes) keeps them. SHM buffers first (dmabuf later), damage events to skip encoding when nothing
  changed (then the fixed-rate repeat frame of 5.3). **xdg-desktop-portal is not in the image** and is not wanted:
  portal + portal-wlr + a D-Bus session + PipeWire video nodes would put the screen into the PipeWire graph that
  boxes share (decision V-D6).
- **Encoding**: libvpx VP8 realtime (`cpu-used` 8-10, CBR, error resilient, key frame on PLI and every 10 s).
- **Packetizing**: libdatachannel 0.23.2 has `addVP8Codec` for SDP, `PliHandler`, `RembHandler`,
  `RtcpNackResponder` and `PacingHandler`, but **no VP8 packetizer or depacketizer** (headers checked: H.264, H.265,
  AV1 only). Write one (RFC 7741, ~250 lines) with the synthetic prefix, and the hostile-input tests of `rtp-test`.
- **Three processes, so the one that parses hostile video holds nothing worth stealing** (rec.):
  - `osyr-call-capture`: camera and screen to raw I420 frames over a memfd/pipe; no network (`unshare -n` or a
    seccomp filter without `socket(AF_INET*)`), no keys.
  - `osyr-call-rtc`: network, keys, sealing, encoding (its input, raw frames, is trusted), opening; hands the
    opened VP8 frames to the viewer.
  - `osyr-call-view`: decodes the other side's VP8 (libvpx: hostile input; see the risks) and shows the tiles in its
    own Wayland window (xdg-shell, wl_shm, app id `osyr-call-video`); seccomp, no network, no keys, no camera, and
    its Wayland connection under a security context so it cannot capture the screen.
  The cog call window keeps the controls, code and names.
- **Protocol v3** (JSON lines, top of `src/main.cpp`): `video {track: camera|screen, on: bool, source}`, `sender_key`
  derives track keys itself (no new key op), `subscribe {slots}` (group), stats per track (sent, opened, dropped,
  bucket histogram, key frames), events `video_on`/`video_off`, `video_error {why}`.

**Built so far (11 Dec 2026, branch `videocalls-rtc`, helper 0.3.0; details in CALLS-PLAN 7.4 "Video"):** the 1:1
part of `osyr-call-rtc` only. `start {"video": true}` (camera mid 1, screen mid 2, VP8 only, no header extension;
without it the helper is the voice-only one and answers a browser's video m-lines inactive); `video {track, on,
source}` with sources `fd:N` (raw I420 frames, `u32le width, u32le height, I420`, even sizes up to 1920x1080) and,
in test builds, `test:RRGGBB`; libvpx VP8 encoding as above (camera 640x360 15 fps 300 kbit/s, screen its own size
5 fps 800 kbit/s, CBR, fixed rate, key frame every 10 s and on PLI/FIR); sealing in `src/videocrypt.cpp` (bytes
checked against `tests/video_vectors.json`); our own RFC 7741 packetizer and bounded reassembler (`src/vp8rtp.cpp`,
hostile-packet tests under ASan/UBSan); NACK both ways, PLI on loss; reconnect legs keep sealers and counters and
start with a key frame. Events as built: `video {track, dir: send|recv, on}` (not `video_on`/`video_off`) and
`video_error {track, why: source|encoder}`; stats `video.camera|screen` {sent, opened, dropped, keyframes,
sizes_min, sizes_max (sealed ciphertext sizes: bucket + 16), rx_frames, ctr, rx_keyframes, key_asks, to_view,
view_lost, drops, ...}. **Decoding (since 11 Dec 2026, helper 0.4.0), as the split above says:** the helper never
decodes the other side's video. It opens each frame (authenticated), reads only its key-frame bit, and writes it
still encoded to `--view-fd N` as `u8 track, u32le length (at most 4 MiB), VP8 frame`, length 0 = that track stopped
(3 s without a frame); each track starts at a key frame, and a slow reader loses frames up to the next one (a short
queue per track; the network never waits). `{"op":"keyframe","track":..}` asks the other side for a key frame now
(PLI): OSYR's Python sends it when the viewer (re)starts or asks. libvpx's decoder is not in the helper at all (only
the encoder is linked). The helper hardens itself first thing: `no_new_privs`, no core dump, at most 512
descriptors, a bounded address space. **Not built here:**
`osyr-call-capture` (V4L2 camera, sway screen capture), `osyr-call-view` (the window), group video (`sender_key`
track keys, `subscribe`), the bucket histogram, and anything in the Python (8.3), the page or the forwarder.

#### As built: capture and view (11 Dec 2026, branch `videocalls-view`)

`package/osyr-call-capture` and `package/osyr-call-view` (C, generic Buildroot packages, deps `wayland`,
`wayland-protocols`, and `jpeg` when selected; not yet in the defconfig; 12 Dec 2026: both packages are in the defconfig). Host build: `scripts/call-view-hostbuild.sh`
(Buildroot's cross toolchain and sysroot, read-only, into `build/view/`); tests: `tests/call_capture_cases.py`.

- **Formats** (what `osyr-call-rtc` reads and writes): capture → helper `u32le w, u32le h, I420` (sizes even, at
  most 1920x1080); helper → viewer `u8 track (1 camera, 2 screen), u32le length, an opened VP8 frame` (at most 4 MiB;
  length 0 = that track stopped). As the rec. above: the viewer, which has nothing to steal, decodes the other
  side's VP8; the key-holding helper never parses it (11 Dec 2026; before, the helper decoded and passed I420).
- **`osyr-call-capture`**: `--camera /dev/videoN` (V4L2 mmap, YUYV preferred, MJPEG through libjpeg-turbo when
  built with it; 640x360 if offered, else the smallest size that covers it, cropped to 16:9 and scaled; paced to 15
  fps). Never an infrared camera: a name with "IR"/"infrared" (sysfs, before opening; and the driver's card name)
  or any grey format (GREY, Y10, Y16, Z16 ...) is refused. **The gate**: stdin gives a nonce line, then
  `go <nonce>`; the device is opened only after it (`{"ev":"opening"}` then `{"ev":"opened",...}` on stderr); a
  wrong, late (10 s, `--gate-timeout`) or missing go is exit 4 (`CAMERA_NO_INDICATOR` for the Python side). Stdin EOF
  or SIGTERM close the device at once. `--screen output` (the first output) or `--screen window:<identifier>`:
  ext-image-copy-capture-v1 with the output or foreign-toplevel source, wl_shm, cursors painted, the buffer never
  rewritten so the compositor copies only what changed; whole screen falls back to wlr-screencopy-v1 (forced with
  `--screencopy`). Shrunk by an integer factor to fit 1920x1080, a fixed 5 fps (the last frame again when nothing
  changed). `--list-windows`: `{"id","title","app_id"}` per window, private ones left out. Private app ids
  (`osyr-secret`, `falken-passwords`, `osyr-call-video`): `window:` refused (exit 3), also when the shared window
  takes such an app id later (a black frame, then exit 3); `output` sends black frames and captures nothing while
  a secret one (`osyr-secret`, `falken-passwords`; since 13 Dec 2026 not `osyr-call-video`) is mapped
  (`{"ev":"private_window","on":true|false}`), and after it closes stays black until a fresh capture.
  No toplevel list = no screen share (it could not see private windows). `--test-pattern RRGGBB` for tests.
  Exit codes: 0 stopped, 2 usage, 3 private window, 4 gate, 5 no usable source, 6 compositor, 7 sandbox.
- **`osyr-call-view --title T [--layout side|big]`**: decodes the VP8 frames with libvpx (the image's, VP8 only, one
  thread, one decoder per track): a key frame's start code and picture size are checked before libvpx sees it, and
  every decoded picture after (I420, even, width at most 1920 and height at most 1080, each against its own limit).
  A frame libvpx refuses, a corrupt or out-of-bounds picture: dropped, that track waits for its next key frame and
  says `{"ev":"need_key","track":N}` on stdout (at most once a second; `media.py` asks the helper, rate-limited);
  garbage never ends it. A framing violation does: a bad track, a length above 4 MiB or a short read, exit 2. Stdin
  EOF: exit 0. xdg-shell window, app id `osyr-call-video`, wl_shm ARGB8888, two buffers; camera and screen side by
  side or the screen big with the camera small (a click switches), each letterboxed. A picture arriving while both
  buffers are busy is not drawn (the next one is): it never waits for the compositor. `--stats [N]` (tests): no
  window, a JSON line per track every N pictures `{track, frames, w, h, yuv, dropped, in}`.
- **Sandbox, both**: `no_new_privs` and a seccomp filter (raw BPF, x86_64) before anything is read: `socket()` only
  for `AF_UNIX`, every other family `EACCES`; `io_uring_setup` refused; x32 refused, 32-bit calls kill. An empty
  network namespace too when the kernel allows it (usually not for an ordinary process: the filter is what holds).
  No keys reach either. **The viewer, which parses hostile video, also** (`confine.c`): RLIMIT_CORE 0, at most 32
  descriptors, 512 MiB of address space, RLIMIT_NPROC 0 (no new process or thread); and once its Wayland socket is
  connected, a Landlock domain with no file system access at all (not `$HOME`, `/etc` or `/dev`; no TCP; no abstract
  Unix socket or signal outside it). A kernel without Landlock: `{"ev":"sandbox","landlock":0}` on stderr and it goes
  on under the rest (the image's kernel has it). `--selftest-confine` checks all of it.
- **Tested** (`tests/call_capture_cases.py`, all passing on 11 Dec 2026): units and a fuzz of the viewer's reader under
  ASan/UBSan (300 000 random streams); the filters by self-test and `/proc` (`Seccomp: 2`); the gate (the device path
  not among the process's fds before go; wrong, late, missing go); 640x360 at 15 fps; and under a **headless sway
  1.12 from the Buildroot target tree** (pixman renderer): window and whole-screen capture of coloured test windows
  (both protocols), black frames exactly while an `osyr-secret` window is mapped, private windows refused, the
  viewer's tiles checked with grim, its window not offered for sharing and (since 13 Dec 2026) not blacking out
  whole-screen shares, bad input exit 2.
- **Not tested here, for the laptop**: a real webcam (YUYV and MJPEG, the 15 fps pacing, the light and `● CAM call`
  only after go; never without the owner's OK), an IR camera refused, a HiDPI or rotated output (the transform event
  is ignored), several outputs (`output` takes the first), CPU at 1080p 5 fps, and the viewer under a
  `wp_security_context_v1` (not applied in the image yet, so today it could still bind the capture globals).
  The Python side (gate driver, picker, red band, mako do-not-disturb) and wiring the helper to these fds are V7-V9.

### 8.3 OSYR Python

`osyr call camera on|off`, `osyr call share [stop]`, `osyr call video status` (as built: `osyr call video`) in `privatecli.py`/`groupcli.py` on
the existing control socket; tokens as admit/remove; the picker window; the `look`/screenshot refusal while
`osyr-call-video` exists; the state file gains counts only. After a reconnect (branch `reconnect`), video tracks
restart with a key-frame request and the camera stays as the person left it (no new question: it was never off).

### 8.4 The forwarder (`osyr-sfu`)

**Built on the branch `videocalls-sfu` (piece V5, 11 Dec 2026; not installed); measured numbers and the full list in
GROUP-CALLS-PLAN 7.6 "Video (V5)".** What it does, all without a key:
- Media engine: Opus **and VP8** (VP9 later); video m-lines in the offer, after the audio ones: one `sendonly` camera,
  one `sendonly` screen, `max-1` `recvonly` camera positions and **one** `recvonly` screen position (video only in
  groups of up to 8; anything else is refused). Audio checks unchanged (sizes 84-91, no extensions).
- RTCP on video legs only, **handled by the forwarder itself instead of pion interceptors** (the registry stays empty,
  so audio is untouched): NACK answered from a 1 s buffer of the packets sent on that leg, its own NACKs to a sender,
  PLI/FIR from receivers forwarded to the sender as one PLI (at most one per source stream per second), a PLI to each
  sender when a member connects, and to a source whose position waits for a key frame. **Differs from the plan:** no
  `transport-wide-cc` (decision V-D5 not taken: no video header extension is registered at all) and no REMB; a
  receiver's weakness is not reported to the sender yet.
- A position starts, and switches source, only at a key frame (the synthetic prefix, 5.5); packets before it are held.
- Size and rate checks per kind: video payloads **1-1300 bytes** (plan said 16-1200) with a valid VP8 descriptor and,
  on a frame start, a whole prefix; per member and stream token buckets (camera 600 kbit/s, screen 1.5 Mbit/s,
  250 packets/s), the global `--video-out-mbps` (new video packets are dropped above it; voice never); one screen
  sender per group (first come; the others' screen packets are dropped and counted, released after 3 s of silence).
  **Differs:** the next sharer is not told `busy` by the forwarder (it only counts `drop_busy`); the call server's
  `screen` message is the place for that.
- Not built: `subscribe {slots}` (receiver subscriptions); each other member keeps its camera position.
- Counters only in the log, as now; `--capture` (tests) records video payload heads, in and out.
- Load test (`sfu-load --video`): 4 groups of 8 with cameras and voice, 20 s: every packet delivered to every other
  member, ~0.27 core per call of 8 (10 groups of 8 not run here).

## 9. Milestones (agent days; tests in each)

| # | Piece | Estimate | Tests |
|---|---|---|---|
| V0 | Spike: Chromium (and Firefox if it installs) VP8 with encoded transform and the synthetic prefix; whether VP9 needs a prefix; repeat frames for a still screen; libvpx and the forwarder's packet rate on video; laptop CPU (`ssh osyr-bench`) with the model loaded; sway window capture there | 0.5-1 d | a short report added to this plan |
| V1 | Formats: track keys, KIDs, u32 padding to buckets, prefix; `callcrypto`/`groupcrypto` JS + Python, C++ in the helper | 0.5 d | new vectors (`call_vectors.json` and `group_vectors.json` gain a `video` section; audio bytes unchanged), tamper, wrong track, non-canonical padding |
| V2 | Page 1:1 camera | 1-1.5 d | headless Chromium with fake cameras (a y4m with a distinct colour per page): each page's canvas shows the other's colour; every sealed video frame on a bucket; prefix synthetic; guard: a pass-through transform turns video off and the voice goes on; relay and server see no SDP |
| V3 | Page screen share (1:1 and group) | 0.5 d | fake display capture; badge and stop; one share at a time |
| V4 | coturn caps (owner's yes), Permissions-Policy in the Apache snippet | 0.25 d | relayed video call from a Docker container and a phone |
| V5 | Forwarder video (8.4), VPS upload measured | 1.5-2 d | 8 pages with cameras: every page sees 7 colours; the capture shows only sealed frames on buckets and no extension beyond the allowed one; PLI/NACK; subscriptions; budgets; load test |
| V6 | Page group video UI (tiles, subscriptions on phones) | 1 d | 8 pages, a late joiner gets a key frame within 1 s, a removed member's video stops |
| V7 | OSYR camera: `osyr-call-capture` (V4L2), helper VP8 packetizer, `osyr-call-view`, indicator gate | 2-3 d | `vivid` test camera; helper ↔ page both ways (colours); `CAMERA_NO_INDICATOR`; hostile VP8 packets under ASan; the viewer has no network (checked) |
| V8 | OSYR screen share: picker, red band, black frame for secret windows, do-not-disturb | 1.5-2 d | headless sway (`WLR_BACKENDS=headless`): a window share shows that window only; an `osyr-secret` window gives black frames; the band stops the share |
| V9 | Commands, tokens, look refusal, traces, help.md, Falken docs, bench families (7 languages) | 1-1.5 d | `callprivate_cases.py`/`callgroup_cases.py` additions; bench run |
| V10 | Independent Opus review (given the code) + fixes | 1 d | the review's tests |
| V11 | Install (forwarder, page, coturn), Android hand-off note (CALLS-ANDROID.md) | 0.5 d | phone on mobile data with camera, 1:1 and a group |
| V12 | Later, if needed: simulcast, VP9 for screens, ICE-TCP for UDP-blocked networks | — | — |

Browser video, 1:1 and groups (V0-V6, V10): **~6-8 agent days**. Everything including OSYR's own camera and screen
(V0-V11): **~12-16 agent days**. For calibration: the group-calls plan said 6-8 agent days and was built in about two
calendar days. Real waits: the owner's decisions, a phone and the test laptop.

## 10. Risks

- **Traffic analysis** of video (section 2): narrowed, not removed. Stated plainly in the help.
- **Hostile video decoders**: VP8/VP9 decoders have had serious bugs (libvpx CVE-2023-5217 was exploited in the
  wild). Mitigation: the decode runs in `osyr-call-view` with nothing to steal (as built since 11 Dec 2026: seccomp,
  Landlock with no file access, no new process, bounded memory; the key-holding helper links no decoder), frames are
  opened (authenticated) before decoding so only a call member can feed it, libvpx kept current, hostile-frame runs
  in `tests/call_view_fuzz_cases.py`.
- **Screen share leaks** (a notification, a password, another window): window share by default, do-not-disturb,
  black frames on secret windows, Cancel focused in the picker.
- **A spoofed yes** (auto-repeat, virtual keyboard, a covering window): the question rules of 7.2, carried over from
  the camera review.
- **Browser support of the synthetic prefix**: if a browser refuses it, fall back to the real 3/10 bytes (V-D4) or
  turn video off for that browser.
- **Indicator after the fact** for programs other than the call (CAMERA-PLAN limit): unchanged.
- **VPS upload, traffic and CPU**: ~19 Mbit/s and ~0.6 core per full 8-person video call; the global cap and
  voice-first rule keep voice working.
- **Laptop CPU** next to the local model: 360p15 default, measured in V0; video tiles paused while the model writes
  is a later option.
- **Browser trust** (CALLS-PLAN 2) now covers a camera: a dishonest page could send video without its badge. OSYR
  and Android carry their page.

## 11. What changes in other documents when built

SECURITY.md 10c (video and screen sharing, the traffic-analysis limit, the assistant's rules), 11b (the call as a
camera user), help.md ("Calls": camera and sharing), CAMERA-PLAN.md (video calls now through the helper, not WPE),
GROUP-CALLS-PLAN.md non-goals, TRACES.md (new codes), MILESTONE-0.md.

## 12. Sources and checks (11 Dec 2026)

Read in this repository and the build tree: sway 1.12 `sway/server.c` (capture globals, privileged list), the
libdatachannel 0.23.2 headers (no VP8 packetizer), ffmpeg 6.1.5's configure line (libvpx on, dav1d/libaom off),
libvpx 1.16.0, PipeWire 1.6.6 SPA plugins (no v4l2/libcamera), the forwarder's sources and the G6 measurements.
Not checked: the bitrate table (common figures, V0 measures), Chrome/Firefox behaviour with a synthetic VP8
prefix (V0), the VPS port speed and traffic allowance (V5 and the owner's panel).

## 13. Decisions for the owner (recommendation first)

- **V-D1 Codec:** (a) VP8 first for camera and screen (every browser, already in the image), VP9 for screens later;
  (b) VP9 from the start (less traffic, more CPU, a prefix question less); (c) AV1 (not in the image, heavy).
- **V-D2 Default quality:** (a) camera 640x360 at 15 fps (~0.3 Mbit/s), screen up to 1080p at 5 fps; (b) 720p at
  30 fps (~1.5 Mbit/s, 5x the VPS traffic in groups).
- **V-D3 Simulcast:** (a) not at first: one layer, receivers can drop tiles, add simulcast if traces ask;
  (b) from the start (more laptop CPU, a bigger forwarder).
- **V-D4 Frame start in clear for browsers:** (a) a synthetic one (leaks only "key frame or not"), if V0 shows
  browsers accept it, else (b); (b) the real 3/10 bytes (also leaks a partition size and the picture size).
- **V-D5 Bandwidth feedback header (`transport-wide-cc`) on video legs only:** (a) yes, per leg, never forwarded
  (smoother video, carries no content); (b) no (loss-based only, choppier on mobile).
- **V-D6 Screen and camera in OSYR:** (a) camera by V4L2 and screen by sway's protocols in the helper's own
  processes, PipeWire stays without video, no portal; (b) PipeWire camera + xdg-desktop-portal (every box could
  reach them).
- **V-D7 Relay caps for 1:1 video:** (a) raise coturn to ~2 Mbit/s per allocation and ~100 Mbit/s in total;
  (b) keep them: relayed 1:1 calls stay voice-only.
- **V-D8 What a share may show:** (a) one window by default, the whole screen only if picked, secret windows always
  black; (b) whole screen only.
- **V-D9 The assistant's look during video:** (a) refused while a call shows video or a share runs; (b) asks each
  time (frames of other people could go to a remote model).
- **V-D10 Traffic budget:** (a) forwarder video capped at 200 Mbit/s out, voice never refused (adjust once the
  upload and the monthly allowance are known); (b) no cap.
