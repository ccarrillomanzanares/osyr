# Private calls — plan (10 Dec 2026)

Status (v0.54.0 ships everything below: the call, verified contacts, the TURN relay, the personal call link, 5.7 and 7.8; group calls came in v0.55.0, in [GROUP-CALLS-PLAN.md](GROUP-CALLS-PLAN.md); 12 Dec 2026: v0.56.0 put every group through the forwarder, and v0.57.0, not yet released, adds the reconnect after a network change (5.8) and video and screen sharing (5.9, [VIDEO-CALLS-PLAN.md](VIDEO-CALLS-PLAN.md)); group calls, video and screen sharing, listed below as later or as non-goals, are therefore built): **milestone 1 done (10 Dec 2026): browser-to-browser post-quantum voice works end to end** on branch `calls`
(P1-P4 merged; section 7.2); the independent review's findings fixed on branch `calls-fix` (section 7.3).
**Milestone 2 started: the desktop media helper `osyr-call-rtc` is built and talks to the page (branch
`calls-rtc`, section 7.4)**; `osyr call private` (P5, section 7.5) runs on it and calls a browser end to end
(section 7.5); security review of the helper in 7.6. Server and page installed at https://call.ccmai.org (10 Dec 2026, owner's OK; branch `calls-deploy`). Owner's request of 10 Dec 2026:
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
- **The link stays in the guest's browser history.** The page removes the fragment from the address bar
  (`history.replaceState`), but the browser has already written the visited URL, fragment and all, into its
  history (and, with browser sync on, into the account's synced history; session restore keeps it too). Anyone who
  reads that history later holds the link secret. Bounds: the link is single use (a room that was joined or ended
  cannot be opened again with it, 7.3) and an unanswered link dies within 1 hour, so a late reader finds nothing
  to join and cannot decrypt a past call (keys are fresh per call, never derivable from the link alone). Advice
  for the mail text (P5): "open it in a private window if this is a shared computer".
- **Module integrity covers the page, not its worker.** The import map pins every `.js` of the page by SHA-384
  (Chromium 127+, Firefox 138+, Safari 18+; older browsers ignore it). Module workers have no import map, so
  `transform-worker.js` and the copy of `callcrypto.js` it imports are protected only by CSP `'self'` and the
  served bytes. A server that serves bad code can change `call.html` (and its pins) too: integrity guards against a
  partly changed or stale cache, not against the origin itself (that is the browser-trust limit above).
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
    S1["Apache call.ccmai.org static page\n(CSP header, pinned hashes)"]
    S2["osyr-call service :8094\nown account, RAM only\nrooms + mailboxes"]
  end
  subgraph Guest["Ana"]
    G1["phone/desktop browser\nlink https://call.ccmai.org/#secret"]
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

### 4.4.1 TURN on the VPS: install plan

Status: written 10 Dec 2026 (branch `turn`, merged for v0.54.0); coturn now runs on the VPS (`turn.ccmai.org`,
the installation is the owner's, outside this repository). The code half is done and tested
without any server: `call-server.py` issues credentials (`turn.cred`, section 5.2), the guest page
(`call.js` `turnServers()`) and the desktop (`rtc.py` `turn_ice()`) use them and fall back to STUN only when the
server has no TURN, says no, or fails. Until the owner installs coturn the server has no secret and answers
`none`, so today's behaviour is unchanged.

**Choices**

- coturn 4.6.1 from the Ubuntu 26.04 package (`apt install coturn`), as the `turnserver` user.
- Name `turn.ccmai.org`, **DNS only (grey cloud)**: the Cloudflare proxy carries HTTP/WebSocket, not TURN/UDP.
  It reveals the origin IP to anyone who resolves the name. The web stays protected (Apache takes only
  Cloudflare, with its client certificate; the 443 rule is untouched), but the 35B/Caddy on 8443 and any other
  listener must stay closed in the Contabo panel too (today only 443 is open, so nothing changes).
- **Phase 1, no certificate**: STUN/TURN on 3478 UDP and TCP, relay range UDP 49160-49200. The media is already
  sealed end to end (frame keys the relay never sees) inside DTLS-SRTP, so TURN without TLS leaks nothing new;
  TLS would only hide that a call exists and get past UDP-blocking networks (TCP 3478 does the second part for
  most of them).
- **Phase 2 only if the traces show failures on 443-only networks**: `turns:` on 5349/tcp. It needs a public
  certificate (Cloudflare's Origin CA is not trusted by phones). Port 80 is closed on purpose, so the way is
  DNS-01 through the Cloudflare API (a token that can edit DNS of the zone: an owner decision) or HTTP-01 with
  80 opened for a minute (not wanted). TURN on 443 itself is not possible: 443 on this IP is Apache (T1b).
- Credentials: coturn REST API style (`use-auth-secret`). The call server and coturn share one secret; the call
  server hands `username = "<unix expiry>:<8 random hex>"`, `credential = base64(HMAC-SHA1(secret, username))` to
  a member of a live, joined room (side + cap, 4 per side, expiry = end of the room at most 4 h + 60 s). No
  accounts, no identity in the username, a strange client without a room gets nothing.

**Ports to open in the Contabo panel (inbound, IPv4 and IPv6 if the panel asks)**

| Port | Protocol | What | Phase |
|---|---|---|---|
| 3478 | UDP | STUN/TURN | 1 |
| 3478 | TCP | TURN over TCP | 1 |
| 49160-49200 | UDP | relay ports (41: one per allocation, about 20 calls at once; widen to 49152-49251 for 50) | 1 |
| 5349 | TCP | TURN over TLS | 2, later |

Everything else stays closed. Outbound is open already. Keep 443 as is; 80 stays closed.

**DNS (owner, Cloudflare panel)**: `turn` type A, content `31.220.80.78`, proxy status **DNS only** (grey cloud),
TTL auto. Optional: `turn` AAAA `2a02:c207:2311:7361::1`, also grey (helps IPv6 mobile networks; coturn then
listens on both; then deny the v6 address as a peer too, below).

**Commands for later** (after the owner's yes; run as `ccmai`, with sudo)

```
sudo apt install coturn
S=$(openssl rand -hex 32)
sudo install -d -m 0750 -o root -g osyr-call /etc/osyr-call
printf '%s\n' "$S" | sudo install -m 0640 -o root -g osyr-call /dev/stdin /etc/osyr-call/turn-secret
# write /etc/turnserver.conf from the config below (static-auth-secret=$S), then:
sudo chown root:turnserver /etc/turnserver.conf && sudo chmod 0640 /etc/turnserver.conf
sudo systemctl edit coturn          # the sandbox drop-in below
sudo systemctl enable --now coturn
# call server: a drop-in for osyr-call.service
sudo systemctl edit osyr-call       # LoadCredential + ExecStart, below
sudo systemctl restart osyr-call
```

`/etc/turnserver.conf` (0640 root:turnserver; the secret lives here and in `/etc/osyr-call/turn-secret` only):

```
listening-port=3478
listening-ip=31.220.80.78
relay-ip=31.220.80.78
min-port=49160
max-port=49200
realm=turn.ccmai.org
fingerprint
use-auth-secret
static-auth-secret=<the secret>
secure-stun                 # no unauthenticated STUN answers: no reflection helper for spoofed UDP
no-rfc5780
no-stun-backward-compatibility
no-tcp-relay                # TURN is for UDP voice; no RFC 6062 TCP connections out of the VPS
no-multicast-peers
no-loopback-peers
no-cli
no-software-attribute
stale-nonce=600
# quotas: one call = 2 allocations (one per side) with their own credential
user-quota=2
total-quota=60
max-bps=64000               # bytes/s per allocation (about 512 kbit/s; voice needs about 60 kbit/s); raise for video
bps-capacity=2000000        # bytes/s for the whole server (about 16 Mbit/s)
# peers a caller may NOT make the relay talk to (the classic TURN SSRF hole)
denied-peer-ip=0.0.0.0-0.255.255.255
denied-peer-ip=10.0.0.0-10.255.255.255
denied-peer-ip=100.64.0.0-100.127.255.255
denied-peer-ip=127.0.0.0-127.255.255.255
denied-peer-ip=169.254.0.0-169.254.255.255
denied-peer-ip=172.16.0.0-172.31.255.255
denied-peer-ip=192.0.0.0-192.0.0.255
denied-peer-ip=192.168.0.0-192.168.255.255
denied-peer-ip=198.18.0.0-198.19.255.255
denied-peer-ip=224.0.0.0-255.255.255.255
denied-peer-ip=31.220.80.78
denied-peer-ip=::1
denied-peer-ip=::
denied-peer-ip=fc00::-fdff:ffff:ffff:ffff:ffff:ffff:ffff:ffff
denied-peer-ip=fe80::-febf:ffff:ffff:ffff:ffff:ffff:ffff:ffff
denied-peer-ip=::ffff:0:0-::ffff:ffff:ffff
denied-peer-ip=2a02:c207:2311:7361::1
# logs: no addresses. Default level only logs session lines with IPs, so send them nowhere;
# turn `verbose` on and a log file only for a debugging hour, then remove it.
no-stdout-log
log-file=/dev/null
```

Sandbox drop-in (`/etc/systemd/system/coturn.service.d/sandbox.conf`): `NoNewPrivileges=yes`,
`ProtectSystem=strict`, `ReadWritePaths=/var/lib/turn`, `ProtectHome=yes`, `PrivateTmp=yes`, `PrivateDevices=yes`,
`ProtectKernelTunables/Modules/ControlGroups=yes`, `ProtectProc=invisible`, `RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX`,
`RestrictNamespaces=yes`, `LockPersonality=yes`, `MemoryDenyWriteExecute=yes`, `SystemCallFilter=@system-service`,
`CapabilityBoundingSet=` (empty: all ports are above 1024), `MemoryMax=256M`, `TasksMax=128`, `LimitNOFILE=4096`.
(Check `systemd-analyze security coturn` after; the 26.04 unit may already set some.)

Call-server drop-in: `LoadCredential=turn-secret:/etc/osyr-call/turn-secret` and
`ExecStart=` (empty, then) `... serve --port 8094 --max-waits 60 --turn-secret-file %d/turn-secret
--turn-url turn:turn.ccmai.org:3478?transport=udp --turn-url turn:turn.ccmai.org:3478?transport=tcp`. (`%d` is
the credentials directory; the secret file is not readable by anyone else.) The call page and Apache need the new
`call.js` pin and CSP hash from this branch (`scripts/call-page-pin.py` already rewrote `call.html`, `csp.txt` and
`osyr-call-apache.conf`), so the installed Apache snippet must be refreshed at the same time.

**fail2ban: not needed.** There is no password to guess (a 256-bit shared secret, credentials expire with the
room); abuse is bounded by quotas. Rate limits for asking credentials are in the call server (4 per side per room,
the per-visitor limits, a room must exist and be joined).

**Tests to run once installed** (from a Docker container or the laptop, never from the VPS itself, where "local"
is exempt from some rules): (1) `turnutils_uclient` with a credential from `turn.cred`: allocation works, an
allocation to 127.0.0.1, 10.0.0.1, 172.17.0.1, 169.254.169.254, `[::1]` and 31.220.80.78 is refused 403; (2) an
expired username (`<past>:x`) and a wrong password are refused 401; (3) a fifth credential in a room gets 429;
(4) STUN with no credential gets no answer (`secure-stun`); (5) a phone on mobile data to a laptop, forced relay
(a test-only relay-only switch, not in the page yet: D10), both a page call and a helper call; (6) `ss -ulnp` shows only 3478 and the relay
range; `nmap -sU` from outside sees nothing else; (7) a helper call through the relay (libdatachannel v0.23.2's `IceServer(url)` was read: it splits `user:pass@host` with a regex and percent-decodes both, so the encoded `:` and `+/=` are right; only the real call proves it).

**Cost.** Opus CBR 32-40 kbit/s of payload, plus per packet (50/s) RTP 12 + SRTP tag 10 + our frame tag + UDP 8 +
IP 20 + TURN channel header 4, about 55-60 kbit/s on the wire per direction. A relayed call crosses the VPS four
times (a in, b out, b in, a out): about 120 kbit/s **out** and 120 kbit/s in, so about 54 MB/h out (108 MB/h both
ways). 1000 relayed call-hours a month would be about 54 GB out. The 1-in-5 calls that need the relay, for a
single user, are a few GB a year. The owner should read his plan's traffic line in the Contabo panel (not
checked: I have no access) but at this size it cannot matter; the 16 Mbit/s `bps-capacity` also caps the worst case at
about 5 TB/month if someone saturated it for a whole month, which `total-quota=60` and the room-bound credentials make hard.

**What changes for D10 (hide your IP from the other person).** With a relay, "relay-only" becomes possible
(`iceTransportPolicy: "relay"` in the page, only relay candidates in the helper): the other side then sees the VPS's
address, never yours; our server sees both addresses (it already sees the setup's) and nothing else. Costs: every
packet crosses the VPS (the ~54 MB/h above, plus latency of the detour), a dead relay means no call (fail closed,
never fall back to direct), and calls then depend on the relay's 20-call capacity. Not built yet: D10's wording
decides when (default direct for contacts, relay-only for link calls to non-contacts); the credentials are already
there for it, so it is a small page/helper switch after D1a is installed. Also note: even in the default direct
mode, a call that falls back to the relay already hides each side's address from the other.

**Decisions for the owner (D1a installs this)**

1. Yes to D1a (own coturn) over D1b (Cloudflare TURN: no install, but a Cloudflare token and 1 TB free).
2. Contabo panel: open 3478/UDP, 3478/TCP and 49160-49200/UDP (phase 1). Nothing else.
3. Cloudflare DNS: `turn` A 31.220.80.78, DNS only (grey). AAAA 2a02:c207:2311:7361::1, DNS only, optional.
4. Phase 2 (TLS on 5349) later, with a Cloudflare DNS-edit token for DNS-01, or never (3478/TCP only).
5. D10 default after the relay exists (a) or (b).

## 5. Protocol (version 1)

### 5.1 The link

`https://call.ccmai.org/#v1.<s>` with `s` = 32 random bytes, base64url (a host of its own: section 7.3, finding 4). The part after `#` never leaves the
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
| `pow.challenge` | — | `challenge` (expiry, random, HMAC; 2 minutes), `bits` |
| `room.create` | `room, join_hash, ttl` (≤ 1 h), `challenge`, `pow` (D3) | `ok` / `exists` (also: a spent link) / `limit` |
| `room.join` | `room, join` | `ok` (first time) / `gone` |
| `room.peek` | `room, join` | `waiting` / `gone` (v0.62.0, ring mode, 5.10): read only, nothing set or stored; a wrong `join` and an unknown room cost a wrong guess like `room.join`, and an unknown room is never told apart from a joined or ended one |
| `room.send` | `room, side ("a"/"b"), cap, seq, blob` (≤ 8 KB, base64) | `ok` |
| `room.recv` | `room, side, cap, after` | messages of the other side after `after`, or `[]` at 25 s |
| `room.end` | `room, cap` | room and its messages dropped now |
| `turn.cred` | `room, side, cap` | time-limited TURN credentials (section 4.4.1), room members only; `none` when the server has no TURN |
| `box.open` | `box_hash`, `pow` | a mailbox for rings (OSYR devices; `box` known only to the device and its contacts) |
| `box.ring` | `box, blob` (sealed to the owner, section 5.5) | `ok` / `limit` |
| `box.wait` | `box, after` | rings, or `[]` at 25 s |

`cap` is a per-side random token returned by create/join, so only the two sides post and read. Limits: rooms and
rings per visitor (IPv4 address or IPv6 /48) per hour, messages per room side (64) and bytes per room (64 KB), blob
size, long polls (one per room side and per box, 8 per visitor, 3000 in all), held message bytes (96 MB), rooms in
RAM (10 000). A room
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
  The plaintext is **padded**: `u16(length) || frame || zeros` to a multiple of 128 bytes, so every voice frame
  (Opus up to 126 bytes) is 144 bytes plus the header on the wire, whatever was said (Opus VBR frame sizes leak
  words; review finding 3). The header length depends only on the counter. Both sides also ask for `cbr=1;usedtx=0`
  in the SDP.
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

### 5.6 Identity of OSYR devices (verified contacts, v0.54.0)

A ring is between two cards: the caller knows the card it rings, the one rung learns the caller's card from the ring.
Both then prove they hold their card's key, inside the call's sealed signalling, after step 5 of 5.3:
- each side sends `{"t": "id", "ct"}` with `ct, ss = XWing.Encaps(other's card key)`;
- on the other's `id`: `ss_in = Decaps(ct, own card seed)`, then `{"t": "idok", "mac"}` with
  `K = HKDF(ikm = ss_ab || ss_ba, salt = k_conf, info = "osyr-call id v1" || th || SHA-256(cardA) || SHA-256(cardB))`
  and `mac = HMAC(K, "osyr-call id ok v1" || side)`;
- the helper gets the media keys only once the other's `mac` checks; a wrong one, or none within 15 s, ends the call
  (`IDENTITY_FAILED`). Only the holder of the card's seed can open `ct`, and `K` depends on `th`, so the proof is bound
  to this call and to the check code the two people compare: confirming the emoji once vouches for that card key.
- a call can also end before the other's proof is read: its hang-up or `bye` (handled before the proof), or a
  `room.end`, which empties the room's queues (a wrong proof not yet read is lost with them). Whoever wants to avoid the
  warning can always do this, so once the keys exist such a call is never shown as a plain end or a bare code: "The call
  with Ana ended before it was verified." (no accusation). On a card ring: `CONNECTION_LOST` says both ("The connection
  was lost and could not be restored." and that sentence; a `bye` with `lost` is the other side's claim);
  `IDENTITY_FAILED` keeps its warning, and `NOT_SECURE` (something wrong did arrive: a proof of the wrong size, a
  message that does not open, a signal before the proof) shows the same warning, with its reason and trace unchanged;
  after the person's own hang-up, the plain end notice. A ring by mail says the sentence however it ended (5.10). A call
  that ends before the keys (no check code yet) is shown as before: the ring notice had already said "Private call from
  Ana (not yet proven to be their key)".
The check code (5.3 step 6) is unchanged, so the page's bytes are too; a link call (a browser guest) sends no `id`.

### 5.7 The personal call link (v0.54.0)

A person's own link, kept and shared like a phone number, so that someone **without OSYR** can call them from a
browser: `https://call.ccmai.org/#r2.<L>.<C>`, `L` = 32 random bytes, `C` = the first 16 bytes of SHA-256 of the
link's **own** X-Wing public key `pk` (made with the link from a seed of its own, never the call card's key), both
base64url (66 characters after `#`). As in 5.1 the fragment never leaves the browser. From `L || C` (HKDF-SHA256,
salt empty):
- `lid = HKDF(L || C, "osyr-call link id v2", 16)` — the only id the server knows. It is not the mailbox `box` (5.5):
  holding the link never gives the card, and rotating the link cuts its holders off without a new card.
- `lkey = HKDF(L || C, "osyr-call link key v2", 32)` seals the **link card** the server keeps for the browser:
  `nonce (12) || AES-256-GCM(lkey, nonce, JSON {"pk": b64url(link key), "name", "hours"}, AAD = "osyr-call link card v2" || lid)`.
  `name` is the name the person chose to show (optional, empty by default), `hours` `[from, to]` whole hours of their
  own clock, or null. The server stores it and cannot read it (no name, no key). The page **refuses a card whose
  `pk` does not hash to `C`**: someone who knows an old link (and so its `lkey`) and gets its id set on a mailbox of
  their own can never make the page ring anybody but the owner.
- The link's own key pair means a ring is a link ring **by construction**: it opens with the link's key or not at
  all, so a link ring can never pass as a contact's ring, nor the reverse. Rotating makes a new key pair.

Server (new ops; nothing of 5.2 changes, so older clients keep working):

| op | body | result |
|---|---|---|
| `link.set` | `box, key, link, blob, own` | the owner of the box (its `key`, as `box.wait`) sets its **one** link: the old one, if any, stops at once; `ok` / `gone` / `exists`. `own` = HKDF(link seed, "osyr-call link owner v1", 16): the server keeps only its SHA-256 |
| `link.off` | `box, key` | the box has no link any more; `ok` / `gone` |
| `link.get` | `link` | `ok` + the sealed link card / `gone` (a miss counts as a wrong guess, as a wrong join) |
| `link.ring` | `link, blob, challenge, pow` | the blob goes into the box's rings, **living 60 s**; proof of work on `lid`; `ok` / `gone` / `limit` |

Limits on `link.ring`: per link and visitor 3 a minute and 20 an hour, under 10 a minute and 60 an hour per link (one
visitor cannot use up a link for everybody else), per visitor the rings limit of 5.2, at most 16 pending rings per box
(5.2). A link lives as long as its box. A link id that stops (rotated, off, or its box forgotten) stays **retired**
for 30 days: nobody can set it again but the same `own`, the owner coming back after the box was forgotten. Link
cards count in the server's memory cap. `box.wait` marks a ring that came through the link with `"link": true`
(older clients ignore the field); OSYR opens those with the link's key only, and the others with the card's key only.

The call (the browser is side a, OSYR side b; the handshake, check code and frames are 5.3-5.4 unchanged):
1. The page reads the fragment, removes it from the address bar, derives `lid`/`lkey`, gets and opens the link card,
   and shows "Call <name>" (or just "Call") with one button; outside the person's hours it says when they take calls.
2. On the button: microphone, a fresh link secret `s`, `room.create` (5.1, its own proof of work, ttl 120 s), then
   `link.ring` with `0x03 || ct || nonce || AES-256-GCM(HKDF(ss, "osyr-call ring v1" || ct), JSON {s, t})`,
   `ct, ss = XWing.Encaps(pk)`: the ring format of 5.5/7.5, sealed to the link's own key, so the server cannot read
   `s`. No `card` field: the caller has none.
3. `osyr call listen` opens the ring. A ring that opens with the link's key is a **link ring**: it counts only while
   that is the person's current link (a rotated or turned-off link's ring does not open, even if a server forwarded
   it) and its hours allow it; any `card` in it is ignored, the caller is "someone through your call link" (never a
   name from the caller), and the call has **no identity proof** (5.6): it is a link call, the 4 emoji are the only
   check. A ring to the card key is the OSYR-to-OSYR path of 5.6 and needs that card's key, as before.
4. Answer (`osyr call answer`, Super+Alt+A): OSYR joins the room as side b and the call goes on as any link call.
   Decline (Super+Alt+H), or a ring outside the hours: OSYR joins and ends the room at once, and the page says the
   person did not take the call. No answer in 60 s: the page ends the room and says so.

What each party learns: the server, a `lid` mapped to a box, a sealed card, that the link rang (time, the caller's IP
as for any room) — no name, no key, not the room secret. The person: that someone holding the link called. The
caller: the name the person chose to show, and the hours. The assistant: nothing: `osyr call mylink` shows the link
(and a QR code) only to the person at a terminal or in a window, and puts it in the clipboard (sensitive).

Commands (all take the chat's generic question, like `card`): `osyr call mylink` (show; made the first time, with the
card and its mailbox), `mylink new` (rotate), `mylink off`, `mylink name <text>|off`, `mylink hours HH-HH|off`. Kept in
`~/.config/osyr/call/secrets/mylink.json` (0600: the link secret, the link's key seed, the id, name and hours). A
rotation writes the new link there first, keeping the one before as `prev` (its rings still open), then switches the
server, then drops `prev`; if the server refuses, the file goes back as it was. The window with the QR code has the
app id `osyr-secret`: while it is open, `look` and `osyr ui screenshot` refuse, as for the password vault's windows. The listener must be on (`osyr-call-ring`, opt-in) for it to ring.

Accepted limits: anyone holding the link can ring (the reason for rotation, hours and the limits); a browser caller
trusts the page the server sends (section 2), as any link guest; the ring's time `t` is the caller's clock, so the
60 s lifetime is the server's, and OSYR only refuses rings older than 10 minutes.

### 5.8 Reconnecting after a network change (owner's decision of 11 Dec 2026, branch `reconnect`)

A call survives a change of network (wifi to mobile data, a short drop): within a window of 45 s
(`RECONNECT_S`/`RECONNECT_MS`) the two sides make a new media connection and go on with the SAME keys and frame
counters; after it the call ends cleanly with "lost" (`CONNECTION_LOST` for the assistant). Before, the page retried
the forwarder 3 times and OSYR ended the call.

**1:1 (OSYR and browser, every pair).** Each side's first `sdp` carries `"r": 1`; rejoin is used only when both
sides announced it and the call had connected once (a call that never had a path still ends at once with
`ICE_FAILED`) (an older side ignores the field; Python's `clean_signal` rebuilds messages from known fields
only). There is no ICE restart (libdatachannel cannot do it): each attempt is a new peer connection, a *leg*. Side a
(the offerer) sends sealed `{"t":"sdp","d":offer,"leg":L}`; side b asks with sealed `{"t":"rejoin","leg":L}` and
answers an offer of a higher leg with a new connection; ICE candidates carry `leg` and those of another leg are
dropped; a later leg's candidates go in batches (`{"t":"ice","cs":[..up to 16],"leg":L}`: OSYR sends them 0.4 s after
the first, the page puts them in its sdp), so a leg costs a few sends and the room's budget lasts many drops. A leg not connected within 12 s (`LEG_S`) is followed by the next. Broken = the connection "failed", or
"disconnected" for 0.5 s (OSYR) / 1.5 s (page); the helper reports "disconnected" itself when no packet arrived for
2.5 s (voice is CBR, so silence means a broken path; libjuice alone would wait 30 s). A later leg counts as connected
only once media arrive on it. When the window ends, the side that gives up sends sealed `{"t":"bye","lost":true}`, so
the other ends with "lost" too. Keys: the page's worker keeps one sealer/opener per direction across legs and the
helper keeps them across its `restart` op; no new handshake, no new use of the link. Signalling waits out the drop:
failed polls and sends are retried within the window with the same `seq` and blob, which the server answers "ok"
without queueing twice (it keeps only a SHA-256 of each side's/member's last send for that, not the blob); a sealed message whose counter was already
opened is skipped. `room.send` allows 192 sends per side and 192 KB per room (64 and 64 KB before).

**Groups.** Through the forwarder: a connection that fails, or stays "disconnected" while someone else is in the
epoch, is made again with a FRESH ticket (`group.sfu` gives one only to a present member, so a removed member never
comes back this way; the forwarder replaces the slot's old leg and refuses a kicked slot for 300 s) and a new
helper/page connection, every 12 s within the window; "none" from `group.sfu` while the forwarder is down counts as
a network failure. In the mesh (fallback) a broken pair makes a new connection the same way as 1:1 (`page.sdp` with
`leg`, `page.rejoin`), only between members of the current roster, over their sealed pair. Group sends and polls
wait out the drop as above.

**What the server learns that it did not before:** that a call had a drop (more sealed messages, their timing), and
the new address the side comes back from. Keys, epochs and who may be in the call are unchanged.

**UI.** The page shows "reconnecting" (`reconnecting`, `g_reconnecting`) and, on failure, `lost`, in the 7 languages;
OSYR's state is `reconnecting`, the trace has `reconnecting`/`reconnected`, a notice says so (7 languages) and the call
window says it.

**Tests.** `tests/call_reconnect_cases.py` (helper↔helper with the test-only `test_block` op of a host build with
`OSYR_RTC_TESTS`, never in the image: a 6 s drop comes back; a permanent one ends "lost" at ~45 s; without rejoin
nobody tries; eight drops in one call, then a normal hang-up), `tests/call_page/reconnect.js` (page↔page and OSYR↔page through a local coturn that is killed and
restarted; the permanent case), `tests/call_page/group_reconnect.js` (two pages and an OSYR member through a real
`osyr-sfu` that is stopped and started again: fresh tickets, same code, everyone hears again, no frame dropped; the
permanent case; the mesh through a coturn that restarts). Not tested yet: an OSYR member in a mesh pair that drops.

### 5.9 Video and screen sharing (11 Dec 2026, branch `videocalls`)

The full design is [VIDEO-CALLS-PLAN.md](VIDEO-CALLS-PLAN.md); what it changes here:

- A side that can do video says so in its handshake capabilities (`caps` "codec=opus;video=vp8", in `hello` and
  `reveal`, so before the offer; the server sees that word and nothing more), and its first sealed `sdp` carries
  `"v":1`. The offerer adds the video m-lines **only when the other side's caps said video**: an older page, OSYR or
  app gets exactly the voice-only offer it knew (fix of 11 Dec 2026: the Android app's audio page took a video m-line
  for a second voice channel and hung up; tests/call_page/compat.js checks old <-> new both ways).
- The offerer adds two VP8 video transceivers (camera, screen) at the start, so turning a camera on is
  `replaceTrack` and never a new offer/answer; their header extensions are removed except transport-cc.
- A new sealed signal `{"t":"video","cam":bool,"share":bool}` says what each side shows (for the notices).
- Video frames are sealed like voice frames (5.4) with keys derived from the same direction keys, one per track
  (`"osyr-call track key v1"||t`, t=1 camera, t=2 screen) and their own counters, so no nonce repeats; a 10- or 3-byte
  synthetic VP8 prefix stays clear; the sealed frame is padded to buckets. Counters live across reconnect legs (5.8).
- Each track has its own guard: no sealed frames within 3 s turns that track off (`video_not_private`); the voice
  goes on.

### 5.10 Ring mode by mail (v0.62.0, branch `ringmode`)

Status: **R0, R1 and R2 built** (server op, sender, pair ring key, tag, several cards per contact; the mailbox
watcher on OSYR, its command and unit: "The receiver's half (R2) as built" below); **R3 (the phone) not built**. The design is the ring mode plan (RING-MODE-PLAN.md in the
osyr-mobile repository, 17 Dec 2026) with its "Decisions" and "Security review" sections, which win over its earlier
text: only verified contacts can ring by mail (no "known address" level at all).

- **`room.peek {room, join}`** (5.2): `waiting` while the link's room waits for its guest, `gone` for anything else.
  A ringing device asks it every few seconds and stops at the first `gone` (the caller hung up, or another of the
  person's devices answered). Read only: the room is not joined, nothing is stored, the log has counts. The join is
  checked for any room the server holds (waiting, joined or ended), and a miss costs a wrong guess; an unknown room
  costs one too: the answer and its cost never tell an unknown room from a gone one to someone without the join.
  Client: `private.peek_room(server, secret)`. A watcher stops at the first `gone` (a room forgotten 10 s after its
  end is unknown, so asking on would cost wrong guesses).
- **Pair ring key** (`rtc.Peer.pair_ring_key`, `ringkey.py`): `P = HKDF-SHA256(ikm = ss_ab || ss_ba, salt = k_conf,
  info = "osyr-call pair ring v1" || th || SHA-256(pk_a) || SHA-256(pk_b), 32)`, the inputs of the identity proof of
  5.6 with another label, so only the two card holders of a call can compute it and it is fresh per call (both
  encapsulations are). `kid = SHA-256("osyr-call pair kid v1" || P)[:8]`. A session keeps P in memory and stores it
  **only for a verified card**: at once when the contact is verified, else when the person confirms the emoji in
  that call (`Session.keep_pair_key`). Kept in `~/.config/osyr/call/secrets/pairkeys.json` (0600, the 0700 secrets
  folder, `store.write_private`; sealed by the file key on the phone), newest 3 per card, each with the fingerprint
  of this device's own card at the time (an entry made with another card of this device is dropped). Deleted with
  the card's mark: `osyr call unverify`, a changed key (`trust.state` -> changed), another main card verified or saved
  in its place. Never synced; never in a result, a state file, a trace or a log.
- **Tag**: an invitation mail to a verified contact carries one `X-OSYR-Ring` header per card of that contact that has
  a pair key, at most 4: `v1.<kid b64url 11>.<t 10 digits>.<voice|video>.<mac b64url 22>`, `mac =
  HMAC-SHA256(P, input)[:16]` over 146 fixed-size bytes: `"osyr-ring mail v1"` (17) || kid (8) || t (u64 big-endian,
  8) || kind (1: 0x01 voice, 0x02 video) || room (16) || SHA-256(recipient address, stripped, lower case) (32) ||
  fingerprint of the sender's card (32) || fingerprint of the recipient's card (32). The two fingerprints in
  sender-then-recipient order are the direction (review point 3): a tag never checks the other way round. The
  fingerprint is `trust.fingerprint` (`SHA-256("osyr-call identity v1" || pk)`). `ringkey.ring_tag_make` builds it
  and checks its own output against the strict pattern `v1\.[A-Za-z0-9_-]{11}\.[0-9]{10}\.(voice|video)\.[A-Za-z0-9_-]{22}`;
  `ringkey.ring_tag_check(values, keys, room, recipient, me_fp)` (for R2) parses with the same pattern first (only
  spaces and tabs around a value are forgiven; canonical base64url only; a value over 128 characters or more than 4
  values -> nothing), looks the kid up among this device's keys, compares in constant time and returns `{"card",
  "t", "kind"}` or None. Freshness, trust state, seen-set, limits and only then `room.peek` are the watcher's (R2).
- **How the header reaches the mail**: `osyr call private <contact>` (mail route) computes the tags itself and gives
  them to Mail in the send request's `_meta` (`"osyr/ring"`), which `falkencli.run(..., meta=)` passes through
  `falken.host._call(request_meta=)` on the Mail app's stdin. It is never an argument of `mail.send`: neither a
  command word nor a chat tool argument can set a header (checked). Mail refuses (nothing sent, `BAD_RING_TAG`) a tag
  that does not match the same pattern, more than 4, or a mail with tags to more than one recipient. The audit log
  and Mail's sent log never hold a tag; the trace says only how many.
- **Video**: `osyr call private <contact> --video` sends the same invitation saying "video call" (subject and first
  sentence, 7 languages, `private.RING_WORDS`) and tags it `video`. The camera still turns on only by the person's own
  act during the call (VIDEO-CALLS-PLAN 7.1).
- **Several devices of one contact** (review point 2), the smallest storage change: a contact keeps ONE main card
  (`cards.json` or their vCard) and a card ring goes there exactly as before. Up to 3 more cards, one per other
  device, are saved with `osyr call card save <name> <card> --device` (the person's alone, asked at a terminal; the
  assistant gets `USER_ONLY`, because such a card is never `changed` for a verified contact) in
  `~/.config/osyr/call/morecards.json` (0600, `{name: [card, ...]}`): a call from one of them gets the contact's name (`name_of_card`) and is `new` or `verified`,
  never `changed`. Verifying such a call adds its fingerprint to the contact's entry in `verified.json` as `"more":
  [fp, ...]` (an entry without it reads as before). `trust.ring_cards(name)` (the verified main card, then the
  verified other devices) is the list an invitation carries tags for.
  `osyr call card devices <name>` lists them (number and verified or not; the start of each fingerprint only at a
  terminal); `osyr call card remove <name> <n | fingerprint start> --device` (the person's alone, like save) drops
  one: its card, its fingerprint in `"more"` and its pair keys. The name in these three commands (17 Dec 2026,
  `privatecli.contact_name`): a name that already keys a main card, a device card or a verified mark is used as typed;
  otherwise a first name is enough when one contact matches (as `private` and `mailring always` find it), several
  matches are refused, never guessed, and a name that is no contact stays as typed. Nothing stored is renamed or merged.
- **Promotion rule** (review of 17 Dec 2026): `osyr call card save <name> <card>` (the main card; the assistant may
  run it) takes the card out of the other devices if it was one, and the old main card's pair keys go in every
  case. If the new main card had been verified **by a call of its own** (it was in `"more"`), it becomes the
  verified main card and the old main mark is dropped (the answer says so). Otherwise the old mark becomes
  `changed` (the warning of every next call until the person compares the emoji with the new card), and nothing
  is verified. Saving a card never makes a contact verified by itself. A key that is the contact's main card in
  `cards.json` is always marked as the main card, never as another device.
- **Key lifecycle**: every change of a mark and of the pair keys runs under one exclusive lock
  (`flock` on `secrets/pairkeys.lock`, `ringkey.locked()`), and the keys go **before** the mark is written away
  (unverify, `changed`, a new main card, a removed device): a failure leaves the mark and its keys, never keys
  without a mark. A key is kept only for a card that is a verified card of some contact at that moment
  (`trust.remember_pair`, under the same lock), and keeping one drops the keys of every card that is not
  (orphans). A write that fails while a call checks the other side's key is warned as `changed` with the trace
  code `CALL_TRUST_WRITE_FAILED`. The yes of `osyr call private` is bound to the kind: a yes to a voice invitation
  is not a yes to `--video` (and the question says VIDEO).
- An address beyond ASCII (IDN or not) gets no tag and no tag checks for it (one spelling only; such an invitation is
  an ordinary mail).

**Notes for R2 (the watcher), from the review:**
- It must check itself that the card `ring_tag_check` returns is still in `trust.ring_cards` of a contact (a key
  could outlive its mark only through a failure; never rely on that not happening), and name the contact from that.
- Order: tag, freshness and the seen-set **before** any `room.peek`; stop peeking at the first `gone`. Keep a peek
  budget well under the server's wrong-guess limit (10 per 60 s per address, shared with `room.join`): a replayed old
  tagged mail for a room already forgotten costs a wrong guess per peek, and a flood of them must not block the
  person's own calls.
- `ring_tag_check` returns the tag's `t` and `kind`; a value that cannot be a tag for this mail is skipped, the
  others still count.
- Privacy, to say in help.md and the consent text: the `kid` stays the same between two verified calls, so the
  provider can link invitations from the same person until the next verified call; the number of `X-OSYR-Ring`
  headers tells how many verified devices the recipient has (up to 4); `room.peek` lets whoever holds a link see
  whether the invitation was answered, without joining it.

**The receiver's half (R2) as built** (`osyr/call/mailring.py`, `mailringcli.py`, `osyr-mail-ring.service`,
`/usr/lib/osyr/osyr-mail-ring`; tests `tests/mailring_cases.py`):
- **Off by default.** `osyr call mailring on` is the person's alone at a terminal: it shows the consent text (the plan's
  6.1 with its review point 9 and the privacy notes above; 7 languages, `private.MAILRING_WORDS`), offers quiet hours
  23-07 (unchecked), writes `~/.config/osyr/call/mailring.json` and enables the user unit. The assistant gets
  `USER_ONLY` for `on` and for anything that makes the device ring more (quiet hours off or shorter, a mute lifted or
  shortened, `always <contact>`); `status`, `off`, a longer mute, wider quiet hours and `always remove` are free.
  The watcher also exits at once when that file says off (an enabled unit alone is not consent).
- **The mailbox**: a second IMAP connection with Mail's own rules (`mail_net.load_account` refuses an account file that
  is not the person's 0600 file; `tls()`/`imap_login`: TLS, certificate checked, no plain text), `EXAMINE INBOX` only,
  IDLE re-issued every 9 minutes (`imaplib` IDLE of Python 3.14), a look every 60 s without IDLE (status "polling").
  Per new mail: `UID FETCH (UID INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM X-OSYR-RING CONTENT-TYPE
  CONTENT-TRANSFER-ENCODING MIME-VERSION)]<0.16384> BODY.PEEK[TEXT]<0.16384>)`: no flag changes. The partial fetch is
  a request, not a limit, so against a hostile server what holds is `mailring._guard`: a literal announced above 64 KB,
  or more than 4 MB read for one command or one wait, drops the connection (`MAILRING_TOO_BIG`; that mail is skipped,
  then the backoff); untagged answers are dropped after each command; the unit has `MemoryMax=256M`. Nothing a server
  sends ends the watcher: a date, a FETCH answer or a mail it cannot read is traced (`MAILRING_BAD_FETCH`), skipped
  (the last UID moves past it) and the watching goes on; TCP keepalive notices a dead connection in about two minutes;
  the reconnection backoff (30 s doubling to 15 minutes) starts again after any session that opened INBOX. `To`
  is not fetched (the recipient is always the logged-in account). Catch-up after a (re)connection: UIDs above the last
  one, the newest 50, none that arrived more than an hour ago (the others are skipped without their bodies); a new
  `UIDVALIDITY` starts over from the newest 50 (the seen-set stops a second ring). The password is read from Mail's
  file for each login and dropped (`acc.clear()`); the process is not dumpable (`PR_SET_DUMPABLE 0`, the vault's
  `secure.harden`) and the unit has `LimitCORE=0`, `NoNewPrivileges=yes`.
- **The order of checks** (`Watcher._consider`; nothing reaches the call server before step 10): 1. 1-4 raw
  `X-OSYR-Ring` values (never decoded: an encoded-word is no tag), one of the strict pattern; 2. its kid among this
  device's pair keys, and the mail not from the account's own address; 3. exactly one call link of the configured
  server in the plain-text part (`get_body(("plain",))`; HTML-only, two links or another server: nothing); 4. the MAC
  (`ring_tag_check`, the account's address, this device's card); 5. that card a verified ring card of a contact now
  (`verified_contact`: `trust.ring_cards`, the name and the card text from cards.json, morecards.json or the contacts);
  6. the tag's time at most 120 s after INTERNALDATE (else nothing); a tag that fits the provider's time but is more
  than 120 s ahead of this clock means this computer's clock is behind: a missed call (`MAILRING_CLOCK`), and `status`
  says "the clock may be wrong" (also after two `BAD_TIME` in a day); 7. the persisted seen-set (SHA-256 of the room,
  2 h; when the state file cannot be read at start, or written, it fails closed: every tag older than the watcher's
  start counts as seen, persisted as `closed_before`, and `status` says so), then fresh (180 s; older and under an hour: a missed call); 8. persisted limits (3 per contact in 10 minutes,
  6 an hour, 12 an hour over all; beyond: "Ana tried to call you N times", quietly); 9. mute and quiet hours (a contact
  on the "always" list skips both, not the limits); 10. `room.peek` within a budget of 5 a minute: `gone` -> nothing;
  a server that cannot tell (`bad op` from an old server, no network, a limit) -> it rings all the same and `status`
  says "cannot tell"; 11. the ring.
- **Ringing** (one owner): handed to the running card listener over its control socket (`ring_mail {s, fp, kind, t}`;
  every connection's peer uid is checked, `private.peer_uid`; the listener checks the card and the time again and takes
  the name from the contacts, never from the message, `mailring.handoff_info`, and keeps a seen-set of rooms of its own
  in memory; a listener that is there but does not answer within 3 s is left alone for 5 minutes, its rings missed
  calls meanwhile, never a second ringing owner), else a `private.Listener` of the
  watcher's own, with the control socket only while it rings. The notice says "Private (video) call from Ana · verified
  contact · invitation by mail", the keys and `osyr call answer` are a card ring's. While it rings, `room.peek` every 3
  s; the first `gone` stops it (`MAILRING_GONE`); declining ends the room at once. On answer the call runs the 5.6 proof
  with that card. Only a proof MAC that ARRIVED and was wrong (`rtc.Peer.id_outcome() == "wrong"`) ends the call
  with "could not prove" and deletes that card's pair keys (review point 8). A proof that never came (none within
  `rtc.ID_S`, the other side's bye, an end sent by the call server, the network) proves nothing either way: the call
  ends with "The call with Ana ended before it was verified." and the keys stay. Busy (ringing or in another call) ->
  a missed call.
- **Missed calls**: stale, over a limit, quiet hours, muted, busy: a history entry (`"via": "mail"`, not answered) and
  one quiet notice; the mail itself is never touched.
- **Files**: `~/.config/osyr/call/mailring.json` (0600: on, hours, mute_until, always as folded names),
  `~/.local/state/osyr/mailring.json` (0600: uidvalidity, last_uid, seen room hashes, ring times per contact hash,
  peek times, status), `~/.local/state/osyr/mailring.lock` (one watcher per person). Traces in tools.log, tool `call
  mailring`, codes only: `MAILRING_RING` (detail handed/rung, voice/video, peek-unknown), `_BAD_TAG`, `_OWN`,
  `_NO_LINK`, `_NOT_VERIFIED`, `_BAD_TIME`, `_SEEN`, `_STALE`, `_LIMIT`, `_SILENT` (muted), `_QUIET`, `_GONE`,
  `_BUSY`, `_PEEK_UNKNOWN`, `_BAD_MAIL`, `_KEYS_LOCKED`, `_NO_IDLE`, `_CONNECT`, `_LOGIN`, `_CERT`, `_NO_ACCOUNT`,
  `_UIDVALIDITY`, `_CATCHUP`, `_HANDOFF_BAD`, `_PROOF_FAILED`, `_CLOCK`, `_TOO_BIG`, `_BAD_FETCH`, `_INTERNAL`,
  `_STATE_BAD`, `_STATE_WRITE_FAILED`, `_LISTENER_HUNG`, `_START`, `_STOP`, `_OFF`; the refusals are written at most
  once a minute per code with a count (a flood of bogus mails cannot fill the log).
- **Multi-user**: a user unit, so only the person on screen is rung; another person's invitations stay mails and,
  within the hour, become missed calls when they log in (catch-up).
- **Not done here**: the phone (R3); the live call server has no `room.peek` yet (the watcher rings anyway, see 10).

## 6. Components

| Component | Where | What |
|---|---|---|
| `callcrypto.js` | `board/osyr/rootfs-overlay/usr/share/osyr/call/` (same files on call.ccmai.org) | X-Wing (vendored noble-post-quantum, pinned), HKDF/AES-GCM via WebCrypto, handshake state machine, check code, frame seal/open |
| `transform-worker.js` | same | `RTCRtpScriptTransform` / `createEncodedStreams` glue; drops what does not open |
| `call.html` + `call.js` + `i18n.json` | same | the page: link parsing, signalling client, WebRTC, 7 languages from the browser's language, big check code, mute/hang up, "not secure" stop |
| `scripts/call-server.py` | VPS `/opt/osyr-call/`, account `osyr-call`, :8094 | section 5.2 |
| `scripts/osyr-call-apache.conf` | VPS, vhost `call.ccmai.org` (P8) | the page's own origin, CSP and the other headers as HTTP headers, no service worker, `/api/` to :8094 |
| `scripts/call-page-pin.py` | repo | import map with SHA-384 of every page module, i18n/css hashes, the CSP (csp.txt and the Apache snippet) |
| `osyr/call/private.py` | OSYR Python | `osyr call private <contact>`, `osyr call link [--send-to <contact>] [--expires]`, `osyr call card`, ring waiter in the call daemon, notices, history (0600, no secrets), traces |
| `osyr-call-rtc` | `package/libdatachannel` + `package/osyr-call-rtc` (C++), driven by `osyr/call/rtc.py` | section 4.3.1, built (7.4): WebRTC voice, Opus, pipewire-pulse, frames sealed with OpenSSL (WPE has no working Encoded Transform) |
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

### 7.3 Independent review, fixes (10 Dec 2026, branch `calls-fix`)

An Opus review given the code found ten problems; all are fixed, each with a test that failed before and passes
now (`tests/call_server_cases.py`, `tests/callcrypto_cases.py` + `callcrypto_test.mjs`, `tests/call_page/run.js`).

1. **Long-poll exhaustion** (`call-server.py`): one wait per room side and per box (a newer one answers the older
   at once), 8 per visitor, 3000 in all; IPv6 visitors are counted per /48, not /64 (a /48 is 65 536 /64s). The
   test fills five attacking visitors' buckets and a real call still gets its messages. `osyr-call.service`:
   `TasksMax=3600`, `LimitNOFILE=8192`. **For P8:** each long poll also holds an Apache worker and a Cloudflare
   connection; Apache's `MaxRequestWorkers` (event MPM) must be sized for it or the long polls of calls will
   queue behind web traffic (measure before opening; not touched here).
2. **Memory**: 64 KB of blobs per room over its life, 96 MB of held messages in all (each message counted with
   256 bytes of overhead), new rooms refused when near that cap; 429 long before `MemoryMax=512M` (~250 MB at all
   caps: 10 000 rooms ~32 MB, 3000 waiting threads ~65 MB measured). `MAX_TTL` is 3600 s (D4a).
3. **Opus VBR size leak**: frames padded inside the AEAD (5.4), same bytes in `callcrypto.js`, `callcrypto.py` and
   `tests/call_vectors.json` (remade with `call_vectors_make.py --frames-only`: only `frames` changed); SDP asks for
   `cbr=1;usedtx=0`. The page test checks that every sealed frame is 144 bytes plus header. **The desktop helper
   (`osyr-call-rtc`, branch `calls-rtc`) must follow this frame format**: pad before sealing, refuse non-canonical
   padding after opening, and check itself against the new vectors (`frames.pads` and the 65600-65605 frames).
4. **Shared origin**: the page is served only from its own host, **`call.ccmai.org`** (link `https://call.ccmai.org/#v1.<s>`;
   ccmai.org/call/ only redirects there), so nothing else on ccmai.org shares its origin, storage or service-worker
   scope. `scripts/osyr-call-apache.conf` (not installed) sets the CSP as an HTTP header (also `frame-ancestors`,
   which a `<meta>` cannot), COOP/CORP, Permissions-Policy, and refuses any request with a `Service-Worker` header,
   so no service worker can ever be registered there (tested). Whether that host goes through the Cloudflare proxy
   or DNS-only stays decision D6. The page's API path is now relative (`api/v1`).
5. **Proof of work**: synchronous noble SHA-256 in the page; the proof answers a server challenge (`pow.challenge`:
   expiry, random, HMAC under a per-process key, 2 minutes), so it cannot be computed ahead. Still only a brake:
   the limits are the defence.
6. **Counter restart**: the worker keeps one `FrameSealer` and one `FrameOpener` per direction for the whole call
   (a second transform shares them; tested: headers 0..5, not 0,1,2,0,1,2); the page refuses a second SDP
   (one offer, one answer) and a second send transform.
7. **After a failure past the reveal** the page says "possible interference: do not retry this link" (7
   languages) instead of a retryable error, and the server keeps a mark (hash of the room id, for 1 hour) of any
   room that was joined or ended, so the link can never open a room again (tested with a middle-man that breaks
   the key confirmation).
8. **Integrity**: `call.html` carries an import map with the SHA-384 of every page module (Chromium supports it
   since 127; tested: a changed `callcrypto.js`, `sha2.js` or `call.js` stops the page), plus hashes for `i18n.json`
   and `call.css`; the CSP allows only that inline map by its SHA-256. Workers are not covered (section 2).
9. **History leak** documented (section 2).
10. **Capabilities in the clear** carry the codec only (`codec=opus`; since 11 Dec 2026 also `video=vp8` from a side that can do video, 5.9, so that an older side never gets a video m-line), not the transform API (which told the
    browser family).

### 7.4 The desktop media helper `osyr-call-rtc` (10 Dec 2026, branch `calls-rtc`)

- **Packages**: `package/libdatachannel` (v0.23.2, `_SITE_METHOD = git`, `_GIT_SUBMODULES = YES`, hash of the
  tarball Buildroot makes + the five licence files; OpenSSL, bundled libjuice/usrsctp/libsrtp/plog, no WebSocket)
  and `package/osyr-call-rtc` (local source in `src/`, cmake; links libdatachannel, OpenSSL, Opus, nlohmann/json at
  build time, libpulse-simple when PulseAudio is selected). Both in the defconfig. Opus, json-for-modern-cpp and
  PulseAudio are Buildroot's own.
- **Split (P5's choice, made here as recommended)**: the handshake, check code and sealed signalling run in Python
  (`osyr/call/rtc.py` over `callcrypto.py`); the helper never sees the link secret. `rtc.py` has `RtcHelper` (the
  child process) and `Peer` (one side through the call server: room create/join with the challenge proof of work, caps
  `codec=opus` only as the page's, the page's
  blob framing `0x01`/`0x02`, signalling sealed with `k_sig`, `bye`, `room.end`), for P5 to build on.
- **Helper protocol** (JSON lines, defined at the top of `src/main.cpp`): in `keys` (hex, first; the helper wipes
  them from its buffers), `start` (role `offer` = side a, `answer` = side b; ICE server URLs), `signal` (the page's
  own `{"t":"sdp"|"ice"}` messages, unchanged), `mute`, `stop`; out `signal`, `state`, `guard`, `stats` (counts
  only, every second), `error`, `ended`. libdatachannel's log goes to stderr (warnings only unless `--verbose`).
- **Media**: Opus 48 kHz mono, 20 ms, 32 kbit/s **CBR, no DTX** (SDP `cbr=1;usedtx=0`, 7.3 item 3), in-band FEC; the
  answer offers Opus only, with the offer's payload type. Each frame padded to 128 bytes and sealed
  (`src/framecrypt.cpp`, OpenSSL EVP AES-256-GCM, HKDF ratchet; one sealer and one opener per direction for the
  whole call) before packetizing, and opened and unpadded (canonical only) after; one that does not open is dropped. Playout buffer (`src/playout.cpp`, ~120 lines): sequence order
  with 16-bit wrap, target delay from the RFC 3550 jitter (40-200 ms), a lost frame from the next one's FEC or by
  Opus concealment, a late frame still played (concealment waits for it), late/duplicate dropped, a buffer too deep
  trimmed. Audio: PulseAudio simple API (pipewire-pulse; `--mic`/`--speaker` take the echo canceller's nodes), or
  `--audio file` (tone/raw file in, raw file out) for tests.
- **Guard** as the page's (4.3.1): the microphone's sound is replaced by silence (still sealed) until 5 frames were
  sent and one of the other side's arrived; no frames 3 s after `connected` → `error no_frames`.
- **Tests** (VPS, host build `scripts/call-rtc-hostbuild.sh` into `build/host/`, ~230 MB):
  `tests/call_rtc_cases.py` — the 84 checks of `framecrypt-test` against `call_vectors.json` after 7.3 (padding
  table and non-canonical padding refused, headers, ratchet, every frame sealed byte for byte, opening,
  replay/old/tamper/wrong key, forged next-epoch frame, counter end),
  `playout-test`, the stdin protocol, helper ↔ helper through the real `call-server.py` (same code; 440/660 Hz tones
  each heard by the other, ~200 frames each way, none dropped, every sealed frame 144 bytes after its header) and
  a broken receiving key (all dropped as bad, pure
  silence out). `tests/call_page/rtc.js` — headless Chromium page ↔ helper both ways (page caller / helper guest
  and the reverse): same 4 emoji, the page hears the helper, the helper's output carries the page's 440 Hz, frames
  opened with none dropped on both sides, the server reads only commit/hello/reveal/confirm (no SDP, candidate or
  address) and never the link secret or psk, hang-up from either side reaches the other.
- **Buildroot**: both packages built in a separate small output against the image's toolchain (external, gcc 15,
  no PulseAudio there): libdatachannel 2 min with OpenSSL; `osyr-call-rtc` 0.35 MB unstripped, needing
  libdatachannel, libssl/libcrypto, libopus, libstdc++ (+ libpulse-simple in the image). That target binary, run
  through the target's own loader, passes all of `tests/call_rtc_cases.py`. libsrtp needs an out-of-source build
  (`_SUPPORTS_IN_SOURCE_BUILD = NO`).
- **Not yet**: a laptop with a real microphone and the echo canceller; an image with it. (P5 is on top: 7.5.) ICE candidates: the helper gathers host (and STUN, when given) candidates; it skips
  mDNS (`.local`) candidates, which Chrome sends only when the page has no microphone permission.
- **Video** (11 Dec 2026, branch `videocalls-rtc`, helper 0.3.0; [VIDEO-CALLS-PLAN.md](VIDEO-CALLS-PLAN.md) 5 and
  8.2): `start` takes `"video": true` (default false: exactly the voice-only helper above). The offerer then adds mid
  `1` (camera) and mid `2` (screen), sendrecv, VP8 only, feedback `nack`, `nack pli`, `ccm fir`, no header extension;
  the answerer takes the offer's 1st and 2nd video m-lines as camera and screen. Every m-line of an offer gets a track
  of the helper's own before the answer is made: without video (or past the 2nd, or without VP8) a video m-line is
  answered `inactive` with VP8 only (rejected if the offer has no VP8). Before this, libdatachannel answered a
  browser's video m-lines by itself, echoing every codec, extension and SSRC group of the offer (seen with a
  Chrome-like offer, now a check in `tests/call_rtc_video_cases.py`). `{"op":"video","track":"camera"|"screen",
  "on":..,"source":"fd:N"}` turns a track on or off without renegotiating; frames (raw I420 from an inherited fd;
  `test:RRGGBB` in test builds) are encoded with libvpx (VP8 realtime, CBR, error resilient, no frame dropping; key
  frame every 10 s and on PLI/FIR; camera 640x360 at 15 fps 300 kbit/s, screen at its own size up to 1920x1080 at
  5 fps 800 kbit/s; a fixed frame rate), sealed whole (`src/videocrypt.cpp`, the bytes of `videocrypto.js`: track
  keys from the direction's voice key, one counter per track, u32 length + bucket padding, synthetic VP8 prefix),
  then cut into RFC 7741 packets of at most 1100 bytes (`src/vp8rtp.cpp`, written here: libdatachannel 0.23.2 has
  no VP8 packetizer). The receiver reassembles within bounds (4 MiB, 4096 packets, 16 frames pending, timeouts,
  sequence wrap) and opens; an opened frame goes, still encoded, to `--view-fd N` (`u8 track, u32le length, VP8
  frame`; non-blocking: a slow reader loses frames up to the next key frame). The helper never decodes video (since
  0.4.0, 11 Dec 2026): `osyr-call-view` does, in its sandbox (VIDEO-CALLS-PLAN 8.2); `{"op":"keyframe"}` asks the
  other side for a key frame when the viewer (re)starts. NACKs are answered
  (`RtcpNackResponder`) and sent on a gap; a lost frame → PLI, delta frames dropped until a key frame. Video leaves
  only after the voice guard and only on a track the other side receives. Events `video {track, dir, on}`,
  `video_error {track, why: source|encoder}` (the voice goes on); stats `video.camera|screen`. A `restart`
  keeps the video sealers and opener (counters go on); the new leg's tracks ask for a key frame. Tests:
  `videocrypt-test`, `vp8-test` (also run under ASan/UBSan), `tests/call_rtc_video_cases.py` (helper ↔ helper
  colours through the real viewer's `--stats`, view fd, key-frame op, garbage VP8 from the other side, off,
  reconnect, one side without video, fd sources). Buildroot: `osyr-call-rtc` now depends on `libvpx` (already in the image for `wf-recorder`, built
  there `--target=generic-gnu`, plain C: the laptop's encoding cost is still to measure, V0).

### 7.5 `osyr call private` (P5) as built, on the real helper (10 Dec 2026, branches `calls-cli` and `calls`)

**Who does what.** The handshake, the check code, the sealed signalling and the server talk run in Python, once:
`osyr/call/rtc.py` (`Peer`, `RtcHelper`) on `callcrypto.py` (the same bytes as the page, so a browser guest and an
OSYR device interoperate). `osyr/call/private.py` (`Session`) is P5's layer on top of `Peer`: notices, state file,
control socket, history, traces and fixed reason codes. The helper does only media and speaks its own protocol
(section 7.4, defined at the top of `src/main.cpp`): `keys` first, then `start` (role, ICE server URLs), the page's
own signalling messages passed through as `signal`; out `signal`, `state`, `guard`, `stats`, `error`, `ended`.
The two branches were first built against two different helper interfaces; they were unified on 10 Dec 2026:
P5's own JSON interface and its second copy of the room flow are gone.
- The helper is started only once the keys are agreed (not while a link waits up to an hour), its stderr goes to a
  0600 `rtc.err` in the runtime folder, and every message from the other side is rebuilt from known fields with
  bounded sizes before it reaches the helper (`rtc.clean_signal`: SDP <= 32 KB, candidate <= 1 KB).
- Guard twice: the helper's own (4.3.1), and Python's: no `guard` event 5 s after `connected` ends the call
  (`NOT_PRIVATE`). Any end after the keys (an error included) sends the sealed `bye`, so the other side ends at once.
- Reasons (trace codes, upper case): `ENDED`, `ENDED_OTHER`, `NOT_PRIVATE`, `NOT_SECURE`, `ICE_FAILED`, `NO_AUDIO`,
  `NO_NETWORK`, `NO_HELPER`, `LIMIT`, `EXPIRED`/`GONE`, `HELPER_ENDED`, `INTERNAL`. (Before the fix the trace kept
  lower-case `ended` codes, which the trace scrubbed to `?`.)
- Tests: `tests/callprivate_cases.py` (144 checks; `tests/fake_call_rtc.py` now speaks the real protocol: keys
  before start, `signal` in and out, `guard`, `error why`) and **end to end** `tests/call_page/private.js`: the real
  `osyr call private Ana` (confirmation, mail captured, detached session process, `rtc.py`, the host-built
  `osyr-call-rtc` with file audio) <-> the page in headless Chromium opening the mailed link, through the real
  `call-server.py` on a free port. Twice (OSYR hangs up with `osyr call hangup`; the page hangs up): same 4 emoji,
  both connected, the page hears OSYR's 660 Hz, OSYR's loudspeaker file carries the page's 440 Hz, ~200 frames each
  way with none dropped, the session ends `ENDED`/`ENDED_OTHER` by itself, the assistant's result and every file
  the session wrote hold no link, secret or address, the helper's log is 0600, the server never sees the secret,
  an SDP or a candidate. `OSYR_CALL_LIVE=https://call.ccmai.org/api/v1` runs it against the installed server: passed on 10 Dec 2026
  (both ends on the VPS, no TURN; the page opened the real `https://call.ccmai.org/#v1...` link through Cloudflare).

**P5 as built (branch `calls-cli`).** `osyr call private <contact>`, `osyr call link`, `osyr call card`,
`osyr call listen` (the ring waiter), and "call Ana" going private first when she has no SIP address (D8a).
- The command makes the room on the server (`room.create` with the proof of work), the link, and starts a detached
  session process that holds the secret (stdin, never argv) and does the rest. Settings: `~/.config/osyr/call/private.json`
  (`server`, `ttl`, `stun`), or `OSYR_CALL_SERVER`; default `https://call.ccmai.org/api/v1` (installed 10 Dec 2026).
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

### 7.6 Security review of `osyr-call-rtc` (10 Dec 2026, while unifying P5)

Read as a reviewer: the network input (RTP through libdatachannel, the other side's SDP and candidates), the JSON
lines on stdin, the frame opener, keys and resource limits. Confirmed and fixed, each with a test in
`tests/call_rtc_cases.py` section 6 (also run against an AddressSanitizer/UBSan build: no finding):
1. **Crash at exit** (segfault) when a call ended right after `start`: `rtc::Cleanup()` only starts libdatachannel's
   shutdown, and the DTLS certificate was still being made in its thread pool. Now waited for. Reached by a
   malformed offer from the other side (the test sends it 5 times; it crashed before).
2. **Key text left in memory**: the 64 KB read buffer kept the `keys` line, the parser copied the hex strings and
   freed them unwiped, and the line buffer could reallocate. Now the read buffer is wiped, the line buffer never
   reallocates, the key fields are read by reference, and every block the C++ heap frees is zeroed
   (`src/wipeheap.cpp`). The test reads the helper's whole memory after the keys line: no key text (it was found
   before, also in an ASan build's freed-memory quarantine).
3. **RTP parsing** moved to `src/rtp.hpp` with every length checked against the packet (CSRC count, extension
   length, padding of 0 or past the header refused; the old check let padding reach into the header and returned
   an empty payload as data); `rtp-test` runs 21 hostile cases, under ASan in the review.
4. **Unbounded growth from the other side**: candidates held before the answer (now 64; 256 remote candidates in
   all; longer than 1 KB skipped), the playout queue under a flood of frames (now 256), and decoded audio when the
   other side sends 120 ms frames at the 20 ms rate (now 240 ms ahead; `playout-test` checks both). SDP over 64 KB
   is refused.
5. An exception in the network callback (OpenSSL out of memory in the ratchet) could escape into libdatachannel:
   now a dropped frame. `RAND_bytes` failures are an error, not a zero SSRC/timestamp. The guard event is said once
   (two threads raced). A sealer whose cipher context failed to build no longer leaves a pointer freed twice.
Checked and fine: frame header bounds and the 2^48 counter limit, replay window (128, a forged frame never moves
it), the ratchet (only an authentic frame derives the next epoch), malformed or oversized offers fail closed
(error, exit 1), deep JSON and lines over 1 MB, keys of the wrong type. Left as they are (as in browsers): the
other side's candidates make the helper send STUN checks to the addresses they name; the guard counts frames
that arrive but do not open (the other side's sealing is its own business; ours is checked).

### 7.7 Verified contacts and the code read aloud (10 Dec 2026, v0.54.0)

- Protocol 5.6 in `rtc.Peer(identity=...)`; `private.identity_for(card)` builds it when this device has a card and the
  other's card is known (`osyr call private --ring` passes the contact's card to the session; the listener the
  caller's card from the ring). Session `trust`: `None` (link call), `pending`, `new`, `verified`, `changed`.
- `osyr/call/trust.py`: `~/.config/osyr/call/secrets/verified.json` (0600) maps a folded contact name to
  `{fp: SHA-256("osyr-call identity v1" || card key), state: verified | changed}`. A different key turns `verified`
  into `changed`, kept until the person confirms again (a new card saved with `osyr call card save` says so at once).
- The window shows "verified contact", or the warning, and asks "same emoji? y/n" while the contact is not verified
  (`y` = verify, `n` = hang up). `osyr call verify <contact>` does the same during the call, after the person's yes
  (CONFIRM_REQUIRED bound to the call's process); `osyr call unverify <contact>`; `osyr call status` gives
  `verified: verified | changed | not verified | checking | no key (link call)`. The model never sees keys or emoji.
- The code read aloud: at the start (or after the identity proof) the session says the 4 names in the person's
  language with OSYR's voice (`voice.speak`: Piper or espeak), on this computer's loudspeaker only; for a verified
  contact only "verified contact"; for a changed key the warning and the names. Decision: local only, the other side
  reads theirs; `osyr call say-code on|off` (`say_code` in `private.json`, default on).
- The answering side opens the call window when `osyr call answer` answers a private ring.
- Tests: `tests/callprivate_cases.py` `identity_cases` (proof both ways, verify, second call verified with nothing to
  compare, key changed warns in 7 languages, an impostor holding the right box but not the key gets no media and
  `IDENTITY_FAILED`, link call has no key, say-code on/off, commands) and the listener case with a real caller card.

### 7.8 Personal call link, audio level, invitation mail (10 Dec 2026, v0.54.0, branch `calllink`)

- **Personal call link** as in 5.7: server ops `link.set/off/get/ring` (`tests/call_server_cases.py`: ring through a
  link, rotation kills the old one for `get` and `ring`, one link per box, another box cannot take an id, 3 a minute
  and 20 an hour per link, proof of work bound to the link id, 60 s ring life, a box that expires drops its link,
  guessing ids counts as wrong guesses); `osyr call mylink [new|off|name|hours]` and the listener in `private.py` /
  `privatecli.py` (`tests/callprivate_cases.py` `mylink_cases`: the result never holds the link, file 0600, the
  card on the server opens only with the link key, a link ring carrying a contact's card still rings as unknown with
  no identity proof, answer gives the same code, decline ends the browser's room, out-of-hours declined without
  ringing, a rotated link's ring is dropped even if a server forwarded it, off, traces without ids); the page
  (`#r2.`) in `call.js` with `callcrypto.js` `parseMyLink/deriveMyLink/openLinkCard/sealRing`. End to end
  `tests/call_page/mylink.js`: headless Chromium opens the link, sees "Call Marcos", rings; the real listener
  (`tests/call_mylink_osyr.py`) with the host-built helper answers: same 4 emoji, voice both ways (440/660 Hz), no
  identity proof, the server never saw the link secret, link key, room secret or psk; decline reaches the page at
  once; the rotated link is refused and the new one opens; a `#v1.` link still opens as before.
- **No audio level in the clear** (piece G0 of GROUP-CALLS-PLAN): `call.js` removes the `ssrc-audio-level` and
  `csrc-audio-level` `a=extmap` lines from every local and remote SDP; `rtc.clean_signal` removes them before the
  helper reads the other side's SDP; the helper never offers them and now counts received packets with any RTP header
  extension (`rtp_ext`) and reports the RFC 8285 ids it saw in them (`ext_ids`; Chrome may still send others, such
  as `mid`, abs-send-time or transport-cc, when they are negotiated). Tests: `run.js` (Chromium offers it by itself —
  the control — and no SDP of either page has it), `mylink.js` (the page's SDPs; the ids OSYR received, mapped to the
  URIs of the SDP, are never an audio-level one), `rtp-test` (id parsing, one- and two-byte forms, hostile packets),
  `call_rtc_cases.py` part 7 (no extension in the helper's offer, nor in its answer to an offer that has both; rtc.py
  strips them) and part 4 (none both ways).
- **Invitation mail** (owner's request): plain text in the person's language; subject "<sender> invites you to a
  private call" (the mail account's name, else its address); who sends it and that it comes from their own mail;
  opens in the browser, nothing to install, no sign-up; never asks for data, passwords or payments; "valid N hours,
  single use"; the 4-picture check in one line; "ignore it if you did not expect it"; the link alone on its line.
  The personal link goes to the clipboard with a share text built the same way. The link itself stays
  `https://call.ccmai.org/#v1.<43 characters>`: 43 base64url characters are already the shortest URL-safe writing of
  the 256-bit secret (base32 would take 52, words more), and a shorter secret would change the protocol and its
  vectors; the host is at the start, as asked. Tests: `callprivate_cases.py` `mail_text_cases` (7 languages).
- **Review fixes** (independent review, 11 Dec 2026): the link commits to its own key (`#r2.<L>.<C>`, the page refuses
  a card with another key) and retired link ids cannot be taken over (server keeps them 30 days; only the owner's
  `own` takes one back); the link has its own X-Wing key pair, so link rings and card rings cannot be mistaken for
  each other (and `box.wait` marks link rings); per link and visitor limits under the per-link ones; link cards
  count in the memory cap; a rotation writes the file first and rolls back if the server refuses; the QR window has
  the app id `osyr-secret` and `look`/`osyr ui screenshot` refuse while it is open. Tests in `call_server_cases.py`,
  `callprivate_cases.py` (`mylink-card-key-committed`, `mylink-old-id-not-taken`, `mylink-keys-not-confused`,
  `mylink-rotate-*`, `mylink-qr-window-secret-app-id`), `passwords_cases.py` and `mylink.js`.
- Headless Chromium on the VPS: a `DISPLAY` left by an X-forwarded SSH session that is gone stalls Chromium's frames
  (clicks never land): run the page tests with `env -u DISPLAY`.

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
- **D4 How long an unanswered link lives:** (a) 1 hour, single use; (b) 24 hours; (c) 10 minutes. (The server's
  `MAX_TTL` is now 1 hour, review finding 2; (b) would mean raising it.)
- **D5 Check code:** (a) 4 emoji with their names in the 7 languages; (b) 6 digits; (c) 4 words.
- **D6 Where the guest page comes from** (it is `call.ccmai.org` either way, its own origin: 7.3 finding 4):
  (a) through the Cloudflare proxy (Cloudflare could change it; OSYR-to-OSYR calls are not affected); (b) DNS-only
  with its own certificate, so only our server serves the code (exposes the server's IP, more work).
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
