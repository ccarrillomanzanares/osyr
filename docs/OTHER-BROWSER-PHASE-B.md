# The other browser, phase B: the assistant works in Firefox (design, 20 Dec 2026)

**Note added 28 Dec 2026: parts of this design are superseded** (v0.77.0, published 31 Dec 2026; written when no image was built
yet). The text below is kept as written. See [FIREFOX-MAIN-PLAN.md](FIREFOX-MAIN-PLAN.md) and
[SECURITY.md](SECURITY.md) layer 17.

- "Official Firefox, no fork": the browser is now **OSYR Browser**, our build of Mozilla's Firefox ESR source, in the
  image at `/usr/lib/osyr-browser/`, root's. No download, installer account or `/home/.osyr/firefox` (the link's peer
  check accepts only the two programs in the image's folder).
- The unsigned extension installed by policy, with signature checks locked off: it now ships in the browser's own
  `browser/extensions/`, the one place exempt; signatures are required everywhere else.
- App id `osyr-other-browser` is `osyr-browser`; the name "Other browser" is "OSYR Browser"; the policy file is
  `/etc/osyr-browser/policies/policies.json`.
- Still as designed: the engine socket, the host and the vault's fill. The setting `browser.engine.firefox` is replaced
  by a permission at each use (plan, stage 3), and cog, beside which this design ran, is removed (stage 5, 30 Dec 2026;
  not yet in an image).

Status (22 Dec 2026): shipped in v0.70.0 behind the person's setting (off by default); step B6 (the vault fills in
Firefox, section 11), the review's fixes and the setting asked through OSYR's own question (10.1) ship in v0.71.0,
tested natively and with the real Firefox ESR 153.9.0 under a headless sway (11.8 item 2), not yet on a seat in the VM
nor on a laptop; the VM runs of B1/B4 are `[other-browser-b]` in `tests/vm-checks.sh`. First steps of B2/B3 built and tested natively, then: the
link's `engine.sock` with the §1.3 peer check and `fx.<tab>.<doc>` pages (`APP/browser_link.py`), the host
`APP/falken-browser-host`, its system manifest, and the extension's sources in `package/falken-browser-ext/firefox/src/`
(rules.js and policy.js tested with the image's jsc; background.js and content.js written only, not run: B1/B4).
Tests: `tests/otherbrowser_b_cases.py`. Branch `firefox-b` (from `firefox-a`). Step B4, native part, built 21 Dec 2026
behind the setting `browser.engine.firefox` (off by default) and reviewed the same day: section 10 (its governing rule
first), tests `tests/otherbrowser_engine_cases.py`. Follows
[BROWSER-ENGINE-STUDY.md](BROWSER-ENGINE-STUDY.md) sections 4 and 6 and [SECURITY.md](SECURITY.md) layer 17 (phase A).
Goal: Falken's browser tools work on the person's Firefox (official ESR, unchanged) exactly as they work on cog,
mainly by voice, under the same rules. cog stays the default until the owner says otherwise; both run side by side.

Fixed by the owner: official Firefox, no fork; only our layer (policies, our own WebExtension installed by policy,
a native messaging host); no debugging port, no Marionette, nothing listening on the network; the OSYR vault is the
only password store; sites with the personal certificate stay in cog until the vault can serve Firefox.

Paths: `APP` = `board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/`, `EXT` = `package/falken-browser-ext/src/`,
`PW` = `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/`, `OB` = `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/`.
Marks: **[code]** checked in our tree; **[web]** a public page; **[unverified]** to be checked in the step named.

## 1. Architecture

### 1.1 The pieces and who starts whom

```
 Falken browser app (APP/browser_app.py, one process per tool call, as the person)
      | control.sock  ($XDG_RUNTIME_DIR/falken/browser/, 0700)            unchanged protocol
 browser link (APP/browser_link.py, as the person; started by the app)
      | link.sock (cog pages, as today)      | engine.sock (NEW, same private folder as control.sock)
 cog web extension (EXT/extension.c)      native host  falken-browser-host (NEW, Python, as the person)
                                              | stdin/stdout, 32-bit length + UTF-8 JSON (native messaging)
                                          Firefox main process (started by OB/other_browser.py)
                                              | runtime.connectNative / Port
                                          background script of falken-browser@osyr.org (extension process)
                                              | runtime.Port per document (content script connects)
                                          content script = reader.js + policy.js, main frame of http(s) pages
```

- **The app does not change its protocol.** It talks to "a page" through `ask()` (`APP/browser_app.py:302-316`) and
  to the link through `control()` (`:236-259`). Only the engine layer (`:393-876`: start, stop, pid checks,
  `cogctl`, sway placement) gets a second implementation, chosen per tab (§1.4).
- **The link stays the one meeting point**, so the after-fill masking (`hide_all`, `APP/browser_link.py:54-86`,
  `:133-143`), the vault's `exposed` question (`:401-433`) and the vault's `link_ok` check (`PW/daemon.py:264-279`)
  cover Firefox with no second copy. New: a third socket `engine.sock` in `$XDG_RUNTIME_DIR/falken/browser/`
  (the private folder cog's sandbox never sees, `APP/browser_link.py:13-14`), and Firefox pages in its page table.
- **The native host** `/usr/lib/falken/apps/browser/falken-browser-host` (in the read-only image; first line
  `#!/usr/bin/python3 -IB`). Firefox starts it as its own child when the background calls
  `runtime.connectNative("org.osyr.falken_browser")`, with two arguments: the manifest's full path and the add-on
  id [web: MDN Native messaging]. It runs as the person, outside Firefox's sandbox. It listens on nothing: it
  connects out to `engine.sock` (retrying every 0.5-2 s, as `EXT/extension.c:200-247` does) and relays lines both
  ways. Firefox ends it with SIGTERM/SIGKILL when the port closes or the browser exits [web].
- **The manifest** `/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json` (image):
  `{"name": "org.osyr.falken_browser", "description": "...", "path": "/usr/lib/falken/apps/browser/falken-browser-host",
  "type": "stdio", "allowed_extensions": ["falken-browser@osyr.org"]}`.
- **The extension** `falken-browser@osyr.org` (Manifest V2 as built, see run 1 of the VM answers below; `browser_specific_settings.gecko.id` fixed; permissions
  `nativeMessaging`, `tabs`, `webNavigation`, host permissions `http://*/*`, `https://*/*`; no
  `web_accessible_resources`, no `externally_connectable`, no `storage`). Background: as designed, an event page that keeps the
  native port open; as built (commit b0a09dd5), a persistent MV2 background, with no lifetime question at all. Content script:
  `reader.js` (512 lines, almost unchanged) plus `policy.js` (a port of `EXT/policy.c`), `all_frames: false`,
  `run_at: document_idle`, matches http(s) only.
- **Installed by policy** from a file in the image: `ExtensionSettings` →
  `"falken-browser@osyr.org": {"installation_mode": "force_installed", "install_url":
  "file:///usr/share/osyr/firefox/falken-browser.xpi"}`. Firefox reinstalls it when the file changes [web: policy
  templates], so the extension always matches the host and the link of the same image. Signing: §2.6.

### 1.2 Messages

App ↔ link: unchanged (`{"op": "pages"|"ask"|"exposed"|"forget", ...}`, `APP/browser_link.py:15-18`).
Link ↔ host (one JSON line each way, like `link.sock`):

```
host → link   {"hello": "firefox", "proto": 1, "ext": "falken-browser@osyr.org", "version": "<ext version>"}
link → host   {"id": 7, "to": {"tab": 12, "doc": "c3f9…"}, "req": {"op": "read", "max": 2200, "items": 30}, "timeout": 5}
host → link   {"id": 7, "answer": {...reader.js answer...}}
link → host   {"id": 8, "tabs": "list"} | {"id": 9, "tabs": "switch", "tab": 12} | "close" | "create" {"url"} |
              "go" {"tab", "url"} | "back" | "forward" | "reload" | "discard" {"tab"}
host → link   {"event": "docs", "tab": 12, "docs": [...]}   (a document connected or went: pushed, not asked)
```

Host ↔ background: the same objects, framed by native messaging (host → browser at most 1 MB a message, browser →
host up to 4 GB [web]). Requests are small; `fill` text is capped at 256 kB by the app. Background ↔ content
script: `{"id", "req"}` down a `runtime.Port`, `{"id", "answer"}` back; the content script's answer is
`handleLine()`'s (`EXT/reader.js:491-509`), the same JSON as cog's.

**Page keys.** Today a page is `"<pid>.<page>"` and belongs to the tab whose cog it descends from
(`APP/browser_link.py:250-262`). A Firefox page is `"fx.<tabId>.<doc>"` (`doc` a random id the background gives
the document's port at connect); its tab is `"f<tabId>"`. The app's `tabs.json` lists Firefox tabs too
(`{"id": "f12", "engine": "firefox"}`), because the vault reads it (`PW/daemon.py:235-262`).

### 1.3 How the host and the link know each other (and what native messaging proves)

What Firefox's native messaging proves, and no more: a Firefox process read a manifest whose `name` is the one asked
for, whose `type` matches, whose `path` is absolute, and whose `allowed_extensions` contains the id of the extension
that called `connectNative` (Firefox's `NativeManifests.sys.mjs`, checked 20 Dec 2026 [web]). It does **not** prove
that the Firefox is ours, that the manifest is ours, or that the program at the other end of the pipe is ours:
anything running as the person can run the host file with made-up arguments and its own stdin.

**Lookup order, a finding that matters now.** On Linux Firefox looks for the manifest first in
`$XDG_CONFIG_HOME/mozilla/native-messaging-hosts/`, then `~/.mozilla/native-messaging-hosts/`, and only then in
`/usr/lib/mozilla/...` [web: `NativeManifests.sys.mjs` `init()`, user directories before the system one]. Both
user folders are writable by the person, and today **the box sees them** (`OB/zones.py:24-34` hides
`.config/osyr` and `.local/share/falken`, not `.config/mozilla` or `.mozilla`; `.mozilla/firefox` is only in
`hidden_inside`, `:143`). A box program could plant `org.osyr.falken_browser.json` there pointing at a script of
its own, and Firefox would run that script **outside the box** as the person the next time our extension connects.
Rules:
1. `.mozilla` and `.config/mozilla` join `HIDDEN_DIRS` (the box covers them; the file tools and the shell guard
   refuse them). This also closes the same door for any extension the person installs in phase A: do it in phase A.
2. The launcher refuses to start Firefox while a user-level manifest with our name exists in either folder
   (`UNSAFE_INSTALL`, told to the person), and the background connects only after Firefox started (a tripwire, not
   the fix: rule 1 is the fix).
3. The host checks its own `argv[1]` is the system manifest path and `argv[2]` is our id; it refuses otherwise.

**Who the link accepts on `engine.sock`** (all from the kernel and `/proc`, as `PW/daemon.py:264-279` does for the
link itself):
- `SO_PEERCRED` uid is the link's uid;
- `/proc/<pid>/exe` is the system Python and `argv` is exactly `[python3, -IB, <host file>, <system manifest>,
  falken-browser@osyr.org]`;
- its parent is **the person's running Firefox main process**: `/proc/<ppid>/exe` under
  `/home/.osyr/firefox/versions/`, that folder and everything below it owned by `osyr-firefox` and writable by nobody
  else (the launcher's own trust check, `OB/other_browser.py:73-113`), and its arguments **exactly the launcher's**
  (`OB/other_browser.py` `command()`): `[<program>, --no-remote, --profile, <profile>, --name, osyr-other-browser,
  --class, osyr-other-browser]` plus at most one address that passes the launcher's own rule, `argv[0]` the same path
  as `/proc/<ppid>/exe` (the launcher runs `versions/<version>/firefox/firefox`, never the `current` link). Any other
  switch (`--marionette`, `--remote-debugging-port`, `-start-debugger-server`, `-jsconsole`, a content process's
  `-contentproc`) is refused (`parent_arguments`); a test ties the link's list to `command()`. The parent's start time
  is recorded at accept and checked on every request (no pid reuse).
  **Mozilla's stub (seen in the VM, 21 Dec 2026, ESR 153.9.0).** `versions/<v>/firefox/firefox` is a stub that
  exec's `firefox-bin` of its own folder in the same process, keeping `argv[0]`: the main process's `/proc` exe is
  `.../firefox/firefox-bin` while its `argv[0]` is `.../firefox/firefox`. Decided the same day (coordinator, option A;
  the launcher unchanged): the link accepts exactly two pairs, `argv[0] == exe`, or `argv[0] ==
  <base>/versions/<v>/firefox/firefox` with exe `==` the same folder's `firefox-bin`, both files passing the trust
  check (the installer's account alone, regular files, no link on the way); anything else is `parent_arguments`, a
  stub file that is not the installer's alone `parent_program` (`browser_link.firefox_launched_as`, tests
  `stub_pair_cases`).
- **The setting off** (§10.1): the link lets a connected host go as soon as the setting is read off and takes it back
  **open-only** (`browser_link.OpenOnlyHost`, kept in `Link.opener`, never `Link.host`; the same peer check and
  one-host rule). Every op answers as with no host. It is sent `{"linked": true}` like every accepted host, then only
  the `create` of a person-open; a line from it is parsed only when it
  begins as the answer to a create still waited for, and only ok or a code of that is kept, so the `docs` events are
  dropped unread. The setting switched on drops it, and it connects again in full. It does not keep the link alive
  (`Link.busy`): the link ends about 15 s after the last tab, the launcher starts it again when it needs it and the
  host, trying every 0.5 to 2 s, connects within `HAND_WAIT` (8 s). A refusal of a host is logged once for each reason
  until a host is accepted. Tests `setting_off_cases`,
  `open_only_cases`, `person_open_cases`.
- **person-open** (both states of the setting): `{"op": "firefox", "tabs": "person-open", "url": U}` on
  `control.sock`, served only to the launcher (`browser_link.launcher_peer`): this uid; the system Python; the command
  line as `/proc` shows it after `procname.own` (its trailing zeros dropped) exactly
  `[/usr/lib/osyr/osyr-other-browser, --open|--link, U']` or `[/usr/lib/osyr/osyr-other-browser, U']` (U' not
  beginning with "-"); `ascii_url(U') == U` (the launcher makes every form's address ASCII); no `OSYR_CHAT_SESSION` in
  `/proc/<pid>/environ`; the same start time before and after. Else `NOT_THE_LAUNCHER`. Then `TOO_MANY` above 8 in 10
  seconds (every one that passed counts, except the same process and address asking again after `HOST_GONE`),
  `BAD_ADDRESS` when `U` fails `fx_web`, `HOST_GONE` with no host (or when it went during the create). Any code of the
  host's outside `OPEN_CODES` is `BAD_ANSWER`. The answer is `{"ok": true}` or `{"ok": false, "error": CODE}`. The
  launcher (`other_browser.hand_over`) starts the link if need be and tries again on `HOST_GONE` for `HAND_WAIT`; on
  anything else it shows its notice. `--after-install ADDRESS` is not one of the forms: that waiter, finding a copy
  already running, shows the notice. A program of this user that runs the launcher, or
  imitates it, can open an address, as it can when Firefox is closed; it gets nothing of Firefox.
- A Firefox updated while it runs has a `/proc/<ppid>/exe` ending in ` (deleted)`: its host is refused
  (`parent_program_replaced`) until Firefox is started again (fails closed).
- One host at a time. A new host whose Firefox is the **same** process (pid and start time) as the connected host's
  replaces it (the extension connected again); a new host of **another** Firefox while the connected one lives is
  refused (`second_browser`) and the connected one stays.
- The host checks only that the link's end of `engine.sock` has the person's uid: the socket's folder is private
  (0700) and hidden from the box and the assistant's tools, and the `/proc` identity of a same-user process is
  forgeable by that process, so checking it would prove nothing more.

**The `docs` event** (host → link; the background fills it from its own view, never from a content script's
message): `{"event": "docs", "tab": <tab id, 0..2^31-1>, "docs": [<document ids, 32 lower-case hex, at most 16,
distinct>], "url": "<the parent's URL of the tab, at most 8192, '' when not http(s)>"}`. An empty `docs` removes the
tab. The link keeps at most 2000 tabs.

Still not proven: that the Firefox main process is honest (a person's own program can start the real Firefox with
the real profile), the limit the vault already names for the link (`PW/daemon.py:268-269`). The box cannot: it
does not see the profile and cannot write `/home/.osyr/firefox`.

### To verify in the VM (B1)

1. **Firefox's fork server**: whether Firefox ESR starts native messaging hosts from its main process or through its
   fork server. The link requires the host's parent to be the main process with the launcher's arguments; through
   the fork server every real host would be refused (check the host's ppid and that process's arguments).
2. **The manifest's path**: Firefox passes the path where it found the manifest as the host's first argument; the
   image links `/usr/lib64` to `/usr/lib`, and if Firefox looks in `/usr/lib64/mozilla/native-messaging-hosts` first
   the host refuses that path. Check the argument Firefox gives.
3. **MV3 event page**: whether an open native port keeps the extension's MV3 event page alive (§1.1); the fallback is
   MV2 with a persistent background.
4. **Firefox's own arguments**: that Firefox does not rewrite its command line (the link compares it exactly).
5. **Firefox's window in sway** (step B4): that its app id is `osyr-other-browser` and that the pid sway gives for it
   (the Wayland client) is the main process the host descends from; if it is another process, "looked at last"
   never names Firefox until the link is told that pid (the tools then follow sway's tree by app id when no host is
   connected, and fail; with a host, they stay on cog).
6. **`windows.update({focused: true})` under sway** (`tabs switch`): whether Firefox can raise its own window on
   Wayland, or the switch only changes the active tab inside a window the person does not see.
7. **`tabs.goBack` with no history**: answered (29 Dec 2026): in ESR 153 `tabs.goBack` and `goForward` answer nothing
   and never reject (ext-tabs.js). The background now asks the page first (`rules.js` `noHistory`, below).
8. **Lone surrogates**: that Firefox's native messaging writes a lone surrogate of a page's title as `\udXXX`
   (JSON.stringify), as the tests' stand-in does.

### Answers from the VM (21 Dec 2026, Firefox ESR 153.9.0 from OSYR's updater, no KVM)

Runs: `build/test-results/vm-b1-run1-checks.txt` (10:12, image c9c7c6a9) and the [other-browser-b] runs of the
afternoon (images 25618016, f8f9d864, 5f00c6cf; the last one's results in `vm-checks.txt`).

1. **Fork server: the main process starts the host.** Host pid 2300, ppid 1867; 1867 is the main process
   (`argv` the launcher's, ppid 1); the fork server exists (pid 2051, `-contentproc ... forkserver`, child of 1867)
   and is the parent of the content processes only. The link's rule (parent = main process) holds as written.
2. **The manifest's path**: Firefox passes `/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json`
   (not `/usr/lib64/...`, though `/usr/lib64 -> lib`) and `falken-browser@osyr.org`; the host's `argv` is exactly
   `[/usr/bin/python3, -IB, <host>, <that path>, falken-browser@osyr.org]`, `exe` `/usr/bin/python3.14`.
3. **MV3 event page**: with the MV3 build (run 1) an open native port kept it: the same host pid after 100 s with
   nothing asked. The extension is now MV2 with a persistent background anyway (commit b0a09dd5: no lifetime
   question at all); Firefox lists it `manifestVersion` 2, `signedState` 0, `incognito` `not_allowed`, installed by
   `enterprise-policy` from `file:///usr/share/osyr/firefox/falken-browser.xpi`.
4. **Firefox's own arguments**: not rewritten: `/proc/<main>/cmdline` is exactly the launcher's (with its address).
   But `/proc/<main>/exe` is `.../firefox/firefox-bin` while `argv[0]` is `.../firefox/firefox`: Mozilla's stub
   exec's `firefox-bin` in the same process. The link refused it (`parent_arguments`) until the stub pair was
   accepted (option A, section 1.3).
5. **The window's pid in sway** is the main process's (window `osyr-other-browser`, pid 2559 == the main pid).
6. **`windows.update({focused: true})` under sway**: it does not move sway's focus. `osyr browser tabs --switch 1`
   made tab 1 the active one in Firefox (the tab list then said so), but the window in front stayed the terminal the
   checks ran from (`focus before [foot] after [foot]`, runs 6 and 7). So a switch changes the tab inside Firefox's
   window and does not bring that window to the front.
7. **`tabs.goBack` with no history**: not observed yet. In runs 6 and 7 the tab the check went back in still had
   history, because a new tab opened by `open --new-tab` was listed behind the old one (below).
8. **Lone surrogates**: a title with a lone surrogate (`A\uD800B half`) reached the tool as `A\uFFFDB half`
   (`obb-lone-surrogate-replaced`, runs 6 and 7).

Also seen in runs 6 and 7:

- **A page kept for "back" kept its port open while frozen.** The tab then had two documents, one of them silent, and
  every tool on it was refused `NO_HELLO` (go, back, and a read after 100 s idle). Now the content script lets go of its
  port on a trusted, persisted `pagehide` and links again on `pageshow`. In run 7, go, back and the read after idle
  passed.
- **A new tab is listed behind the old one.** After `open --new-tab` (`tabs.create`, `active: true`), Firefox's list
  still had the old tab as the active tab of the last focused window. The open's own read was right (it reads the new
  tab by its id), but the next tools went to the old tab. Changed: the background makes the tab active again, waits
  300 ms, and passes back what Firefox then says (`active`). If the tab is still behind, the open says so ("The new tab
  opened in the browser but stays behind the tab on show: the next browser actions work on the tab on show. To work on the
  new one: browser.tabs to switch to it."). Also, with one normal window and a last-focused id that matches none of
  the listed windows, that window's active tab counts as current. A private window in front still gives none (since
  review M1 for real: `getLastFocused` rejects then, and a rejection gives no current tab; section 11.2).
  Run 8 (image bc64ec01) used these changes. The tab still stayed behind: both tabs were in window 1, Firefox's own
  list had the new tab with `active: false` after `tabs.update(active)` and 300 ms, and sway had Firefox's window in
  front. The open's answer said so (the hint above).
  **Cause (found 21 Dec 2026, reproduced off the VM):** Firefox's "Welcome to Firefox" window (the Terms of Use and
  privacy notice, window-modal, shown on every new profile until someone presses Continue). While a window-modal
  dialog is open, Firefox's `gBrowser.selectedTab` setter returns without doing anything, so `tabs.create(active)`
  opens the tab behind and `tabs.update(active)` changes nothing, for any tab (the `switch` of runs 6 and 7 only
  "passed" because it switched to the tab already on show). Reproduced with ESR 153.9.0 under a headless sway, the
  window focused, with the shipped policies, with and without uBlock Origin, and in `--headless`: every create and
  update stayed behind. Fixed by the policy preference `datareporting.policy.dataSubmissionPolicyBypassNotification`
  (true, locked; `termsofuse.*` cannot be set by the Preferences policy): no welcome window, and every create, update
  and switch made the tab active. Not chosen: the `SkipTermsOfUse` policy (also works) states that the Terms are
  accepted on the person's behalf. The background's second try and the open's "stays behind" answer remain for any
  other dialog of that kind.
  The next read says it once more ("This is the tab on show in the browser, not the new tab the last open made (it stays
  behind): browser.tabs switches to it."). Numbers stay bound to the document last read, in both browsers, through
  the one path every numbered request takes (`call()`: the last read's tab and page). After an open that read the new
  tab by its id, a number aimed at the tab on show is therefore refused (`NO_SUCH_ITEM`, "read again"), and nothing
  reaches that tab. This held before this change as well; it is now a regression test. Known limit: a new tab the
  assistant opens in Firefox may stay behind the tab on show; the assistant says so and switches with the tabs tool.
- **`osyr app list` was slow.** It took 89 s with Firefox closed and did not finish within 180 s with it open, because
  it ran one `pgrep` per application. It now reads `/proc` once. Run 8: 69 s with Firefox closed and 121 s with it
  open (it passes the 180 s check). The list's own parts, timed one by one with Firefox open, took about 3.4 s
  together (applications 0.0, processes 0.2, the box 1.6, the other browser's state 1.6), so the rest is the
  `osyr` command's own start-up on this machine without KVM.
- **The signature preference is needed.** In a new, empty profile without it, the policy does not install our
  extension; uBlock Origin alone is there. With `user_pref("xpinstall.signatures.required", false)` in the profile's
  `user.js` only (the policy without the preference), it is installed and active. Run 6 had reported "active without
  it", but that run reused a profile where the extension was already installed: Firefox checks an installed
  extension's signature again only when its own version changes.
- **Firefox's cache.** The launcher's Firefox made `~/.cache/mozilla`. Its cache now goes to
  `~/.local/share/falken/other-browser/cache` (run 7: `fontconfig`, `mesa_shader_cache` and `mozilla/firefox` there,
  and no `~/.cache/mozilla`).
- **Switch names are not plain text in the binary.** `grep -c no-remote libxul.so` gives 0 in ESR 153 (here, and on
  the owner's laptop, where the launcher works). The flags check now judges the running program instead.

Also seen: the image's policy installs the extension and keeps uBlock Origin (`signedState` 2, from AMO) with
`install_sources` limited to AMO (so that limit does not stop a policy's `file:` install); with the setting off the
link (as built then) refused the host once in its log and the host kept trying (0.5 s doubling to 2 s); the tools then
acted on cog with Firefox in front, as before (today the link takes the host open-only, above). A press on a form's button asks the person first in Firefox as in cog
(`CONFIRM_REQUIRED`, risk `send`).

### 1.4 Cases

- **Several people logged in.** Each has their own runtime folder, link, Firefox, host and profile; the uid check
  keeps them apart.
- **Firefox closed.** No host; the link has no Firefox pages. Tools on a Firefox tab answer `BROWSER_NOT_OPEN` with
  today's text (`APP/browser_app.py:461-467`). `browser.open` opens in the browser in use (§4.3); if that is Firefox
  and it is closed, the app runs the launcher with **no address** (the phase A rule `OTHER_BROWSER_NO_ADDRESS`,
  `OB/other_browser.py:253-263`, stays for the launcher), waits for the host (up to 20 s), then sends `create` with
  the address the preview already passed through rule 0.6 (`APP/browser_app.py:1037-1058`).
- **Firefox open, link not running.** The host retries; the app's `ensure_link()` (`:274-299`) starts the link,
  which must count a connected host as busy (today it ends after 15 s with no tab and no page, `:538-549`).
- **Two windows.** Tabs are numbered across normal windows, by window then position. The current tab is the active
  tab of the last focused window (`windows.getLastFocused`). Private windows: the extension is not allowed there
  (Firefox's default for extensions); their tabs are not listed (owner question 5).
- **Popups.** Firefox opens `window.open` as a tab or a popup window with an `openerTabId`. A popup window's tab is
  folded into its opener: its page is listed first among the opener tab's pages, as cog's related views are
  (`APP/browser_app.py:332-356`), and it is not a tab in `browser.tabs`.

## 2. Threat model and rules

### 2.1 A hostile page

- **It cannot reach the host.** Content scripts have no native messaging [web: MDN]; the page's own scripts have no
  extension API at all. The background accepts ports only from its own content scripts (`sender.id` is ours;
  no `onMessageExternal`, no `externally_connectable`).
- **Isolation.** Firefox content scripts see the page through Xray wrappers: the page cannot see or replace the
  reader's functions, as with WebKit's isolated world today (`EXT/reader.js:1-3`).
- **What the extension takes from a page: nothing unasked.** The content script does not listen to `postMessage`
  or DOM events for commands; it answers only lines from its port, with the ops of `OPS` (`EXT/reader.js:484-489`).
  Every answer is data, never instructions, as today.
- **The study's open question: can a compromised content process speak for another tab or origin?** What we know:
  with Fission (site isolation, on by default in desktop Firefox) each content process holds documents of one site
  [web: Mozilla Fission docs, unverified for ESR 153 defaults: step B1 checks `about:support`]. Mozilla treats
  content processes as unverified senders by design: a content process can call the APIs content scripts have
  (Mozilla closed bug 2018494, "Compromised content process can read/write any extension's storage.local", as
  invalid for that reason [web]). So:
  - **We never trust `sender` for authority.** The background routes outward: a request goes down the port the
    background chose for `(tabId, doc)`; before forwarding an answer it compares the answer's `origin` with the
    origin of `tabs.get(tabId).url` (the parent process's view of the tab). A mismatch is `PAGE_CHANGED`. A
    compromised process for site A can therefore at most answer for documents of site A, possibly in another
    tab showing site A in the same process.
  - **The extension keeps nothing in `storage.*`** (a compromised content process can read `storage.local`): no
    password, no ticket, no history. The manifest asks for no `storage` permission.
  - **Residual risk**, the same size as cog's today: a renderer exploit for site A lets A lie about its own pages
    (text, links) and pass a ticket check by forging the content script's answers in its own process; it gains no
    other site, no host, no vault entry for another origin (the vault's origin check uses the parent's URL, §2.3).
    Cog isolates per tab, not per site: "another tab of the same site" is the one new case, and that site
    already runs script in both tabs.

### 2.2 A manipulated assistant (each rule stays where it is today)

| Rule today | Where | In Firefox |
|---|---|---|
| Numbers only on the page last read | `APP/browser_app.py:370-390` | Same code; the page key is `fx.<tab>.<doc>`, and a new document gets a new `doc`, so a number of the old page is refused |
| Link must still go where the preview said | `:1061-1094` | Same code |
| Preview words must match (`expect`) | `:1470-1480` | Same code |
| One-use tickets bound to the element | `EXT/reader.js:322-339` | Same JavaScript (tickets live in the content script's memory) |
| Address rule 0.6 (open, follow, download) | `:1037-1058`, `:1656-1685` | Same previews; `create`/`go` only with an address the preview gave |
| Risk of a press, fields named whole | `:946-1024`, `:1542-1584` | Same; `reader.js` `describe`/`fields` unchanged |
| Writing as `send` unless the person typed it | `:1459-1464`, `:1483-1511` | Same |
| Sensitive fields never read | `EXT/policy.c`, `EXT/reader.js:110`, `:147` | `policy.js`, tested against the same cases as `EXT/test_policy.c` (one shared table) |
| Only http(s) | `:197-201`, `:894-898` | Same, plus content script matches http(s) only |
| One request at a time per page; late answers | `APP/browser_link.py:264-297` | Same class for Firefox pages; the host refuses more than 8 requests in flight and more than 50 a second |

### 2.3 The vault fill (`browser.autofill`, Super+P)

Today: the app only asks the vault (`APP/browser_app.py:1863-1886`); the vault asks the page `login`, shows site and
user names in `falken-passwords`, waits for the key, notes the origin (`PW/daemon.py:788-798`) and sends `autofill`
through the link (`:740-781`); the content script checks ticket, main frame and origin (`EXT/reader.js:379-422`).

In Firefox the path is the same up to the link; then link → host (Unix socket) → Firefox main process (pipe) →
background (extension process memory) → content script (IPC) → the field, set with the prototype's setter as today
(`:410-416`). Added checks: the **background** refuses `login` and `autofill` unless the port is frame 0 and
`tabs.get(tabId).url`'s origin equals the request's `origin`; the **host** forwards an `autofill` only from the link
connection it accepted. The secret is never written: not in `storage`, not in a log (the host logs fixed words only,
like `note()`, `APP/browser_link.py:180-201`), not on a command line (it travels in JSON over sockets and pipes;
`no-secrets-in-argv` holds); the host sets `RLIMIT_CORE` to 0 as the link does (`:488-496`). It stays dumpable so the
link can check `/proc/<pid>/exe`; under Yama only its parent, Firefox, could read its memory, and Firefox gets the
password anyway. Password fields are never read back (unchanged reader code).

The after-fill hold needs no change: the link masks every answer (`hide_all`), and the agent's core marks every
browser result after any fill and asks before sending it to a remote provider (`OB/agent/core.py:1985-2005`),
whatever the engine. Two places must learn about Firefox: `exposed` (`APP/browser_link.py:401-433`) counts a
Firefox tab as showing a filled site when its active tab's origin (parent's URL) is filled, or the host does not
answer while Firefox runs (fails closed); and `browser_open()` (`PW/onscreen.py:90-118`) is true while the person's
Firefox runs, so `/look` refuses a screenshot then, as it does with cog (`:161`).

In v0.70.0 the vault filled only cog's pages and refused (`OTHER_BROWSER`) whenever a Firefox window was in front.
Since step B6 (section 11) it fills the Firefox page on show too, with the setting on; with a Firefox window in front
and the setting off, or when it cannot tell which browser the person looks at, it still refuses, with a notice in the
person's words (section 11.7). A fill started by the person's key shows a notice for every refusal
(`passwords/cli.py` `FILL_NOTICES`).

### 2.4 Other extensions

Policy as built: `ExtensionSettings` `"*": {"install_sources": ["https://addons.mozilla.org/*"]}` (installs only from
Mozilla's store; the first version of this design blocked `"*"` altogether, which would also have removed what the person
installs), ours `force_installed`. The owner may want an ad blocker: proposed, uBlock Origin
(`uBlock0@raymondhill.net`) `force_installed` from AMO's latest URL, signed by Mozilla, updated by Firefox. It can
read every page, as ours can; it cannot reach our host (`allowed_extensions` names only ours). Owner question 3.

### 2.5 No port, no automation

The launcher already fixes Firefox's command line and environment (`OB/other_browser.py:265-272`: `--no-remote`,
no `MOZ_*`, no `LD_*`), so neither `--marionette` nor `--remote-debugging-port` can be passed, and the policies lock
`devtools.debugger.remote-enabled` off (`board/osyr/rootfs-overlay/etc/firefox/policies/policies.json`). Added:
`DisableDeveloperTools: true` (it also removes `about:debugging`, where an unsigned temporary add-on can be
loaded). `vm-checks` asserts Firefox has no listening socket (`ss -lptn`).

### 2.6 Signing and updating our extension (the hardest practical point)

Facts [web: extensionworkshop.com "Signing and distribution overview"; policy templates; Mozilla bug 1819744]:
- Release and Beta Firefox install **only Mozilla-signed** extensions; `xpinstall.signatures.required` is ignored
  there since Firefox 48.
- **ESR, Developer Edition and Nightly** honour `xpinstall.signatures.required = false`, and the `Preferences`
  policy accepts it **on ESR only** (since ESR 102.10). So on ESR an unsigned XPI can be force-installed by policy.
- **Unlisted (self-distributed) signing** on addons.mozilla.org: upload with `web-ext sign --channel=unlisted`
  (or the API) using an AMO account's API key and secret; automatic validation, signed in minutes, "up to 24 hours";
  "may be manually reviewed at any time". The id must be fixed. Our own `update_url` is possible but not needed
  (the policy installs from the image's file).

Two ways:
- **(A, recommended) Mozilla signs each version, unlisted.** Works on ESR and release, so a later move to release
  costs nothing; the profile's copy of the XPI keeps a signature Firefox checks. Release flow: the extension's
  version is bumped only when its files change; `scripts/sign-extension.sh` (new) uploads it once, stores the
  signed XPI and its SHA-256 in the tree (`package/falken-browser-ext/firefox/falken-browser.xpi`), and the build
  only copies it (the build never calls Mozilla; a test checks the XPI's files are the tree's sources). The owner
  creates a free Mozilla developer account once and an API key; the key lives on the build server like the Lambda
  key, never in the repository. Risks: Mozilla's signing service down on release day (minutes to a day); a later
  manual review could ask for changes (the source is public anyway).
- **(B) Unsigned on ESR**, `xpinstall.signatures.required` locked false by policy, all else blocked. No account,
  but ESR-only forever, and an XPI a person's program drops in the profile loads unchecked (the box cannot: the
  profile is hidden). Used for the VM tests in any case.

### 2.7 Step B5: what the image's policy does now (21 Dec 2026)

Shipped in `etc/firefox/policies/policies.json` (owner's decision 9.2, unsigned for now):
`ExtensionSettings` `"falken-browser@osyr.org": {"installation_mode": "force_installed", "install_url":
"file:///usr/share/osyr/firefox/falken-browser.xpi"}`, `"*": {"install_sources": ["https://addons.mozilla.org/*"]}`,
and `Preferences` `"xpinstall.signatures.required": {"Value": false, "Status": "locked"}`.

- **No narrower form exists.** Firefox (ESR 140 source, read 21 Dec 2026: `XPIDatabase.mustSign`,
  `XPIInstall.loadManifest`, `Policies.sys.mjs` `ExtensionSettings`) has one switch for signatures,
  `xpinstall.signatures.required`, for every add-on of every source; no field exempts an id, a policy install or a
  `file:` install. The `Preferences` policy accepts that name only where `MOZ_REQUIRE_SIGNING` is off (ESR, since
  102.10); release ignores it.
- **What it permits that was refused before** (on this ESR; before, the person could already set the same preference
  in `about:config`, which is not blocked, so the difference is "by default, for everyone, and locked"): any add-on
  without Mozilla's signature (or with a broken one) loads: one installed from a file (`about:addons`, "Install
  Add-on From File", or a file opened in the browser), one a program of the person's drops into the profile's
  `extensions/` folder (the profile scope is enabled, `extensions.enabledScopes` 5; the profile is hidden from the box
  and the assistant's tools, not from the person's own programs), and an unsigned update of one installed. The person
  can no longer turn signature checks back on. Not changed: the blocklist; installs from web sites still ask, and are
  now limited to Mozilla's store (below), whose files are signed anyway.
- **Narrowed at the same time:** `"*": install_sources` limits installs from web pages to `addons.mozilla.org`
  (owner's decision 9.3: "any extension from Mozilla's store"), so an unsigned XPI offered by any other site cannot
  be installed from it. Whether it also stops "Install Add-on From File" is not known (the source read does not show
  it): the VM test does not cover it.
- **With the setting off** the extension is installed and its background starts the host, and the link takes that host
  open-only (§1.3): it asks only for the new tab of an address the person opens, and keeps nothing else it says; no
  tool uses Firefox (§10.1). The extension does nothing on its own: it answers only the host.
- **In one sentence (coordinator, 21 Dec 2026, accepted as built):** the person, or a program already running as the
  person, can add an unsigned extension to this Firefox, and pages cannot start an install outside AMO; signing our
  extension (AMO, unlisted) is the way to lock signatures again.
- **The way to drop the global switch** is Mozilla's signature (way A of §2.6): then the preference goes back to the
  default and nothing else changes. A per-person alternative (the preference written into the person's profile only
  while the setting is on, with the policy not locking it) is measured in the VM (§ VM answers) but not built.

## 3. The tools, one by one

| Tool / guard | cog today | Firefox |
|---|---|---|
| `open` (this tab / new) | `cogctl open`, new cog (`:532-596`, `:622-644`) | `tabs.update(id,{url})` / `tabs.create({url, active})`; `settled()` unchanged, fed by the page's `hello` |
| `follow` n | same, after the preview | same |
| `read`, `find` | `reader.js` read/find | same script; find stays in `reader.js` (not `browser.find`) so results are identical |
| `back`/`forward`/`reload` | `cogctl` or page-side | `tabs.goBack`, `tabs.goForward`, `tabs.reload` |
| `fill`, `press` (+ tickets) | `reader.js` | same script |
| `tabs` list/switch/close | `tabs.json` + sway (`:1140-1184`) | `tabs.query` (title, url from the parent), `tabs.update({active})` + `windows.update({focused})`, `tabs.remove` |
| current tab follows the person | sway focus (`:498-529`, `:840-876`) | active tab of the last focused window; across browsers, §4.3 |
| `download`, `downloads`, `downloads_cancel` | own fetcher, no cookies (`:1594-1816`) | **unchanged** (engine-free); the person's own downloads: Firefox's, to `~/Downloads` by policy |
| `autofill` | vault → link → reader | §2.3 |
| `bookmark(s)` | `~/Bookmarks.html` (`:1200-1389`) | unchanged (engine-free); Firefox can import that file |
| `history` (asked first) | `history.tsv` of pages the assistant read (`:1271-1310`) | unchanged by default; owner question 4 |
| Popups | cog patch 0003 | Firefox's own, folded into the opener (§1.4) |
| Title/site for a tab bar | patch 0005 + falken-tabbar | Firefox's own tab strip and address bar (its trusted UI) |
| Pinned tabs, restored not-loaded tabs | `APP/browser_strip.py` | Firefox's own (right click → Pin; session restore loads on demand, `browser.sessionstore.restore_on_demand`) [unverified on ESR 153 defaults] |
| Sleeping tabs | not loaded until selected | `tabs.discard`; and `browser.tabs.unloadOnLowMemory = true` by the `Preferences` policy (off by default on Linux, study §2.1) |
| Favicons | `browser_icon.py` | Firefox's own; nothing for the assistant |
| Address line | patch 0005, Super+Shift+O | Firefox's own URL bar |
| Screenshots for `/look` | grim, after `exposed` | same, with `exposed` covering Firefox (§2.3); `tabs.captureTab` is not used (the model gets the screen it gets today) |
| Client certificates | patch 0004 + vault | not in phase B: those sites stay in cog (§5) |

### 3.1 Where an identical result is not possible (what the model would see)

1. **Pages with no content script**: `about:` pages, Firefox's PDF viewer, view-source, reader view, error pages
   (`about:neterror`), and Mozilla's restricted domains (`addons.mozilla.org`, `accounts.firefox.com` and others,
   `extensions.webextensions.restrictedDomains`). No page answers; today's text would be `PAGE_NOT_READY` ("try
   again in a moment"), the misleading answer pilot 5 removed for dead engines (`APP/browser_app.py:461-464`).
   Proposed: a new code `PAGE_NOT_READABLE`, "This page is the browser's own (a PDF, an error or a settings page):
   it cannot be read. The person sees it in the window.", given when the tab's URL (parent's) is not http(s) or the
   tab is in a restricted domain, and **added to cog too** for its own error pages, so both give it. A new text the
   model reads: bench families before it ships.
2. **`browser.tabs` lists restored, not-loaded tabs** with their real titles; cog's list leaves them out (they live
   in the strip, not `tabs.json`). Same shape; more entries.
3. **Pressing something that opens a window** with no real click: Firefox's popup blocker shows its bar; cog's patch
   0003 refuses too. Same result (`new_page: false`); the person sees Firefox's bar.
4. **HTTP status** (`data.status`): from `PerformanceNavigationTiming.responseStatus` in the content script
   [unverified in ESR 153]; absent when not given, as today.
5. **Private windows**: their tabs are not listed (owner question 5).

Everything else (tool names, arguments, `say`/`hint` texts, error codes, `data` keys) is produced by the same
Python and the same `reader.js`; a test compares the two engines' results on the same local pages (§6).

## 4. The desktop

### 4.1 What the person sees

Firefox keeps **its own tab strip, address bar and site identity** (its trusted UI; the study's §4 drops our bar for
it). Our tab bar (`falken-tabbar`) stays for cog on workspace 2 and never draws over Firefox. Firefox opens where
phase A puts it (first free workspace from 3, `OB/other_browser.py:438-450`); when the owner makes it the default
(phase C), it moves to workspace 2 and cog's bar retires.

### 4.2 Keys (the owner's habits)

| Key | cog today | Firefox |
|---|---|---|
| Super+Left / Super+Right | `falken-tabbar --send left/right` (`etc/sway/config:86-89`) | the same binding: `falken-tabbar --send` sees a focused window whose pid is our Firefox (§1.3) and asks the link for `tabs prev/next` (new small path in `package/falken-tabbar/src/main.c:82-192`); at the first/last tab it moves the focus as today |
| Alt+1..9, Ctrl+Tab, Ctrl+PgUp/PgDn | cog patch 0005 | Firefox's own (Alt+1..8 a tab, Alt+9 the last, on Linux) |
| Ctrl+T, Ctrl+W | cog | Firefox's own |
| Pin by right click | tab bar | Firefox's own menu |
| Super+O (address or search) | `osyr-web-prompt` → cog | opens in the browser in use (§4.3) |
| Super+P (vault fill) | `osyr passwords fill --window` | the same, on the current tab of either browser |
| Super+Shift+B | starts Firefox | unchanged |

### 4.3 Which browser the assistant works on

Both run. Recommended (owner question 1): **the browser whose window the person looked at last** (sway's focus
order, as the current tab already follows the focus, `APP/browser_app.py:498-519`); a new `open` with no browser
window yet goes to the default (cog until the owner says). `browser.tabs` lists that browser's tabs only, so tab
numbers never mix. Voice needs nothing new: the same tools.

## 5. The certificate bridge (feasibility only)

A PKCS#11 module `/usr/lib/osyr/libosyr-vault-pkcs11.so` (C, in the image), loaded by policy
(`SecurityDevices: {"Add": {"OSYR vault": "/usr/lib/osyr/libosyr-vault-pkcs11.so"}}` [web]). It shows one token with
the person's certificates (public parts) and signs by asking the vault over its socket; the private key **never
leaves the vault** (better than today, where the helper hands the PEM key to cog, `PW/daemon.py:31-37`). The
vault accepts it only from the Firefox main process (§1.3 rules) and asks the person with the key in its window.
Limits: PKCS#11 does not tell the module which site asks, so the vault's window cannot name it; Firefox's own
certificate dialog (`security.default_personal_cert = "Ask Every Time"`) names it first. Needs RSA-PSS and ECDSA
for TLS 1.3 and the token vanishing when the vault locks. Feasible; 6-10 agent-days with tests
against a local TLS server that asks for a client certificate (`tests/clientcert_engine.py` has one). Until then,
those sites open in cog, and the assistant says so when the site asks.

## 6. Work plan

One agent per step, in order; each ends with its tests passing and an independent review for B3, B4 and B7. Estimates
in agent-days. Tests: **native** (Python/node on the build machine), **vm** (`tests/vm-checks.sh` in QEMU with a
downloaded ESR), **laptop** (the owner's, asked first).

| Step | What | Tests | Days |
|---|---|---|---|
| B0 | Phase A fix: `.mozilla` and `.config/mozilla` hidden from the box and the file tools; launcher tripwire for user-level manifests | native: zones cases; vm: box cannot list them | 0.5 |
| B1 | Spike in a VM: MV3 event page + native port lifetime, Fission on ESR 153, restricted domains, `responseStatus`, popups, pinned restore | vm notes in this file | 1 |
| B2 | `policy.js` from `policy.c`, one shared case table for both | native: `test_policy.c` and node on the same table | 1 |
| B3 | Extension (background + content script) and host; link's `engine.sock`, peer checks, page keys | native: host and link with a fake Firefox parent (`tests/firefox_link_cases.py`); refusals of an impostor host | 3 |
| B4 | App engine layer: tabs, navigation, current tab across browsers, `tabs.json` with engine | native: `tests/browser_cases.py` run on both engines with a fake extension; vm: real ESR with local pages | 3 |
| B5 | Policies (`ExtensionSettings`, `DisableDeveloperTools`, unload on low memory), XPI in the image, `scripts/sign-extension.sh` | vm: extension present, nothing else installable, no listening socket | 1.5 |
| B6 | Vault fill and after-fill on Firefox: `exposed`, `browser_open`, background origin check | native: `tests/browser_sealed_cases.py` both engines; vm: fill on a local login page, password masked, `/look` refused | 2 |
| B7 | `PAGE_NOT_READABLE` in both engines; Super+Left/Right on Firefox | native + vm | 1 |
| B8 | Bench: every browser family runs with `--engine cog` and `--engine firefox`; new families for `PAGE_NOT_READABLE`, popups folded, restored tabs, all in es, en, fr, ca, de, it, pt (fr/ca/de/it/pt measure-only) | bench on the VM; diff report of the two engines | 2 |
| B9 | Docs (SECURITY 17, help, code guide), independent Opus review, fixes | — | 2 |
| B10 | PKCS#11 bridge (§5), after the owner says | native + vm | 6-10 |

Total without B10: about **17 agent-days**; with it, 23-27. First to the owner's laptop: B0 (with phase A), then
B3-B6 behind a setting `browser.engine.firefox = on` (off by default), so he can try reading and filling in
Firefox while cog stays as it is.

## 7. Questions for the owner (recommended option first)

1. **When both browsers are open, which one does the assistant use?** (a) the one you looked at last;
   (b) always the main browser (cog) unless you say "in the other browser"; (c) it asks each time.
2. **Mozilla's signature on our extension.** (a) Mozilla signs it (you create a free Mozilla developer account once;
   we keep its key on the server, like Lambda's); (b) no signature, which only works with the ESR version, never
   with the normal Firefox; (c) decide later, test without signature meanwhile.
3. **Other extensions in Firefox.** (a) only OSYR's and the ad blocker uBlock Origin, installed by OSYR; (b) only
   OSYR's; (c) any from Mozilla's store (each can read the pages you visit).
4. **What history may the assistant read (always asking you first)?** (a) only pages it opened itself, as today;
   (b) all of Firefox's history, including pages you opened by hand.
5. **Private windows in Firefox.** (a) the assistant does not see them; (b) it may work in them too.
6. **Super+Left / Super+Right on Firefox.** (a) change tab, as in today's browser; (b) move between windows only.
7. **Firefox's developer tools.** (a) off (nobody can load extensions by hand); (b) on.

## 8. Security review of this design (21 Dec 2026)

Reviewed before any phase B code. The design is accepted with these additions, which are part of steps B3-B6:

1. **Addresses are checked again in the background.** `create` and `go` take http(s) addresses only; the background
   refuses every other scheme itself (`file:`, `about:`, `javascript:`, `data:`, `moz-extension:`, `view-source:`),
   whatever the link sent. The app's rule 0.6 stays the first check; this is the second.
2. **Everything a content script sends is untrusted input**, because a compromised content process can use the
   content-script API. The background accepts only an answer to a request it sent on that port (its own request id,
   one answer, within the timeout); it sends nothing to the host on a content script's initiative but the `docs`
   event, whose fields it fills from its own view of the tab (tab id, the parent's URL), never from the message;
   sizes and rates are capped in the background and again in the host.
3. **A fill is bound to the parent's view twice.** The background checks frame 0 and the origin of
   `tabs.get(tabId).url` before sending `autofill` and again when the answer comes; if the tab navigated in between,
   the link is told `PAGE_CHANGED` and the vault's window says the fill may not have reached the page it showed.
4. **The peer check of `engine.sock` proves less than it reads.** A program of the person's own can start the system
   Python with the host's exact arguments; what holds it back is the parent check (the person's Firefox main
   process) together with rule 1 of §1.3 (the hidden folders). Both are needed; the tests must include an impostor
   with the right arguments and the wrong parent, and one started by a Firefox that is not under
   `/home/.osyr/firefox/versions/`.
5. **No phase B code reaches a laptop before phase A has run on a real image** (the updater under its unit, the
   launcher, the hidden folders), and B3, B4 and B6 each get an independent review, as §6 says for B3, B4 and B7.
6. **Unsigned extensions (way B of §2.6) are for the VM tests only** unless the owner chooses otherwise: with
   signatures not required, a file dropped in the profile loads unchecked, and the profile's protection is then the
   only one.

## 9. The owner's decisions (21 Dec 2026)

The questions of section 7 are answered:

1. With both browsers open, the assistant uses the one the person looked at last.
2. The extension goes unsigned for now (the ESR accepts it by policy); signing by Mozilla is decided later.
3. The person may install any extension from Mozilla's store; uBlock Origin comes installed. Consequence for this design: an extension the person adds can read the pages they see, so nothing here may trust another extension — the native host accepts only our extension's id (`allowed_extensions`), and our extension accepts no message from another one (`onMessageExternal` not handled).
4. The assistant may read the whole history of this browser, not only the pages it opened. Titles and addresses of the history are page-derived data: they reach a remote provider only through the same send question as page text.
5. Private windows are not seen by the assistant (the extension is not allowed in private windows).
6. Super+Left and Super+Right change tab, as in the browser of today.
7. Developer tools stay off.

## 10. Step B4: the application's engine layer (native part, 21 Dec 2026)

Built and tested natively (`tests/otherbrowser_engine_cases.py`); not yet run against a real Firefox (the VM part of
B4 is still to do). Nothing changes unless the person turns the setting on. Reviewed the same day (H1-H2, M1-M3, L1-L9
and the coordinator's decisions below); fixed as described here.

**THE GOVERNING RULE.** When the browser looked at last is Firefox, a tool NEVER falls back to cog. Only two things
mean "use cog": the setting is off, or the link positively says no host is connected (`HOST_GONE`) AND Firefox was not
the browser looked at last. Every other condition (a timeout, a busy, stalled or crashed host, a slow list, an answer
that cannot be read, no current tab, a private window in front) makes the tool FAIL with a clear code; it never
switches browser. In the code: `browser_app.fx_view` (the only place that returns "use cog"), `in_use`, and the vault's
`not_the_other_browser`.

### 10.1 The setting

`browser.engine.firefox`, a line `browser.engine.firefox = on` in `~/.local/share/falken/browser/engine.conf` (the
last line naming it decides; lines end at `\n` only; anything else, a missing file, a link, a file others can write, a
file longer than 4096 bytes, is off). It lives in the browser's data folder, which `osyr/zones.py` hides from the
assistant's tools, shell and box: only the person turns it on. There are two ways, both the person's own yes: the terminal
command `osyr browser engine firefox on`, or, in the chat, their yes to OSYR's own question (21 Dec 2026, the owner's wish:
"use Firefox"). In the chat the assistant calls the osyr tool with `browser engine firefox on`; osyr-chat (`engine_request`)
then asks the person with the fixed text `falkencli.ENGINE_QUESTION` ("Let the assistant use Firefox? The assistant will be
able to read and act on the pages of the Firefox window you looked at last, with the accounts you are signed in to there. It
stays on until you run: osyr browser engine firefox off"), written by OSYR and never by the model, through the same
keyboard-only `ask_yes` as the commands that need a yes (a `/command` typed at it is a no). The model cannot answer it: no
text of a tool result or a page reaches that question. A no leaves the setting off and is kept for the conversation: the
model is told not to ask again (`ENGINE_DECLINED`). In a turn that read text from outside (a mail, a page) it is refused
without a question (`ENGINE_NOT_FROM_OUTSIDE`), as routines are. `firefox off` asks nothing (it only narrows). Where nobody
can answer (`--json` outside the chat, no terminal) the command stays refused (`USER_ONLY`). One reader, the link's
(`browser_link.firefox_on`); the application calls it, and the link refuses its `firefox` op itself when the setting is
off (`SETTING_OFF`). The path is built from the account's home in the password database (`pwd`), never from an
environment variable (`XDG_DATA_HOME`, `HOME`: the assistant's shell could set one). This differs from how the cog data
folder is found today: `browser_app.data_dir()` uses `XDG_DATA_HOME`, else `~` (the `HOME` variable), so with a changed
`XDG_DATA_HOME` the two folders are not the same one. With the setting off, or with no host connected and Firefox not
looked at last, every tool answers byte for byte as before (tested against the application of `c9c7c6a9`, with a cog tab
and Firefox's host connected and looked at last).

### 10.2 The link's control op

On `control.sock`, the same peer check (the person's uid) as the other control ops:

```
app -> link  {"op": "firefox", "tabs": "list"}
             {"op": "firefox", "tabs": "switch"|"close", "tab": "f12"}
             {"op": "firefox", "tabs": "create", "url": "https://...", "active": true}
             {"op": "firefox", "tabs": "go", "tab": "f12", "url": "https://..."}
             {"op": "firefox", "tabs": "back"|"forward"|"reload", "tab": "f12"}      (+ optional "timeout", <= 30 s)
link -> app  {"ok": true, "answer": {...}} | {"ok": false, "error": CODE}
             list: {"ok": true, "tabs": [{"tab": "f12", "window", "index", "title", "url", "active", "discarded"}],
                    "current": "f12"|null, "last": "cog"|"firefox"|null, "watching": bool, "pid": <Firefox's pid>}
             create: {"ok": true, "tab": "f34"}; the others {"ok": true}, or {"ok": false, "code": CODE}
             no host: {"ok": false, "error": "HOST_GONE", "last": "cog"|"firefox"|null, "watching": bool}
```

The link checks the request (known operations only, `discard` is not the app's; a tab named `f<id>`, ASCII digits with
no leading zero, as the app's own rule; http(s) only for `create` and `go`, the host's own rule) and rebuilds the answer
with only the known keys. Codes: `SETTING_OFF` (the link read the setting off), `HOST_GONE` (only when no host is
connected), `HOST_STALLED` (a connected host that does not read what is written to it within 2 s), `TIMEOUT`,
`BAD_REQUEST`, `BAD_ADDRESS`, `BAD_ANSWER`, and the host's or extension's (`BUSY`, `TAB_FAILED`, `NO_HISTORY`...).

The application sends the link's own wait with each tab request (`timeout`, 5 s) and waits longer itself (that, the
link's 2 s to write to the host, and a margin: `FX_LINK_WAIT`), so a slow host is the link's `TIMEOUT`, never a socket
timeout in the app. If the app's wait still ends, it asks the link something it answers at once: a link that answers
is `PAGE_NOT_ANSWERING`, never "no Firefox".

**Text from Firefox and lone surrogates.** Firefox's `JSON.stringify` writes a lone UTF-16 surrogate (half an emoji
left by a cut, or one a page wrote into its title) as `\udXXX`; UTF-8 cannot carry it. The host and the link replace
every lone surrogate in what comes from the extension with U+FFFD (`whole()`), the host drops and counts any message it
still cannot write (never ends), and the link writes any answer with them replaced. The extension's own cuts
(`rules.js` `tabList`, `reader.js` `part()`) never split a pair, and `rules.js` replaces lone ones too.

### 10.3 Which browser the tools work on ("looked at last", decision 9.1)

1. **sway's focus events, in the link.** While the setting is on, the link follows `/usr/bin/swaymsg -t subscribe -m
   -r '["window"]'` (the system's program, never one in `PATH`); when it ends it is started again after 1 s, doubling
   up to 60 s, and what it saw is forgotten; with the setting off it is stopped and forgotten. A `focus` event on a
   window whose app id is `falken-browser.tN` or `osyr-other-browser` is kept (its pid and app id); any other window
   (the chat, a terminal, the vault's window) leaves it as it was; a `close` event of that very window forgets it. When
   asked, it counts only while a watcher runs, and only if it is still ours: for Firefox, the pid is the connected
   host's Firefox; for cog, the pid is the engine of the tab its app id names (tabs.json's pid and start time).
   Otherwise it names no browser. With no host connected, a Firefox window whose process still runs counts as Firefox
   (between two hosts, or its host crashed): a window that only claims the app id can then make the tools fail, never
   act.
2. **sway's focus order, in the app,** when the link has no such event (it started after the person last changed
   window): the same walk as the cog tab's (`sway_windows`), the first cog tab window or Firefox window in focus order.
   Its limit: sway orders focus by container, so a browser window that shares a workspace with a window focused later
   counts from that workspace's place.
3. **The rule:** Firefox when it was looked at last; if it then has no active tab in a normal window (the host's
   `current`, the active tab of the last focused normal window: none when a private window is focused), every tool but
   `browser.tabs` is refused with `OTHER_BROWSER_NO_PAGE`. Cog when it was looked at last and a cog tab runs; otherwise
   the browser that has a tab, cog first (the default, section 4.3). `browser.open` with no tab in either opens cog.
   Decided **once per tool call** (the first question of the call; `guarded`'s `_CALL`): `fill`, the previews,
   `follow` and a new tab of `follow`/`open` all use that browser even if the person changes window in the middle.
4. **Never by mistake:** the governing rule above. The host or the extension busy is asked again for up to 2 s with a
   growing pause (a page's hello too); any other failure is `PAGE_NOT_ANSWERING` (its code in `data.error`). A Firefox
   tab with more than one document where one does not say hello is refused rather than guessed. A link this command had
   to start gives the host 5 s to connect (two of its 2 s retries and its checks) while sway shows Firefox in front, and
   then the tool fails rather than open a cog window; with cog in front it does not wait.

### 10.4 What the tools do on a Firefox tab

The tab id is `f<id>`, its pages `fx.<id>.<doc>`. `read`, `find`, `follow`, `fill`, `press`, `bookmark`, `download` (by
number) use the same `pages`/`ask` requests and the same Python as cog; `open` (this tab / new), `back`, `forward`,
`reload` use the tab operations (`go`, `create`, `goBack`...), never the page's own `go`; `tabs` lists Firefox's tabs
only (numbered by window, then place), switch and close by those numbers; a title and an address are cut and spaced by
the same `shown()` as cog's and masked by the link (`hide_in`). The numbered rule holds across engines: the last read
is kept as `{"tab", "page"}` in tabs.json's `read`, and a page key of one browser never equals the other's, so a read in
cog never lets a fill reach Firefox, nor the other way round; a new document (`doc`) refuses the old numbers.
`autofill` on a Firefox tab answered `OTHER_BROWSER_NO_AUTOFILL` in v0.70.0; since step B6 it asks the vault as on cog
(section 11.6). `back` and
`forward` with nowhere to go (the background's `NO_HISTORY`) answer at once with the page on show; any other failure
of them (no answer in time, busy) is a failure, not a wait. Since `goBack` and `goForward` say nothing, the background
first asks the granted page for `history.length` and the Navigation API's entries and current index (1.5 s at most):
`NO_HISTORY` only when certain (one entry; or every entry is of the page's own origin, which is all that API lists,
and the current one is the first or the last). Known limit: at an end of a history that has another origin in it no
page can tell, so the browser is asked, nothing happens, and the app answers `PAGE_NOT_READY` after its wait, as
before (`tests/browserback_cases.py`, on the real browser).

A grant's answer waits for the reader up to 4 s from the grant's start (the link gives a grant 5 s); a read, find, fill
or press waits 3 s more for one that still has not linked (`browser_app.reader_came`).

**Firefox's own history.** Pages the assistant opens in Firefox go into Firefox's own history, as the person's do (the
assistant's `open` is Firefox's `tabs.update`/`tabs.create`). Kept: decision 9.4 gives the assistant the whole history
of that browser, so there is nothing to hide from it there; the person sees those pages in Firefox's history too.

Firefox's tabs are **not** written into tabs.json's `tabs` list (a change from section 1.2): the vault (`PW/daemon.py`
`tabs`, `tab_engines`), `onscreen.browser_open` and the link's `tabs()` read that list as cog engines with pids. Only the
`read` binding may name a Firefox tab. Step B6: the vault learns Firefox's tabs from the link's tab list (section 11).

**Addresses, four checks:** the app (`web_only`, rule 0.6 before it), the link (`FX_WEB`), the host (`WEB`), the
background (`webAddress`). An address with a user name (`https://u@host/`) opens in cog but is refused by the three
Firefox checks (`BAD_ADDRESS`).

**Private windows:** the extension never lists their tabs; the link keeps only entries of the exact shape (one with
`incognito` or any other key is dropped, as is a duplicate or a too long title), the app checks again, and a tab is
named only by its number in that list, so no request names a tab outside it. A lying list could still give a private
tab in the right shape: the background's `normalTab` refuses every operation on it, and its documents never have a
content script port (`contentSenderOk`), so no page of it is read.

**What a remote model gets:** Firefox's answers come out of the same capabilities, so they pass the same point as
cog's: `OB/agent/core.py` `run_app` (the person's yes for an application, F.6; after any fill, every browser result
marked and `ask_send` asked; `tab_state` reads `browser tabs`, which lists Firefox's tabs while Firefox is in use). No
second path was added.

### 10.5 Firefox's history (decision 9.4): design only, not built

The extension gets the `history` permission and the background a host request `{"history": "search", "text":
"<words>", "max": 10}` (`browser.history.search`, private browsing is never recorded), answering `[{"title", "url",
"when"}]` bounded like the tab list (title 200, address 8192, at most 10). The host and the link check and rebuild it;
the link masks it (`hide_in`). The app's existing `history` capability (risk read, `confirm=True`: the person is asked
first) answers, while Firefox is in use, from that list in today's shape (`{"pages": [{"when", "title", "url"}],
"total"}`), so it reaches a remote model only through `run_app`: F.6's question for the browser, and after a fill
`ask_send` every time (`history` is not in `SEND_ONE_PAGE`). Open: whether addresses keep their query (today's history
drops it and the title of a page that had one, "never what was searched").

### 10.6 Texts the model reads

New (the first, removed again by step B6): the code `OTHER_BROWSER_NO_AUTOFILL` and its hint ("The password vault does not fill in the other browser
(Firefox) yet: the user types the password in its window."), required by the step; the code `OTHER_BROWSER_NO_PAGE`
and its hint ("The browser in front has no page the assistant may read (a private window, or no tab): the user goes to
a tab of a normal window."); the shell guard's reason for a sway command naming a browser's window ("This moves the
focus or a window of a browser: the assistant's browser tools work on the browser you looked at last"). The person
sees (not the model): the vault's refusal `OTHER_BROWSER`, "The vault does not fill in the other browser yet: type it
there." (also as a desktop notice after Super+P; replaced by step B6's notices, section 11.7). Not changed, and would need a
change before Firefox is more than a trial: `browser.autofill`'s description and the app's instructions (they promise
the vault's fill on "the page on show"); `PAGE_NOT_READY` for a Firefox page with no content script (B7's
`PAGE_NOT_READABLE`); `help.md` has since had its section "The other browser" written (the setting, the vault, the extensions). No tool description, hint or help text was changed by this step.

### 10.7 The coordinator's decisions (21 Dec 2026, on the open questions of the first version)

1. **The vault's fill while Firefox is the browser looked at last: refused** until step B6 (now section 11), with a notice the person
   sees ("The vault does not fill in the other browser yet: type it there."). Every fill (Super+P, `osyr passwords
   fill [--window]`, `unlock --fill`, the assistant's `browser.autofill`) goes through the vault's `_fill`, which first
   asks the link (`passwords/daemon.py` `not_the_other_browser`): the fill goes on only when the setting is off, when the
   link says cog was looked at last, or when no host is connected, the link watches sway and Firefox was not looked at
   last. Anything else (Firefox looked at last, no watcher, no browser looked at yet with a host connected, no answer)
   refuses: it never fills a cog tab the person is not looking at. After Super+P (`--window`) and the vault's own
   unlock window (`--fill`) the refusal is also a desktop notice.
2. **The assistant moving the focus between the browsers:** the shell guard asks the person (its `confirm`, never
   "always") for any `swaymsg`/`i3-msg` command whose arguments name `osyr-other-browser` or `falken-browser` (any
   case: criteria, focus, move). Its limit: sway commands that move the focus without naming a browser (`focus left`,
   `workspace 2`, criteria by `pid`, `con_id` or a pattern such as `[app_id="other"]`) still run unasked.
3. **The rate limit:** the host and the extension's background count every request in the 50 a second except a page's
   hello and the tab list, which are bounded by the requests in flight (8) instead; the app asks a `BUSY` list, hello or
   tab operation again with a short growing pause (up to 2 s).
4. **`browser.open` when Firefox is closed** (section 1.4: start the launcher, wait for the host): not now; the tools
   work on cog then (Firefox closed is not looked at: its window is gone).

## 11. Step B6: the vault fills in Firefox (native part, 21 Dec 2026)

Built and tested natively (`tests/otherbrowser_engine_cases.py` `vault_cases`: the vault's daemon, the real link and
host, a fake Firefox whose background checks mirror `rules.js` on a shared table; `tests/otherbrowser_b_cases.py`
`fill_js_cases`: the real `rules.js`, `background.js`, `policy.js`, `reader.js` and `content.js` run together in the tests' JavaScript shell (`osyr-qjs`)
with a stand-in for Firefox's API and a small DOM; after every scenario the whole state folder is searched for the
password); not yet run against a real Firefox (list below). The person's key (Super+P, `osyr passwords fill
--window`, the vault's own window after its master password `unlock --fill`) fills the sign-in form of the Firefox page
they look at, with the cog path's guarantees. Only with the setting `browser.engine.firefox` on: the vault reaches Firefox
only through the link's full host, and with the setting off the link has only an open-only one (section 1.3), which the
vault cannot reach. No second setting.

### 11.1 Which browser the vault fills (`passwords/daemon.py` `browser_in_front`)

Every fill (the key, `osyr passwords fill`, the assistant's `browser.autofill`) asks it first; it answers "cog" or "the
Firefox tab fX", or refuses. THE GOVERNING RULE holds: a fill that cannot be done in Firefox is refused, never done in cog.

1. sway's focused window (`get_tree`, app id and pid). A browser window in front (Firefox's app ids, or cog's
   `falken-browser.tN`) must agree with the link's answer below, or the fill is refused. When the vault's own window
   (`falken-passwords`) is in front, the window sway focused just before it counts as the one in front
   (`front_for_fill`): Super+P with the vault locked types the master password in that window and the fill follows at
   once (fixed 22 Dec 2026, after a fresh laptop refused with `NO_BROWSER`: the link was not running and was not started
   because the vault's window, not Firefox's, was in front). Since the review of 22 Dec 2026 that window is looked for
   only on the vault window's own workspace (a window not on show is never the one), and only when the window with
   that app id is really the vault's: its process is the one that started the vault (the terminal of `osyr passwords
   unlock --fill`, still the vault's parent's parent during the fill) or one the vault opened itself (its prompts);
   any program can claim the app id. A link that is not OSYR's (`link_ok` fails) is refused with its own code,
   `LINK_NOT_OURS`, whatever is in front, and its notice does not invite pressing the key again. With no link, Firefox open and another window in front, the
   refusal is the "cannot tell" notice, not `NO_BROWSER`. Every refusal is logged in passwords.log as `fill_refused`
   with `why` (the code) and `at` (which check refused, a short word: `no_link`, `setting_off`, `cog_no_tabs`...).
2. The link's `{"op": "firefox", "tabs": "list"}`. When the link does not run and a Firefox window is in front, the vault
   starts it as the browser application does (`python3 -I -B <link>`, then `link_ok` as for every request) and gives
   Firefox's host up to 5 s to connect.
   - `SETTING_OFF`: cog, unless a Firefox window is in front: refused (`OTHER_BROWSER`, the "turned on" notice).
   - a list: Firefox when its `last` is `firefox`, or `last` is null and sway's focus order names Firefox's window first
     with the host's Firefox pid (kept for Firefox only: a link the vault started a moment ago has seen no focus event);
     cog only when the link's `last` says cog (review L3: sway's focus order is never used to choose cog, as before
     step B6); anything else refused. Firefox with no `current` tab (a private window in front, no tab) is refused
     (`OTHER_BROWSER`, the "private window" notice).
   - `HOST_GONE`: cog as before (the link watches, and cog or no browser was looked at last), unless a Firefox window is in
     front or Firefox was looked at last: refused (the "not connected" notice).
   - anything else (no watcher, no answer, busy): refused (the "cannot tell" notice).

### 11.2 The Firefox fill, step by step (`Vault._fill_firefox`)

The tab is the list's `current` (`fN`); a `tab` in the request (the assistant's `browser.autofill`) must be that one.

1. The list's entry for that tab: `active` true and an http(s) address; `tab_origin = vault.origin(url)` (the same
   function that made the entries' origins; compared as strings, exactly as the cog path compares, no domain matching).
2. The page on show (`pages` + `hello`, as cog's), then `login` to it. Its origin (the content script's
   `location.origin`) must equal `tab_origin`, else `PAGE_GONE`. Entries by `vault.for_origin` (exact), the person's
   key in the vault's window (unchanged: site, user names, random letters).
3. **Check 1, by the vault, fresh facts after the choice:** `browser_in_front` again gives Firefox and the same tab, the
   list's entry is still active with the same origin, and the page key is still in `pages` (a navigation makes a new
   document id). Any difference: `NOT_FILLED` ("Nothing was filled: the page changed before the fill."). Then
   `mark_filled(origin)` (before the page gets it, as cog) and `autofill` to that page key.
4. **Check 2, by the background, at fill time** (`rules.js` `fillCheck`, for `login` and `autofill`): `tabs.get(tab)` is
   not private (`incognito` false), is the active tab, its window is `windows.getLastFocused(...)` (a rejection
   refuses), and the origin of its parent URL (`originOf`) equals the request's `origin` (autofill) or is a web origin
   (login). Codes: `PRIVATE_WINDOW`, `NOT_ON_SHOW`, `ORIGIN_CHANGED`, `PAGE_NOT_READABLE`. After the answer,
   `answerCheck` as before: the tab's origin before and after and the answer's origin all equal, else `PAGE_CHANGED`
   (for an autofill the page says it did, `FILL_UNKNOWN`: step 6). The port is the document's own (`fx.<tab>.<doc>`):
   another document of the tab is `PAGE_GONE`. Firefox's own "focused" flag is not required: with the vault's window up
   (`unlock --fill`) Firefox is not focused, though its window is still the last focused one.

   **Facts measured on Firefox ESR 153.9.0 under a headless sway (21 Dec 2026)**, which replace the guesses of the first
   version: `windows.getLastFocused` **rejects** ("Invalid window") for an extension without private access when a
   private window is in front, with or without `windowTypes` (so a private window in front always refuses the fill);
   `windowTypes` is ignored: a popup window on top counts as the window in front; Firefox reported `focused: false`
   for its windows under a seatless sway, so "really focused" cannot be told from "last focused" there. **A popup
   window on show** (a site's sign-in popup) is filled like a tab of a normal window: it is the window on show, its
   origin is checked the same three times, and the person chose; only private windows are never filled.
   The tab list used the same call: with a private window in front it rejected and `tabList` fell back to the normal
   window's active tab, so the tools (and the vault) acted on the tab hidden behind the private window (review M1, a bug
   also in v0.70.0). Now the background tells "rejected" (no current tab) from "resolved to an id none of the listed
   windows has" (the one-window fallback, kept for that case only).
5. **Check 3, by the content script** (the shared `reader.js`, unchanged, the cog path's code): `content.js` runs only in
   the top document (`all_frames` false and `window.top !== window` returns), the port is accepted only from frame 0;
   `autofill` needs the `login` ticket (one use, 2 minutes, bound to the two fields and to `location.origin`),
   `window.top === window`, `location.origin === ticket origin === request origin`, and the password field still a
   usable `type=password` field; it sets the values with the prototype's setter, fires `input` and `change`, never
   submits.
6. The vault maps a refusal that comes before the autofill is posted to the document to `NOT_FILLED` ("Nothing was
   filled"), except `PAGE_GONE`. A tab closed meanwhile can come back as either (`PAGE_GONE` when its port went first,
   `PAGE_NOT_READABLE` when `tabs.get` fails first): both fill nothing. Once the autofill has gone on its way, "nothing
   was filled" may be untrue (review M3), so these are `MAYBE_FILLED`, "The page may have been filled: it stopped
   answering during the fill. Look at the page.": no answer in time (`TIMEOUT`), the host or the link gone or stalled
   (`HOST_GONE`, `HOST_STALLED`, the vault's own `LINK_LOST` when its socket fails after the request was written), an
   answer too big or malformed (`TOO_BIG`, `BAD_ANSWER`), and the background's `FILL_UNKNOWN` (the document went with
   the fill posted to it, or the page said it filled and the tab had moved meanwhile). The fill was noted for the screen
   guard before it was sent, as on cog.
7. **Did the page keep it?** After the reader writes and fires `input` and `change`, the content script waits for the
   next animation frame (or 100 ms in a tab that draws none) and the next task, then asks the reader's `kept` (new, one
   use: whether both fields still hold exactly what was written; it gives yes or no, never the values). A page that
   threw a value away (it only accepts typing) answers `NOT_KEPT`: "The page did not keep what the vault wrote (it only
   accepts typing): copy it instead with osyr passwords copy NAME." Limit: a page that replaces the field with a new
   element holding the same value reads as not kept. `kept` is not one of the host's page operations, so only the
   content script asks it; cog's path never asks it (its reader answers it, unused). Tickets stay single-use.

### 11.3 Messages (new and changed)

```
vault -> link   (unchanged ops) {"op": "firefox", "tabs": "list"} | {"op": "pages", "tab": "f12"}
                {"op": "ask", "page": "fx.12.<doc>", "req": {"op": "login"}, "timeout": 5}
                {"op": "ask", "page": "fx.12.<doc>", "req": {"op": "autofill", "ticket": T, "origin": O, "user": U,
                                                          "password": P}, "timeout": 5}
link -> vault   a Firefox page's refusal now also says its code: {"ok": false, "error": "Connection refused: CODE",
                "code": "CODE"} (CODE: the host's or the background's, [A-Z_]{1,40}; cog's answers unchanged)
host, background: `login` must carry nothing but "op"; `autofill` exactly the five keys above, all strings, the ticket
                32 hex, the origin one that `originOf` gives back unchanged (at most 300), user and password at most 4096
                UTF-16 units; else BAD_REQUEST. One rule on both sides (review L1): the host's `origin_of` is
                `originOf` line by line, lengths are counted in UTF-16 units in Python too (host and vault, whose
                `FIELD_MAX` now counts them), and a shared table runs through both
background -> host  new codes: FILL_UNKNOWN (above); the content script's answer {ok: false, code: NOT_KEPT}
```

### 11.4 The secret's path

vault daemon (the entry, then one JSON line, a `bytearray` zeroed after it is written) → `control.sock` (this person's
uid only, in the 0700 folder; the vault sends only to the link `link_ok` proves) → the link (keeps the password in memory
to mask it, as for cog, `SECRETS_KEPT`; logs fixed words only; its line to the host is a `bytearray` zeroed after it is
written) → `engine.sock` → the host (relays the request object; keeps only the request id and a deadline; logs fixed
words) → Firefox (native messaging, a pipe) → the background (`pageRequest`: keeps `{op, origin}` only for the answer
check and deletes the password from the request object once it is posted, also when it refuses, and from a request it
refuses as `BAD_REQUEST` or `BUSY`) → the content script's
port (`content.js` deletes it from the message after `handleLine`) → `reader.js` (sets the field; keeps the password in
`state.secrets` for the life of the document, to mask copies, exactly as on cog). Never in argv, the environment, a log,
a trace, tabs.json, the extension's storage (it has no `storage` permission), or an answer: a refusal anywhere is a code,
and every answer the link passes on is masked (`hide_all`), so an extension that echoes its input gives back `[hidden]`.
Python and JavaScript strings cannot be wiped: the objects are dropped after use.

### 11.5 What the assistant gets after a fill (the cog rules, one by one)

The same code serves both engines, so each rule holds in Firefox as in cog:
- the reader never returns the value of a password field, of a field the vault filled, or of one that was a password
  field before the page changed its type (`state.vaulted`, `sensitive`; `reader.js` is the same file in both);
- every copy of a filled password, whole or a piece of 4+ characters, any case, is `[hidden]` in every answer: in the
  reader (`hideAll`) and again in the link (`hide_all`, `fx_ask`), for titles and addresses of the tab list too;
- after any fill every browser result is marked `vault_filled` and a remote model gets it only after the person's yes
  (`agent/core.py` `run_app`, engine-blind);
- a press of the sign-in form is `send` (the form has a sensitive field), named with where it sends, the password as dots,
  and asked (`press_risk`, `press_words`); an open or follow goes through the address previews as always;
- `/look` and screenshots after a fill: cog as before (any cog tab running). For Firefox (review M2; the first version
  refused while any Firefox process ran, all session long): while a Firefox of OSYR's runs (a process under
  `/home/.osyr/firefox/versions/`), `onscreen.firefox_exposed` asks the link for Firefox's part of `exposed`
  (`{"op": "exposed", "browser": "firefox", "origins": [...]}`: an active tab whose parent origin is one filled in this
  session or no web origin, or no tab list in time, counts as showing it). The link not reachable, or its host not
  connected, counts as showing it when the vault filled in Firefox in this session (a second list, `filled-fx`, written
  before Firefox gets the password; `forget-fills` clears both): a Firefox that never got a password cannot draw one,
  and the link may not run at all (no cog tab, no assistant).
- Window titles: a page can copy the password into its title, which becomes Firefox's window title. `osyr app type`
  and `osyr app key` (`drive.py`) gave window titles to the assistant; they now leave out the title of a browser's
  window (Firefox's app ids and class, cog's), and refuse to type into the other browser's windows at all, as into the
  Falken browser's (`TYPE_REFUSED`: keys typed into a signed-in browser would bypass the browser tools' rules). The assistant's shell can still run `swaymsg -t get_tree` after the
  person's yes (the guard asks: "not known to be read-only"), which shows every window's title, cog's included (as
  before step B6). Firefox keeps such a title in its history and session files, in the other browser's own folder,
  which no tool of the assistant's reads (SECURITY.md).

### 11.6 Who starts it

The person's key (Super+P), and, as on cog, `osyr passwords fill` and `browser.autofill`: on cog the assistant may ask the
vault, and the person confirms with the key shown in the vault's own window; the same now holds on a Firefox tab (the
code `OTHER_BROWSER_NO_AUTOFILL` is gone). Nothing fills without that key. A page cannot start or redirect a fill: the
content script answers only its port, which only our background holds; it listens to no page event for commands.

### 11.7 Texts (verbatim)

The person (notices after the key; `passwords/cli.py`; the code is `OTHER_BROWSER` in each):
- setting off, Firefox in front: "Nothing was filled: the vault fills in the other browser (Firefox) only while the
  assistant's use of Firefox is on; turning it on also lets the assistant read and act in Firefox's pages when you ask
  it. To turn it on, run in a terminal: osyr browser engine firefox on (to turn it off: osyr browser engine firefox
  off). To copy the password instead: osyr passwords copy NAME." (One switch, the owner's decision of 22 Dec 2026, and
  a reminder of it: the launcher shows `other_browser.VAULT_REMINDER` once as a notice the first time the other
  browser opens while a vault exists and the switch is off (marker `~/.local/state/osyr/vault-firefox-reminded`), and
  again when a vault is made or imported with the other browser installed; `osyr passwords status` adds the same line
  while the switch is off. With the switch off the host's log says the link's refusal once (`unlinked`, why
  `refused`) instead of linked/unlinked every 2 s; the host still tries every 2 s, so that it is back within the
  vault's 5 s wait once the switch is turned on.)
- no host: "Nothing was filled: Firefox is not connected to OSYR yet. Wait a moment and press the key again."
- private window or no tab: "Nothing was filled: the Firefox window in front is a private window or shows no page. The
  vault never fills a private window."
- the page may have been filled (code `MAYBE_FILLED`): "The page may have been filled: it stopped answering during the
  fill. Look at the page."
- the page did not keep it (code `NOT_KEPT`): "The page did not keep what the vault wrote (it only accepts typing):
  copy it instead with osyr passwords copy NAME."
- cannot tell: "Nothing was filled: the vault cannot tell which browser you are looking at. Click in the browser's window
  and press the key again."
- the others as before (`PAGE_GONE`, `NOT_FILLED`, `NO_LOGIN_FORM`...).
`osyr browser engine firefox on` now says: "The assistant can now read and act on the pages of the Firefox window you
looked at last, from the next thing it does, and the password vault (Super+P) fills its sign-in forms. To turn it off,
run: osyr browser engine firefox off".
The model: `browser.autofill` gets two new hints, for `MAYBE_FILLED` ("The page may have been filled: it stopped
answering during the fill. The user looks at the page.") and `NOT_KEPT` ("The page did not keep what the vault wrote
(it only accepts typing): the user copies the password in a terminal (osyr passwords copy NAME) and pastes it."); else
on a Firefox tab it answers as on cog (its hints for `CANCELLED`,
`NO_ENTRY_FOR_SITE`, `NO_LOGIN_FORM`, else "Nothing was filled. The user can type the password in the window.").

### 11.7b Left as they are (review L2, L4, L5)

- L2: a tab on an IPv6 address or a host with a trailing dot never fills: `vault.origin` and `originOf` write them
  differently, so the exact comparison fails (refused, never the wrong site).
- L4: a Firefox not started by OSYR's launcher (one in the box, one the person started by hand) is never filled: the
  link accepts no host from it, and in front it gets the `OTHER_BROWSER` refusal.
- L5: The vault and the link accept test-only environment overrides (OSYR_TEST_*) of the programs they start; a
  process that can set the vault daemon's environment could already run commands through them before step B6. Left as
  it was; to be limited to test builds.

### 11.8 To verify in the VM (B6)

1. A real sign-in page (a local page with a plain form, and one built with a framework that reads input events, such as
   React): the user name and password are accepted after the fill (`input`/`change` from a content script are untrusted
   events; most sites accept them, some may not).
2. Done on ESR 153.9.0 (headless sway): `getLastFocused` rejects with a private window in front; fill refused. Still to
   see on a seat: the tab list with a private window in front gives no current tab (M1), and the tools answer
   `OTHER_BROWSER_NO_PAGE`.
3. With the vault's window up (`unlock --fill`) and after it closes: `getLastFocused` still names Firefox's window, so the
   fill passes. A site's sign-in popup is filled.
8. `NOT_KEPT` on a page that clears a value it did not see typed, and no false `NOT_KEPT` on React and plain forms;
   `MAYBE_FILLED` when the page hangs during the fill (a script spinning in the input handler).
9. `/look` after a Firefox fill: refused on the filled site, allowed on another site, refused again when back.
4. Firefox's own password manager and `about:logins` play no part (its store is off by policy): no "save password?" bar
   after the fill, nothing in `about:logins`.
5. A read after the fill shows the password field as sensitive with no value, also after the page's "show password" eye
   (for `/look` after a Firefox fill, item 9: since the review it refuses only on a filled site, no longer whenever
   Firefox is open).
6. Timing: the 5 s of `autofill` and the 1.5 s hellos are enough on the owner's 2014 laptop.
7. Super+P on Firefox with no link running (the assistant not used since login): the vault starts the link and the fill
   passes within the 5 s it gives the host.
