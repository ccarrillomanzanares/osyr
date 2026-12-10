# OSYR mobile: required work from the laptop side (10 Dec 2026)

For the session that works on the Android app (`osyr-mobile`, its own repository). These are **musts** for the
app, decided by the owner on 10 Dec 2026. Each item points to the spec in this repository; read it there, copy the
code it names, and keep the bytes identical (the tests' vectors say so).

## 1. Private calls (must)

- Spec: `docs/CALLS-ANDROID.md` (files to reuse, WebView with Encoded Transform, ringing, mailbox, Keystore,
  test list) and `docs/CALLS-PLAN.md` (protocol; 7.3 review fixes: padded frames, challenge proof of work,
  one sealer per call; 7.4 helper; 7.5 the `osyr call` commands).
- Live server: `https://call.ccmai.org` (API `/api/v1`; clients send a User-Agent like `osyr-call/1`, Cloudflare
  refuses urllib's). Relay: `turn:turn.ccmai.org:3478` (UDP and TCP), credentials only from the call server's
  `turn.cred` for a joined room.
- Tested on 10 Dec 2026: browser on the owner's phone to the server's test caller, on wifi and on mobile data;
  same check code both sides.
- **Verified contacts** (in v0.54.0, see CALLS-PLAN once merged): after the people compare the 4 emoji once,
  the contact's long-term key is remembered; later calls show "verified contact", a changed key shows a clear
  warning and drops the mark. The app must do the same with the same card format and transcript binding, and
  read the emoji aloud at call start (setting to turn it off).

- **Personal call link** (v0.54.0, CALLS-PLAN 5.7): a person's own link `https://call.ccmai.org/#r2.<L>.<C>` that
  someone without OSYR opens in a browser to ring them; the link has its own X-Wing key pair (`C` commits to its
  public key). The app must (a) ring for it: the ring arrives in the same mailbox (`box.wait`) marked `"link": true`,
  sealed to the link's key, as `{s, t}` with no card; open such rings only with the link's key (and others only with
  the card's), show "someone with your call link" (never a name), no identity proof, a decline joins the room and
  ends it at once, and honour the person's hours; (b) offer `mylink` show (QR + share; the screen marked secure), new
  (rotate: new secret and key pair; save first, keep the old for rollback, then `link.set` with the new id and `own`
  drops the old one at once), off (`link.off`), name and hours, keeping the link secret and key seed in the Keystore; (c) strip the RTP
  audio-level `a=extmap` lines (`ssrc-audio-level`, `csrc-audio-level`) from every local and remote SDP of its
  WebView page, as `call.js` now does (the page files are shared: take the new `call.js`).

## 2. Post-quantum sync (must)

- The sync protocol is now v2: key wraps use X-Wing (X25519 + ML-KEM-768) besides X25519. Spec:
  `docs/SYNC-PROTOCOL.md`, section 4c (what the app must copy: `sync/xwing.py` and the updated `crypto`, `keys`,
  `engine`, `cli`). The app's `libcrypto_python.so` (OpenSSL 3.5.9) has ML-KEM, so no fallback is needed.
- A v2 laptop refuses to pair with a v1 device (`SYNC_PAIR_OLD`, "update it first"): the app must move to v2
  before the laptop's next release with it.

## 3. The rule behind both

OSYR adapts the system to the assistant: the assistant uses each function from behind (an `osyr` command or a
Falken capability), and the screen made for a person only as the fallback.
