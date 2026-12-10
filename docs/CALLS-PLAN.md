# Private calls — plan (10 Dec 2026)

Status: **milestone 1 done (10 Dec 2026): browser-to-browser post-quantum voice works end to end** on branch `calls`
(P1-P4 merged; section 7.2). Not installed on ccmai.org, nothing in OSYR yet (milestone 2). Owner's request of 10 Dec 2026:
call anyone with no phone number and no account. Decisions the owner still has to take are in section 9; until then the
recommendations (marked **rec.**) are what the pieces assume.

## 1. Goals

- "Call Ana" (any wording, any of the 7 languages): OSYR makes a call link and sends it with the tools it already
  has (mail today; a message later). If Ana has OSYR (laptop, or the Android app being built in `osyr-mobile`), it
  rings there. If not, she opens the link in any recent browser, phone or desktop, and talks; nothing to install,
  no account, no phone number.
- Voice goes **peer to peer**, **end-to-end encrypted** with **post-quantum protection**: a hybrid X25519 +
  ML-KEM-768 key agreement (FIPS 203) and AES-256-GCM on every voice frame.
- The project's server (ccmai.org, behind the Cloudflare proxy, only 443 open) **only introduces** the two sides.
  It never sees keys, voice, contacts or names, and keeps nothing longer than the call needs (seconds after it
  ends, in memory only).
- Both screens show a short **check code** (4 emoji) that the two people can compare by voice: if they match,
  nobody is in the middle.
- Voice first; video is a second milestone (section 8).

Non-goals for now: group calls, calls to phone numbers (that stays `osyr call` with SIP), screen sharing,
recording (meeting notes already have their own plan, MEETINGS-PLAN.md).

## 2. Threat model

| Who | Can | Cannot (by design) |
|---|---|---|
| Someone on the network (wifi, ISP) | see that two IPs exchange encrypted UDP | read or change voice: DTLS-SRTP outside, frame encryption inside |
| A future quantum computer recording today ("harvest now, decrypt later") | break X25519 and DTLS later | read the voice: the frame key also depends on ML-KEM-768 |
| The ccmai.org server (or whoever takes it over) | see that a room was opened, its random id, the two IPs, message sizes and times, for the length of the call | read keys or voice; put itself in the middle without the link secret; put itself in the middle unseen even with it (check code) |
| Cloudflare (terminates TLS of the proxied site) | the same as the server; **also** change the guest page's JavaScript it serves | change OSYR's own page (OSYR and the Android app carry the page in the image/app, never load it) |
| The mail provider that carries the link | read the link and try to answer first | stay unseen: the link is single-use (Ana finds it used) and the check codes differ |
| The other person | see your IP (direct path) | — (a relay-only option hides it: decision D10) |
| A stranger | ring you | only those holding your call card can ring an OSYR device; link rooms take one guest; limits per IP |
| The assistant / a remote model provider | ask to call someone; see "a link was sent to Ana" | see the link, the keys or the check code: the command builds and sends the mail itself |

Accepted limits, written in SECURITY.md when built:

- **A browser guest trusts the code the server sends.** That is true of every web-based E2E call (it is what a
  Signal or WhatsApp web page also relies on). Mitigations: strict CSP, no third-party code, the page and its
  vendored libraries pinned by SHA-256 in this repo and published with each release so anyone can compare; the
  check code catches a middle-man as long as the guest's page is honest. Calls between two OSYR devices do not
  have this limit. Option D6 removes Cloudflare from the page path.
- DTLS-SRTP (the browser's own layer) is not post-quantum; it is kept anyway as the outer layer and to hide RTP
  headers. The post-quantum layer is the inner frame encryption.
- Metadata on the direct path (who talks to whom, when, how long) is visible to the networks in between and, for
  the setup, to the server and Cloudflare. A relay (TURN) moves that to the relay; it does not remove it.

## 3. Architecture

```mermaid
flowchart LR
  subgraph Caller["OSYR laptop (caller)"]
    A1["assistant: 'call Ana'"] --> A2["osyr call private\n(contacts, mail, ring)"]
    A2 --> A3["call window: WPE/cog\nlocal page /usr/share/osyr/call\n(same JS as the guest)"]
  end
  subgraph Server["ccmai.org (Cloudflare proxy, 443)"]
    S1["Apache /call/ static page\n(CSP, pinned hashes)"]
    S2["osyr-call service :8094\nown account, RAM only\nrooms + mailboxes"]
  end
  subgraph Guest["Ana"]
    G1["phone/desktop browser\nlink https://ccmai.org/call/#secret"]
    G2["or OSYR / OSYR Android app\n(local page, rings)"]
  end
  A2 -- "mail with link (asked: 'send')" --> G1
  A3 -- "HTTPS long-poll: opaque blobs" --> S2
  G1 -- "loads page" --> S1
  G1 -- "HTTPS long-poll: opaque blobs" --> S2
  G2 -- "mailbox long-poll (ring)" --> S2
  A3 <== "WebRTC (DTLS-SRTP) carrying\nAES-256-GCM frames (keys from X-Wing)" ==> G1
  T["STUN / TURN (decision D1)"] -.-> A3
  T -.-> G1
```

One implementation of the call itself: a web page (HTML + JS + a worker) that runs in the guest's browser, in
OSYR's WPE WebKit window, and in the Android app's WebView. The OSYR side around it (contacts, mail, ringing,
notices, keys Super+Alt+A/H, history, traces) is Python like the rest of `osyr call`.

## 4. Evidence behind the hard choices

### 4.1 What the image has today (Buildroot tree on the VPS, defconfig of main)

- **WPE WebKit 2.50.5 + cog**, with `BR2_PACKAGE_WPEWEBKIT_MULTIMEDIA=y` and the bubblewrap sandbox. Buildroot's
  `package/wpewebkit/wpewebkit.mk` passes **`-DENABLE_WEB_RTC=OFF`** unconditionally, and `ENABLE_MEDIA_STREAM`
  is off (`BR2_PACKAGE_WPEWEBKIT_MEDIA_STREAM` not set). So today's browser has **no WebRTC and no
  getUserMedia**.
- GStreamer 1.x core, base, good (pulse) and libav are in the image. **gst1-plugins-bad is not**; Buildroot has it
  with `webrtc` (selects libnice), `dtls`, `srtp` (libsrtp) options. `libnice` and `libsrtp` exist as packages.
- **No libdatachannel, no liboqs, no PyGObject** (no GObject introspection) in Buildroot or the image.
  `python-cryptography` exists in Buildroot but is not in the image; OSYR's Python crypto goes through
  libcrypto with ctypes (`osyr/sync/crypto.py`).
- **OpenSSL 3.6.5**: has ML-KEM-768 natively (since 3.5). Usable from Python with ctypes for a reference
  implementation and test vectors; not needed on the call path if the page does the crypto.
- baresip + libre (ICE, DTLS-SRTP, Opus) power today's SIP calls; Opus and webrtc-audio-processing (echo
  cancellation) are in.
- Python 3.13 (stdlib only for OSYR's own code), PipeWire with pipewire-pulse.

### 4.2 What phone and desktop browsers support

- WebRTC audio with Opus: every current browser (Chrome/Android WebView, Safari iOS/macOS, Firefox).
- Frame access for app-level encryption (WebRTC Encoded Transform):
  - **`RTCRtpScriptTransform`** (the standard, runs in a worker): Safari since 15.4 (iOS too), Firefox since
    117, Chrome since about 141 (Interop 2025; Baseline "newly available" Oct 2025).
  - **`createEncodedStreams()`** (Chrome's older Insertable Streams, since M86): still present in Chromium;
    covers older Android WebViews and Chromes. The page detects and uses either; with neither, it **refuses to
    start** ("this browser cannot do a private call") instead of falling back to unprotected voice.
- WebCrypto: AES-GCM and HKDF everywhere, also in workers; X25519 in WebCrypto in recent browsers, but
  **no ML-KEM in WebCrypto** → ML-KEM must come from a JS library.
- JS post-quantum: **`@noble/post-quantum`** (pure JS, no dependencies, same author as the audited noble-curves /
  noble-hashes; implements ML-KEM-768 and the **X-Wing** hybrid). Its own audit status must be checked when it
  is pinned (piece P1); vendored file + SHA-256 in the repo, no CDN, no npm at run time.
- X-Wing (IETF draft-connolly-cfrg-xwing-kem, draft 11, Sep 2026): the standard hybrid of X25519 + ML-KEM-768,
  with a combiner that hashes both secrets, the ciphertext and the public key (SHA3-256). Public key 1216 bytes,
  ciphertext 1120 bytes, secret 32 bytes. Using it instead of a home-made combiner is the main design choice of
  the key agreement.

### 4.3 The OSYR desktop side: which WebRTC stack

| Option | What it takes | For | Against |
|---|---|---|---|
| **A. WPE page (rec.)**: the same page in a cog window | override `wpewebkit.mk` (`ENABLE_WEB_RTC=ON`, `ENABLE_MEDIA_STREAM=ON`, GStreamer WebRTC backend; `USE_LIBRICE` off on WPE), add gst1-plugins-bad (webrtc, dtls, srtp, sctp), libnice, gst rtp/rtpmanager/opus; a local secure origin for the page (127.0.0.1 server or a scheme registered as secure); mic permission answered by OSYR, not the page | one implementation for guest, laptop and phone; interop tested by browsers themselves; video later for free | WebKit's GStreamer WebRTC backend is younger than Chrome's/Safari's; **whether it implements `RTCRtpScriptTransform` is unconfirmed** (not found in public notes; FOSDEM 2026 talk says the backend is still moving). WPE rebuild of hours; image grows (gst-bad, libnice) |
| B. libdatachannel helper in C++ | new Buildroot packages (libdatachannel, libjuice, usrsctp; libsrtp exists); a small `osyr-call-rtc` that captures/plays with PipeWire, encodes Opus, seals frames itself, packetizes | full control of frames, small, no browser | a second implementation of the media protocol to keep in step with the JS; echo cancel and jitter buffer to wire by hand |
| C. GStreamer webrtcbin directly | gst-bad webrtc + a C element (or PyGObject, not in the image) that seals Opus frames between `opusenc` and `rtpopuspay` | no browser | same second implementation; C plugin to maintain |
| D. baresip with a frame-sealing codec wrapper | a baresip module wrapping Opus; browser interop (bundle, rtcp-mux, DTLS) to prove | reuses the call service | interop with browsers uncertain; most custom work |

**Recommendation: A, decided by a one-day spike (piece P4).** The spike builds WPE with WebRTC and checks, in
QEMU and on the test laptop: `RTCPeerConnection` audio to Chrome/Firefox, `getUserMedia` through PipeWire, and
`RTCRtpScriptTransform` (or an equivalent). If the transform is missing, **B** is the fallback (frames sealed in
C++ with the same format and test vectors), not shipping without the inner layer.

**Superseded by the P4 result below: A is not possible; the desktop uses B.**

### 4.3.1 P4 result (spike of 10 Dec 2026): WPE cannot do it; use B

Answered from WebKit's own source; no WPE build was made, because the source leaves nothing for a build to
show (a build would only confirm a stub, at ~2 h of WPE compile).

**1. WPE has one WebRTC backend in practice, and its Encoded Transform is an empty stub.**
- WPE 2.50.5 (the image's) chooses the backend in `Source/cmake/GStreamerChecks.cmake`: `USE_GSTREAMER_WEBRTC`
  (default ON) → GStreamer `webrtcbin`; LibWebRTC only if that is OFF, but **release tarballs do not ship
  `Source/ThirdParty/libwebrtc`** (checked: absent in 2.50.5, 2.54.4 and 2.55.1). So WPE from Buildroot = GstWebRTC.
- In that backend the transform does nothing: `GStreamerRtpTransformBackend::processTransformedFrame()` is
  `notImplemented()`; `GStreamerRtpSenderTransformBackend::setTransformableFrameCallback()` stores the callback
  and calls `notImplemented()`; the stored callback (`m_inputCallback`) is **never called anywhere** in the
  GStreamer code (in LibWebRTC's backend it is called for every frame). Frames never reach the worker.
- Same in the newest stable, **WPE 2.54.4** (downloaded and read: identical stubs).
- Upstream **removed the GstWebRTC backend on 24 Jul 2026** (commit 317849@main: "un-maintained and provides
  incomplete WebRTC support. The WPE and GTK ports will leverage LibWebRTC"). 2.55.1 (development) has only
  LibWebRTC, still not in the tarball: WebRTC there means building Google's libwebrtc out of tree. Not a path for
  Buildroot today; worth a new look when a stable WPE with it (2.56, about March 2027) reaches Buildroot.

**2. A trap for the page (affects P3, and any WebKitGTK browser on Linux, e.g. GNOME Web):** with GstWebRTC,
`WebRTCEncodedTransformEnabled` defaults to **true** (`UnifiedWebPreferences.yaml`: `"USE(GSTREAMER_WEBRTC)":
true`), so `RTCRtpScriptTransform` **exists** and feature detection passes, while frames go out without the inner
layer (DTLS-SRTP only) and incoming sealed frames go straight to the decoder. A Chrome/Safari peer drops the
unsealed frames (silence), so that side fails closed, but the WebKit side's own voice leaves without the inner
layer. **Rule for `transform-worker.js`/`call.js`:** the API existing is not enough; keep the mic track off
(`replaceTrack(null)`) until the worker has sealed at least a few frames and opened at least one, and hang up with
"this browser cannot do a private call" if that has not happened within ~3 s of `connected`. P3's Playwright
WebKit run must not be read as Safari's result unless that build uses LibWebRTC.

**3. What A would have cost (for the record):** override `wpewebkit.mk` (`ENABLE_WEB_RTC=ON`,
`ENABLE_MEDIA_STREAM=ON`), gst1-plugins-bad webrtc+dtls+srtp+sctp, libnice, libsrtp; WPE rebuild 112 min on
16 cores (measured in today's `build-time.log`), plus ~2-3 MB of image. Moot: the transform would not work.

**4. The fallback, measured.** libdatachannel v0.23.2 built on the VPS with its bundled libjuice (ICE), usrsctp,
libsrtp and plog, OpenSSL backend, no websocket, media on: **51 s** build (4 jobs), **3.0 MB** stripped, needing
only libssl/libcrypto, libstdc++, zlib and zstd (all already in the image). It has `OpusRtpPacketizer` /
`OpusRtpDepacketizer` and a C API (`rtc.h`). Not yet a Buildroot package.

| | B. libdatachannel helper (rec.) | C. GStreamer webrtcbin helper |
|---|---|---|
| New packages | `libdatachannel` (git, `_GIT_SUBMODULES = YES`) | gst1-plugins-bad webrtc/dtls/srtp/sctp, libnice (+gst element), libsrtp (all in Buildroot) |
| Image growth | ~3.1 MB (lib 3.0 + helper ~0.1) | ~2-2.5 MB (libnice 0.4, gstnice 0.08, libsrtp 0.12, plugins with internal usrsctp ~1.5; distro sizes); + PyGObject and gobject-introspection (several MB, heavy to cross-build) if the helper is Python |
| Build time | ~1 min | ~3-4 min (gst-bad rebuild 2.3 min measured, + libnice) |
| Frame access | direct: seal the Opus frame, then packetize; open after depacketize | a C element or appsink/appsrc between `opusenc`→`rtpopuspay` and `rtpopusdepay`→`opusdec` |
| Written by hand | playout/jitter buffer (~150 lines; Opus PLC covers losses), PipeWire capture/play, libopus | little media code (rtpbin jitter buffer, RTCP), but GLib signal-driven C |
| Echo cancel | PipeWire `module-echo-cancel` (webrtc-audio-processing already in the image) | same, or gst `webrtcdsp` |

**Recommendation: B**, a small C++ `osyr-call-rtc` on libdatachannel, sealing with OpenSSL's AES-256-GCM and
checked against P1's `tests/call_vectors.json` (the same bytes as the JS). About 3 MB and a 1-minute package; no
WPE rebuild, no GStreamer WebRTC (whose WebKit side upstream has abandoned). C stays as the plan B of B if the
hand-made playout buffer sounds poor. Extra time against A as planned: about 2-3 days (section 10). The OSYR call
window keeps the page for the UI (check code, buttons) without WebRTC in WPE; media goes through the helper,
driven over a Unix socket like baresip's. Where the handshake runs (in the page, passing the frame keys to the
helper over that socket, or in the helper with OpenSSL 3.6's native ML-KEM-768 + X25519, cross-checked with P1's
vectors) is P5's choice.

### 4.4 NAT traversal

- **STUN** tells each side its public address. Public STUN servers (Google's, Cloudflare's) see the IPs of both
  sides. Cloudflare already sees them (it proxies the page and the signalling), so `stun.cloudflare.com` adds
  no new party; Google's would.
- **TURN** relays the (already encrypted) packets when a direct path fails: symmetric NATs, many mobile networks
  (CGNAT), strict company wifi. Without TURN, roughly 1 call in 10 to 1 in 5 will not connect (most often on
  mobile data); IPv6 on both sides helps.
- The Cloudflare proxy cannot carry TURN (it proxies HTTP/WebSocket only; UDP needs Spectrum, paid).

| Option | Privacy | Cost | Effort | Server change |
|---|---|---|---|---|
| **T1. coturn on this VPS (rec.)**, DNS-only `turn.ccmai.org`; UDP 3478 + a small relay range (e.g. 100 ports) opened on the Contabo firewall; also STUN | only our server sees IPs; media stays E2E | 0 (traffic in the VPS plan; voice ~40 kbit/s per side) | half a day | **new open ports, new DNS-only name**: exposes the origin IP (the web stays protected: Apache accepts only Cloudflare with its client certificate) |
| T1b. + TURN over TLS on 443 by SNI routing | same | 0 | 1-2 days, delicate | a TCP/SNI splitter in front of Apache (HAProxy/sslh); Apache must then read the real IP with the PROXY protocol, or `cloudflare-only.inc` would see every visitor as local. Only for networks that block everything but 443 |
| T2. Cloudflare Realtime TURN | Cloudflare sees IPs (already does) | 1 TB/month free, then about $0.05/GB | 2 h (server mints short-lived credentials with an API token) | none on the VPS; a Cloudflare API token |
| T3. No TURN at first | best (nothing relays) | 0 | 0 | none; some calls fail |

**Recommendation: T3 + Cloudflare STUN for the first milestone (no server change), then T1** once the owner
opens the ports; T1b only if failures behind 443-only networks show up in the traces.

## 5. Protocol (version 1)

### 5.1 The link

`https://ccmai.org/call/#v1.<s>` with `s` = 32 random bytes, base64url. The part after `#` never leaves the
browser: neither the server nor Cloudflare receives it.

From `s` (HKDF-SHA256, salt empty):
- `room = HKDF(s, "osyr-call room v1", 16)` — the only id the server knows.
- `join = HKDF(s, "osyr-call join v1", 32)`; the caller registers `SHA-256(join)`, the guest proves it has the
  link by sending `join`; the server takes **one** guest and the room is then closed to others.
- `psk = HKDF(s, "osyr-call psk v1", 32)` — mixed into the key schedule: without the link nobody, the server
  included, can derive the keys even when sitting in the middle.

### 5.2 Signalling server API

All calls are `POST /call/api/v1` with a JSON body (one URL: the ids never appear in the Apache or Cloudflare
logs). Responses within 25 s (long-poll; Cloudflare cuts at 100 s). Stdlib only, as `sync-server.py`.

| op | body | result |
|---|---|---|
| `room.create` | `room, join_hash, ttl` (≤ D4), `pow` (D3) | `ok` / `exists` / `limit` |
| `room.join` | `room, join` | `ok` (first time) / `gone` |
| `room.send` | `room, side ("a"/"b"), cap, seq, blob` (≤ 8 KB, base64) | `ok` |
| `room.recv` | `room, side, cap, after` | messages of the other side after `after`, or `[]` at 25 s |
| `room.end` | `room, cap` | room and its messages dropped now |
| `box.open` | `box_hash`, `pow` | a mailbox for rings (OSYR devices; `box` known only to the device and its contacts) |
| `box.ring` | `box, blob` (sealed to the owner, section 5.5) | `ok` / `limit` |
| `box.wait` | `box, after` | rings, or `[]` at 25 s |

`cap` is a per-side random token returned by create/join, so only the two sides post and read. Limits: rooms and
rings per IP per hour, messages per room (64), blob size, concurrent waits (500), rooms in RAM (10 000). A room
lives until `ttl` if nobody joins, 4 hours at most once joined, and is gone **10 s after `room.end`**. Nothing is
written to disk; the service logs counts and error codes only (no ids, no IPs). Apache: `CustomLog` excludes
`/call/api/`.

### 5.3 Handshake (commit, then reveal; ZRTP-style so the check code cannot be ground)

A = caller (made the link), B = guest. All keys are fresh for each call (forward secrecy). Messages go through
`room.send/recv`.

1. **B → A `commit`**: `c = SHA-256("osyr-call commit v1" || nB)`, `nB` = 32 random bytes. B's part of the
   check code is now fixed, unseen.
2. **A → B `hello`**: `pkA` (X-Wing public key, 1216 bytes), A's capabilities (`transform`, `codec`).
3. **B → A `reveal`**: `nB`, `ct = XWing.Encaps(pkA)` (1120 bytes), B's capabilities. A checks
   `SHA-256("osyr-call commit v1" || nB) == c` or stops ("not secure").
4. Both: `ss = XWing shared secret`;
   `th = SHA-256("osyr-call v1" || room || c || pkA || nB || ct || capsA || capsB)`;
   `prk = HKDF-Extract(salt = psk, ikm = ss)`; from `prk` with info `"osyr-call <label> v1" || th`:
   `k_sig` (signalling), `k_ab`, `k_ba` (media keys, 32 bytes each), `salt_ab`, `salt_ba` (12 bytes),
   `k_conf`.
5. **Key confirmation**: each side sends `HMAC(k_conf, side || th)` sealed with `k_sig`. A mismatch stops the
   call with "not secure" (a server without the link ends here).
6. **Check code** = `SHA-256("osyr-call sas v1" || room || pkA || nB)`, first 24 bits → 4 emoji from a fixed list
   of 64 (each with its name in the 7 languages, so it can be read aloud). Only values each side fixed before
   seeing the other's are in it (`pkA` is revealed only after B committed; `nB` is committed before `pkA` is
   seen), so a middle-man gets **one** try: 1 in 16.7 million. `ct` is left out on purpose: it is chosen after
   seeing `pkA`, and a middle-man could grind it; the keys still depend on it.
7. After step 5 **all signalling is sealed** with `k_sig` (AES-256-GCM, a counter per side as nonce): the SDP
   offer/answer, DTLS fingerprints and ICE candidates (the IPs). The server sees only sizes.

### 5.4 Voice frames

- WebRTC with Opus (mono, 20 ms, ~24-32 kbit/s), DTLS-SRTP as normal underneath.
- Each encoded frame from the transform is replaced by an **SFrame-style** frame (RFC 9605 layout, AES-256-GCM):
  `header (key id, 64-bit counter) || ciphertext || tag(16)`, nonce = `salt_dir XOR counter`, AAD = header.
  The receiver drops frames that do not open (silence, never noise) and counts them for the trace.
- New keys every 2^20 frames per direction (~6 hours of voice) by `HKDF(k, "osyr-call ratchet v1")` — well
  before the GCM limits.
- Video (later) uses the same frame layout per track, with its own keys.

### 5.5 Ringing an OSYR device (no link by mail)

- Every OSYR device that turns private calls on makes a long-term X-Wing key pair and a mailbox id `box`
  (random 16 bytes); its **call card** = `{box, pk, name it gives itself}`. The card goes to a contact in the
  first call (sealed, after the check code matches, on the person's yes) or in a vCard field (`X-OSYR-CALL`).
- To ring: the caller makes a link secret `s` as in 5.1 and posts `box.ring` with
  `HPKE-style seal(XWing.Encaps(pk_box_owner), {s, caller's card})`. The server sees a blob for a random box.
- The ringing device opens it, shows a notice (caller's name **from the person's own contacts**, never the
  caller's own words, as in today's `osyr call`) and on answer joins room `room(s)` as B.
- Who can ring you: whoever holds your card. Forgetting a contact = a new `box` given to the others (per-contact
  boxes are a later option). A box with too many rings from unknown keys mutes itself and says so.

## 6. Components

| Component | Where | What |
|---|---|---|
| `callcrypto.js` | `board/osyr/rootfs-overlay/usr/share/osyr/call/` (same files on the website) | X-Wing (vendored noble-post-quantum, pinned), HKDF/AES-GCM via WebCrypto, handshake state machine, check code, frame seal/open |
| `transform-worker.js` | same | `RTCRtpScriptTransform` / `createEncodedStreams` glue; drops what does not open |
| `call.html` + `call.js` + `i18n.json` | same | the page: link parsing, signalling client, WebRTC, 7 languages from the browser's language, big check code, mute/hang up, "not secure" stop |
| `scripts/call-server.py` | VPS `/opt/osyr-call/`, account `osyr-call`, :8094 | section 5.2 |
| `osyr/call/private.py` | OSYR Python | `osyr call private <contact>`, `osyr call link [--send-to <contact>] [--expires]`, `osyr call card`, ring waiter in the call daemon, notices, history (0600, no secrets), traces |
| `osyr-call-rtc` | new `package/libdatachannel` + `package/osyr-call-rtc` (C++) | section 4.3.1: WebRTC voice, Opus, PipeWire, frames sealed with OpenSSL (WPE has no working Encoded Transform) |
| Call window | `osyr/call/window.py` | starts cog with the local page on a local secure origin, answers the mic permission only for it |
| Android | `osyr-mobile` (its own session) | the same page as app assets (WebViewAssetLoader), mic permission, mailbox wait while the app or an opt-in service runs |

## 7. Work split (independent pieces for parallel agents)

Each piece in its own worktree/branch from `calls`; no piece edits another's files. Agents kill only their own
PIDs and check ports are free first.

| # | Piece | Inputs | Outputs | Tests | Depends |
|---|---|---|---|---|---|
| P1 | Crypto core | this plan §5.1, 5.3, 5.4; X-Wing draft-11 vectors; noble-post-quantum release + its audit status | `callcrypto.js`, vendored lib + `HASHES` file; a Python reference via OpenSSL 3.6 ML-KEM (ctypes) for cross-checks; `tests/call_vectors.json` | X-Wing vectors; handshake both sides; wrong psk/commit/ct → stop; check code fixed vectors; frame seal/open, tamper, replay counter; Node and Python give the same bytes | — |
| P2 | Signalling server | §5.2 | `scripts/call-server.py`, `scripts/osyr-call.service` (own account, no `/home`, `IPAddressDeny` except local, RAM only) | unit tests: one guest only, caps, TTL, end after 10 s, limits, long-poll timing, nothing on disk, no ids in its log | — |
| P3 | Guest page | P1's API (stub until merged), P2's API (stub) | `call.html`, `call.js`, `transform-worker.js`, `i18n.json` (es, en, fr, ca, de, it, pt), CSP header text | headless Chromium + Firefox (+ Playwright WebKit as Safari's stand-in) with fake audio: tone in, tone out; with a broken key: silence; a browser without transforms: refuses | P1, P2 for the end-to-end test |
| P4 | WPE WebRTC spike | §4.3 | branch with the wpewebkit override and gst/libnice packages; a report: sizes, build time, `RTCRtpScriptTransform` yes/no, mic via PipeWire | build; QEMU smoke (page loads, `RTCPeerConnection` exists); on the test laptop a call to Chrome | — |
| P5 | OSYR integration | P2/P3 contracts | `osyr/call/private.py`, window, contacts field, mail send done by the command (the model never sees the link), confirmation as 'send' with the recipient shown, ringing, Super+Alt+A/H, history, traces (`tools.log` codes only), `zones.py` for the key folder | `tests/call_private_cases.py`: no link/name/id in traces; confirm token required; two contacts same name → asks | P4 for the real window |
| P6 | Words and bench | §6 commands | `help.md` "## Calls" section, Falken/assistant instructions, bench families es+en (`call-private`, `call-link-mail`, `call-which-way`) and measure-only fr/ca/de/it/pt | bench run | P5 commands frozen |
| P7 | NAT/TURN | decision D1 | coturn config, firewall/DNS steps written for the owner, server credential minting (short-lived, HMAC) | STUN/TURN from a phone on mobile data | owner's yes |
| P8 | VPS install | P2, decision D3/D6 | install steps like osyr-sync's (unit, `/opt`, ProxyPass `/call/api/`, static `/call/`, log exclusion), backup of vhost first | from a Docker container (counts as outside); CSP checked | owner's yes |
| P9 | Android hand-off | P3 page, §5.5 | a short spec for the osyr-mobile session (read-only here) | their tests | P3 |
| P10 | Independent review | all code | Opus review given the code, not this plan's conclusions | — | P1-P5 |

### 7.1 P1 as built (10 Dec 2026)

- `usr/share/osyr/call/callcrypto.js` (ES module, browsers, workers and node 19+): link, handshake
  (`Caller`/`Guest`, `receive(msg)` returns what to send), check code, sealed signalling, `FrameSealer`/
  `FrameOpener`. **Its header is the byte-exact definition** of every value (encodings the plan left open:
  caps are an ASCII string hashed with a 2-byte length; sealed signalling nonce `side || 000000 || u64(n)`;
  frame header in RFC 9605's shortest form with KID = epoch = ctr / 2^20; counters below 2^48; replay
  window 128; a receiver derives at most one epoch ahead and only an authentic frame moves the ratchet).
- X-Wing from **@noble/post-quantum 0.7.1** (+ curves/hashes 2.4.0), vendored in `vendor/noble` (only the
  import closure of `hybrid.js`, bare imports made relative); npm integrity, tarball and file SHA-256 in
  `vendor/HASHES`. Not independently audited (self-audit of 0.6.1; ACVP reproducibility study of 0.7.0);
  0.8.0 (8 Dec 2026, rewritten ML-KEM) left for later.
- `osyr/call/callcrypto.py`: the same protocol over OpenSSL (ML-KEM-768 by ctypes, seed import and `ikme`
  for derandomized encapsulation); OpenSSL 3.5 or later.
- `tests/call_vectors.json` (made by `tests/call_vectors_make.py` from the pinned X-Wing draft-11 and NIST ACVP
  files): both implementations must give the same bytes. `tests/callcrypto_cases.py` runs Python and the JS
  in headless Chromium (no node on the VPS).

### 7.2 Integration and milestone 1 (10 Dec 2026)

- The page (P3) now runs on P1's real API: `call.js`, `transform-worker.js` are ES modules importing
  `callcrypto.js` (`Caller`/`Guest`, `receive(msg)`, `sealSignal`/`openSignalJSON`, `FrameSealer`/`FrameOpener`);
  P3's stub is gone. Blob framing inside `room.send` (the page's, base64): `0x01 || JSON` for the handshake
  messages, `0x02 || u32 n || box` for sealed signalling. All sends go through one queue, so sealed counters
  arrive in order.
- `i18n.json` "emoji" is P1's `SAS_EMOJI` (order and English names are normative), with names in the 7 languages,
  distinct within each language; the page test checks it against `callcrypto.js`.
- **P4's guard**: the mic track starts disabled (silent frames still flow) and is enabled only when the worker has
  sealed 5 frames and seen the other side's frames arrive; if not within 3 s of `connected`, the call stops with
  "this browser cannot make a private call". Tested with a pass-through transform standing in for WebKit's stub.
- `call-server.py` (P2) unchanged except that it prints the real port (`--port 0` for tests). P2's mailbox ops
  (`box.*`) differ from the plan's table (owner key for `box.wait`); fine for now, P5 follows P2's docstring.
- `tests/call_page/run.js` (headless Chromium, fake microphones) runs the REAL server on a free port behind a
  logging proxy: same 4 emoji, tone heard both ways (`totalAudioEnergy`), frames sealed and opened with none
  dropped, the server never sees the link secret, psk or media keys and reads only commit/hello/reveal/confirm
  (no SDP, fingerprint, candidate or address), the room is ended at hang-up and forgotten 11 s later; a second
  guest and a wrong link secret are refused; a broken frame key gives silence + warning; the stub transform stops
  the call; `createEncodedStreams` path; no transform API → refused before contacting the server; 7 languages.
  Firefox and WebKit not run here (only Chromium is installed for Playwright on the VPS).

### 7.3 Interface of `osyr-call-rtc` (the media helper) and P5 as built (10 Dec 2026)

**Who does what.** The handshake, the check code, the sealed signalling and the server talk run in Python
(`osyr/call/private.py`, on `callcrypto.py`: the same bytes as the page, so a browser guest and an OSYR device
interoperate). The helper does only media: WebRTC (libdatachannel), Opus, PipeWire, and sealing/opening every Opus
frame with the keys Python gives it (layout of 5.4, checked against `tests/call_vectors.json`). It never talks to the
call server and never sees the link secret. One helper process per call; `OSYR_CALL_RTC` or `osyr-call-rtc` on the PATH.

JSON lines (one object per line, UTF-8), over its stdin and stdout. stderr is for fixed words only (never a key, SDP
or address); Python keeps it in a 0600 file for the report. Closing stdin means `stop`.

| OSYR -> helper | Fields | Meaning |
|---|---|---|
| `start` | `role` ("offer" caller / "answer" guest), `keys` {`send`:{`key`,`salt`}, `recv`:{`key`,`salt`}} hex (32 and 12 bytes), `stun` [urls], `codec` "opus" | open the audio devices, make the peer connection; the offerer then emits its `sdp` |
| `sdp` | `type` ("offer"/"answer"), `sdp` | the other side's description |
| `ice` | `candidate`, `mid` | a remote candidate (empty candidate = end, ignored) |
| `mute` | `on` (bool) | stop sending voice (silence, frames still flow) |
| `stop` | - | hang up and exit 0 |

| helper -> OSYR | Fields | Meaning |
|---|---|---|
| `hello` | `version` (1) | first line, once the process is up |
| `sdp` | `type`, `sdp` | the local description to send (sealed by Python) |
| `ice` | `candidate`, `mid` | a local candidate to send (sealed by Python) |
| `state` | `state`: "connecting", "connected", "failed", "closed" | ICE/DTLS state; Python shows the call as active on "connected" |
| `stats` | `sealed`, `opened`, `dropped`, `seconds` | every 2 s: frames sealed, opened, dropped (did not open) |
| `error` | `code` (fixed word: `NO_MIC`, `NO_SPEAKER`, `BAD_KEYS`, `BAD_SDP`, `INTERNAL`) | fatal; the helper exits after it |
| `ended` | - | the helper is leaving |

Python guards the call like the page does (4.3.1): if 3 s after `connected` the helper has not reported `sealed` >= 5
and `opened + dropped` >= 1, the call stops with "cannot make a private call". Python translates browser signalling:
the page's `{"t":"sdp","d":{type,sdp}}` and `{"t":"ice","c":{candidate,sdpMid,sdpMLineIndex}}` map to `sdp` and `ice`;
`{"t":"bye"}` is the other side hanging up. Tests use `tests/fake_call_rtc.py`, a helper that follows this table.

**P5 as built (branch `calls-cli`).** `osyr call private <contact>`, `osyr call link`, `osyr call card`,
`osyr call listen` (the ring waiter), and "call Ana" going private first when she has no SIP address (D8a).
- The command makes the room on the server (`room.create` with the proof of work), the link, and starts a detached
  session process that holds the secret (stdin, never argv) and does the rest. Settings: `~/.config/osyr/call/private.json`
  (`server`, `ttl`, `stun`), or `OSYR_CALL_SERVER`; default `https://ccmai.org/call/api/v1` (not installed yet: P8).
- **The model never sees the link.** `private` sends the mail itself, through `osyr mail send` run in the same process
  (Mail's own limits and recipient rules apply; the person's yes to "send a call link to Ana (address)?" is the
  command's own CONFIRM_REQUIRED, bound to the address, and is what lets Mail take that address). Results, traces and
  the status never carry the link, the secret, the check code, an address or a name. `link` and `card` show their string
  only to a person at a terminal (and put it in the clipboard); in the chat they say it is in the clipboard.
- Ringing (5.5): the card is `osyr-call-card:v1.<base64url JSON {box, pk, name}>`; its keys are in
  `~/.config/osyr/call/secrets/private.json` (0600, folder already a secret zone). A ring is
  `0x03 || X-Wing ciphertext (1120) || nonce (12) || AES-256-GCM(HKDF(ss, "osyr-call ring v1" || ct), JSON {s, t, card})`.
  A contact's card is read from a vCard line `X-OSYR-CALL:` or saved with `osyr call card save <name> <card>`
  (`cards.json`, 0600).
- Control of a running call: a Unix socket in the runtime folder (0600) used by `osyr call answer|hangup|mute|status`;
  the state file `private.json` (no secrets, no code in what the chat gets) feeds the bar and Talk (`store.in_call`).

## 8. First milestone (one day)

**Deliverable: browser-to-browser post-quantum-encrypted voice through a call server, with the check code, and
the spike's answer on OSYR's own window.**

1. P1, P2, P3 and P4 start together (four agents).
2. **Done (10 Dec 2026, Chromium only; section 7.2).** Two headless browsers on the VPS, with fake microphones, call each
   other through `call-server.py` running **locally** (127.0.0.1, no VPS config touched); the test shows the
   same 4 emoji on both, the tone arrives, a wrong key gives silence, the server holds nothing 10 s after the end.
3. The same page opened from a phone through the owner's laptop or a tunnel, once the owner says yes to P8
   (install on ccmai.org; STUN from Cloudflare, no TURN, so no ports opened).
4. P4 answered (section 4.3.1): WPE does not do `RTCRtpScriptTransform` (stub in its GStreamer backend), so the
   desktop uses option B (libdatachannel helper); MILESTONE-0.md says so when the work starts.

Milestone 2: OSYR integration (P5, P6) with the `osyr-call-rtc` helper (section 4.3.1; new Buildroot packages
`libdatachannel` and `osyr-call-rtc`, frames sealed with OpenSSL and checked against `tests/call_vectors.json`),
ringing between OSYR devices (§5.5), Android hand-off (P9), TURN (P7, D1), install on ccmai.org (P8, D11),
Firefox/Safari runs of the page test. Milestone 3: video
(VP8/Opus, same frame encryption; needs libvpx or openh264 in the image: licence check first, no x264).

## 9. Decisions for the owner (recommendation first)

- **D1 Relay for calls that cannot go direct:** (a) own coturn on this VPS, ports UDP 3478 + ~100 UDP opened in
  Contabo, `turn.ccmai.org` without the Cloudflare proxy; (b) Cloudflare's TURN (free to 1 TB/month, sees IPs);
  (c) no relay for now (some mobile calls fail).
- **D2 First milestone's STUN:** (a) Cloudflare's (already sees the IPs); (b) wait for our own (D1a); (c) Google's.
- **D3 Who may open a call room on ccmai.org:** (a) anyone, with per-IP limits and a small proof of work (no
  accounts); (b) only OSYR devices given a token by the owner, like sync spaces.
- **D4 How long an unanswered link lives:** (a) 1 hour, single use; (b) 24 hours; (c) 10 minutes.
- **D5 Check code:** (a) 4 emoji with their names in the 7 languages; (b) 6 digits; (c) 4 words.
- **D6 Where the guest page comes from:** (a) ccmai.org through Cloudflare, as today (Cloudflare could change it;
  OSYR-to-OSYR calls are not affected); (b) a DNS-only `call.ccmai.org` with its own certificate, so only our
  server serves the code (exposes the server's IP, more work).
- **D7 Video:** (a) voice first, video in milestone 3; (b) both from the start.
- **D8 "Call Ana" when she has a phone number too:** (a) private call first, the phone only when asked;
  (b) ask every time; (c) phone first.
- **D9 Android rings with the app closed:** (a) only with an opt-in background service (no Google push);
  (b) Google's push service (Google sees when you are rung).
- **D10 Hide your IP from the other person:** (a) direct for contacts, relay-only for link calls to people not in
  contacts (needs D1a/b); (b) always direct.
- **D11 Install the call server on ccmai.org (P8) for the milestone:** (a) yes, as a new service with its own
  account like osyr-sync; (b) not yet, test locally only.

## 10. Risks

- **WPE's GStreamer WebRTC backend** has only a stub `RTCRtpScriptTransform` (P4, section 4.3.1) → option B
  (libdatachannel helper, ~3 MB), about 2-3 days more. The stub also fools feature detection in WebKitGTK
  browsers: the page must prove frames pass through its worker before the mic goes on.
- **noble-post-quantum's audit status**: not independently audited (checked 10 Dec 2026, section 7.1); if not audited, the plan still uses it (the hybrid
  keeps X25519's security if ML-KEM code is wrong) and states it in SECURITY.md; cross-checked against OpenSSL 3.6
  with vectors.
- **Older phones** without either transform API cannot do private calls (refused, never downgraded). Chrome < 86
  and Safari < 15.4 are rare in 2026.
- **Browser code trust** (section 2): Cloudflare or a taken-over server could serve bad JS to guests. D6b and the
  published hashes reduce, the check code partly detects; OSYR-to-OSYR is immune.
- **TURN ports** open the origin IP to direct traffic; coturn must be configured tightly (no relay to private
  ranges, `denied-peer-ip`, short credentials) — a classic SSRF hole otherwise.
- **SNI routing on 443** (T1b) can silently break Apache's "only Cloudflare" rule if the real IP is not passed
  with the PROXY protocol: not done without a test from a Docker container.
- **Abuse**: an open signalling service can be used by strangers; limits and D3 bound the cost (signalling is
  tiny).
- **Laptop CPU**: Opus + per-frame AES is negligible; a WPE window with WebRTC costs memory next to the model
  (to measure in P4 on 16 GB).
