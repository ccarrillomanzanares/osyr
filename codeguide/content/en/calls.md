---
id: calls
title: Calls: SIP, private calls, groups and video
short: Calls
summary: SIP calls with baresip, and private end-to-end encrypted calls by link: the keys in Python, the media helper in C++, the call server, the relay and the group forwarder in Go.
order: 140
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-calld
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-calld-ring
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call.service
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call-ring.service
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-mail-ring
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-mail-ring.service
  - board/osyr/rootfs-overlay/usr/share/osyr/call/
  - board/osyr/rootfs-overlay/usr/share/osyr/pipewire/call-echo-cancel.conf
  - scripts/call-server.py
  - scripts/call-page-pin.py
  - scripts/call-rtc-hostbuild.sh
  - scripts/call-view-hostbuild.sh
  - scripts/osyr-call-apache.conf
  - scripts/osyr-call.service
  - sfu/
  - package/osyr-call-rtc/
  - package/osyr-call-capture/
  - package/osyr-call-view/
  - package/libdatachannel/
  - package/baresip/
  - package/libre/
commands: [call]
commit: b8b07692
---

## Why this piece exists {#why}

OSYR can make two kinds of call, and they have almost nothing in common inside.

- **SIP calls** are ordinary phone calls. [[glossary#sip|SIP]] is the standard protocol of Internet phone providers. You add an
  account from your provider, and OSYR can call phone numbers and `sip:` addresses and receive calls. The work is done by
  **baresip**, a small SIP program.
- **Private calls** need no phone number and no account. You call a person (or a group of up to eight) by a link or a
  "ring" on their OSYR. The voice is **end-to-end encrypted**: the keys exist only on the two computers, so the call
  server in the middle only introduces the two sides and cannot hear anything.

The second kind is where most of the code is. The rule behind it: the server is not trusted. Everything the server
passes is sealed with keys it never sees, everything it keeps is in memory, and a person who gets a link needs only a
web browser.

## Who does what {#who}

| Part | Language | What it does |
| --- | --- | --- |
| `osyr call` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/cli.py}} and the other files of `osyr/call/`) | Python | the commands, the key agreement, the call session |
| **baresip**, **libre** | C | SIP calls ({{dir:package/baresip/}}, {{dir:package/libre/}}) |
| `osyr-call-rtc` ({{dir:package/osyr-call-rtc/}}) | C++ | the **media helper**: WebRTC with **libdatachannel**, Opus voice, VP8 video, sealing every frame |
| `osyr-call-capture`, `osyr-call-view` | C | the camera and screen source, and the video window ({{dir:package/osyr-call-capture/}}, {{dir:package/osyr-call-view/}}) |
| the call page ({{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}}) | JavaScript | what a guest opens in a browser; the same protocol as the Python |
| {{file:scripts/call-server.py}} | Python | the call server: rooms, mailboxes, long polling |
| `osyr-sfu` ({{dir:sfu/}}) | Go | the forwarder for group calls |
| a TURN relay (`coturn`) | (outside this repository) | passes the media of two sides that cannot reach each other directly |

**WebRTC** is the standard way browsers send voice and video directly between two computers. **ICE** finds a path
between them; **STUN** helps a computer learn its public address; **TURN** is a relay of last resort when no direct path
works. {{dir:package/libdatachannel/}} builds the [[glossary#webrtc|WebRTC]] library (version v0.23.2, from git).

## SIP calls: `osyr-calld` {#sip}

The program {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-calld}} runs `daemon.main()` from
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/daemon.py}}. It is a user service
({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call.service}}) that starts only if
`~/.config/osyr/call/accounts.json` exists (`ConditionPathExists`), so a person with no account runs nothing.

- It writes [[glossary#baresip|baresip]]'s configuration into the runtime folder (`baresip_config`): in memory, mode 0700, **with no
  account in it**. Each account is given to baresip over its control socket with the command `uanew`, password
  included, so the password is never written outside `~/.config/osyr/call/secrets/`. baresip's own output is thrown away because it
  can print numbers and addresses.
- The control socket is a **Unix socket**, never a TCP port. The stock baresip module `ctrl_tcp` only listens on TCP;
  `package/baresip/0001-ctrl_tcp-listen-on-a-unix-socket.patch` adds the Unix socket. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ctrl.py}} speaks to it in
  JSON inside netstrings.
- baresip uses only the modules listed in `BARESIP_MODULES` of `baresip.mk` (account, menu, ctrl_tcp, uuid, g711, opus,
  srtp, stun, ice, turn, pipewire, auconv, auresamp). By default an account uses TLS and the provider's certificate
  is checked (`sip_verify_server yes`); an account added with `--plain` uses plain UDP, and the command warns about
  it.
- When a SIP call is dialled or answered, the daemon starts an echo canceller for the call (`mic_on`), using
  {{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/call-echo-cancel.conf}}: the same file as the one of
  conversation mode ([[voice]]) with other node names (`osyr-call-source`, `osyr-call-sink`). If the canceller is
  missing, the call goes on with the default microphone and loudspeaker (headphones then avoid echo). Private calls
  do not start this canceller: the media helper records and plays through the default microphone and loudspeaker.
- An incoming call shows a notice and a ring tone the daemon makes itself; **Super+Alt+A** answers and
  **Super+Alt+H** hangs up. In conversation mode, saying "answer" also works, but only when nothing else is playing
  (`other_audio_playing` in `cli.py`), so a video that says the word cannot answer.
- While a call uses the microphone, conversation mode lets it go and comes back afterwards
  (`store.mic_busy`, `pause_talk`; see [[voice]]).

**Who is asked.** Dialling is never silent. A phone number costs money, so it is risk `spend`. A `sip:` address is
`spend` too when it may reach the phone network (a number as its user, the account's own server, an address given by
number); only a non-number user at another domain is `send` (`classify` in `store.py`). Both ask every time. `op_dial` checks again that the request carries the token that only a yes in the chat or
at the terminal produces (`store.token`); without it the answer is `CALL_NOT_CONFIRMED`. An account's password
is typed at a terminal prompt and never goes through an argument or the chat. See [[guards]] for the general idea of who is
asked, and {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/contacts.py}} for how "Ana" becomes a number or address (the Contacts application, or vCard
files in `~/Contacts`).

What is kept is described at the top of {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/store.py}}: accounts and the history are in the person's own folder
(`~/.config/osyr`, `~/.local/share/osyr`), which the assistant's tools do not read. The tool log only has codes and
durations, never a number or a name. Adding a line to the history (`add_history`) is done under a lock: the two sides of a
call and the mail watcher can write at about the same moment, in threads of one process or in two processes of the
same person, and the file is rewritten whole. So the read, the new line and the write go under a lock of the process
(`_HISTORY_LOCK`) and a `flock` of the folder; where `flock` is not available the lock of the process is all there is.

## Private calls: the link {#link}

`osyr call private <contact>` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}) does this, in order:

1. It finds the contact (it must be exactly one) and chooses the way (`route`): a **ring** if the contact has an OSYR
   call card, else a **link by mail** to their address (`--ring` and `--mail` force one; with several addresses the
   answer is `CALL_AMBIGUOUS` and `--email` picks one).
2. It asks the person (risk `send`), naming the contact and the address. The link is never in the question. At a
   terminal the command asks itself; in the chat, the chat asks and returns a token.
3. It makes a **room** on the call server (`make_room` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}). The room's secret `s` is 32
   random bytes. The **link** is the page's address followed by `#v1.` and `s` in base64url. Everything after `#`
   stays in the browser: it is never sent to the server.
4. It sends the link by mail through the Mail application (`send_link_mail`), or a ring (below).
5. It starts the call itself in a **detached process** (`start_session`): the secret goes through its standard input,
   never its command line. That process is `private._main_session`, which keeps a `Session` until the call ends.

The server does not get the secret. From `s`, both sides derive with HKDF (`derive_link` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py#derive_link}}): the **room** id, a **join** secret (the server stores only its SHA-256, so it can tell a
real guest from a guesser), and a pre-shared key (`psk`) that goes into the key agreement. A room that nobody opens lives at most
`DEFAULT_TTL` (3600 s); once joined, 4 hours at most; and a used link cannot be used again (the server keeps a mark, a hash).

Creating a room costs the caller a small **proof of work**: the server gives a challenge and the caller finds a number
value such that the SHA-256 of a fixed prefix, the challenge, the room id and that value starts with `POW_BITS` (16)
zero bits (`solve_pow`). It slows down floods; the server's limits are the real defence.

## Private calls: the key agreement {#handshake}

This runs in Python for OSYR ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}} calling {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}) and in JavaScript in the page
({{file:board/osyr/rootfs-overlay/usr/share/osyr/call/callcrypto.js}}); the two give the same bytes, and the tests compare them. The
top of `callcrypto.js` is the exact definition. The two sides are **a** (the caller, who made the room) and **b** (the guest).
The messages travel through the server as opaque blobs, in this order:

1. **b** sends a **commit**: the SHA-256 of a random 32-byte number `nB` (`commit_of`). It does not show `nB` yet.
2. **a** answers **hello**: a fresh **X-Wing** public key and its capabilities string (`CAPS` is only `codec=opus`, so nothing
   tells OSYR from a browser). [[glossary#x-wing|X-Wing]] is a key exchange that combines X25519 with ML-KEM-768, a post-quantum scheme, so recorded calls stay safe
   even if quantum computers arrive.
3. **b** encapsulates a secret to that key and sends **reveal**: `nB` and the ciphertext. It also sends its **confirm**.
4. **a** checks that `nB` matches the commit, decapsulates, and sends its **confirm**.
5. Both compute the **transcript hash** of everything said, and from the shared secret, the `psk` and the transcript, derive six values (`key_schedule`):
   a key for the signalling (`sig`), a media key and salt for each direction, and a confirmation key. A confirm is an HMAC over the transcript;
   if it does not match, the handshake fails (`NotSecure`).

Committing to `nB` before seeing the key stops either side from steering the **check code**. The code is four pictures
(emoji) chosen from a hash of the room, the public key and `nB` (`sas_of`, six bits each from the 64 in `SAS_EMOJI`). Both
screens show them, and the two people say them aloud: if they differ, someone is in the middle, and they hang up. OSYR also
reads them out with the voice, on this computer only (`osyr call say-code`).

After this, all signalling (the WebRTC offers and answers and the network candidates) is **sealed** with AES-256-GCM
under `sig`, with a counter per side (`seal_signal`): the server sees only more opaque blobs. The messages carry a first byte, `0x01` for the
handshake and `0x02` for a sealed one (`_on_blob` in `rtc.py`).

## Private calls: the media helper {#helper}

Python does the keys; a separate program does the sound. Why: the media must go through a real WebRTC stack, and
the keys must be held by a small, hardened process. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#RtcHelper}} starts
`osyr-call-rtc` and talks to it with one JSON object per line on its standard input and output (the protocol is written at
the top of `package/osyr-call-rtc/src/main.cpp`). The helper never sees the link secret; it gets only the two media keys,
with `give_keys`, on its standard input. Its first steps are `no_new_privs`, no core dump (a dump would hold the keys) and limits
on descriptors and memory.

Each voice frame is sealed with AES-256-GCM under the direction's key before it is sent (`FrameSealer` in `callcrypto.py`,
the same in the helper and the page): a header with the counter, then the frame padded to a multiple of 128 bytes, so every voice frame has the
same size on the wire. The key is ratcheted every `FRAME_RATCHET` (2^20) frames, and the receiver refuses repeated or old counters
(`REPLAY_WINDOW`, 128). A frame that cannot be sealed is not sent.

The **guard**: the helper replaces the microphone with silence until it has sealed and sent some frames and has received at least one
sealed frame of the other side; if that has not happened 3 seconds after "connected" (`GUARD_MS` in `main.cpp`), the
call stops with `no_frames`. Python checks it again (`GUARD_S`, 5 s). The person sees the code `NOT_PRIVATE`. In this way a build where sealing silently does nothing cannot make an unprotected call.

If the network path breaks (for example the wifi changes), both sides try to make a new connection (a **leg**) for up to `RECONNECT_S`
(45 s), with the same keys and counters, before the call ends with `CONNECTION_LOST`.

## TURN {#turn}

A direct path does not always exist. After the keys are agreed, `Peer._start_media` asks the server for short-lived credentials
(`turn.cred`) and gives the helper the relay's address too. The relay only passes sealed frames. The default [[glossary#stun|STUN]] server is
`stun:stun.cloudflare.com:3478` (`DEFAULT_STUN`); the person can change it in `~/.config/osyr/call/private.json` (`settings`).

## Rings, cards and identity {#rings}

A link by mail works for anyone. For another OSYR there is a nicer way, the **call card** (`osyr call card`): a long-term X-Wing key
and a **mailbox** on the server (a random id). The card string starts with `osyr-call-card:v1.`; you give it to people who may ring you
(or it comes from the Contacts application). `osyr call private` then does `box.ring`: the room's secret, sealed to the card's key
(`ring_seal`), is dropped in the mailbox. The service {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call-ring.service}}
(off until the person enables it; `osyr-calld-ring`) keeps a long poll on the mailbox (`Listener`), opens each ring, ignores replays and old rings,
and shows a notice. You have `RING_ANSWER_S` (40 s) to answer.

A ring that proves the caller's card key gives the call an **identity check**: each side sends the other a ciphertext to its card key
and then a MAC that only the holder of the key can compute (`_on_identity`); media starts only when it is right, and the call ends with
`IDENTITY_FAILED` if the proof does not come within `ID_S` (15 s). Once the person has compared the four pictures with that contact, `osyr call verify` makes the
contact **verified** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/trust.py}}): the next call with the same key needs no comparing; if the key changes, a warning stays until they compare again.

A call can also end before the other side's proof is accepted (`close_out` in `private.py`). On a card ring, once the keys exist: a wrong or late proof, or anything else wrong that arrives first (a malformed proof, a sealed message that does not open: `NOT_SECURE`), gives the warning that the other side could not prove who it is. A lost connection is reported together with "The call with {who} ended before it was verified." After your own hang-up the notice is the plain one. Any other end, for instance the other side hanging up first, gives that sentence alone, with no accusation. A ring by mail gives it however the call ended. A call that ends before the keys exist gets the usual notice.

A person can also have a **personal link** (`osyr call mylink`, `r2.` links): a stable address anyone can open in a browser to ring them.
The page makes a fresh room and rings the owner's mailbox (`link.ring`). The owner can set hours for it, and a ring that arrives out of hours is declined.

The assistant never sees a link, a card, a check code or an address: these are shown only to a person at a terminal (and put in the clipboard
marked as sensitive). The assistant may know that a call was started, ended or failed, with a code.

## Ring mode: ringing from a mail invitation {#ring-mode}

A card ring needs the caller to have the receiver's card. **Ring mode** gives the same "rings like a phone" result for a
call link that comes **by mail**, but only when it comes from a **verified contact**. It is off until the person turns it
on, and it works in four steps. The design and its review are in `docs/CALLS-PLAN.md`, section 5.10.

1. **A secret between two card holders.** At the end of a call with a card, both sides can compute a **pair ring key**
   (`Peer.pair_ring_key` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}): an HKDF of the two key
   agreements of that call and of the two public keys, so nobody else can know it and it is new for every call. A session
   stores it only for a **verified** card (`Session.keep_pair_key`, at once if the contact is already verified, else when
   the person confirms the four pictures). It lives in `~/.config/osyr/call/secrets/pairkeys.json` (0600), the newest 3
   per card, and it goes away whenever the verification does: `osyr call unverify`, a changed key, a replaced card
   (`trust.remember_pair`, all under one lock, `locked` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ringkey.py}}; the keys are deleted *before* the mark).
2. **The tag.** When `osyr call private` sends a link by mail to a verified contact, it also computes one `X-OSYR-Ring`
   header per card of that contact that has a pair key (at most 4; `ring_tag_make`): the key's short id, the time, voice or
   video, and a MAC over the room, the recipient's address, and the two card fingerprints in sender-then-recipient order
   (a tag never checks the other way round). The several cards come from the **several cards per contact** feature: a
   contact keeps one main card and up to 3 more, one per other device (`osyr call card save --device`, the person's alone
   at a terminal; `trust.ring_cards` lists the verified ones). `card devices`, `card remove` and `card save --device`
   find the contact with {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#contact_name}}: a name
   that already keys a card, a device or a verified mark is used as typed; otherwise a first name is enough when one
   contact matches, several matches are refused (never guessed), and nothing stored is renamed or merged. The tags go to Mail in the request's `_meta`, never as an
   argument, so neither a command word nor the assistant can set a header, and Mail refuses a tag that does not match
   the strict pattern ([[falken-apps#host]]). `--video` makes the same invitation for a video call.
3. **The watcher.** `osyr call mailring on` (the person's alone, at a terminal: it shows what will happen, asks, and offers quiet hours)
   writes `~/.config/osyr/call/mailring.json` and enables the user unit
   {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-mail-ring.service}}, which runs
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-mail-ring}} (not dumpable, no core file, a memory limit). It is a second IMAP connection to the
   person's own Mail account, read-only on INBOX, waiting with IDLE, that **marks, moves and deletes nothing**.
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailringcli.py#on_cmd}} is the command; the assistant may run `status`, `off` and anything that makes the
   device quieter, and gets `USER_ONLY` for what makes it ring more.
4. **The checks, then the ring.** For each new mail, `Watcher._consider` in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailring.py#Watcher}} goes in a fixed order and stops at the first "no": the tag's shape; its key id among
   this device's pair keys; exactly one call link of the configured server in the plain-text part; the MAC
   (`ring_tag_check`); the card is a verified card of a contact **now**; the tag's time against the provider's date; a
   persisted seen-set of rooms; freshness (3 minutes); limits (3 per contact in 10 minutes, 12 an hour in all); mute and
   quiet hours; and only then **`room.peek`**, with a budget, so a flood of old mails cannot use up the server's limits.
   If the room is `gone` (the caller hung up, or another of the person's devices answered) nothing rings. If it
   passes, the watcher hands the ring to the card listener of [[calls#rings]] over its control socket (`ring_mail`; the
   listener checks the other side's user id, the card and the time again, and takes the name from the contacts, never
   from the mail), or runs a listener of its own. While it rings, it peeks every 3 seconds. Then the call is an ordinary
   private call and runs the identity proof of the card; only a proof that **arrived wrong** deletes the pair keys. What does not ring becomes a quiet "missed call"
   notice and a line in the history.

Everything a hostile mail server sends is treated as untrusted: literals above 64 KB or more than 4 MB for one answer
drop the connection (`mailring._guard`), a mail it cannot read is skipped, nothing a server says ends the watcher, and
the reconnection waits grow from 30 seconds to 15 minutes. With several people on one computer only the person logged
in is rung (it is a user unit); the others' invitations stay mails and become missed calls when they log in. What the
mail provider can see is in the consent text, `MAILRING_WORDS` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py}}, and in the help.

## The call server {#server}

{{file:scripts/call-server.py}} is the server. It "only introduces two sides": a standard-library Python HTTP server with one URL,
`POST /api/v1`, taking a JSON object with an `op`. Ids never appear in a web server log. The main operations, as listed in its header:

| Op | Meaning |
| --- | --- |
| `pow.challenge` | a fresh proof-of-work challenge |
| `room.create`, `room.join` | make a room (side a), or join with the join secret (side b, once) |
| `room.send`, `room.recv` | pass a blob to the other side; `recv` is a long poll (answers after 25 s with nothing) |
| `room.peek` | read only: is the link's room still waiting for its guest (`waiting`) or not (`gone`)? Used by ring mode |
| `room.end` | end the room; it is forgotten 10 s later |
| `turn.cred` | short-lived TURN credentials for the two sides of a live room |
| `box.open`, `box.ring`, `box.wait` | mailboxes for rings |
| `link.set`, `link.get`, `link.ring`, `link.off` | the personal link |
| `group.*` | group rooms: knock, admit, send, recv, sfu ticket |

Everything lives in memory and nothing is written to disk. Byte and time limits (`MAX_BYTES`, per-address limits) refuse before memory
runs out. The body must be strict UTF-8, and `json_depth` ({{file:scripts/call-server.py#json_depth}}) refuses JSON
nested deeper than `MAX_DEPTH` (32) before it is parsed: every request is a flat object, and on Python 3.12 deep
nesting crashed the whole server in a request thread's small stack. A wrong proof gets `gone`, the same answer as a missing room, so the answer tells nobody which rooms exist. How it is installed on ccmai.org is
described by {{file:scripts/osyr-call.service}} (its own account, no `/home`, memory limit) and {{file:scripts/osyr-call-apache.conf}}
(Apache passes `/api/` and `/sfu/`); it is outside this chapter.

## The page {#page}

{{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}} is what a guest opens: `call.html`, `call.js`, `callcrypto.js` and the workers, with the noble
cryptography libraries vendored in `vendor/` (their hashes in `vendor/HASHES`). Nothing is loaded from outside. The link's secret is
read from the address fragment only. WebKit's own audio transform could not be relied upon on OSYR's desktop (the header of `rtc.py` says WPE WebKit has no working Encoded
Transform), which is why OSYR uses the helper instead of the page for its own calls.

{{file:scripts/call-page-pin.py}} pins the page: it writes into `call.html` an import map with the SHA-384 of every JavaScript module the
page imports (module workers have no import map, so `transform-worker.js` and what it imports are not covered), and writes `csp.txt`, the
Content-Security-Policy header with the SHA-256 of that inline map and no other inline script allowed. The page test runs it with `--check`.

## Video and screen sharing {#video}

Private calls can carry a camera and a shared screen, as VP8 video, sealed per frame like the voice. The helper sends and receives it
but **never decodes** the other side's video: it passes the opened, still encoded, frames to `osyr-call-view`, which decodes them in its own sandbox
(`media.py`). `osyr-call-capture` reads the camera or the screen and gives raw frames to the helper through a file descriptor.
The camera is gated: the capture program opens nothing until it is given a one-time word, and that is given only after the bar has drawn "CAM call"
(`CAMERA_NO_INDICATOR` otherwise). A whole-screen share sends black frames while a private window (the password vault) is on screen, and the person is told.
The commands are `osyr call camera on|off` and `osyr call share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/videocli.py}}); turning a camera on is always the person's own act.

## The call window {#window}

`osyr call window` shows the call until it ends; `h` hangs up and `m` mutes
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#window_main}}). Since v0.76.0 an answer counts only
for the question that was on the screen when the key was pressed: `y` to verify, and in a group `a` (admit), `d` (deny),
`r N` or `q N` (remove). When who or what is asked about changes, what was typed before is dropped as an answer (it is
read, not flushed away, so a hang up or a mute is never lost), and while keys keep coming nothing answers the new question
yet.
A paste is dropped whole and never answers the window's questions or works as `h` or `m`; the window says it was not taken.

## Group calls {#group}

A private group call has up to 8 people. `osyr call group` (in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcli.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/group.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/grouppeer.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcrypto.py}})
makes a group room; contacts are rung with a one-time ticket, and anyone else with the group link **knocks** and waits in a lobby until the host admits them (`admit`, `deny`, `remove`, `lock`).
Each pair of members does the handshake above; the voice is sealed with **sender keys** that change (epochs) when someone joins or leaves.
When the call server has a forwarder, every group uses it from the start and never goes back; up to `SFU_MAX` = 8 people. Without one, each
pair of members has its own connection (a "mesh"), always through the [[glossary#turn-relay|TURN]] relay, never a direct path (no relay means `no_relay`), and at
most `MAX` = 4 fit.

The forwarder, **osyr-sfu** ({{dir:sfu/}}, written in Go with the Pion WebRTC library), receives each member's sealed frames and sends them on to the others. It holds no key and opens nothing; it
does not decode, mix, or choose speakers. Each member has one connection to it. The call server gives an admitted member a 60-second ticket (`group.sfu`) and tells the forwarder when
someone leaves (a kick) or renews each present member's lease every two minutes; a connection not renewed in time is closed. In `consent.go`, the forwarder sends media to an address only while that address keeps answering its own checks, so a member
cannot make it send a flood to a stranger. The forwarder's systemd unit is `sfu/deploy/osyr-sfu.service`.

## What this does not do {#limits}

- The call server and the relay see **who talks to whom, when, and how much** (addresses and sizes), not what is said.
- The check code protects only if the two people really compare it. A verified contact does not need it again.
- A ring or a SIP call arrives only while the matching service runs: `osyr-call.service` needs an account, and `osyr-call-ring.service` and `osyr-mail-ring.service` are off until the person enables them (`osyr call mailring on` does it for the second).
- Voice is Opus at a fixed rate and frames are padded, so lengths say little, but the timing of a conversation can still be seen by the relay.
