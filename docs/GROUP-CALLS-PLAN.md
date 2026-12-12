# Private group calls — plan (10 Dec 2026)

Status: **shipped in v0.55.0 (11 Dec 2026)**: G1 (group crypto), G2 (server), G3 (page, mesh to 4), G5 (OSYR joins:
helper v2, `GroupPeer`, `osyr call group`, §7.5), G6 (the forwarder `osyr-sfu` and its mode in page, helper and
Python, §7.6) and G8 (words, bench families). **G7 done on 11 Dec 2026:** the forwarder runs on ccmai.org (UDP 49210-49260 open, `/sfu/` proxied), the call server has `--sfu-secret-file` and answers `sfu: true`, and the server and page with the group ops are live, so a group there takes up to 8. Tested from outside (a home network): 5 members joined the live forwarder in 1.9 s. Not yet tested: a real 5-person call with phones on mobile data. **12 Dec 2026, v0.57.0 (not yet released):** video and screen sharing for browser members through the forwarder (V6 in the page, V5 in the forwarder, deployed on 11 Dec; [VIDEO-CALLS-PLAN.md](VIDEO-CALLS-PLAN.md)), and the reconnect after a network change (a fresh forwarder ticket, mesh pairs inside the roster; CALLS-PLAN 5.8). An OSYR member of a group stays voice-only; the non-goals below are as written on the day.

## 1. Goals and non-goals

- "Call Ana, Luis and Marta" or "make a group call link": OSYR makes **one group link**, sends it (mail) and/or
  **rings** the OSYR devices of contacts whose call card it holds. Anyone with the link and a recent browser joins
  after the host lets them in.
- Voice of every member is sealed **end to end** with keys only the members hold (AES-256-GCM, SFrame layout as in
  1:1), the keys come from **X-Wing** (X25519 + ML-KEM-768) exchanges, and neither the call server nor a relay or
  forwarding server can read them.
- One **group check code** (4 emoji, read aloud by one person, checked by all) that catches a middle-man on any pair.
- Verified contacts (CALLS-PLAN 5.6) are reused: members known by card are marked "verified contact".
- Host controls: admit, remove, lock. Joining or leaving changes the keys.

Non-goals for now: video (later, same frame layout), screen sharing, recording, groups larger than 16, dial-in by
phone, persistent "rooms" that live for days.

## 2. What the server, relay and forwarder see

| Who | Sees | Does not see |
|---|---|---|
| Call server (call.ccmai.org) | a group room id, number of member slots, join/leave/knock times, IPs of everyone, sizes of sealed messages | link secret, keys, names, SDP (sealed in mesh), voice |
| Relay (coturn, turn.ccmai.org) | IPs and timing of the members it relays | voice, keys |
| Forwarder (SFU, if used, section 4) | IPs of all members, which slot sends which stream, packet sizes and times | voice (sealed inside), keys, names |
| Other members | in a full mesh **each other's IP addresses** (direct path); names they give themselves | — |
| Cloudflare | as in 1:1 (proxies the page and the signalling) | as in 1:1 |

**Who talks when must stay hidden** from server, relay and forwarder. Kept as in 1:1: Opus **CBR, no DTX**, every
frame padded inside the AEAD to one size, mute sends sealed silence (never `replaceTrack(null)`, which stops packets).
New for groups (and a check for 1:1 too):

- **The RTP audio-level header extension** (`urn:ietf:params:rtp-hdrext:ssrc-audio-level`, RFC 6464) carries the
  speaker's loudness **in clear**: SRTP does not encrypt header extensions unless "cryptex" (RFC 9335) is negotiated.
  Chrome offers it by default and the page does not strip it today (grep of `call.js`: no `extmap` handling), so a
  browser-to-browser 1:1 call through TURN may already leak voice activity to the relay. Every SFU uses it to pick
  the active speaker. **Rule: the page and the helper remove every `a=extmap` for audio from offers and answers,
  and the SFU never needs it.** Fix it in 1:1 first (piece G0, section 9).
- Speaker detection ("who is talking" highlight) is done **after opening** the frames, on each device.
- In a mesh, a stranger who joins by link learns every member's IP. With an SFU or relay-only mode (D10 of the
  1:1 plan) members see only the forwarder's or relay's address. This is one reason for the SFU in section 4.

## 3. Bandwidth, measured from the 1:1 format

Per voice stream on the wire (1:1 today: Opus 32 kbit/s CBR, 80-byte frames padded to 128 → 144 bytes sealed):
144 + SFrame header ~4 + RTP 12 + SRTP tag 10 + UDP 8 + IPv4 20 = **~198 bytes every 20 ms ≈ 79 kbit/s** (IPv6
~87, through TURN +4 bytes). So the "40 kbit/s" rule of thumb is half the truth: padding and headers double it.

**Group voice profile (rec.)**: Opus **24 kbit/s CBR** (60-byte frames, fine for speech), padded to **64** →
80 bytes sealed → ~134 bytes on the wire ≈ **54 kbit/s** per stream. Since frames are CBR the padding unit can match
the frame size: same privacy, a third less traffic. New test vectors for the profile (`pad=64`).

Upload per member (download is the same in a mesh):

| Members | Mesh, 1:1 profile (79) | Mesh, group profile (54) | SFU (any size), group profile: up / down |
|---|---|---|---|
| 3 | 158 kbit/s | 108 | 54 / 108 |
| 4 | 237 | 162 | 54 / 162 |
| 5 | 316 | 216 | 54 / 216 |
| 6 | 395 | 270 | 54 / 270 |
| 8 | 553 | 378 | 54 / 378 |
| 12 | 869 | 594 | 54 / 594 |

Phones on mobile data: 4G upload is usually 2-10 Mbit/s but drops to 200-500 kbit/s indoors or at a cell edge, and
uplink loss hurts every listener. A browser in a mesh also **encodes Opus once per peer connection** (N-1 encoders)
and keeps N-1 DTLS/ICE sessions: battery and CPU on phones. Downloads in an SFU can be cut later by forwarding only
the 3 loudest — but loudness is hidden by design, so **no last-N forwarding**: everyone receives everyone.

## 4. Topology

### 4.1 Options

| Option | For | Against |
|---|---|---|
| **Full mesh** (every pair a WebRTC connection, as N-1 1:1 calls) | no new server; same media path as 1:1; nothing on our VPS sees voice packets (unless TURN) | upload and encoders grow with N; every member sees every IP; N(N-1)/2 ICE paths, each may fail on CGNAT |
| **Own small SFU** forwarding sealed frames (rec. above the crossover) | one upload per member; members see only the SFU's IP; one ICE path per member (to a public server: almost always works, no TURN needed) | a new network service on the VPS (UDP ports); it sees who is in the call and their IPs |
| LiveKit (Go, pion) self-hosted | mature, E2EE mode forwards encrypted frames | big (signalling, JWT accounts, optional Redis), its own client SDK and key provider: our page, helper and crypto would have to fit its model; audio-level and speaker features to turn off |
| mediasoup | fast C++ workers | Node.js controller (no Node on the VPS), an app to write anyway |
| Janus (videoroom) | C, proven | plugin config surface; `audiobridge` mixes (impossible with E2EE); hardening a large C server |
| MCU / mixing server | one stream down | **impossible with E2EE** (must decode voice) |

### 4.2 Which SFU (rec.: own, Go on pion)

What it must do is small because it never touches frames: per member one `PeerConnection` to the SFU; it receives
one audio track and sends N-1. To avoid renegotiation every time someone joins, each member's connection is made
with **fixed slots** (one send + `max-1` receive transceivers, inactive until filled). RTCP: receiver reports
terminated per leg, NACK not needed for audio (Opus FEC). No simulcast, no speaker detection, no recording, no
transcoding, no audio-level extension. ~600-900 lines.

- **Go + pion/webrtc (rec.)**: pion is what LiveKit is built on; memory-safe parsing of hostile network input on
  a server that runs next to the rest of ccmai.org; one static binary; own account `osyr-sfu`, RAM only, like
  `osyr-call`. Go is not on the VPS today (`apt install golang-go` or build elsewhere and copy the binary).
- C++ on libdatachannel (alternative): reuses the tested RTP parser and the team's code of `osyr-call-rtc`, no new
  language; but a hand-made forwarder in C++ facing the internet needs another hostile-input review.
- The SFU is controlled by the call server over a local socket (create room, add member with its SDP, remove
  member), so there is still one public signalling API.

Cost on our VPS (estimate of 10 Dec; **measured in G6, §7.6: ~30x more CPU**, ~0.3-0.4 core per call of 8 and ~4.2
cores for 30 calls of 8, mostly one `sendto` per packet and leg): forwarding SRTP is AES-GCM/HMAC per packet with
AES-NI: well under 1 % of a core per 8-member call (8 × 50 pps in, 56 × 50 pps out). Bandwidth: an 8-member call is
~0.4 Mbit/s in and ~3 Mbit/s out; 20 such calls at once ~60 Mbit/s, ~1.4 GB per hour. Contabo's plan includes a
monthly traffic allowance (check the exact figure in the panel); voice is small against it. Ports: like coturn, a
UDP range (e.g. 49210-49260, or one UDP port with ICE-lite muxing, which pion supports) opened in the Contabo
firewall, origin IP already exposed by `turn.ccmai.org`.

### 4.3 Crossover (rec.)

**Mesh up to 4 members, SFU from 5 to 8 (later 16).** At 4 a mesh costs ~160 kbit/s up per phone with the group
profile and 3 connections: fine on most mobile data. At 5-6 it reaches 220-270 kbit/s with 4-5 encoders on a phone,
and every extra pair is another ICE path that can fail. Rule in the client: the host's room says its topology at
creation (`mesh` if max ≤ 4, else `sfu`); no switching mid-call in the first version (switching = new epoch with all
members reconnecting to the SFU, a later improvement). Until the SFU exists, groups are capped at 4.

Video later: a VP8 stream at ~500 kbit/s makes a mesh of 4 already ~1.5 Mbit/s up: video groups go through the SFU
from 3 members.

## 5. Group keys (post-quantum)

### 5.1 Options

| Option | For | Against |
|---|---|---|
| **MLS** (RFC 9420) with a post-quantum suite | standard; TreeKEM scales to thousands; post-compromise security built in; `epoch_authenticator` could feed a group code | PQ suites are still a draft: `draft-ietf-mls-pq-ciphersuites` (-06, July 2026; ML-KEM-768 + X25519 and ML-KEM-1024 + P-384 hybrids; the X-Wing suite was only in the earlier individual draft `draft-mahy-mls-pq-00`); member authentication uses signatures (Ed25519, not PQ; ML-DSA suites even less settled); no MLS lib in C/Python/JS we could vendor like noble: OpenMLS or mls-rs (Rust) → WASM in the page (~1-2 MB to pin), Rust toolchain in Buildroot for the helper, JNI on Android; needs an ordered delivery service for commits; link psk and commit-then-reveal check code would have to be bolted on. Whether OpenMLS ships a hybrid PQ suite in a release, and its audit, were not confirmed today |
| **Sender keys over pairwise X-Wing channels** (rec.) | reuses the audited-by-us 1:1 handshake (`callcrypto.js` / `.py`, same vectors) per pair; each member picks its own frame key and sends it sealed to each other member; SFrame's key id was designed for exactly this (RFC 9605 §4.4 "sender keys"); tiny new code; same in page, helper and Android | O(N²) handshakes (28 for 8, ~2.4 KB each: nothing); post-compromise only by re-handshaking pairs |
| Group leader distributes one group key over its pairwise channels | simplest | the leader is a single point of trust and failure; members not paired with each other: a middle-man on one leader pair sees everything; one key for all senders = nonce coordination |

**Rec.: sender keys over pairwise X-Wing channels, with the host ordering epochs** (the leader only orders who is
in, it never holds anyone else's key). Re-check MLS when the PQ suite is an RFC and a small audited library exists
for the browser and C, or if groups above 16 are wanted.

### 5.2 The scheme

1. **Link** `https://call.ccmai.org/#g1.<s>` (32 random bytes). As 1:1: `room`, `join`, `psk` by HKDF with labels
   `"osyr-group room v1"` etc. (`g1` so a 1:1 page never mistakes it).
2. **Slots.** The server gives each admitted member a slot number (0 = host, 1..max-1) and a cap. Slot numbers are
   not reused within a room.
3. **Pairwise channels.** Every pair (i, j), lower slot as caller (side a), runs the 1:1 handshake unchanged
   (commit, hello, reveal, key confirmation; `psk` from the link; transcript `th_ij` with the room and both slots
   in the capabilities string) through the group mailbox (section 7). Result: `k_sig_ij` for sealed messages, and the
   two SAS inputs `(pk_i, n_j)` of that pair. OSYR devices with cards add the identity proof of 1:1 §5.6 on the pair.
   The pair's media keys `k_ab/k_ba` are not used (frames use sender keys).
4. **Epochs.** The host sends `{"t":"epoch", e, roster:[slots]}` over each pairwise channel. On a new epoch each
   member makes a fresh random **sender key** `K_i,e` (32 bytes) and sends it sealed with `k_sig_ij` to every member
   of the roster only. Frames: `key = HKDF(K_i,e, "osyr-group frame key v1")`, `salt = HKDF(K_i,e, "... salt v1")`,
   SFrame KID = `slot (8 bits) || epoch (16 bits) || ratchet step`, counter per sender epoch, padded as in §3, same
   ratchet every 2^20 frames. A receiver picks the key from the KID (no SSRC mapping needed: works the same in mesh and
   SFU).
5. **One sealer per sender.** A member's frames for all its peer connections go through **one** `FrameSealer` (one
   counter): in the page one worker holds it for every outgoing transform (mesh: N-1 transforms sharing it); the
   helper encodes once and sends the same sealed frame to every connection.
6. **Join = new epoch.** The newcomer does handshakes with every member, then the host announces e+1 and everyone
   rotates. A late joiner cannot open frames sent before it joined (even recorded by the SFU or relay).
7. **Leave or removal = new epoch** without that member: its pairwise channels are closed and it never receives the
   new sender keys (**forward secrecy against the leaver**). Old sender keys are kept 2 s for frames in flight, then
   wiped.
8. **Host leaves**: the remaining member with the lowest slot becomes host (all compute the same) and announces the
   next epoch. Two announcements for the same epoch: the lower slot wins.
9. **Post-compromise**: a member whose device was read during the call can read later sender keys sent over its own
   pairs (it is still a member). After it is removed, the new sender keys go only over other pairs, whose secrets it
   does not hold, unless it also stole another member's pairwise keys; for that, **pairs re-handshake every 30 min and
   on every removal** (new X-Wing per pair). That is the honest limit; MLS would give the same in log time, not more.
10. **Capacity rule**: a member ends the call ("not private") if a frame-sealed check fails as in 1:1's guard, or if it
    receives a sender key from a slot not in the current roster.

### 5.3 Formats (G1, binding for G2 and G3)

Code: `osyr/call/groupcrypto.py` (reference) and `usr/share/osyr/call/groupcrypto.js` (page); same bytes, checked by
`tests/group_vectors.json` (made by Python, replayed by the JS). Everything not said here is as in 1:1
(`callcrypto.js` header). `u16`/`u32` are big-endian. HKDF = SHA-256, empty salt = 32 zero bytes.

**Link.** `https://call.ccmai.org/#g1.<base64url(s)>`, `s` 32 random bytes. `room = HKDF(s, "osyr-group room v1",
16)`, `join = HKDF(s, "osyr-group join v1", 32)`, `join_hash = SHA-256(join)`, `psk = HKDF(s, "osyr-group psk v1",
32)`. The server sees `room` and `join_hash` (create) / `join` (knock), as in 1:1.

**Slots.** Integers `0 <= slot < 65536`, given by the server, never reused in a room; 0 is the first host. A roster
is a sorted list of distinct slots, 2 to `MAX_MEMBERS` = 32 entries (design for 25 without change).

**What the server carries (G2).** `group.send {to: slot, blob}` where `blob` is a UTF-8 JSON object (≤ 8 KB; the
biggest, a `hello`, is ~1.7 KB). `group.recv` must give each message as `{from: <slot of the sender's cap, stamped
by the server>, seq, blob}`; the client hands `(from, blob)` to `GroupMember.receive`. The crypto never trusts
`from` alone (every pair is bound to its two slots), so a server that lies about it only breaks the call. G1 needs
no broadcast (`to: "*"`): everything goes pair by pair. The server must also tell members when a slot left or was
removed (`peer_gone(slot)`). Blob shapes:

| blob | meaning |
|---|---|
| `{"p":G,"m":{"t":"commit","c":..}}` | pair handshake message G (generation, 0, 1, ..) of the pair; `m` is the unchanged 1:1 message (`commit`, `hello`, `reveal`, `confirm`) |
| `{"p":G,"m":{"t":"sealed","n":N,"box":..}}` | a control message sealed with the pair's `k_sig` (1:1 sealed signalling, in order, replay refused) |

**Pairs.** For slots `a < b`, `a` is the 1:1 caller and `b` the guest; **the higher slot starts** (sends `commit`):
a newcomer, always the highest slot, starts every pair it needs. Pair caps string = `group=<a>.<b>.<G>` and
optionally `;` + the app's caps (e.g. `codec=opus`); each side refuses a peer whose caps do not begin with exactly
its own `group=<a>.<b>.<G>`. The handshake uses the group link's `room` and `psk`, so `th` binds room, both slots and
the generation. A re-handshake (every 30 min, on every removal; the client decides when) is generation `G+1`;
the old generation keeps working until the new one is ready.

**Control messages** (JSON plaintext inside `sealed`, compact, keys in this order):

| message | from → to | rule |
|---|---|---|
| `{"t":"epoch","e":E,"host":H,"roster":[..]}` | host → every other roster member | `E` > the last epoch; sender must be the current host and in the roster; the receiver must be in it |
| `{"t":"key","e":E,"k":<b64 32>}` | each member → every other roster member of E | the sender's sender key `K_i,E`; a key from a slot outside E's roster ends the call (not secure) |
| `{"t":"commit","e":E,"c":<b64 32>}` | each → every other, after it holds every key of E | `C_i = SHA-256("osyr-group commit v1" ‖ r_i ‖ V_i)` |
| `{"t":"reveal","e":E,"r":<b64 32>,"v":<b64 V_i>}` | each → every other, after it holds every commit of E | checked against `C_i`; views compared (§6) |

**Sending switches** to epoch E when a member holds every other member's `commit` of E (proof they all hold every
key); the previous epoch's keys are kept 2 s for frames in flight, then wiped. A removed member gets none of E's
messages. **Host change**: on `peer_gone(host)` the lowest remaining roster slot becomes host and announces E+1.

**View** `V_i = u32(E) ‖ u16(host) ‖ u8(n) ‖ n × u16(roster slot) ‖ u16(i) ‖` for every other roster slot `k`,
ascending: `u16(k) ‖ u32(G) ‖ th(32)`, where G and th are those of the pair generation that carried i's `key` of E
to k. A receiver compares j's entry for itself with the generation and `th` that delivered j's key to it.
**Group code** = first 24 bits of `SHA-256("osyr-group sas v1" ‖ room ‖ u32(E) ‖` for each roster slot ascending:
`u16(slot) ‖ r(32) ‖ u16(len V) ‖ V)` → 4 × 6 bits → the 1:1 emoji list.

**Frames.** Sender key `K` (32 random bytes per member and epoch). `base = HKDF(K, "osyr-group frame key v1" ‖
u16(slot) ‖ u16(E), 32)`, `salt = HKDF(K, "osyr-group frame salt v1" ‖ u16(slot) ‖ u16(E), 12)`, step key
`key_0 = base`, `key_{s+1} = HKDF(key_s, "osyr-group ratchet v1", 32)`. Counter `ctr` from 0 per sender and epoch,
`step = floor(ctr / 2^20)`, `ctr < 2^36`. **KID = slot·2^32 + E·2^16 + step** (48 bits, exact in JS numbers).
Frame = RFC 9605 header(KID, ctr), shortest form ‖ AES-256-GCM(key_step, salt XOR u96(ctr), aad = header,
`u16(len) ‖ opus ‖ zeros` to a multiple of **64**). The receiver picks the key from the KID only (mesh and SFU
alike); unknown slot or epoch, a step that does not match `ctr`, a replay (window 128 per slot and epoch) or
non-canonical padding → dropped. One `GroupSealer` (one counter) per member for all its connections.

**API** (same names in both; JS camelCase and async, calls queued in order): `GroupMember(s, slot, caps, rng)`;
`connect(peer)` / `rehandshake(peer)` (does something only on the higher slot), `receive(from, blob)`,
`new_epoch(roster)` (host; needs a ready pair with each), `peer_gone(slot)` (the host, or the new one, then
announces the next epoch by itself) all return `[(to, blob)]`; `code` (4 indexes, `None` until every reveal
checked), `epoch`, `active` (the epoch being sent), `roster`, `host`, `sealer`, `opener`, `failed`, `warnings`.
Any `NotSecure` from a pair with a roster member, or from the group checks, ends the call for that member
(`failed`, everything refused). A failing pair with a slot outside the roster (a stranger with a wrong link, caps
naming other slots) only drops that pair (`warnings`).

**What G2/G3 must respect.** Messages of one sender to one receiver arrive in order (the server keeps per-recipient
order); `peer_gone` reaches each member in the same order as the messages around it (a leave before the next
host's epoch). A newcomer learns who the host is from its first `epoch` (the server need not tell it; the code binds
it). Pair re-handshakes are started by the client of the higher slot; the next epoch then uses them.

**Measured (G1, 10 Dec 2026).** 25 members: all 300 pairs, one epoch and one code in 0.7 s in Python (OpenSSL)
and ~2 s for the whole group in one headless Chromium page (pure-JS X-Wing); a member does only its own 24. The
biggest blob is a `hello` (1.7 KB); a 25-member `reveal` 1.9 KB. A sealed voice frame is 80 bytes + a 4-11 byte
header (1 + KID 3-5 + counter 0-5; it depends only on slot, epoch and counter).

**Limits, honestly.** Sender keys are symmetric: any member can forge another member's voice towards third members
(as in every SFrame sender-key design without signatures; MLS-based SFrame has the same). The third-party check
of §6 compares two members' views of their pair only when both used the same pair generation; a middle-man who
makes the generations differ is left to the group code (one try in 2^24).

## 6. Verification in a group

Pairwise emoji do not scale (28 codes for 8 people). Instead **one group code per epoch** that every member's
screen shows and one person reads aloud.

- **Inputs**: each member i computes `V_i` = the list, for each of its pairs, of `(slot_a, slot_b, pk_a, n_b)` as
  **it saw them** (the non-grindable SAS inputs of 1:1 §5.3 step 6), plus the roster and epoch.
- **Commit, then reveal, at group level**: after its pairs are confirmed, each member sends
  `C_i = SHA-256("osyr-group commit v1" || r_i || V_i)` (r_i 32 random bytes) to everyone, and only after holding
  every roster member's commit, reveals `(r_i, V_i)`.
- **Checks**: each member compares every other member's `V_j` entry for their common pair with its own: a mismatch
  stops the call ("not secure"). A middle-man in pair (A, B) makes A's own view differ from B's own view; it can
  forge what A is told about B's view, but then A's and B's codes differ.
- **Code** = `SHA-256("osyr-group sas v1" || room || e || sorted (slot, r, V))`, first 24 bits → 4 emoji (same list
  and names as 1:1). Each member computes it with its own V and the others as revealed. Every r is fixed (committed)
  before anyone's r is revealed, so a middle-man gets one 1-in-16.7-million try per epoch, as in 1:1.
- **Reading it**: the screen says "one person reads the 4 emoji; everyone checks". The host's screen has the button
  "read code now" which, with the 1:1 say-code setting, speaks it locally.
- **New epoch = new code.** On a join, the new code is shown with a short sound and "new person: check the code
  again". On a leave the code also changes but a check is optional (no new pair exists). The newcomer must hear it.
- **Verified contacts**: in the roster each member shows "verified contact" (card proof on that pair and its key
  in `verified.json`), "contact" or "guest (says they are X)". If every pair of an epoch is between verified
  contacts, the screen says so and the code check is optional, like 1:1. A guest's name is always its own words,
  shown as such, never as a contact's name.

## 7. Links, invites and the server

### 7.1 Group room API (new ops in `call-server.py`, same rules: one URL, RAM only, no ids in logs)

| op | body | result |
|---|---|---|
| `group.create` | `room, join_hash, max (2..8, later 16), topology, ttl, challenge, pow` | `ok + cap (slot 0)` / `exists` / `limit` |
| `group.knock` | `room, join, challenge, pow` | `ok + knock id + cap` (waits in a lobby) / `gone` / `full` / `locked` |
| `group.admit` / `group.deny` | `room, cap (host), knock` | `ok + slot` |
| `group.remove` | `room, cap (host), slot` | `ok` (its cap dies at once) |
| `group.lock` / `group.unlock` | `room, cap (host)` | no more knocks |
| `group.send` | `room, slot, cap, to (one slot; no "*" since the G4 review), seq, blob` (≤ 8 KB) | `ok` |
| `group.recv` | `room, slot, cap, after` | messages addressed to this slot, and `{from, gone}` leave/removal events in order (long poll, one per slot) |
| `group.leave` / `group.end` | `room, slot, cap` / host cap | `ok`; room forgotten 10 s after the end or the last leave |
| `group.wait` (added in G2) | `room, knock, cap` | the knocker's long poll: `waiting` / `admitted` (+ slot, member cap, max, topology, host) / `denied` |
| `group.members` (added in G2) | `room, cap (host), after` | host only, long poll on a version: lobby (knock ids, opaque hello blobs), member slots, host, locked. No names |
| `group.invite` | `room, cap (host), invite_hash` | a pre-admitted ticket for a rung contact (§7.3) |

Host rights are server-enforced (caps), and also end to end: the epoch and removal messages travel sealed over the
pairwise channels, so a server that "removes" someone cannot add anyone (no pairwise handshake without the link psk)
and a server that keeps a removed member connected gains nothing (no new sender keys reach it).

### 7.2 The group link

- **Multi-use until the call ends** (unlike the 1:1 link): everyone invited uses the same link. Unjoined, it dies
  at `ttl` (1 h as 1:1); once the call runs, at the end of the call (4 h max). After the end the room id is marked as
  in 1:1, so the link never opens a room again.
- **Every knock is admitted by the host** (rec.): the lobby shows "someone wants to join (says: Luis)". Option for the
  host: "admit everyone with the link" (off by default). Lock when everyone is in.
- Because the link lives longer and reaches more inboxes, the history and mail-provider risks of CALLS-PLAN §2 are
  larger; the host's admit step and the group code are the guards. Mail text advises a private window on shared
  computers.
- Limits: max members (D-G1), lobby ≤ 4 pending, knocks per visitor per hour, proof of work on knock, messages and
  bytes per room scaled by members (handshake traffic is ~N² × 3 KB), rooms per visitor per hour shared with 1:1.
- **Personal call link** (being built for 1:1): not for groups in the first version; a group always gets a fresh link.

### 7.3 Ringing several OSYR users

The host rings each contact's box as in 1:1 §5.5 with a ring blob carrying `{g: s, ticket, card}`: `s` is the group
link secret and `ticket` a per-invitee random token whose hash the host registered with `group.invite`, so a rung
device that answers is admitted without waiting in the lobby. A rung device shows "group call from Ana (from your
contacts) with N others"; missed/refused as in 1:1. Ringing goes out only after the person's yes for the whole list
("ring Luis, Marta?"), like the 1:1 confirmation; the model never sees the link or tickets.

G2 built (branch `g2`, `scripts/call-server.py`, `tests/group_server_cases.py`): the ops above plus `group.wait` and
`group.members`; `group.knock` also takes an optional opaque `blob` (hello for the host, 2 KB) and `ticket`; members max
`--group-max` (default 8, hard 25); host rights pass to the lowest slot when the host leaves; the last one out ends the
group; `to` is one slot (`"*"` was dropped after the G4 review); messages carry `from` (slot).

G3 reconcile (branch `g3`): G2 already stamped `from` from the sender's cap and kept per-recipient order, but never
told members about a leave or removal. Now `_drop_member` puts `{n, from: slot, gone: true}` into every remaining
member's queue, in order with the messages around it (never refused by the queue limits); `group.recv` returns it and
the page hands it to `peer_gone`. `turn.cred` also takes `{room, slot, cap}` of a present group member (4 per slot,
none in the lobby; the `turn` branch is merged into `g3` for it). Tests in `tests/group_server_cases.py`.

### 7.4 The page (G3, built)

`call.html` serves both kinds of link: `#g1.<s>` (guest) and `#g1.<s>.h` (host; the no-link screen also has "Start a
group call", which makes `s` in the browser). `call.js` hands them to `group.js`; frames go through
`group-worker.js` (one `GroupSealer` for every connection, one `GroupOpener`; keys mirrored from `GroupMember` as it
makes them). Formats added by the page, all inside what 5.3 already defines:

| what | format |
|---|---|
| knock blob (the guest's name, for the host only) | base64(iv 12 ‖ AES-256-GCM(HKDF(s, "osyr-group knock v1", 32), iv, aad = room, JSON `{"n":name}` padded with spaces to 160 bytes)): names cut to 60 UTF-8 bytes; 188 bytes for every name; the server cannot read it |
| group.send blob | base64 of: `0x01 ‖ JSON {"p":G,"m":..}` (pair handshake), `0x02 ‖ u32 G ‖ u32 n ‖ box` (sealed control), `0x03 ‖ u32 G ‖ u32 n ‖ box` (sealed page message); boxes are binary (no double base64) |
| page message to one peer | sealed with the same pair's `k_sig` and counter as the control messages (one ordered chain per peer): `{"t":"page.sdp","d":{type,sdp}}`, `{"t":"page.ice","c":..}`, `{"t":"page.name","n":..}`; the `page.` prefix and the kind byte separate them from control messages, which GroupMember's parser refuses |
| every sealed plaintext (control too) | JSON padded with spaces to 160, 640, 2560 or 5120 bytes |

Media: one `RTCPeerConnection` per other member, the higher slot offers once, never a renegotiation;
`iceTransportPolicy: "relay"` with `turn.cred` for every page (a browser page is always a link guest, G-D4); no TURN on
the server = the call does not start ("no_relay"), never a direct fallback. Opus `maxaveragebitrate=24000;cbr=1;
usedtx=0`, frames padded to 64 (80 bytes sealed). The audio-level extensions (`ssrc-audio-level`, `csrc-audio-level`)
are refused with `setHeaderExtensionsToNegotiate` where the browser has it and removed from every local and remote
SDP. The host admits, refuses, removes and locks. Admission is end to end: the host pairs with, and puts in an epoch,
only slots it admitted itself (or inherited in the roster when the host rights passed to it); messages from any other
slot wait for the admit answer and after 5 s the host's screen says the server added someone it did not let in. A
newcomer pairs with everyone the first `epoch` names. From a leave or removal (or an epoch whose roster drops someone)
until the next epoch's key is active the worker sends nothing (the old key never seals again); not active in 10 s =
"not secure". The code on screen is G1's code bound to the host's slot and name (`SHA-256("osyr-group page code v1" ‖
code(4 bytes) ‖ u16 host ‖ u16 len ‖ name)`, 24 bits), and every screen says who the host is (their own words). A
frame that would not fit one 64-byte unit is dropped and counted, never sent bigger. Server side (review G4):
no `to: "*"`, send budgets per member and 10-minute window plus a per-visitor byte budget, and `turn.cred` only once
the group has two members (a credential cannot be revoked; it ends with the group). The group code is shown at every epoch
and "the code has changed, check it again" for 30 s after a change. Guard: mic off until frames pass the worker; a
connection whose transforms see no frames 8 s after it connected with keys stops the call ("unsupported").
Not yet in the page: pair re-handshakes every 30 min (5.2 step 9), verified-contact badges, who-is-talking,
"admit everyone", a sound on a new code. Test: `tests/call_page/group.js` (local coturn on loopback, one browser per
page with its own tone).

### 7.5 OSYR in a group call (G5, built)

**Helper** (`osyr-call-rtc` 0.2.0, `src/groupcall.cpp`): a first line `{"op":"group","slot":S}` selects group mode.
Ops: `sender_key {slot, epoch, key, salt}` (hex; this member's own key also arms the sealer), `hold {above: E}` (stop
sending until an own key of an epoch above E; a late own key of E or older is ignored), `stats` (one now), `forget {slot}`, `peer {id, role, ice, relay}` (one PeerConnection per member, always
`TransportPolicy::Relay`), `signal`, `close {id}`, `mute`, `stop`. Events: `signal`, `state {id, s}`, `guard`,
`stats` (every second: per connection sent / seen / opened / dropped / wrong-slot / RTP extensions seen / played),
`error {why}`, `ended`. One Opus encoder (24 kbit/s CBR, FEC, no DTX); each 20 ms frame is padded to 64 and sealed once
(`GroupSealer`, 80 bytes) and the same bytes go to every connection; the microphone stays silent until a frame
from another member has OPENED (frames that only drop prove nothing); a frame that would not fit is dropped and
counted. `GroupOpener` keyed by KID; a frame is played only if its KID's slot is the member of that connection. One
playout buffer per connection, summed, soft knee (tanh) above 0.75. No audio-level `extmap` is offered or accepted.
Per-connection guard: 8 s after a keyed connection with no frames both ways = `no_frames`.

**Python** (`osyr/call/grouppeer.py`): `GroupPeer` speaks §7.4 byte for byte (knock blob, kinds 0x01/0x02/0x03,
padding, `page.name/sdp/ice`), as host or guest, with the host-admitted-set rule, hold from a roster drop until the new
key (10 s → `not_secure`) and the display code. Of a slot the host did not admit, only `page.ticket` is taken (the
rest waits); no connection is opened to it and it is not a member. One addition the page ignores: a ring's ticket `t`
never leaves as itself: the knock carries `HKDF(t, "osyr-group ticket server v1")` (the host registered its SHA-256
with `group.invite`), and the rung guest sends the host `{"t":"page.ticket","k":HKDF(t, "osyr-group ticket e2e v1")}`
sealed in its pair; the host, the only one holding that value's hash, admits the slot. The server, which saw the knock,
cannot make the proof (review of G5).
`osyr/call/group.py`: `GroupSession` (the detached process, state file with counts for the assistant and names only
for the window, notices, the code spoken at each new epoch when say-code is on, traces `call group` with codes
`GROUP_ENDED`, `REMOVED`, `NOT_SECURE`, `FULL`, `LOCKED`, `DENIED`, `NO_RELAY`, ...), the words in 7 languages, the
window. `osyr/call/groupcli.py`: `osyr call group <contacts...> | link | join | admit [N] | deny [N] | remove N |
lock | unlock | status | leave`. Each host decision takes a yes of its own: a token with a fresh nonce bound to the
operation, the person (knock id or slot, never a position in a list that may move) and the call's process; the
question names the person in their own words, shown to the person only (the chat asks it itself); the call window's
keys make their own. The link goes to the person only (as `mylink`); `join` reads the clipboard and asks its own
question saying so, refuses a link passed in the chat or a copy the assistant made (the chat's clipboard tool marks
its copies, `osyr/clipboard.py`; the shell guard refuses `wl-copy`), and starts muted until the person unmutes in
the window. A ring blob for a group is
`{g: "g1.<s>", ticket, n, t, card}`; the listener notifies "Private group call from X (N invited)" and answering starts a
guest `GroupSession` with the ticket. Up to 4 members (3 rung).

Tests: `tests/call_page/group_rtc.js` (OSYR host + 3 pages with a late join, a removal and the host leaving; a page host
+ 2 OSYR + 1 page, the page host removing an OSYR; an OSYR host ringing an OSYR guest with a ticket, and an unknown
ticket that waits and is refused): every member hears every other (Goertzel/FFT of distinct tones), the same code on
every screen and in OSYR's events, the removed member's connection closed and the new epoch only.
`tests/callgroup_cases.py` (368 checks: rings, words, window, tokens, the command against the real server, three
`GroupSession`s with the helper on a local coturn). `tests/call_rtc_cases.py` runs `groupframe-test` against
`tests/group_vectors.json`. Bench families `call-group-*` and `call-group-link-*` (es, en; fr, ca, de, it, pt
measure-only).

### 7.6 The forwarder (G6, built; not installed)

**What runs.** `sfu/` is a Go module (`osyr.org/sfu`, pion/webrtc v4.2.29, versions pinned in `go.mod`/`go.sum`, Go
1.27): the binary `osyr-sfu`, `internal/ticket` (format below, with a test vector shared with Python) and
`cmd/sfu-load` (the load tool). It forwards sealed frames and nothing else: it holds no key, opens no frame,
decodes, mixes and records nothing, and picks no speaker. Each member has **one** PeerConnection to it: the
member's offer has one `sendonly` audio m-line (its voice) and `max-1` `recvonly` ones (**positions**); the forwarder
answers with one track per position and gives each other member of the group one position of this member, for the
life of the connection, so a join or a leave never renegotiates. A position that changes source keeps its RTP
sequence and timestamp running. The receiver opens every frame by its KID (slot, epoch) only. Per packet the
forwarder rebuilds the RTP header for the leg (SSRC, payload type, sequence, timestamp) **without any header
extension, CSRC or padding** and copies the payload, the sealed frame, byte for byte. Its media engine registers
Opus only and **no header extension**, with an empty interceptor registry (pion otherwise adds transport-wide
congestion control, which negotiates an extension, plus NACK, reports and stats): no extension can be negotiated,
and none a sender adds is passed on. RAM only; the log has counters only (no group id, slot or address); pion's own
log is off. ICE-lite on the public address (`--public-ip`), DTLS-SRTP per leg (AES-GCM preferred). **IPv4 only** for
now (no UDP6 candidates): the provider's firewall rules for the media ports will be IPv4; IPv6 can be added later
(one setting in `buildAPI` and the rules).

**Signalling.** One URL, `POST /sfu/v1` (Apache passes `call.ccmai.org/sfu/` to `127.0.0.1:8096`; the page posts to
`sfu/v1` relative to itself, so `connect-src 'self'` still holds): `{"op":"join","ticket":T,"sdp":OFFER}` ->
`{"r":"ok","sdp":ANSWER}` (every candidate in it: no trickle; the member's candidates are not needed, ICE-lite learns
them from the member's checks) | `gone` | 429 `limit` | 400. `{"op":"kick","ticket":K}` -> `ok`.
`{"op":"renew","tickets":[R...]}` -> `{"r":"ok","n":N}` (the lease round, below).

| ticket | format |
|---|---|
| join (call server, op `group.sfu`, to a present member of a group with 2+ members; 16 per slot; lives 60 s) | `1.<group 32 hex>.<slot>.<max>.<expiry unix s>.j.<mac 64 hex>` |
| kick (call server -> forwarder, in the background, when a member leaves or is removed; tried again until it expires) / end (the group ended or was forgotten) | same with kind `k` / `e` |
| renew (call server -> forwarder every 2 min, one per present member of each group that used the forwarder) | same with kind `r` |
| mac | `HMAC-SHA256(secret, "osyr-sfu ticket v1|" + everything before ".<mac>")`; the secret is shared like coturn's (`--sfu-secret-file` on both) |
| group | `HMAC-SHA256(secret, "osyr-sfu group v1|" + room)[:16]`: the forwarder never learns the room id |

The forwarder refuses a ticket that is changed, expired or longer-lived than 300 s, of another kind, with `max` above
`--max-members`; a kicked slot (and an ended group) stays refused for 300 s, longer than any join ticket issued
before the kick. **A join ticket joins once**: the forwarder remembers its MAC until it expires (a copied ticket
cannot open more legs), and counts joins per slot (6 a minute) and per group (4 x its max a minute). **Leases**: a
leg the call server has not renewed for `--lease` (5 min; it renews every 2) is closed, so a kick lost while either
server restarted cannot leave a removed member connected for longer than that. `group.create` answers `"sfu": true|false`; the first ticket marks the group's topology `"sfu"`,
which `group.knock`/`group.wait` then tell newcomers.

**When (page `group-sfu.js`, `GroupPeer`, the helper; one rule).** Mesh up to 4. A member moves to the forwarder
once an epoch's roster has more than 4 members, or at once when `group.wait` said the group is on it, and **never
goes back to the mesh in that call**: every member sees the same rosters (they are bound in the group code), and the
sticky flag on the server tells a late joiner of a group that shrank to 4 or fewer; a server that lies about it only
breaks the call (the forwarder sees sealed frames, and mesh connections are relay-only). On the switch the mesh
connections close and one forwarder connection opens (at most ~1-2 s without voice). A host makes groups of up to 8
(`SFU_MAX`) when the server has a forwarder, else 4. Mesh offers that arrive after the switch are ignored. A failed
or silent forwarder connection is made again with a fresh ticket, every 12 s for at most 45 s (CALLS-PLAN 5.8, page and
OSYR); the per-connection frame guard (8 s) applies to each new one.
**Helper** (`osyr-call-rtc`): op `{"op":"sfu","positions":N,"ice":[]}` closes the mesh connections and opens one
connection, id 65536 (offer out and answer in as `signal` events/ops with that id); any frame on it that opens with a
roster member's key, not its own, is played, one playout per sending slot, into the same mixer; `peer` is refused
after it. **Python** (`GroupPeer`): `group.sfu`, then the helper's offer POSTed to `sfu_url` (default: the call
server's URL with `api/v1` -> `sfu/v1`, also when the api is the session's own function: v0.55.0's `GroupSession`
left it empty and a fifth member ended with `no_relay`) and the answer handed back.

**Decision of 11 Dec 2026: the forwarder from the start, any size.** Testing v0.55.0 on ccmai.org showed that groups
of 2-4 never connected: in the mesh every member is relay-only, so both ends of each connection are addresses of
the TURN server, and coturn refuses a relay-to-relay path because the server's own IP is a `denied-peer-ip` (403);
the page still said "In group call, end-to-end encrypted" with 0 packets. Of the two fixes (allow the own IP in
coturn, or skip the mesh) the owner chose not to touch coturn: **when the call server has a forwarder, every group is
made with topology `"sfu"`** (the host asks `group.sfu` on the new room first: `gone` = there is a forwarder, `none`
= there is not, nothing is made), so every member goes to the forwarder at once (the host once its first epoch has
someone else) and no member-to-member relay path is ever needed. The mesh through TURN stays only as the fallback for
a call server without a forwarder (`make_group(sfu_first=False)` keeps it for tests). Page (`group.js`), `GroupPeer`
(`topology="sfu"`) and `osyr call group` (`make_group`, the job's `topology`) follow this rule. Also since then: a
connection opened and none connected within 30 s ends the call with `no_media` (the page's new error text, OSYR's
`NO_MEDIA`), and the page says "in group call" only once a connection carries it.

**No TURN for the forwarder (decided in G6).** Members, link guests included, talk to the forwarder **directly**:
it is on the VPS's public address, so every member sees only that address and never another member's (G-D4 holds
without a relay), and it is ICE-lite, so one path per member to a public UDP port almost always works. A relay in
front of it would add a hop, a second service seeing every address (the forwarder already sees them, as coturn
does) and coturn ports for nothing. Not covered yet: networks that block UDP outright (some corporate Wi-Fi); a
later fix is pion's ICE-TCP on one TCP port, or TURN-over-TCP in front of the forwarder for those only.

**Limits** (flags): `--max-groups 64`, `--max-members 25` (the call server's `--group-max` must not exceed it),
`--max-peers 400`, only payloads of a sealed voice frame's size are forwarded (`--min-payload 84`, `--max-payload
91`), per member `--rate-pps 60` packets/s (voice is 50) and `--rate-kbps 96` on the wire (token buckets; each
packet also pays 44 bytes of IP, UDP and SRTP overhead, so floods of tiny packets cannot pass; one voice stream is ~60
kbit/s that way), a connection that is not up in 30 s or lives past `--max-life-hours 4` is closed (timers stopped
when the leg leaves: no goroutine sleeps per join), offers of audio only with exactly one sendonly m-line and 1..max-1 recvonly ones. `--ports 49210-49260`
(distinct from coturn's 49160-49200): every port is bound at start and connections are spread over them in turn (the
one-port-per-connection mode is gone: consent lives on these sockets). One socket's send lock caps at
about 40 000 packets/s out (measured: at 30 groups of 8 on one port half the packets were late or lost), so the
pool matters.

**Review fixes (11 Dec 2026, independent review of G6).** (1) ICE-lite follows whatever pair a check with a valid
MESSAGE-INTEGRITY nominates, so a replayed or spoofed binding request could turn a leg into a stream towards a
third party: the remote address may change only within 10 s of the first selection, at most 4 times (browsers
settle on a better pair at the start: the page tests saw it on every leg), and any later change closes the leg
(the member joins again with a fresh ticket). Inside that window a member could still forge its source as a third
party, so the forwarder also checks **consent** (RFC 7675 style, `sfu/consent.go`, on the muxed sockets): it sends
its own STUN binding request (the leg's ICE credentials, a fresh transaction id) to the selected address at once
and every 5 s, and RTP/RTCP go to an address only while a valid answer from exactly that address came within 15 s
(STUN and DTLS pass); a new address gets no media until it has answered once. A victim cannot answer (it does not
hold the leg's password) and the member cannot answer for it (it never sees the transaction id); an address belongs
to one live leg at a time. Load test with it: unchanged (every packet delivered, ~3.3 cores, no consent drop). (2) single-use join tickets, join rates, timers instead of sleeping
goroutines. (3) the packet budget and the size range above. (4) kicks retried until they expire, a group forgotten
without an end is ended at the forwarder, leases. (6) a join that failed after its connection existed no longer
counts the leg out twice (handlers registered last, and marked gone before the close). (7) the unit denies
private, CGNAT, link-local and unique-local destinations (`IPAddressDeny`; loopback stays for the signalling) and has
no `AF_UNIX` (traced: unused). (8) IPv4 only (above). (9) the profiler is only in a build with `-tags pprof` and
listens on a loopback address only; the default binary has no `net/http/pprof`. `govulncheck`: the module's
`golang.org/x/net`, `x/crypto` and `x/sys` were old (one reachable finding, GO-2026-5942 through the load tool's
mDNS; 35 more in code not called); updated to x/net 0.65, x/crypto 0.61, x/sys 0.51: no vulnerabilities found.

**Tests (G6).** `tests/call_page/group_sfu.js` (54 checks; the real page, call server, forwarder with `--capture`
and a local coturn for the first 4): 4 pages in the mesh; the 5th join moves all to ONE connection to the forwarder
(no relay policy, no ICE server, every remote candidate the forwarder's port, 1 sendonly + 7 recvonly transceivers);
8 pages, each a distinct tone, every page hears all 7 others (FFT of each position) with the same code at every step;
the forwarder's own capture of what it received: 2000+ packets, every payload an SFrame header + **80** sealed
bytes, **no header extension, no padding**, KIDs of the 8 slots only; a removal kicks the page out of the forwarder
and the other 7 go on hearing each other; a late joiner of a group already on the forwarder never opens a mesh
connection; the call server saw no SDP or name, the forwarder no room id or name, and logged counters only. Then
OSYR with pages: a page host, 2 pages, an OSYR member in the mesh (3 helper connections), the 5th member moves it
to the forwarder (connection 65536 only), a second OSYR joins straight onto it; both show the pages' code, hear
every other tone in their loudspeaker (Goertzel) and every page hears both; no extension arrives at the helper and
every frame it seals is 80 bytes. `tests/group_sfu_cases.py` (33 checks, with `SFU_BIN` the real forwarder too):
`group.sfu` (wait/none/gone/limit), the ticket vector, no room id in a ticket, kicks for removal, leave and end only
for groups that used the forwarder, a kick refused by a restarting forwarder sent again, a forgotten group ended,
lease rounds (present members only, none for ended groups or groups that never used it), the topology flag, a
changed or join ticket cannot kick, a kicked slot cannot rejoin, renew tickets counted. `go test ./...` in `sfu/`:
the ticket vector and refusals, a join ticket that joins once, join rates, no goroutine left after legs come and
go, the packet budget and size range, the pair guard, the peer count after failed joins, leases, the profiler's
loopback check (each checked to fail with its fix taken out). G3's `group.js`, G5's `group_rtc.js`,
`callgroup_cases.py`, `call_rtc_cases.py`, `group_server_cases.py`, `call_server_cases.py`, `groupcrypto_cases.py`
still pass (with g5's review fixes merged).

**Load test (11 Dec 2026, this VPS, the load tool on the same machine; run again after the review fixes: every
packet delivered, ~3.3 cores, 115 MB, no drop by size, rate or pair).** `sfu-load --groups 30 --members 8
--seconds 60`: 240 connections up in 1.7 s; 11 200 packets/s in, 78 600 out; **every member got every other's
packets, byte for byte** (lowest share of what a sender sent: 1.00; no extension arrived although the tool put one
on every packet it sent in the short runs); forwarder **~4.2 cores** (420 % of one core, utime+stime from /proc),
125-225 MB resident; on the wire (IPv4, 91-byte payloads) ~12.7 Mbit/s in and ~88.6 Mbit/s out. One group of 8:
0.26-0.43 of a core, ~3.1 Mbit/s out, ~0.4 in. So the estimate in 4.2 ("well under 1 % of a core per call") was
wrong by 30x: on this VPS a forwarded packet costs ~50-80 µs of CPU, mostly the `sendto` system call per packet
and per leg (SRTP itself is cheap). The unit caps it at 4 cores (`GOMAXPROCS=4`, `CPUQuota=400%`), enough for ~25
calls of 8 at once, far above what OSYR needs now; batching sends (`sendmmsg`) is the fix if it ever matters.
Traffic: an 8-member call is ~3.5 Mbit/s both ways, ~1.6 GB per hour.

**Video in the page (V6, 11 Dec 2026, branch `videocalls`).** Only on the forwarder (a mesh group stays voice-only).
Each frame is sealed with the member's group video key for that track (`"osyr-group track key v1"||t||slot||epoch`,
VIDEO-CALLS-PLAN 5.1), changed with the voice keys at every epoch; the sealers live across reconnect legs. What a
member shows goes over the sealed pair channel as `{"t":"page.video","cam":bool,"share":bool}`, and only to members
whose `page.name` said `"v":1` (an OSYR before this release ends the call on a page message it does not know;
`grouppeer.py` now says `"v":1` and keeps the counts). One share at a time: the Share button says who already shares;
a share the forwarder drops gives up after ~4 s. OSYR members (the helper) have no group video yet: voice only.

**Video (V5, built on the branch `videocalls-sfu`, 11 Dec 2026; `docs/VIDEO-CALLS-PLAN.md` 8.4).** The same
forwarder carries sealed video. A member's offer is audio only, exactly as above, or audio followed by video m-lines in
a fixed order: one `sendonly` (its camera), one `sendonly` (its screen share), `max-1` `recvonly` camera positions and
one `recvonly` screen position, VP8 only (groups of up to 8; any other layout is a 400). Every member's camera goes to
the camera position each other member gave it; the screen packets of the **one** current sharer go to every other
member's screen position (first come; another member's screen packets are dropped and counted `drop_busy` until the
sharer has sent none for 3 s). The payload is copied byte for byte and the header rebuilt per leg with no extension
(none is registered for video: **no transport-wide-cc, no REMB**). The only bytes read are the clear VP8 payload
descriptor and, on a frame's first packet, bit 0 of the synthetic prefix (key frame or not): a position starts, and
switches to another source, only at a key frame. RTCP on video legs is handled in the forwarder, not by pion
interceptors (audio legs keep the empty registry): a receiver's NACK is answered from a 1 s buffer of what that leg
sent, gaps in a sender's stream are NACKed to it, a receiver's PLI/FIR becomes one PLI to the source's sender (at most
one per source stream per second), and each video sender gets a PLI when a member connects. Checks: payloads 1-1300
bytes, a valid descriptor and prefix; per stream 600 kbit/s (camera) or 1.5 Mbit/s (screen) and 250 packets/s; and
`--video-out-mbps` (200): above it new video packets are dropped (`drop_video_cap`), voice never. Counters (log only):
`pkt_in_video`, `bytes_in_video`, `pkt_out_video`, `bytes_out_video`, `key_frames`, `pli`, `pli_in`, `nack`,
`nack_out`, `resent`, `drop_busy`, `drop_video_cap`, `drop_desc`. `--capture` also records video payload heads (in and
out). `sfu-load --video` adds a synthetic ~335 kbit/s camera per member. **Measured on this VPS** (load tool on the
same machine, 4 groups of 8, 20 s, voice and cameras): every member got every other's camera packets, byte for byte
(share 1.00, no extension, no changed payload); 1150 video packets/s in and 8060 out (voice 450 in, 3100 out);
forwarder **~1.08 cores** (~0.27 of a core per 8-person call with all cameras and voice), 80 MB; on the wire ~10.6 Mbit/s
in and ~74 Mbit/s out of video (18.5 per call of 8, as VIDEO-CALLS-PLAN 3.3 says). Tests: `go test ./...` in `sfu/`
(`video_test.go`: offers and answer, bad layouts, camera routing and capture, one screen sharer and takeover, PLI on
join and its rate limit, receiver PLI/FIR, waiting for a key frame, size/rate/descriptor drops, the cap never touches
voice, NACK answered, audio-only unchanged).

**Install (G7, owner's yes; done 11 Dec 2026 as below; `sfu-load` filters its own candidates to loopback, so a test from outside needs a copy without `SetIPFilter`).**
1. Build: `cd sfu && CGO_ENABLED=0 go build -trimpath -o osyr-sfu .` (here or on another machine: one static binary;
   Go is not on the VPS and need not be). `go test ./...` first.
2. `sudo install -d -m 755 /opt/osyr-sfu && sudo install -m 755 sfu/osyr-sfu /opt/osyr-sfu/`
3. Secret: `sudo install -d -m 750 -o root -g osyr-call /etc/osyr-sfu && head -c 48 /dev/urandom | base64 | sudo tee
   /etc/osyr-sfu/secret >/dev/null && sudo chmod 640 /etc/osyr-sfu/secret && sudo chgrp osyr-call /etc/osyr-sfu/secret`
   (both units read it through `LoadCredential`).
4. `sudo cp sfu/deploy/osyr-sfu.service /etc/systemd/system/` (check `--public-ip`), `sudo systemctl daemon-reload &&
   sudo systemctl enable --now osyr-sfu`; `journalctl -u osyr-sfu` shows one start line and counters only.
5. Call server: merge `sfu/deploy/osyr-call-sfu.conf` into the existing `osyr-call.service.d/turn.conf` (ONE
   `ExecStart` with the TURN and the `--sfu-*` arguments, both `LoadCredential` lines), install the new
   `call-server.py` and the page (`group.js`, `group-sfu.js`, pinned `call.html`, as in 7.4) as usual, restart.
6. Apache: the `/sfu/` ProxyPass of `scripts/osyr-call-apache.conf` into `call.ccmai.org.conf` (backup first),
   `configtest`, reload.
7. Contabo firewall (the owner): UDP 49210-49260 inbound from anywhere.
8. Test from a Docker container (counts as outside for `cloudflare-only.inc` checks) and a phone on mobile data:
   5 people in one group; then `ss -uanp | grep 4921` and the counters. Before opening the ports: an independent
   review of `sfu/` (a new Internet-facing UDP service, risk list in section 10); the unit's `SocketBindAllow` and
   `DynamicUser` sandbox has not run under systemd yet (built and checked only with `systemd-analyze verify`).

`osyr call group` makes groups of 8 when the call server says it has a forwarder (`make_group` asks for 8; the host
lets in no more than 4 otherwise) and rings up to 7 (3 otherwise). The help says ccmai.org runs the forwarder (since 11 Dec 2026) and takes 8; the page's intro (`g_intro` in `i18n.json`) says "up to 4 people (8 when the call server runs its forwarder)" in
every language
(G8's words; the bench families name no limit).

**When the forwarder cannot be reached**: a call server without `--sfu-secret-file` answers `group.sfu` with `none`
and `group.create` with `sfu: false`, so nobody ever tries the forwarder: groups use the mesh, the fifth person
waits in the lobby, the page's "let in" button is greyed and `osyr call group admit` answers `CALL_GROUP_FULL`. Since
v0.56.0 a call server WITH the secret also checks that the forwarder answers on its control URL (an empty `renew`,
the answer kept 5 s) before saying it has one, so while `osyr-sfu` is down new groups are made as mesh groups instead
of failing. A group already on the forwarder when it goes down reconnects (fresh tickets) if it is back
within 45 s, else ends with "lost" (CALLS-PLAN 5.8).

Not yet: UDP-blocked networks (above), IPv6 media (IPv4 only, above), pair re-handshakes every 30 min. (Re-joining the forwarder or a
mesh pair after a network change: done, CALLS-PLAN 5.8.)

## 8. Clients

| Client | What changes |
|---|---|
| **Page** (browser guests, Android WebView) | `g1` links; group state machine over `group.*`; N-1 pairwise handshakes in parallel (reusing `Caller`/`Guest` of `callcrypto.js`); `GroupSealer`/`GroupOpener` keyed by KID; mesh: N-1 `RTCPeerConnection`s with one shared sealer in one worker; SFU: one connection, fixed receive slots; strip audio `extmap`s; roster UI (badges, lobby, admit/remove/lock for the host, who-is-talking from opened frames); group code; 7 languages. Encoded Transform constraints as 1:1: `RTCRtpScriptTransform` or `createEncodedStreams`, refuse with neither, P4 guard per connection (no frames sealed and opened within 3 s → stop). With `createEncodedStreams` the streams of every connection must be transferred to the one worker |
| **OSYR helper** `osyr-call-rtc` | protocol v2: `sender_key {slot, epoch, key}` messages replace the single `keys`; many connections (mesh) or one with N-1 receive tracks (SFU); **one Opus encode**, the sealed frame sent to all; one playout buffer per remote slot and a mixer (sum, soft clip) to the speaker; limits per slot (the 1:1 hostile-input limits × slots) |
| **OSYR Python** | `rtc.GroupPeer` over `callcrypto.py` (pairwise handshakes, epochs, group code, sealed control); `osyr call group <contacts...>`, `osyr call group-link`, `admit/remove/lock` commands for a person at the terminal (the model may ask, the person confirms); traces with codes only (`GROUP_ENDED`, `REMOVED`, `NOT_SECURE`, `FULL`, `LOCKED`) |
| **Android** | gets the new page as assets (unchanged rule: never loaded from the net); group ring notification; mobile-data warning above 4 members in a mesh; nothing else new. A short hand-off section added to CALLS-ANDROID.md when the page is done |

## 9. Milestones (agent days; tests in each)

| # | Piece | Estimate | Tests |
|---|---|---|---|
| G0 | 1:1 fix: strip audio `extmap` (page and helper), test that no RTP header extension leaves | 0.25 d | page test reads the SDP and captured RTP; helper test |
| G1 | **Done 10 Dec 2026** (branch `g1`, formats in §5.3): `osyr/call/groupcrypto.py`, `call/groupcrypto.js`, `tests/groupcrypto_cases.py` (244 checks), `tests/group_vectors.json` | 0.5-1 d | same bytes JS/Python; forged KID, wrong roster, replay; late joiner, removed member; middle-man in one pair → codes differ / not secure; 25 members |
| G2 | Server `group.*` ops and limits | 0.5 d | admit/deny/remove/lock caps, lobby limits, full, multi-use link dies at end, nothing on disk, no ids in log |
| G3 | Page, mesh ≤ 4 | 1-1.5 d | **headless Chromium with N pages** (2, 3, 4), each a distinct tone (300-600 Hz): every page hears every other (FFT), same code on all; late joiner cannot open frames captured before it joined; removed page gets only undecryptable frames (all dropped, silence) while the others still hear each other; every frame one size; server reads no SDP |
| G4 | Independent Opus review + fixes | 0.5 d | the review's tests |
| G5 | **Built 11 Dec 2026** (branch `g5`, §7.5): Helper v2 + `GroupPeer` + `osyr call group` + ringing several; the bench families and help of G8 for these commands too | 1-1.5 d | helper ↔ 3 pages and 2 helpers ↔ 2 pages through the real server; mixer hears all; ring with ticket admits without lobby |
| G6 | **Built 11 Dec 2026** (branch `g6`, §7.6): SFU (Go/pion) + SFU mode in page and helper, 5-8 members | 1.5-2 d | 8 pages through a local SFU; the SFU's own capture shows only sealed frames and no extension; load test: 30 synthetic groups of 8, CPU and bandwidth measured |
| G7 | Install SFU on the VPS (owner's yes), ports, unit like osyr-call | 0.25 d | from a Docker container and a phone on mobile data |
| G8 | Words: help.md, Falken instructions, bench families es+en (`call-group`, `call-group-link`) and measure-only fr/ca/de/it/pt; Android hand-off note | 0.5 d | bench run |

Mesh group calls in the browser (G0-G4): about **2-3 agent days**. Everything up to 8 people through the SFU, on
OSYR and Android: about **6-8 agent days**. Real waits: the owner's decisions, the VPS ports, a phone test.

## 10. Risks

- **Group code fatigue**: people will not re-check the code on every join. Mitigation: verified contacts skip it;
  the newcomer is told to listen; a changed code during a call is always announced.
- **N² handshakes at join time** in the page with pure-JS X-Wing: ~5-10 ms each on a phone, fine to 16.
- **Mesh ICE failures** grow with pairs; TURN (turn.ccmai.org) as in 1:1; above 4 the SFU removes the issue.
- **SFU = new internet-facing UDP service** on the VPS: memory-safe language, own account, RAM only, limits per
  room and visitor, independent review before opening ports.
- **Browser trust** (CALLS-PLAN §2) applies to every browser guest; one dishonest page breaks the group. OSYR and
  Android carry their page.
- **Own protocol**: not a standard. Kept small, built from the 1:1 handshake already reviewed, with vectors and an
  independent review (G4); MLS re-checked when its PQ suite is final.

## 11. Decisions for the owner (recommendation first)

- **G-D1 Largest group:** (a) 8; (b) 4 (mesh only, no SFU); (c) 16.
- **G-D2 Forwarding server (SFU) on the VPS for 5+ people:** (a) yes, our own small one, with a UDP port range opened
  in Contabo; (b) no, groups stay at 4 in a mesh; (c) a ready-made one (LiveKit).
- **G-D3 Who lets people in:** (a) the host admits each one (rung contacts come in directly); (b) anyone with the link.
- **G-D4 Hide members' IPs from each other:** (a) yes for link guests (relay or SFU), direct between contacts;
  (b) always direct in a mesh.
- **G-D5 Voice quality for groups:** (a) 24 kbit/s (a third less data, still clear speech); (b) 32 kbit/s as 1:1.
- **G-D6 Fix the 1:1 loudness leak (G0) now:** (a) yes, in the next release; (b) with the group work.

Sources checked on 10 Dec 2026: the IETF datatracker pages of `draft-ietf-mls-pq-ciphersuites` (-03 to -06) and
`draft-mahy-mls-pq-00`. Not checked: OpenMLS's current PQ suite support and audit status, Contabo's traffic figure.

## 12. Owner's decisions (10 Dec 2026)

- G-D1: up to 8 first (mesh to 4, the forwarder from 5 to 8), raised to about 25 once it works; the design must not
  need a rewrite for 25.
- G-D3: the host admits each person (and can remove and lock).
- G-D4: yes, link guests never see members' IP addresses (relay or forwarder); verified contacts may go direct.
- G-D5 (decided by the coordinator): 24 kbit/s CBR, 64-byte padding for groups.
- G-D6: the 1:1 audio-level leak is fixed in v0.54 (branch `calllink`).
- G-D2 (forwarder on the VPS): yes, own Go/pion forwarder; the UDP port range is opened by the owner when G5 is ready.
