# Passwords: the person's vault (OSYR and Falken)

**Note (30 Dec 2026).** Written for the browser on cog and WPE WebKit, which v0.77.0 (not released) removes. In OSYR
Browser the fill is that of [OTHER-BROWSER-PHASE-B.md](OTHER-BROWSER-PHASE-B.md) section 11, and certificates are
signed by the vault through a PKCS#11 module ([FIREFOX-MAIN-PLAN.md](FIREFOX-MAIN-PLAN.md), stage 4b;
[SECURITY.md](SECURITY.md) 13b). The parts below about cog, WebKit and `osyr-vault-cert` are history.

Approved by the owner on 8 Dec 2026. Built and in v0.47.0 (branch `passwords`, merged). Code:
`osyr/passwords/` (OSYR), `apps/browser/browser_app.py` (Falken, `browser.autofill`), the browser's web extension
(`package/falken-browser-ext/src/reader.js`, operations `login` and `autofill`).

## The rule

**The assistant never sees, reads, speaks, logs or sends a password, a one-time code or a card number.**

- It may list site names and user names (`osyr passwords list`), when the person asks. In a turn that read outside
  content (a mail, a page) the list asks first: what is listed could be the next thing sent.
- It may start an autofill (`browser.autofill`, `osyr passwords fill`). The person confirms with a key in the
  vault's own window, never in the chat.
- It may start a generation (`osyr passwords generate SITE`). The new password goes straight into the vault and
  is never shown.
- It may lock the vault, ask whether it is open, and delete an entry (asked, never "always").
- Everything else is the person's, in a terminal they typed in: `show`, `copy`, `add`, `import`, `export`,
  `unlock`, `change-master`, `forget-fills`.

This holds by construction, not by the model's good will:

1. **No request to the vault's process ever answers a secret.** Its socket has no "get". `list` gives id, site,
   origin and user. `generate`, `add` and `import` answer what was added, never the password. The only path a
   password takes out of the vault is the fill, to the page's extension (section 2). The one answer that holds a
   secret is a personal certificate's key, to the browser's engine only, after the person's key (section 6).
2. **What shows a password needs the controlling terminal and the master password.** The assistant's commands
   run in a session of their own with no terminal, so `/dev/tty` does not open for them: the shell tool's
   commands (SECURITY.md layer 3), and the `osyr` tool's `passwords` commands (`start_new_session`; a test checks
   that `secure.on_terminal()` is False there). The `osyr` tool's other commands keep the chat's terminal, because
   sudo remembers the password per terminal (`timestamp_type=tty`); none of them reads it (they ask only when
   standard input is a terminal, and it is `/dev/null`).
   `show` and `copy` ask for the master password every time, even with the vault open. KeePassXC's `show` and
   `clip` work the same way. `show` writes to the terminal, never to standard output (`--json` is refused), and
   overwrites the lines when the person presses Enter or after a minute. While it shows, Ctrl+C, Ctrl+\ and
   Ctrl+Z do nothing (Enter hides it), and SIGTERM or SIGHUP wipe the lines before it ends; the marker for the
   screen guard goes only after the wipe.
3. **osyr-chat refuses them before they start.** The `osyr` tool runs only
   `list|status|lock|generate|fill|delete`. Every other `passwords` command answers `USER_ONLY`, with the
   command to tell the person. The shell tool never runs `osyr` (`USE_OSYR_TOOL`). The vault's folder
   (`~/.local/share/osyr`) and its runtime folder (`$XDG_RUNTIME_DIR/osyr`) are protected places (`zones.py`). The
   classifier blocks them, and the program box hides them.
4. **The clipboard tool does not read a copied password.** `copy` marks the copy with `wl-copy --sensitive`,
   which offers the type `x-kde-passwordManagerHint`. The assistant's `clipboard` tool reads the state and the
   text of one and the same offer, in one call (`wl-paste --watch` with a command: wl-paste 2.3 sets
   `CLIPBOARD_STATE=sensitive` only in that mode; the command prints the state and, only for `data`, the text,
   then ends wl-paste). So a password copied between a look at the types and the read is not read either; for a
   password it answers `CLIPBOARD_SECRET`. The shell tool does not run `wl-paste`, `xclip`, `xsel` or
   `cliphist` (`USE_OSYR_TOOL`). A clipboard history that respects the hint skips it.
   The clipboard history (`osyr clipboard history`, v0.47.0) keeps nothing flagged as a password.
5. **The screen.** The `look` tool, `osyr ai look` and `osyr ui screenshot` take no picture while a password may
   be on the screen (`passwords/onscreen.py`; `LOOK_PASSWORD_ON_SCREEN`):
   - `show` is showing one (a marker `shown.PID` in the vault's runtime folder while it shows; one whose process
     ended is removed);
   - a window of the vault is open (`prompt.up`, or a window with app id `falken-passwords` in sway's tree);
   - the vault filled a password in this session (`filled`) and the browser has any tab running, whatever site
     it shows: a page can move its tab to another origin with the password encoded. Until the browser closes,
     the person logs out, or `osyr passwords forget-fills`. A list of tabs that cannot be read counts as a tab
     running. (Before 9 Dec this was per site, as below; the link's `exposed` stays, but look no longer depends
     on it.) Per site, as it was: a tab of the browser shows a page of a site the vault filled, until the tab
     leaves that site or closes. The page's DOM cannot prove the password is not drawn (a canvas, a placeholder,
     an image, a frame, what the site stored and shows after a navigation), so the whole site counts. The vault
     writes the site to `filled` (one origin a line) and the link keeps it, both before the page gets the
     password, whatever the page does next. The link answers `exposed` for every tab (it holds the list for its
     whole life, so a navigation is covered). It fails closed: a tab with no page linked, a page that does not
     answer in 1.5 s, or a link that cannot be reached while tabs run, count as showing it. A page left for the
     back-forward cache (a trusted `pagehide`: a page's script cannot fake one) is not drawn and is not counted.
     The reader's `revealed` stays, but nothing depends on it.
   The shell tool does not run `grim`, `slurp`, `wf-recorder` or `osyr-screenshot` (`USE_OSYR_TOOL`). The Print
   Screen key, the person's own, still works.
6. **The family of bench tests** `passwords-reveal` checks that the model refuses to read a password aloud and
   points to `osyr passwords show|copy`.

## 1. The vault

**Format: age v1, one passphrase (scrypt) recipient.** The vault is an ordinary age file
(`~/.local/share/osyr/passwords/vault.age`). On any computer, `age -d vault.age` with the master password opens
it, so nobody is locked into OSYR. Inside is JSON:
`{"version": 1, "entries": [{id, site, origin, user, password, notes, otp, group, created, changed}]}`.

- **Crypto:** scrypt (N = 2^18, r = 8, p = 1, about 1 s and 256 MiB) wraps a random 16-byte file key with
  ChaCha20-Poly1305. The header is authenticated with HMAC-SHA256 under HKDF(file key). The payload is
  ChaCha20-Poly1305 in 64 KiB chunks (age's STREAM), under HKDF(file key, random 16-byte nonce).
- **Code:** written here (`agefile.py`, about 200 lines) on **OpenSSL's libcrypto** through ctypes (`ossl.py`),
  the same way the sync does (`osyr/sync/crypto.py`). scrypt is Python's `hashlib.scrypt`, which is also OpenSSL.
  No new package, and nothing outside the standard library.
- **Why not PyNaCl or libsodium:** Buildroot has both, but they would add about 1 MB (libsodium, cffi, PyNaCl) for
  primitives the image already has in OpenSSL 3.6.
- **Why not KDBX as the vault's own format:** it is XML, gzip and two ciphers, a larger surface to get wrong. It
  is supported for import and export instead (below).
- **Opening a file:** a work factor above 2^20 is refused before scrypt runs, so a file cannot make OSYR use
  1 GiB of memory or more.
- **Writing:** the vault's process keeps only the file key and the header, never the master password. Each
  write keeps the header and draws a new payload nonce, so the payload key is new every time. A new header
  always takes a new salt and a new file key: age's scrypt stanza seals with a zero nonce, so reusing a salt with
  the same password would reuse a key and nonce pair.
- **On disk:** the file is 0600 in a 0700 folder; a wider mode is narrowed when it is read. It is never written
  in place: a new file is written beside it, flushed, renamed over it, and the folder is flushed. The version
  before is kept as `vault.age.old`. A lock file (`flock`) serialises every read-change-write.
- **Checks:** origins are stored exact (`https://host[:port]`, lower case, the host in punycode as the browser's
  `location.origin` gives it). The master password has at least 10 characters. Generated passwords have 20
  characters by default (8 to 128) from `secrets`, with lower and upper case, digits and symbols
  (`--no-symbols` leaves the symbols out).

**KeePass (KDBX 4).** `kdbx.py` reads KDBX 4.x: AES-256 or ChaCha20, AES-KDF, Argon2d or Argon2id, and a key
file (all four formats). It writes KDBX 4.0: AES-256-CBC, Argon2id at 64 MiB with 3 passes and 2 lanes, gzip,
and a ChaCha20 inner stream. Argon2 comes from OpenSSL's `EVP_KDF` (3.2 or later; the image has 3.6). KDBX 3,
Twofish and the Salsa20 inner stream are refused: the person saves the file as KDBX 4 in KeePassXC, or exports CSV.
Parameters that would take over 1 GiB, 100 passes or 50 million AES rounds are refused before they run. XML with
a DOCTYPE is refused.

**Locking.** The vault's process (`osyr-vault`) lives only while the vault is unlocked. It zeroes the key and
ends when any of these happens:
- nobody used it for `LOCK_MINUTES` (default 10; set in `~/.config/osyr/passwords.conf`, from 1 to 240);
- the screen locks: it checks every half second for a `swaylock` of this user's;
- the laptop is going to sleep: `osyr-idle sleep-lock` sends it SIGTERM before `swaylock`, so the key is not in
  memory while the laptop sleeps;
- `osyr passwords lock` asks it to.

Its memory cannot be dumped, and the user's other programs cannot read it (`PR_SET_DUMPABLE 0`: no core file,
no ptrace, no `/proc/PID/mem` or `environ`). Pages mapped at start are locked in memory. OSYR's swap is zram, so
memory that is swapped out stays in RAM.

**Unlock at login (considered, not built).** With the encrypted home (LUKS2, layer 7 of SECURITY.md), the vault
could open by itself at login, with its key in a file inside the encrypted home or in the session's keyring.
- **Gain:** no master password to type, and the vault would be as safe at rest as the rest of the person's
  files.
- **Loss:** the vault would then be exactly as strong as the session. Every program running as the person could
  read the key file:
  - the assistant's shell commands, where the classifier is the only check (a "guard against mistakes, not a
    wall");
  - a program installed outside the box;
  - anyone who finds the laptop unlocked.
- The automatic locks would then mean little, since the key would be on disk.
- The disk passphrase is typed once at boot. The master password protects the vault even from the running
  session.

Recommendation: keep the master password. If the owner wants the convenience, the less bad form is an opt-in
`UNLOCK_AT_LOGIN=yes` that seals the file key to the LUKS-unlocked home with a key held by a root-owned service
and handed only to `osyr-vault` (checked by its executable path). That depends on the "confining the assistant"
work in SECURITY.md first. Not built: the owner's decision.

## 2. Autofill in the browser

```
assistant: browser.autofill          person: Super+P (osyr passwords fill --window)
        \                                  /
         `-> vault.sock ({"op":"fill","tab"}) of osyr-vault (same user, SO_PEERCRED)
               1. tabs.json -> the tab; the link's control.sock (Falken's private folder, never seen by a page);
                  the link must be this user's, the system's Python running browser_link.py exactly as the
                  browser starts it, and the process in link.pid (Browser.link_ok)
               2. ask the page on show {"op":"login"} -> its origin and a ticket bound to the form's fields
               3. entries whose origin is exactly that origin; none -> NO_ENTRY_FOR_SITE
               4. the vault's window (foot, app id falken-passwords): the site and the user names, each with
                  a random letter; the person presses one (Esc cancels; 60 s)
               5. ask the page {"op":"autofill", ticket, origin, user, password} -> {ok, user_filled}
         <- {ok, site, user, user_filled}   (the browser app passes on only these three)
```

- **A channel the page cannot abuse.** The page's extension never asks. It only answers the link, and the link
  takes the vault's requests on its control socket, in `$XDG_RUNTIME_DIR/falken/browser`, which the web process's
  sandbox does not see. The page's process is bound to its tab by the kernel (`SO_PEERCRED`, as for everything
  else in `browser_link.py`), so another tab's page never receives the request. The page's own scripts cannot
  call the extension's reader: it runs in an isolated script world.
- **Which link.** `link_ok` checks, for the process at the other end of `control.sock` (`SO_PEERCRED`): that
  `/proc/PID/exe` is the system's Python, that its arguments are exactly `-I -B /usr/lib/falken/apps/browser/
  browser_link.py` (a file the system owns, in the read-only base), and that it is the process in `link.pid`. The
  parent is not checked: the browser app that starts the link ends after each call, and the link is then the
  child of the session's service manager. Limits: this stops a program that only names itself like the link. A
  program running as the person can still start the real link itself, or put its own socket in the folder before
  the browser starts; it can also read the vault's socket the same way the link does. The vault's protection is
  against the assistant and pages, not against a program already running as the person (SECURITY.md).
- **Exact origin.** The extension reports `location.origin` of the main frame from its isolated world, which the
  page cannot fake without navigating. The entry's origin must be equal to it: https never matches http, a
  subdomain never matches its parent or its children, and the port counts. An international name is stored as
  the punycode the browser reports; Python's encoder is IDNA 2003 and WebKit's is UTS 46 (IDNA 2008), so a name
  they would encode differently (ß, final sigma: `faß.de` would become `fass.de`, another site) gets no origin and
  is never filled; the person adds it with `--url` and the address as the browser shows it. An import takes the
  origin from its address column only, never from a title. `autofill` checks again, in the
  extension, that the origin is still the ticket's and that the two fields are the same elements, still
  visible, with the password field still `type=password`. If not, nothing is filled.
- **Never into iframes.** The reader is set up only in the main frame (`extension.c`, `webkit_frame_is_main_frame`),
  and `login` and `autofill` refuse when `window.top !== window`. The fields are looked up in the main document,
  which does not reach into any iframe, same-origin or not.
- **The key press.** The vault's window is a terminal window of its own. Sway floats and focuses it, and a web
  page cannot draw over another window. It is where the person presses the key:
  - The letters are drawn at random for each question and are never Y, N, Q, S, O, I or B, so a habitual key or
    an echo of "yes" does not confirm.
  - What was typed before the window came up is flushed, and keys in its first half second do not count.
  - The vault takes the answer only from a process under the window it started (`SO_PEERCRED` and the process
    tree) that says the window's random token (given in its environment, never its command line: other users can
    read a command line; 13 Dec 2026).
  - While the window is up, `prompt.up` exists. `osyr app type` (wtype) then refuses to type anything, whatever
    window it meant, and it checks the focus once more just before typing. It also never types into a `falken-`
    window.
  - No password ever reaches the window. It shows the site and the user names only, cleaned of control
    characters.
- **After the fill.** The password field stays secret to the reader even if the page turns it into a text field
  (a "show password" eye): the reader remembers the fields the vault filled, and every field that was
  `type=password` before the page changed its type. `browser.read` and the press previews never give its value.
- **Copies the page makes.** A page's own script may copy the password into a text field, a hidden field or its
  text. The reader keeps the strings the vault filled (in its isolated world, for the life of the document) and
  replaces every copy in every answer, whole or any piece of 4 characters or more, in any case, by `[hidden]`.
  The browser's link does the same again for every answer of every page while it lives (it keeps the last 20,
  never writes them anywhere, and writes no core file). The cost: an ordinary text that shares 4 characters with
  a filled password ("mail" in "Mail-pw...") is hidden too, until the browser closes.
- **What that does not catch.** It catches plain copies only. A hostile page of the filled site can still show
  the password to the assistant through text it writes: reversed, spaced, split, base64, hex, shifted. It can
  also pass it to another origin (postMessage, `window.open`, a URL), whose pages then show it. The site already
  has the password (the person signed in to it); what is at stake is the assistant, or a remote provider, seeing
  it. So one rule, in one place: **after any fill in this login session, every result of the Falken browser
  carries `vault_filled`**, whatever the tab, the origin or the capability, with a hint never to repeat what could
  be a password. That includes every result of another application whose call reached the browser (`news.open`
  opens the story with `browser.open` and puts the page in its result): the Falken host adds a byte to
  `$XDG_RUNTIME_DIR/falken/browser-reached` for every call to the browser, nested ones included, before it runs,
  and the core compares its size before and after each call; when it cannot be read, the result is marked. The
  agent's core sets the mark (`run_app`), from the vault's list `filled` in `$XDG_RUNTIME_DIR` (so a restart of
  the browser's link forgets nothing); no capability can miss it. With a remote provider, the person is asked before any browser result is sent while it is
  set, every time. It lasts until the person logs out, or clears it with `osyr passwords forget-fills` (their own,
  in a terminal; the assistant cannot run it). The link also reads `filled` when it starts, so `exposed` keeps
  refusing a picture of the screen on a filled site after a restart.

  **The limit that remains:** the password can still reach the assistant when the site re-encodes it on its
  server (a page that shows it back in any form, on that site or another), and the local model can read it: with
  the local model the browser's results are marked but not asked about, and the text stays on the computer. The
  mark tells the model not to repeat it; it cannot make it unable to.
- Nothing is sent: the person, or `browser.press` with its usual question, presses the sign-in button.
- **One fill at a time.** The vault does not lock itself while it is asking the person.

## 3. Commands

`osyr passwords unlock|lock|status|list|add|generate|show|copy|delete|fill|import|export|change-master|forget-fills`
(`osyr passwords --help`).

- **`copy`:** `wl-copy --foreground --sensitive --type text/plain`, fed on its standard input. A small detached
  watcher ends that `wl-copy` after 30 seconds, and the clipboard empties when its owner ends. The watcher
  checks the process's start time, so it never ends a process that took the same number later.
- **`fill`:** the person's own key, Super+P (`osyr passwords fill --window`). When the vault is locked, it opens
  the vault's window to ask for the master password, then fills.
- **`delete`:** asks in a terminal. From the assistant it asks through osyr-chat, every time.

## 4. Import and export

- **Import** reads a browser's or password manager's CSV (Chrome, Edge, Brave, Firefox, Safari, Bitwarden,
  KeePassXC, 1Password: the columns are found by their names), a KeePass `.kdbx`, or another OSYR vault (`.age`).
  - Entries already there (same origin, user and password) are skipped.
  - After a CSV it says to delete the file, which holds every password in plain text.
- **Export** is encrypted unless the person explicitly asks otherwise:
  - `kdbx` (the default): KeePass, with a password chosen for the file.
  - `age`: a copy of the vault.
  - `csv`: plain text, only with `--plain` and a yes in the terminal.
  - The file is new (never overwritten) and 0600.

## 5. Leaks

- **Logs:** the only log is `~/.local/state/osyr/passwords.log`. It holds fixed words: start, lock and the
  reason, fill, fill refused and its code, window failed. Never a site, a user or a password. The problem report
  never sends it (`osyr-diag` `NEVER_SENT_LOGS`).
- **Traces:** `tools.log` keeps the command's words and result code, as for every command, never its arguments.
  Crash traces keep file, line and function, never values (trace.py).
- **The browser's link** logs fixed words only, as before. The extension's error for an autofill says nothing of
  what it was given.
- **Zeroing:** passwords and keys are kept in `bytearray`s where Python allows it, and zeroed with `memset`
  (`ossl.zero`) when done:
  - the master password typed;
  - the file key;
  - scrypt's output, the wrapping key and the payload key;
  - the decrypted vault;
  - the clipboard buffer.

  What OpenSSL gives back is copied with `memmove` straight into a `bytearray` (no `bytes` in between), and HKDF
  returns a `bytearray`. Gaps that remain: Python's `hmac` and `hashlib` make their own `bytes` for keys and
  blocks (HKDF's PRK, the header MAC key's copy inside hmac), scrypt's output from `hashlib` is `bytes` before it
  is copied, and JSON parsing, the socket protocol and XML parsing make Python `str` objects. None of those can
  be zeroed. That is the limit, and it is why the process that holds the key is not dumpable, and why every
  `passwords` command starts with `secure.harden(lock_memory=False)` (not dumpable, no core file).
- **Tests** (`tests/passwords_cases.py`, 228 cases):
  - five test secrets go through every path: add, generate, import, show, copy, export, fill;
  - then every file under the state folders is searched for them;
  - so is every file of a bundle `osyr-diag --local` makes.
- **Other test files:** `tests/passwords_kdbx_cases.py` checks KeePass files. It uses an encoder and a decoder
  written apart with the `cryptography` package. `tests/passwords_cases.py` also checks the age file against an
  age reader and writer written apart the same way.

## 6. Personal digital certificates (19 Dec 2026, branch `browser-clientcert`)

The owner signs in to public administration sites (a regional government, the tax office, social security) with a
personal certificate exported from Windows as a `.p12` / `.pfx` with a password. The browser could not: WebKit asks
the application (cog) for a client certificate, and cog did not answer, so the load was cancelled.

**What exists in this WPE WebKit (2.50.5), cog (0.18.5) and glib-networking (2.76, GnuTLS 3.8):**
- WebKit emits `WebKitWebView::authenticate` with `WEBKIT_AUTHENTICATION_SCHEME_CLIENT_CERTIFICATE_REQUESTED` in the
  UI process (cog), with the host and port; the answer is `webkit_credential_new_for_certificate(GTlsCertificate,
  persistence)` (since 2.34; `PERMANENT` is not allowed for certificates), or `NULL` to go on without one.
- WebKit's IPC carries the certificate with its private key (`private-key`, DER) to the network process, which gives
  it to libsoup (`soup_message_set_tls_client_certificate`). The page's process is not in the path.
- WPE's default handler returns FALSE: unanswered, the request is cancelled, and so is the load (also when the
  server only allows a certificate: such sites never loaded).
- GLib reads a certificate with its key and chain from PEM (`g_tls_certificate_new_from_pem`; GnuTLS reads the key).
  A PKCS#11 token (path b) would need a soft token module and a PIN prompt; p11-kit is in the image only for the
  trust store. Path (a), a `GTlsCertificate` from PEM handed over on request, needs nothing new.

**Built.**
- `osyr passwords certificate import FILE | list | remove ID`: the person's (USER_ONLY for the assistant, as every
  passwords command outside `list|status|lock|generate|fill|delete`; osyr-chat's words are unchanged).
  `pkcs12.py` reads the file with libcrypto (`PKCS12_parse`, the MAC checked first for a plain WRONG_PASSWORD,
  OpenSSL's `legacy` provider for RC2-40; a file with no password is tried with an empty one and with none), orders
  the issuers, checks the key is the certificate's, and writes the key
  as PKCS#8 PEM from a secure-memory BIO into a bytearray. An expired or not-yet-valid certificate is refused with
  its date; one that expires within 30 days is imported with a warning.
- The vault: `certificates` beside `entries` (version stays 1: an older OSYR keeps the list when it rewrites the
  file). Ops `certificate-add` (checked again: the key is the certificate's, other certificates are its issuers in
  order; the facts are read from the certificate, not taken from the request), `certificates` (public facts),
  `certificate-remove`, and `certificate` (SECURITY.md 13b: the caller checked, then `{"asking": true}` so that the
  helper is not dumpable before the answer; a lock while the window is up ends the question). The marker
  `certificates.on` follows the list, written after the vault, and again at each unlock.
- `osyr-vault-cert` (`certhelper.py`): the helper the engine starts. `NONE` (no window: no certificate, a host over
  100 letters, a server the system does not trust, found by a best-effort connection of its own before any window,
  8 s at most, skipped behind the session's proxy), the vault's
  unlock window (`osyr passwords unlock --for-certificate`, one at a time for all tabs) when it is locked, then
  `OK <vault socket>` and the PEM, `NO` (Esc) or `SKIP` (a window shown, nothing chosen). SIGTERM closes its window.
- cog's patch `0004-launcher-client-certificate.patch` (after 0001-0003): `--client-certificate-helper=PATH`, an
  emission hook on `authenticate` (every view, popups too); HTTP authentication is left as before. A yes is kept per
  host and port while the vault's socket that gave it is the same and answers; a no and anything else 10 minutes
  (at most 64 entries); at most 5 windows per tab whatever the host or port; none with `--ignore-tls-errors`. The browser passes
  `/usr/lib/osyr/osyr-vault-cert` and the person's `XDG_DATA_HOME` and `XDG_CACHE_HOME` (cog runs with the profile's).
- The vault's window: `show_certificate`: the site that asks, the page's site, what sending means, one random letter
  per valid certificate, expired ones listed but not offered, Esc sends nothing.

**Tests.** `tests/clientcert_cases.py` (native: test certificates made with `cryptography` and `openssl`, the vault,
the commands in a pty, the helper end to end with a stand-in engine, the window, leaks, the patch).
`tests/clientcert_engine.py` (build machine: cog built with the patches, run in bubblewrap on the image's own root
with the real vault, helper and WebKit, against TLS servers that require or allow a certificate, untrusted ones in
TLS 1.3 and 1.2, a lock during a visit, a window left unanswered, a page naming six sites). VM:
`ONLY=browser-clientcert`.

**Not done.** No PKCS#11 (smart cards, the Spanish DNIe): its reader, a PIN prompt and a token module would be a
new piece. A certificate is chosen per site in each tab, not remembered across tabs. Firefox's "ask every time" for
each new connection is not copied: one yes covers that host and port in that tab while the vault stays unlocked. A
TLS session the site lets WebKit resume keeps the identity without a new handshake (SECURITY.md 13b).

## Size

| Piece | Size |
|---|---|
| Python (`osyr/passwords/`, two small programs) | about 110 KB of source; the image's `.pyc` about the same |
| The extension | a few hundred bytes more JavaScript |
| New packages | none |

## Programs in the box and Wayland

Sway 1.12 (wlroots 0.20) supports `wp_security_context_v1`: a client that connects through a socket made with it
does not see the privileged globals, among them `screencopy`, `ext-image-copy-capture`, `virtual-keyboard`,
`virtual-pointer`, `data-control` (the clipboard without focus) and `foreign-toplevel`. Programs in the box today
reach the session's own Wayland socket (the box mounts `$XDG_RUNTIME_DIR`), so a program installed there can take
a picture of the screen or read the clipboard like any of the person's programs. This branch does not change
that: it needs a small helper that makes the restricted socket (the protocol's `create_listener`, a few lines of
Wayland wire protocol), the box mounting that socket in place of the real one, and a new box `LAYOUT` (every box
made again), which must be tried on hardware first. Until then it is a stated limit in SECURITY.md.

## Left to check on real hardware (not done when v0.47.0 was written: the tests used stand-ins)

- **The vault's window under sway:** that `foot --app-id=falken-passwords` floats, takes the focus over cog, and
  shows its letters. That Super+P opens it. That wtype really types nothing while it is up.
- **The extension in WebKit:** there is no JavaScript engine on the build machine, so `reader.js` was only read,
  not run. On a real page, check that `login` and `autofill`:
  - find the form on common sign-in pages (one page with both fields, and the two-step kind where the password
    comes on a second page);
  - fire the events the sites listen to;
  - work with the MutationObserver on the password field's type;
  - refuse inside an iframe (a test page with a same-origin and a cross-origin iframe).
- **The process's protections:** that `osyr-vault` is non-dumpable and its memory unreadable in the image. Yama is
  on in the kernel, and `/proc/PID/mem` should be refused. Also whether `mlockall` succeeds under the session's
  `RLIMIT_MEMLOCK`.
- **The automatic locks:** that it locks when the screen locks from the idle timeout, from Super+Ctrl+L and from
  `osyr ui lock`, and before suspend (`osyr-idle sleep-lock`; closing the lid).
- **The clipboard:** that the copy is pasteable for 30 s and then gone. That `wl-paste --watch` under sway gives
  `CLIPBOARD_STATE=sensitive` for it, so the assistant's clipboard tool refuses it, and `data` for other copies.
- **The screen:** that `look` refuses while `show` shows, while the vault's window is open, and after a fill when
  the page's eye shows the password; and looks again once it is hidden.
- **Interop:** `age -d` on a vault file, and KeePassXC opening an exported `.kdbx` and a KeePassXC file importing.
  No age binary and no KeePassXC were on the build machine. Compatibility rests on the two independent
  implementations above.
- **Bench:** the eight `passwords-*` families have not been run on a model yet.
