# Browser engine study: WPE/cog, Firefox, Chromium (20 Dec 2026)

Status: decision document. Written on branch `engine-study` from `main` at v0.68.0. Phase A (section 4) built on
branch `firefox-a` on 20 Dec 2026, not released and not yet run on a built image: the owner chose Mozilla's own
download (no rebuild), the name "Other browser" in OSYR's texts (no Mozilla marks), history kept and its password
manager off. What it does and how it is protected: [SECURITY.md](SECURITY.md) layer 17; tests:
`tests/otherbrowser_cases.py` and section `[other-browser]` of `tests/vm-checks.sh`. Still to measure on the laptop:
section 5. Phases B and C are not started.
Question: OSYR's browser (the Falken browser application on cog / WPE WebKit 2.50) shows its limits for
daily use. Can a big engine (Firefox or Chromium) become the person's browser while the assistant keeps the
same tools and the same safety rules, by voice?

Marks used below: **[code]** read in our tree at the line given; **[web]** a public page, linked;
**[unverified]** not checked against a source or not measured: treat as an estimate.

**Note added 28 Dec 2026 (outcome; the text below is kept as written).** Phase A shipped in v0.69.0 and phase B in
v0.70.0. For v0.77.0 (not released) the owner changed the choice of 20 December: no longer Mozilla's own download but
our own build of the Firefox ESR source, **OSYR Browser**, inside the image and updated only with it, with extension
signatures required again; cog is removed from the code (30 Dec 2026, not yet in an image), so that there is one browser. Why and what is done:
[FIREFOX-MAIN-PLAN.md](FIREFOX-MAIN-PLAN.md).

## 1. What the Falken browser application needs from an engine (inventory of our code)

Paths: `APP` = `board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/`, `EXT` = `package/falken-browser-ext/`,
`BAR` = `package/falken-tabbar/src/`, `PW` = `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/`.

| # | Capability | Where (file:line) | What it asks of the engine |
|---|---|---|---|
| 1 | Start a tab | `APP/browser_app.py:532-596` | One `cog` process per tab with an app id `falken-browser.t<N>`, our web-extension folder, a read-only path in the sandbox, a cert helper, a shared cookie jar; the window placed on workspace 2 by pid |
| 2 | Stop a tab | `APP/browser_app.py:602-619`, `1160` | Kill the tab's process group (SIGTERM, then SIGKILL) |
| 3 | Is the engine alive / is this pid ours | `APP/browser_app.py:426-458` | `/proc/<pid>` checks against the cog binary name |
| 4 | Navigate, back, forward, reload | `APP/browser_app.py:622-644` | `cogctl` over D-Bus; fallback: the page navigates itself |
| 5 | Committed address and title | cog patch 0002 (header lines 1-20); `APP/browser_app.py:894-898` | Address of the *committed* load, not the one on its way; a title cleaned for the window bar |
| 6 | Read: text + numbered items | `APP/browser_app.py:881-922`; `EXT/src/reader.js` (512 lines) | Run our script in an isolated world in the main frame; return text, links, buttons, fields; never a sensitive value (`reader.js:8`, `110`, `147`) |
| 7 | Find | `APP/browser_app.py:1112-1123` | Same script, scrolls to the first match |
| 8 | Follow / fill / press by number, "page changed" guard | `APP/browser_app.py:370-390` (numbers only on the page last read), `1061-1094` (link must still point where the preview said), `1470-1480` (preview words must match), `1542-1584` + `reader.js:331-339` (one-use tickets bound to the element) | Element handles kept inside the page between calls; tickets |
| 9 | Risk of a press | `APP/browser_app.py:927-1024` | The extension describes the button/form (method, action, every field) |
| 10 | Sensitive fields | `EXT/src/policy.h:7-20`, `EXT/src/policy.c` (tested by `test_policy.c`) | Field classification inside the page |
| 11 | Which page is on show | `APP/browser_app.py:332-356`; `reader.js:20-22` | Several pages per tab (popups, back/forward cache); visibility state from the engine |
| 12 | New tab | `APP/browser_app.py:1052-1053`, `1088-1090` | A new engine process |
| 13 | Popups (`window.open`, form to `_blank`) | cog patch 0003 (818 lines) | Related views sharing session; refuse without user gesture; max 3; deny every permission in popups |
| 14 | Tabs list / switch / close; follow the tab the person looks at | `APP/browser_app.py:498-529`, `1146-1184`, `840-876` | sway tree + pid → tab mapping |
| 15 | Downloads by the assistant | `APP/browser_app.py:1594-1816`; `APP/browser_download.py:42-75` | **Nothing**: fetched outside the engine (own fetcher, no cookies, 1 GiB cap, no executables run, never to local addresses) |
| 16 | Downloads by the person in the window | not handled in our code [code: no download handler in the 5 patches] | cog's default behaviour |
| 17 | History and its pause | `APP/browser_app.py:1271-1300`, `1408-1449` | **Nothing**: written by our code when the assistant reads a page; pages the person opens by hand are not recorded (`docs/SECURITY.md`, bookmarks section) |
| 18 | Bookmarks | `APP/browser_app.py:1200-1398` | Nothing (a Netscape `~/Bookmarks.html`) |
| 19 | Vault fill | `APP/browser_app.py:1863-1886` (assistant only asks); `PW/daemon.py:740-781` (vault asks the page `login`, asks the person in its own window, sends `autofill` through the link's control socket); `reader.js:355-394` (ticket bound to the two fields and the origin, main frame only) | Our script in the page receives the secret over a socket the page cannot see; the assistant gets only site + user name (`APP/browser_app.py:1860`) |
| 20 | After-fill rule | `APP/browser_link.py:20-28`, `54-` (`hide_in`: every copy of a filled password masked in every answer); `PW/daemon.py:788-798` (`mark_filled`); `board/.../osyr/agent/core.py:1985-2000` (every browser result marked `vault_filled`, remote model asks); `PW/onscreen.py:90-131` (no screenshot while a filled site may be on show) | The link must see every answer a page sends |
| 21 | Client certificates | cog patch 0004 (407 lines); `PW/certhelper.py` | Engine signal "server asks for a client certificate" → our helper → the vault's window → PEM credential back to the engine |
| 22 | Per-site permissions (camera, mic, notifications, geolocation) | cog patch 0003 line ~693 (popups: deny all); main view: no handler in our code, so WebKit's default (deny) [unverified that cog 0.18 adds none] | Today nothing is ever granted; no consent UI exists |
| 23 | Request blocking / content filters | none of ours: patch 0003 only passes cog's `user-content-filter` to popups (line 113, 776-777) | No ad/tracker blocking is configured by OSYR [code: no filter file in the tree] |
| 24 | Profile / cookies | `APP/browser_app.py:126-135`, `545-562` | One shared profile in `~/.local/share/falken/browser` (0700), cache moved out of `~/.cache` |
| 25 | Private data hidden from the assistant's box | `board/.../osyr/osyr/zones.py:24-34` (`.local/share/falken` and `$XDG_RUNTIME_DIR/falken` covered), `zones.py:143` (also `.mozilla/firefox`) | The profile must live in a path the box covers |
| 26 | Sandbox of the web process | `configs/osyr_x86_64_defconfig:363` (`WPEWEBKIT_SANDBOX`: bubblewrap + seccomp); patch 0001 (one read-only path); `board/osyr/kernel/osyr.fragment:32` (`CONFIG_USER_NS=y`) | Unprivileged user namespaces must stay on |
| 27 | Channel page → app cannot be forged | `APP/browser_link.py:5-12`, `214-216` (SO_PEERCRED, pid walked up to the tab's cog); `EXT/src/extension.c:222-247` | Kernel identity of the page's process |
| 28 | Tab bar's trusted site line | cog patch 0005 (address file written by the UI process); `BAR/bar.c:322`, `558-620`; `docs/SECURITY.md` "A window is a tab only when it is its engine's" | Window client pid == tab's engine pid; committed address from the engine, never from the page |
| 29 | Tab keys | cog patch 0005 (Ctrl+Tab, Alt+1..9 → `falken-tabbar --send`) | Key handling in the engine's window |
| 30 | Pinned / restored / not-loaded tabs | `APP/browser_strip.py:1-30`, `227`, `588-623` | Nothing loads until the person selects it (because a tab costs 160-600 MB) |
| 31 | Site icons | `APP/browser_icon.py` (685 lines) | Nothing: fetched and decoded outside the engine |
| 32 | Other users of cog | `.../falken/apps/diagrams/diagrams_editor.py:21`, `101-104` (draw.io on 127.0.0.1); `osyr/slow.py:73`, `88` (process names of browsers) | A small local web view |
| 33 | Tests | `tests/browser_cases.py` (1,321 lines: commands, tools, address rule, tainted turns, downloads, the image, patch texts, sway tabs, late answers); `tests/browser_sealed_cases.py`, `browser_strip_cases.py`, `browser_icon_cases.py`, `clientcert_cases.py`, `clientcert_engine.py`, `tabbar_headless.py`; `EXT/src/test_policy.c`, `BAR/test_*.c` | Several tests grep the cog patch texts (`browser_cases.py:605-862`): engine-specific |

Three facts from this inventory decide most of the rest:

1. **The engine is driven without automation.** No WebDriver, no debugging port (defconfig comment at
   `configs/osyr_x86_64_defconfig:359-361`; `APP/browser_app.py:4`). The page is read and acted on from *inside*
   (a web-process extension running `reader.js` in an isolated script world, `EXT/src/extension.c:12-14`), and
   the page's process is identified by the kernel (`SO_PEERCRED`), not by anything it says
   (`APP/browser_link.py:9-12`, `EXT/src/policy.h:26-32`). Whatever replaces cog must give the same three things:
   code in an isolated world inside each page, a channel the page cannot forge, and no open port.
2. **Most of the safety lives in our Python, not in the engine.** Address rule 0.6, risk by preview, tickets,
   the "page changed" guard, the download rules, the history rules, the after-fill mark: about 3,700 of the
   ~4,500 Python lines (`browser_app.py`, `browser_download.py`, `browser_icon.py`, `browser_strip.py`) do not
   touch cog. They talk to "a page" through one function, `ask()` (`APP/browser_app.py:302`).
3. **The engine-specific part is small but sharp:** five cog patches (~1,800 lines of diff), the C extension
   (~620 lines with its policy), the tab bar's trust in "the window's pid is the tab's cog" (`docs/SECURITY.md`,
   tab bar section) and the one-process-per-tab model (`APP/browser_app.py:541-596`).

## 2. The candidates

### 2.0 A finding that changes the question: cog has no future on WPE

- WPE 2.54 (16 Sep 2026) made the new WPEPlatform API the default. The libwpe/FDO "legacy API" that cog uses is
  deprecated, and cog gets no stable releases after 0.18.x. The 2.54 notes point to a WPEPlatform-based embedder
  instead. [web: https://wpewebkit.org/blog/2026-09-16-wpewebkit-2.54.html,
  https://wpewebkit.org/blog/2026-03-18-wpewebkit-2.52.html]
- Latest WPE stable is 2.54.5 (14 Dec 2026). **2.56 is not released**; the next stable series is expected around
  March 2027 (two series a year). [web: https://wpewebkit.org/release/]
- **WebRTC is disabled in WPE and WebKitGTK 2.54.** The GStreamer backend is being replaced by a libwebrtc one,
  "expected in the next release cycle". [web: https://webkitgtk.org/2026/09/16/webkitgtk-2.54-highlights.html]
  So "camera/microphone in WPE 2.56" is a hope, not a date. Buildroot's `wpewebkit.mk` also hard-codes
  `-DENABLE_WEB_RTC=OFF`. [web: https://gitlab.com/buildroot.org/buildroot/-/raw/master/package/wpewebkit/wpewebkit.mk]
- Buildroot 2026.08.1 (ours, `Makefile:14`) ships WPE **2.50.5**, cog 0.18.5, WebKitGTK 2.52.4 [code:
  `build/buildroot/package/*/*.mk`]. We are already two WebKit series behind, and WebKit security advisories come
  roughly every 6 weeks (WSA-2026-0004 to -0008 between July and December). [web: https://webkitgtk.org/security.html]

So staying on WebKit is not "do nothing": within about a year we must either write our own WPEPlatform shell
(replacing cog and its five patches) or move to another engine. Both cost real work.

### 2.1 Comparison

| Need | Firefox (ESR 153 / release) | Chromium | WebKit (own WPEPlatform shell, or WebKitGTK) |
|---|---|---|---|
| Control channel for the assistant | **WebExtension + native messaging** (stdio, the browser starts our host as its child). No port. Firefox's remote protocol (BiDi/Marionette) is loopback WebSocket only, **no authentication**, no pipe mode found; CDP removed in 141. [web: https://source.firefox.dev/docs/remote/Security.html, https://fxdx.dev/cdp-retirement-in-firefox/, https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/Native_messaging] | WebExtension + native messaging (`/etc/chromium/native-messaging-hosts/`). CDP over `--remote-debugging-pipe` (fds 3/4, only the parent) is possible; the TCP port has no authentication, and since Chrome 136 it is refused on the default profile because infostealers used it to take cookies. [web: https://developer.chrome.com/blog/remote-debugging-port, https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging] | Web-process extension, as today (no port) |
| Is it safe left on, daily? | Extension + native host: yes, the same model as today (nothing listens; our host connects to our private socket and is identified by `SO_PEERCRED` as a child of the browser we started). The remote port: **no** (any local process, the box included, would drive the logged-in browser). | Same. The pipe is safe but gives full control to whoever holds it; the port: no. | Yes (today's model) |
| Reading the page, numbered items | Content scripts run in an isolated world: `reader.js` ports almost as it is | Same | As today |
| Page identity the page cannot forge | `sender.tab.id` / `frameId`, set by the browser process [unverified in detail for a compromised content process; with Fission/site isolation a renderer speaks only for its own site] | Same, with site isolation | `SO_PEERCRED` (as today) |
| Vault fill without the assistant | vault → link → native host → background script → content script of tab T, frame 0, with today's ticket and origin check. The secret crosses the browser's own extension messaging, never the page's world. The link still sees every answer, so `hide_in` and the after-fill mark stay. | Same | As today |
| Client certificates | NSS; a PKCS#11 module can be loaded by policy (`SecurityDevices`) [unverified policy name]. Today's "ask in the vault's window" needs **our own PKCS#11 module** talking to the vault, or importing the certificate into the profile's NSS store (key on disk, weaker). | NSS DB (`~/.pki/nssdb`) + PKCS#11; `AutoSelectCertificateForUrls` policy [unverified] | Patch 0004 redone in the new shell |
| Popups | Native (opener kept, own popup blocker). Patch 0003 dropped. | Native | Redo 0003 |
| Downloads | Person's: native, directory by policy (`DefaultDownloadDirectory`). Assistant's: our fetcher, unchanged. | Same (`DownloadDirectory`) [unverified] | As today |
| Web notifications | Native, through D-Bus notifications (mako is in the image, defconfig:239) [unverified that it works under sway without a portal] | Same [unverified] | Must be written (none today) |
| WebRTC, camera, mic, screen share | Yes in the engine. Camera through PipeWire needs **xdg-desktop-portal**; screen share under sway needs **xdg-desktop-portal-wlr**. Neither is in our image [code: no portal in defconfig or target]. [unverified details] | Same [unverified] | Not before WebKit's libwebrtc backend ships (2.56 at the earliest) |
| Wayland native | Default since 121 [unverified] | Default since 140 (`--ozone-platform-hint=auto`) [web: https://www.omgubuntu.co.uk/2025/08/chrome-140-wayland-auto-detection-linux] | Yes |
| Intel hardware video decode | VA-API on by default for Intel [web: https://fedoraproject.org/wiki/Firefox_Hardware_acceleration]; libva + intel driver are in the image (defconfig:312-313) | On by default on Wayland since ~121 [partial: https://ubuntuhandbook.org/index.php/2024/01/chromium-va-api-wayland/] | GStreamer VA (not measured) |
| Memory per tab | One browser, shared processes; per-tab figures **not verified**: must be measured (section 5). Tab unloading on low memory is **off by default on Linux** (`browser.tabs.unloadOnLowMemory`, bug 1780058). [web: https://bugzilla.mozilla.org/show_bug.cgi?id=1780058] | Memory Saver discards tabs [unverified on Linux] | One cog per tab today: 160-300 MB, heavy 600 MB (`APP/browser_strip.py:28`); a shared-process shell would cost less [unverified] |
| Extensions | Full WebExtensions; blocking `webRequest` kept in MV3 (uBlock Origin works). Extensions must be **signed** (AMO "unlisted" signing works) [web: https://blog.mozilla.org/addons/2024/03/13/manifest-v3-manifest-v2-march-2024-update/, https://support.mozilla.org/kb/add-on-signing-in-firefox] | MV3 only since 138; MV2 extensions gone from the store 31 Aug 2026 [web: https://developer.chrome.com/docs/extensions/develop/migrate/mv2-deprecation-timeline] | Epiphany: partial, behind a setting |
| Engine sandbox in our image | seccomp + user namespaces; our kernel has `CONFIG_USER_NS=y` (`board/osyr/kernel/osyr.fragment:32`) and WebKit's bubblewrap already uses them, so the full sandbox should work [unverified on the image]. Without namespaces it keeps seccomp only. [web: https://bugzilla.mozilla.org/show_bug.cgi?id=1756236] | Namespaces + seccomp; else a setuid `chrome-sandbox`; else refuses without `--no-sandbox` [web: https://chromium.googlesource.com/chromium/src/+/refs/heads/main/sandbox/linux/README.md] | bubblewrap + seccomp (as today) |
| Phone-home off by policy | `policies.json` in `/etc/firefox/policies/`: `DisableTelemetry`, `DisableFirefoxStudies`, `DisableAppUpdate`, `DNSOverHTTPS`… [web: https://mozilla.github.io/policy-templates/]. Remaining endpoints (Remote Settings, Safe Browsing, captive portal, push) not listed here [unverified] | `/etc/chromium/policies/managed/*.json` [unverified]; plain Chromium has no Google API keys (no sync) | None to turn off (WebKit) |
| Licence / name | MPL 2.0. The name "Firefox" is allowed only for **unaltered** software: adding extensions, changing default settings or files needs Mozilla's written permission. A force-installed extension plus `policies.json` is very likely "altered". [web: https://www.mozilla.org/en-US/about/partnerships/distribution/] | BSD. Google Chrome may **not** be redistributed (its terms: use only; enterprise copies for own staff) [partial: https://ftp.fau.de/gentoo-portage/licenses/google-chrome]. "Chromium" name policy not found [unverified] | LGPL/BSD, no name issue |
| Update cadence | **Two-week major releases since Firefox 155 (1 Sep 2026)**; ESR 153 (21 Jul 2026) gets security releases on the same two-week calendar, for at least 15 months; frequent chemspills (152.0.1 to .6). [web: https://blog.mozilla.org/sumo/2026/08/19/firefox-new-release-cadence-and-what-to-expect/, https://whattrainisitnow.com/, https://www.theregister.com/a/5274423] | ~4-week majors, weekly security fixes [unverified]; current stable 159 [web: https://googlechromelabs.github.io/chrome-for-testing/] | ~6-weekly WSAs; point releases every 2-6 weeks |
| Binary source | Official tarball (ESR 153.0: 82 MB `.tar.xz`), official APT repo [web: https://download-installer.cdn.mozilla.net/pub/firefox/releases/153.0esr/linux-x86_64/en-US/, https://support.mozilla.org/kb/install-firefox-linux] | **No official Chromium binary.** Distro packages (Debian, Fedora…), ungoogled-chromium contributor builds "authenticity not guaranteed", Chrome for Testing (pinned, for testing) [web: https://github.com/ungoogled-software/ungoogled-chromium] | Built in Buildroot today |

What this means for each:

- **Firefox** fits OSYR best on the points that matter here: a no-port control channel through a WebExtension
  with full content-script and blocking APIs, an official binary from the engine's own vendor with published
  checksums, and no Google dependency. Its problems are the **name** (an altered Firefox cannot be called Firefox
  without Mozilla's permission), the **two-week update rhythm**, the **client certificates** (PKCS#11 work) and the
  missing **portals** for camera and screen sharing.
- **DRM** (Netflix, Spotify's web player): an earlier decision kept OSYR without DRM (`docs/MILESTONE-0.md:312`).
  Firefox and Chromium would offer Google's proprietary Widevine module as a separate download; turning it off by
  policy keeps that decision [unverified policy name `EncryptedMediaExtensions`].
- **Chromium** has the same extension route, a safe pipe for CDP and the best site compatibility, but **no
  trustworthy upstream binary** for Linux: we would depend on a distribution's build (only usable inside a Debian
  container: see 3.3) or build it ourselves (100 GB of disk, see 3.1), every few weeks. MV3 also weakens content
  blocking. Google Chrome itself cannot be put in our image.
- **WebKit** (own WPEPlatform shell or WebKitGTK/Epiphany): keeps everything we built and the smallest image, but
  not the things the owner hit: no WebRTC/camera until at least 2.56, site checks that reject a non-Safari WebKit
  (WhatsApp Web: no current confirmation either way; old reports of the QR not loading in GNOME Web [web:
  https://bugzilla.redhat.com/show_bug.cgi?id=1778803]; must be tested), no extensions to speak of. Epiphany would
  replace our tab bar and popups but not our assistant channel (its WebDriver needs an automation session
  [unverified]); a web-process extension works there as in WPE.

## 3. Packaging

### 3.1 Buildroot

- Buildroot 2026.08.1 has **no firefox, chromium or epiphany package** [code: `ls build/buildroot/package`: only
  cog, dillo, links, netsurf, webkitgtk, wpewebkit among browsers].
- Building Firefox ourselves: Rust + clang, 8 GB RAM recommended, 30 GB disk [web:
  https://source.firefox.dev/docs/setup/linux_build.html]; time on our 16-vCPU VPS not known (estimate 1-2 h per
  build [unverified]). A new package of our own, maintained every two weeks. If we change anything, the result must
  be unbranded (another name and logo).
- Building Chromium: 100 GB disk, 16 GB+ RAM [web:
  https://chromium.googlesource.com/chromium/src/+/HEAD/docs/linux/build_instructions.md], several hours per build
  [unverified]. Not realistic next to our Buildroot builds and the 35B model on the same VPS.
- The official Firefox binary needs **GTK 3** (glibc 2.17+, GTK 3.14+) [web:
  https://www.firefox.com/en-US/firefox/153.0esr/system-requirements/]. Our image has glibc but **no GTK 3**
  [code: no `LIBGTK3` in the defconfig, no `libgtk-3` in `output/target/usr/lib`]. Buildroot has `libgtk3`; adding
  it (Wayland backend) and the X11 client libraries the binary links is an image change of roughly 30-60 MB
  [unverified].

### 3.2 Size and updates

- Firefox: 82 MB download, about 250-300 MB unpacked [unverified]. The image is 6.2 GB raw today [code:
  `output/images/osyr.img`]; the WebKit library alone is 114 MB [code: `libWPEWebKit-2.0.so.1.6.10`].
- Two-week security releases do not fit our image rhythm (and releases are on hold until the owner says). So the
  browser should **not live in the A/B image**: keep a small OSYR program that downloads the official tarball,
  checks Mozilla's signed checksums (`SHA512SUMS` + `.asc`) [unverified that we can pin the key reliably], and
  unpacks it into a versioned folder outside the image (e.g. `/var/lib/osyr/engines/firefox-<v>`, root-owned, or
  under the person's hidden folder), switching atomically and keeping the previous one. Firefox's own updater is
  turned off (`DisableAppUpdate`). The image then only carries GTK 3, the extension, the native host, the policies
  and the updater. Our releases stay reproducible; the browser version is recorded in the problem report.
- Downloading at first use also sidesteps part of the trademark question (we do not redistribute the binary), but
  `policies.json` and the force-installed extension are still a change to its defaults: **ask Mozilla** before
  calling it Firefox anywhere in OSYR (`trademark-permissions@mozilla.com`, from the distribution page above).

### 3.3 Running it from the Debian box: not for the person's browser

`osyr box install firefox-esr|chromium` works today (Debian packages, updated by apt). But the box is the
**assistant's** sandbox: it sees the person's home except the hidden folders (`zones.py:24-34`; `.mozilla/firefox`
is not among the covered `HIDDEN_DIRS`, only in `hidden_inside`, `zones.py:143`), and a box program reaches the
Wayland socket, so it can capture the screen and read the clipboard (`docs/SECURITY.md:1631-1632`). A logged-in
browser inside it puts every cookie and session in reach of what the assistant runs there. Acceptable only for
measuring with a throw-away profile and public pages (section 5); never for the daily profile.

## 4. What we keep, rewrite or drop

| Part (size) | Firefox | Chromium | Own WPEPlatform shell |
|---|---|---|---|
| `browser_app.py` (1,891 lines): address rule, risks, tickets, guards, bookmarks, history, autofill call | Keep ~75%; rewrite the engine layer (start/stop, pid checks, `cogctl`, sway placement: lines 395-876) to talk to the native host (tabs API) | Same | Keep ~85%; rewrite start/remote |
| `browser_link.py` (553): `hide_in`, exposed, filled list | Keep; peer check becomes "the native host whose parent is our browser" | Same | Keep |
| `reader.js` (512) + `policy.c` (314) | Port to a content script; policy to JS (same tests, run with node or in the browser) | Same | Keep |
| `extension.c` (307) | Replace by background script + native host (~300 Python lines) | Same | Keep, adapted to the new API |
| cog patches 0001-0005 (~1,800 diff lines) | Drop: sandbox path (no longer needed), title/address (browser's own address bar), popups (native), tab keys (native); **0004 certificates: replace by PKCS#11 module** | Same | Rewrite all in the shell |
| `falken-tabbar` (~4,000 lines C) + `browser_strip.py` (758) | Drop: the browser's own tab strip, address bar, pinning, session restore are its trusted UI | Same | Keep |
| `browser_download.py` (614), `browser_icon.py` (685) | Keep downloads (assistant's); drop icons | Same | Keep |
| Tests (`browser_cases.py` 1,321 and 6 others) | Keep the tool-level families; rewrite patch-text and sway-tab tests (~40%) | Same | Rewrite patch tests |
| Diagrams editor (draw.io in cog) | Keep on cog until cog breaks, then a Firefox window with a separate profile | Same | Keep |

Rough work, in agent-days (estimates; the real waits are builds and the laptop): **Firefox 25-40**
(extension + host 6, engine layer 6, policies/profile/zones 2, PKCS#11 bridge 5-10, updater + GTK 3 in the image
4-6, tests 5-8, independent review 3); **Chromium** the same plus a binary source we do not have (own builds: +10
and a build machine); **WPEPlatform shell** 20-30 and the owner's problems (WebRTC, site checks, extensions) stay.

Main risks (Firefox): the trademark answer; GTK 3 and portals in a Buildroot image (not tried); content script
identity under a compromised renderer (needs a review); the two-week updates failing silently (the updater must
report in the problem report); the person's own history and saved passwords in Firefox (turn its password manager
off by policy so the vault stays the one place [unverified policy name `PasswordManagerEnabled`]).

### Migration, the assistant working at every step

- **Phase A (5-8 days):** Firefox available as "the other browser" for sites that fail, launched by the person
  (`osyr browser other` or a key), profile in `~/.local/share/falken/firefox` (covered from the box), cache moved
  out of `~/.cache`, policies (telemetry, studies, update, password manager off, downloads to `~/Downloads`). The
  assistant keeps using cog; it can say "this site works better in the other browser". Portals added for camera and
  screen share. Measure on the laptop.
- **Phase B (15-25 days):** the extension and native host; the same Falken tools on Firefox behind a setting
  (`browser.engine = firefox`), both engines passing the same tool-level tests; the vault fill and after-fill rule
  on Firefox; certificates through the PKCS#11 bridge (until then, certificate sites stay on cog).
- **Phase C (3-5 days):** Firefox default; cog kept for the diagrams editor and as fallback; tab bar and strip
  retired; docs, code guide and help updated.

## 5. What to measure on the 2014 laptop before deciding

Ask the owner first (his daily machine). Public pages only, throw-away profiles, nothing signed in, no camera or
microphone granted. Firefox and Chromium run **in the box** for this test only (section 3.3: acceptable with a
fresh profile and public pages); a caveat follows for video. Record the image version, whether the 4B model is
loaded, and `free -m` before each run.

1. **Prepare:** `osyr box install firefox-esr` and `osyr box install chromium` (Debian's builds; versions noted).
   Close other applications. One external screen connected, as the owner uses it.
2. **Memory with N tabs** (N = 1, 5, 10), each engine separately, the same list in the same order:
   `https://en.wikipedia.org/wiki/Barcelona`, `https://elpais.com`, `https://www.bbc.com/news`,
   `https://www.youtube.com` (home, no playback), `https://www.google.com/maps`, `https://github.com/torvalds/linux`,
   `https://www.reddit.com/r/linux/`, `https://www.amazon.es`, `https://docs.python.org/3/`, `https://web.whatsapp.com`.
   - Falken (cog): `osyr browser open` with the new-tab option for each (the `new_tab` parameter, `APP/browser_app.py:1043-1049`).
   - Firefox: `firefox-esr --no-remote --profile "$(mktemp -d)" <urls>`; Chromium:
     `chromium --user-data-dir="$(mktemp -d)" --ozone-platform=wayland <urls>`, inside the box.
   - Wait 60 s after the last tab, then from the host sum `Pss` of `/proc/<pid>/smaps_rollup` over every process of
     the engine (cog, WebKitWebProcess, WebKitNetworkProcess; firefox-esr and its children; chromium and its
     children). Also note `MemAvailable` and swap used. Repeat twice; report the median.
3. **Start time:** from the command to the first page drawn (stopwatch or a screen recording), cold (first start
   after login) and warm, 3 times each.
4. **Video:** one public 1080p YouTube video, 2 minutes, full screen on the laptop screen: dropped frames
   (YouTube's "Stats for nerds"), CPU of the engine's processes (`top -b -d 5`). Firefox `about:support` and Chromium
   `chrome://gpu` say whether hardware decode is used. Caveat: the box may not see `/dev/dri`; if it does not, the
   Firefox/Chromium video result is a lower bound and must be repeated outside the box in phase A.
5. **Which sites work** (yes/partly/no, one line why): WhatsApp Web shows its QR code; Google Maps pans; a Google
   Docs public document scrolls and its text can be **selected and copied**; `https://webrtc.github.io/samples/src/content/getusermedia/gum/`
   shows the browser's camera question (answer no); `https://www.bennish.net/web-notifications.html` shows a
   notification question (answer no); a site of the owner's choice that failed in cog (his list).
6. **Tear down:** close everything, delete the temporary profiles; `osyr box remove` the two packages if he wants.

**What tips the decision.** Firefox is worth phases A-C if: WhatsApp Web, Docs selection and the camera question
work in it but not in cog, **and** 10 tabs cost no more than cog's 10 tabs (or less than 3 GB Pss with the 4B
model loaded). If Firefox's 10 tabs cost clearly more than cog's (say 1.5x) and swap starts, phase A still helps
(a second browser for the failing sites) but making it the default needs tab unloading turned on and tested. If
WhatsApp Web and selection work in cog too and only WebRTC is missing, waiting for WebKit's libwebrtc backend and
writing a WPEPlatform shell becomes a fair choice. Chromium is chosen over Firefox only if it alone loads sites the
owner needs, because of its missing binary source.

## 6. Recommendation

**Firefox ESR as the person's browser, driven by our own WebExtension and native messaging host (no debugging
port), installed outside the A/B image by a small OSYR updater that checks Mozilla's signatures; in three phases,
starting with phase A (a second browser for sites that fail) right after the laptop measurement.** cog stays for
the diagrams editor and as a fallback until it no longer builds.

Reasons: cog is a dead end on WPE ≥ 2.54 anyway; WebKit has no WebRTC for at least one more series; Firefox's
extension APIs let `reader.js`, the tickets, the vault fill and the after-fill rule move almost unchanged with
nothing listening on the machine; Mozilla publishes a Linux binary we can verify, which Chromium does not; full
content blocking stays possible. ESR over release: half the feature churn for our extension, same security
rhythm (both every two weeks now).

Main unknowns: Mozilla's answer on the name; GTK 3 and the desktop portals in our Buildroot image; Firefox's real
memory on the 7 GB laptop with the 4B model; whether a hostile page that breaks out of its content process can
speak for another tab through the extension (needs a review before phase B); the PKCS#11 bridge for certificates.

**The biggest risk:** the update rhythm. A browser two weeks behind is a known-vulnerable browser on the person's
bank and mail; if the updater fails silently, OSYR is worse than today. It must be built first, report in every
problem report, and warn the person when it is more than a release behind.

### Questions only the owner can answer (recommended option first)

1. **Which engine for your daily browser?** (a) Firefox ESR, phases A-C; (b) Firefox release (new features sooner,
   more changes for us); (c) Chromium from a distribution's build; (d) stay on WebKit and write our own shell
   (no camera/WhatsApp calls before spring 2027 at the earliest).
2. **How should the browser reach the computer?** (a) downloaded from Mozilla at first use, checked and updated
   by OSYR every two weeks outside the image; (b) inside each OSYR image (a new image every two weeks);
   (c) built by us from source under another name.
3. **The name.** (a) we write to Mozilla asking permission to ship it with our settings and extension, and meanwhile
   call it "the other browser" in OSYR; (b) unbranded build under our own name; (c) use the name without asking
   (not recommended: their policy forbids it for an altered build).
4. **Sites that ask for a digital certificate.** (a) stay in today's browser until the vault can serve Firefox
   (PKCS#11, phase B); (b) import the certificate into Firefox (the key then lives in Firefox's profile);
   (c) not needed.
5. **Firefox's own history and password manager.** (a) history on (you see it in Firefox, the assistant still
   reads only ours and asks you first), Firefox's password manager off so the vault stays the only one; (b) both off;
   (c) both on.
