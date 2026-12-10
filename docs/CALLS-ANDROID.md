# Private calls on Android: hand-off for the `osyr-mobile` session (P9)

10 Dec 2026. A spec, not code. Read first: `docs/CALLS-PLAN.md` (sections 3, 4.2, 5, 5.5, 7.3, 9: D6, D9), the page in
`board/osyr/rootfs-overlay/usr/share/osyr/call/` and `osyr/call/private.py` (the same protocol in Python: the best
reference for the ring and the mailbox). `osyr-mobile` was read (its `docs/PLAN.md`, manifest, `SettingsStore.kt`) and
not changed. Nothing here is built or tested on a phone yet.

## 1. What to reuse unchanged

The app carries the page as **app assets** (never loads it from the network: this is why OSYR and the app are immune to
the browser-code-trust limit of plan section 2). Copy these files byte for byte from the OSYR repo at a pinned commit
(extend `scripts/falken-sync.sh`'s idea: a script that copies them and checks `vendor/HASHES`):

`call.html`, `call.js`, `call.css`, `callcrypto.js`, `transform-worker.js`, `i18n.json`, `vendor/noble/**`, `csp.txt`.

Do not edit them: `call.html` holds an import map with SHA-384 integrity of every module (`scripts/call-page-pin.py`
writes it; `--check` must pass in the app's build). The page is the whole call: link or ring secret in, signalling,
X-Wing handshake, check code in 7 languages, WebRTC audio with Opus, the frame encryption in a worker, mute, hang up.

What the app adds around it is only: how the secret arrives, the microphone permission, the server address, ringing,
and the mailbox. No crypto is written in Kotlin.

## 2. The WebView

- **Does Android WebView have what the page needs?** WebView is Chromium and updates through Google Play (minSdk 29 of
  `osyr-mobile` means Android 10, whose WebView is updatable). Needed: WebRTC audio (yes), `getUserMedia` (yes, with
  the permission below), WebCrypto (needs a **secure origin**, see below), and one of the two Encoded Transform APIs:
  `RTCRtpScriptTransform` (Chromium about 141 on, Interop 2025) or `createEncodedStreams()` (since M86; the page uses
  either and **refuses to start** with neither: "this browser cannot make a private call"). So: any WebView from M86 on
  works through the older API; check `WebView.getCurrentWebViewPackage().versionName` and show a message with the
  "update Android System WebView" link when the major version is below 86. Do not rely on this table: run the
  page test of section 6 on the oldest WebView the app accepts.
- **Secure origin.** Serve the assets with `WebViewAssetLoader` (androidx.webkit) at
  `https://appassets.androidplatform.net/assets/call/`: HTTPS-like and a secure context (WebCrypto, `getUserMedia`,
  module workers work). Do not use `file://` or `loadData`. JavaScript on, DOM storage off, file access off, no
  `addJavascriptInterface` at all (the page never needs the app; see 3), `setAllowContentAccess(false)`,
  `setSafeBrowsingEnabled(true)`, no navigation outside the asset origin (`shouldOverrideUrlLoading` returns true for
  anything else). Block mixed content.
- **The server.** The page reads `<meta name="osyr-call-api" content="api/v1">`, a path relative to its origin, and the
  CSP is `connect-src 'self'`. In the app that origin is the asset host, so answer `POST .../api/v1` in
  `shouldInterceptRequest` by forwarding the body to the configured call server (default
  `https://call.ccmai.org/api/v1`, setting `server` as in `~/.config/osyr/call/private.json`) with your own HTTP client
  (User-Agent `osyr-call/1`: Cloudflare refuses the default one). This keeps the page and its CSP untouched. The
  long poll lasts up to 25 s: use a read timeout of at least 35 s. Never log request bodies.
- **CSP.** `csp.txt` is the header for the page. Put it on the intercepted responses of the HTML (WebResourceResponse
  headers) and also test that WebView honours it (a test page that tries inline script must fail). If it does not, keep
  the integrity pins as the guard and say so in the app's security notes.
- **Microphone.** Request `RECORD_AUDIO` (runtime) only when a call starts or is answered, never at install. In
  `WebChromeClient.onPermissionRequest` grant `RESOURCE_AUDIO_CAPTURE` only when `request.origin` is exactly the asset
  origin and a call screen is open; deny everything else (camera included: video is milestone 3). Use
  `MODE_IN_COMMUNICATION` and a foreground service of type `microphone` while a call runs (Android 14 requires the
  type, and a call must keep the mic when the screen locks). Show the ongoing-call notification with a hang-up action.
- **Starting the page.** The caller makes a room and a link (as `private.py` `make_room`: it needs the proof of work
  of the server's challenge, `pow.challenge`, in Kotlin or through the app's Python), then opens
  `call.html#v1.<s>.a` (side a, the page creates the room itself if it is given no existing one: `call.js` does
  `room.create` for `.a`); the guest side opens `call.html#v1.<s>`. So the app never needs the Python `Session` for
  media; the **page is both sides**. Pass the secret in the URL fragment of `loadUrl`, never in a query string, and
  never write it to disk or the log (`private.py` keeps it in memory only).
- **The check code** is shown by the page. Keep the screen on and the page visible during the first 10 seconds.
- Audio output: the page plays the remote stream in an `<audio>`; route it to the earpiece or speaker with
  `AudioManager` (speaker button in the app's own bar).

## 3. How a link arrives, and the model never sees it

- **Links people send.** An `https://call.ccmai.org/#v1.<s>` link tapped in a mail or a message: register an
  Android App Link for that host so the app (if installed) opens it in its own WebView (the secret is in the
  fragment, the intent data carries it; do not store the intent). Otherwise the phone's browser opens the same page
  from the server (the guest case).
- **The assistant on the phone** only has the applications' tools (`osyr-mobile` PLAN section 1): it has **no**
  `osyr call` command. When it is wanted ("call Ana"), add one native tool, `call_private(contact)`, that works like
  `privatecli.private_call`: the app asks the person with the contact name and address (a native dialog, answered by a
  tap, never by the model: PLAN R4), sends the mail itself through Mail (the app's own send with its limits) and starts
  the call screen. The result given to the model has no link, no address and no check code (see
  `tests/callprivate_cases.py`, "private-result-has-no-link-secret-or-address"). The wordings the benchmark uses are in
  `bench/wordings/call-private-*`, `call-link-mail-*`, `call-which-way-*`.
- "A link for the person to send themself": a native share sheet with the link, never shown in the chat.

## 4. Ringing (D9, recommended default)

The same mailbox as the laptop (plan 5.5, `private.py`: `card_create`, `ring_seal`, `ring_open`, `Listener`):

- **Call card.** On the person's yes ("let people with my card ring this phone"), make an X-Wing key pair (32-byte seed)
  and a mailbox (`box` 16 random bytes, `key` 32 random bytes; the server stores only SHA-256(key)), `box.open` with the
  proof of work. The card is `osyr-call-card:v1.<base64url JSON {box, pk, name}>`; the person shares it as text or a QR
  code. The vCard field is `X-OSYR-CALL`.
- **Ring blob** (`0x03 || X-Wing ciphertext 1120 || nonce 12 || AES-256-GCM(HKDF(ss, "osyr-call ring v1" || ct), JSON
  {s, t, card})`, aad `0x03 || ct`): implement `ring_open` in Kotlin or call the app's embedded Python (`private.py` is
  stdlib plus libcrypto by ctypes: on Android the OpenSSL 3.5+ ML-KEM needs checking; if the Python build lacks it, use
  the page's `callcrypto.js` in a headless WebView or the vendored noble code in Kotlin through a test-vector-checked port;
  `tests/call_vectors.json` is the test either way). Ignore rings older than an hour or that do not open.
- **When the app is closed: opt-in background service (D9a).** Off by default. A setting "Receive private calls" starts a
  foreground service (type `dataSync`, persistent notification "Waiting for private calls") that long-polls `box.wait`
  (25 s, then again; back off to 60 s after errors; `box.open` again on `gone`, the server forgets mailboxes when
  it restarts). It costs a little battery and a permanent notification: say so in the setting. **No Google push**
  (D9b would tell Google when the person is rung). Ask the person to exempt the app from battery optimisation
  (`ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`, explained, never forced); on some makers' Android it still gets killed:
  document that and show "not listening" in the setting when the service is not running.
- **A ring** shows a full-screen incoming-call notification (`USE_FULL_SCREEN_INTENT`, a call-category notification
  channel with the ring tone) with the caller's name **from the person's own contacts by card**, never the caller's own
  words (as `name_of_card`): "someone who is not in your contacts" otherwise. Answer starts the call screen as side b
  (`call.html#v1.<s>` from the ring's `s`); refuse or a 40 s timeout drops it and writes a "missed" line in the history.
- Do not keep `s` after the call. Keep only a history line (time, direction, name, seconds), never the link.

## 5. Keys and secrets (Android Keystore)

- The mailbox `key` and the X-Wing `seed` are long-term secrets: encrypt them with an AES-256-GCM key in the **Android
  Keystore** (non-exportable, `setUserAuthenticationRequired(false)` since the service must run with the screen locked;
  StrongBox when available), as `SettingsStore.kt` does for the provider key; keep the ciphertext in the app's private
  storage. Never in the log, the diagnostic report, backups (`allowBackup` off for that file, `dataExtractionRules`) or the
  Sync data of `osyr-mobile`.
- Per-call secrets (`s`, media keys) live only in the WebView's memory.
- The problem report may carry fixed words and counts (the traces of `private.py`: `call private`, codes like
  `NOT_PRIVATE`, `NO_NETWORK`): never a link, an address, a name or an id.

## 6. What to test

1. **The page in the WebView** (instrumented test on an emulator with a current WebView and, if possible, one with M86 to
   M140): load `call.html` from the asset loader; `RTCPeerConnection`, `getUserMedia`, WebCrypto, a worker and the
   transform API (either) are there; with no transform API the page refuses before any server call.
2. **Against OSYR:** a call from the phone to a laptop session (`osyr call private` with `OSYR_CALL_RTC` pointing at the
   real helper once built) and back; same four emoji on both; voice both ways; hang up from each side; the server holds
   nothing 10 s later.
3. **Against a browser guest** (Chrome on a laptop opening the link): same checks.
4. **Fail closed:** a wrong link, a used link, a second guest, an expired room; frames with a broken key give silence and the
   page's warning, never noise.
5. **Ring:** card made, a ring from `osyr call private` (card route) shows the notification with the right name, answer
   connects, refuse and timeout write "missed", a forged ring (sealed to another key) is ignored; with the service
   off nothing is polled (check with the server's counters). Forced app kill and reboot with the service on.
6. **Permissions:** the microphone is never requested before a call; a request from any other origin is denied; no camera.
7. **Leaks:** grep the logcat, the app's files and the crash reports after a call for `#v1.` and the secret: none.
8. **Real network:** mobile data on both sides (CGNAT): without TURN about one call in ten may fail (plan 4.4, D1);
   record the outcome in the traces so the owner can decide on a relay.
9. **Battery:** one day with the listener on, idle: report the percentage.
