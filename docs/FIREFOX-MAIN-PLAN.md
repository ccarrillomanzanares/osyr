# OSYR Browser, the only browser (plan for v0.77.0)

27 December 2026. Written against `main` at `fb656ee8`; status added 28 December (section 3.0). Stage 1 is written in code
on `next-77`; no image with it has been built or booted, and v0.76.0 is still the published version. Paths under `usr/` and `etc/` are inside `board/osyr/rootfs-overlay/`; `lib/`
means `usr/lib/osyr/osyr/`, `app/` means `usr/lib/falken/apps/browser/`, `ext/` means `package/falken-browser-ext/`.

**Purpose:** remove cog (and WPE WebKit) and make one browser, built by us from Mozilla's Firefox ESR source and shipped
inside the image, without losing what the person or the assistant can do today.

**Names in this document.** "OSYR Browser" or "the browser" is the program this plan ships. "Firefox" is the engine and
its source, and the copy of Mozilla's own program that v0.69.0 to v0.76.0 fetch ("Other browser"). The file keeps its
old name so that links to it hold.

How far to trust it: the statements about today's code come from reading it at `fb656ee8`; those about the engine from
the source of Firefox ESR 153.9.0 and from the recipe on branch `osyr-browser-build` as it was on 27 December
(uncommitted work, still changing). What says **[not confirmed]** is inferred or an estimate. No image, VM or real
machine was used to write this.

The related documents: [BROWSER-PLAN.md](BROWSER-PLAN.md) (the cog browser),
[BROWSER-ENGINE-STUDY.md](BROWSER-ENGINE-STUDY.md) (why Firefox ESR),
[OTHER-BROWSER-PHASE-B.md](OTHER-BROWSER-PHASE-B.md) (the assistant in it), [WEEKLY-BUILD.md](WEEKLY-BUILD.md) (the
Sunday build).

## 0. Summary

- **The browser ships inside the OSYR image**, in the read-only system slot, as "OSYR Browser": our own build of
  Mozilla's Firefox ESR source, with our fixes and no Mozilla marks. A fresh install has it with no network.
- **It is updated only by an OSYR image update**, covered by the owner's one hand signature of the release. Everything
  is built together on Sunday nights: the package review, the browser from the newest ESR source, then the image. The
  result is one candidate for the owner to sign. **A Mozilla fix therefore waits for the next Sunday, plus the
  signature, plus the person installing the update** (stage 1.3).
- v0.76.0 already treats an installed Firefox as "the browser" and can let the assistant drive it behind a switch that
  is off. Still missing: our build in the image, permission for each use, the two things only cog does (the Diagrams
  editor and personal certificates), and then the removal itself.
- The branches `fx-main-a`, `fx-person-open` and `press-guard` are already in `main` and in v0.76.0: nothing to merge.
  All three were tested with stand-ins only, never on a real desktop.
- The person's bookmarks, history, sign-ins and extensions carry over: the new browser opens the same profile folder.
- **Build trap:** `ext/Config.in` depends on `BR2_PACKAGE_WPEWEBKIT` and `BR2_PACKAGE_COG`, and that package also makes
  the browser's `falken-browser.xpi`. Dropping WPE before splitting the package would silently remove the extension.
- **Space trap:** with cog and the new browser both inside, the 7168 MB image is almost full (section 7). Stage 1 is
  for test images; what is published has stage 6 too.
- **One loss to decide:** our build has no Google key, so the lists of dangerous sites (Safe Browsing) do not update
  (stage 1.5).

## 1. What ships today (v0.76.0)

### 1.1 What depends on cog, and what replaces it

| Where | Uses cog for | Replacement |
|---|---|---|
| `app/browser_app.py` | One process per tab, `cogctl`, scopes, sway placement, `tabs.json`; `cog_tabs`; cog branches in `in_use`, `open_`, `fx_view` | Delete; the `fx_*` code becomes the only engine |
| `app/browser_link.py` | `link.sock`, pages by cog pid, "last looked: cog" | Keep `engine.sock`, `control.sock`, masking and `exposed`; delete the rest |
| `app/falken-browser-host` | Only a mention | Keep |
| `app/browser_strip.py`, `app/browser_icon.py`, `usr/lib/osyr/osyr-tabbar`, `package/falken-tabbar` | Tab bar, pins, sleeping tabs, icons | Firefox's own. Keep a small key helper for Super+Left/Right |
| `ext/src/extension.c`, `ext/src/policy.c`, `ext/cog/*.patch` | Web extension and cog patches | Delete. Keep `reader.js`, and keep `policy.c`'s case table for `policy.js` |
| `usr/bin/osyr-web-prompt` | Ctrl+L in a cog window | Keep Super+O and Super+T; remove the `OSYR_WEB_TAB` and `tabs.json` parts |
| `usr/bin/osyr-file-pick`, the guards in `lib/shellguard.py` | cog's file chooser and tab bar | Firefox's GTK chooser; delete. Loss: it also offers hidden and private folders to the person |
| `usr/lib/osyr/osyr-vault-cert`, `lib/passwords/certhelper.py`, `lib/passwords/daemon.py` | Personal certificates | The vault bridge (stage 4b) |
| `lib/passwords/daemon.py` (`browser_in_front`), `onscreen.browser_open` | Which browser to fill; screen guard | Firefox branch only (`firefox_exposed` stays) |
| `apps/diagrams/diagrams_editor.py` | Runs draw.io in cog with `--proxy` and `--ignore-host` | Firefox with its own throw-away profile (stage 4a) |
| `usr/bin/osyr-hwtest` | `OSYR_BROWSER_KEEP=cog`, windows, engine log | Rewrite for Firefox: one window on workspace 2 |
| `front.py`, `memorder.py`, `slow.py`, `drive.py`, `osyr-web.slice`, `etc/sway/config` | Names, window rules, keys | Delete the cog entries; keep the Firefox ones |
| `lib/other_browser.py` | Fallback to cog; `browser_desktop()` | No fallback; always workspace 2 (and stage 1) |
| `package/drawio` | Only its description | Keep the package |

News (`news_app.py`), Maps (`maps_app.py`), the page reader in `lib/translate.py` and `usr/lib/osyr/osyr-term-open-link`
also open or read through the browser. They keep working through the application but must pass the new permission.

### 1.2 The assistant in Firefox (v0.76.0)

| Action | State |
|---|---|
| open, read, find, follow, fill, press, tabs, back, forward, reload | Works with `browser.engine.firefox` on. Checked in part in a VM and under a headless sway |
| Download | Does not use the engine (own fetcher, no cookies), so signed-in downloads fail, as with cog |
| Uploading a file | The person only, as with cog |
| Vault fill | Works with the switch on (step B6); refused with it off |
| Popups | Firefox's own; folding a popup into its opener is designed, **[not confirmed]** built |
| PDF viewer, error and settings pages | Not readable; the model gets a misleading "try again" |
| Personal certificate, the Diagrams editor | Missing |
| The assistant's own session, apart from the person's | Gone with cog; an optional container space could bring it back later |

With the switch off the extension's host is accepted "open-only" (for the person's own opens), but the extension's
content script is in every http(s) page all the same. Turning the switch on is one yes, kept in
`~/.local/share/falken/browser/engine.conf`; reads are not asked after it.

Decided earlier and not built: Super+Left/Right in Firefox (no Firefox code in `package/falken-tabbar/src`), the
history for the assistant (design in OTHER-BROWSER-PHASE-B.md 10.5), and `PAGE_NOT_READABLE` as an answer of the
application (only the extension and the vault know it).

### 1.3 Mozilla's copy, the state to migrate from

- `lib/firefox_update.py` fetches Mozilla's own Firefox ESR from Mozilla the first time a person opens "Other browser",
  checks Mozilla's signature, and keeps it in `/home/.osyr/firefox/versions/`, outside the image. A daily timer updates
  it, only where somebody asked for it once. Without it, `the_browser()` answers "cog", and every failure path falls
  back to cog.
- `condition()` in `lib/other_browser.py` tells the person when an update failed, when no check succeeded for 16 days
  (`LATE_DAYS`), or when Mozilla signed the running release more than 56 days ago (`STALE_DAYS`).
- **Profile:** `~/.local/share/falken/other-browser/profile`, with the cache beside it. `command()` passes it with
  `--profile`, so the engine's own list of profiles is never used.
- **Window restore:** `reopens()` looks for `browser.startup.page = 3` in the profile's `prefs.js`, and nothing sets it.
  `osyr ui restore` starts Firefox at login, but its tabs return only if the person turned that setting on, or the
  last end was not clean. cog brought its tabs back by itself.

## 2. Decisions

### 2.1 The owner's (20 to 27 December 2026)

**Standing requirement, older than this plan** (cog always came inside the image): the browser ships inside the OSYR
image. **The line since 20 December:** the browser is the most important piece of the system; Firefox's code replaces
cog because it does more and weighs less; it is a fork fed by Mozilla's updates that includes our fixes; if the name
cannot be used, it is changed; keeping up with Mozilla's updates is the important point.

1. **cog is removed; there is one browser.** "Open the browser" opens it.
2. **The assistant works in the person's own tabs.** It is off until the person asks for something, and it asks
   permission each time it reads or acts in a tab: one yes is reading one tab for the request just made; every press,
   tick or send still asks on its own, as already ships; sending, paying and deleting keep their usual confirmations.
   The risk of the assistant acting where the person's accounts are signed in was already accepted when cog was to be
   the only browser. A separate container space is an optional extra for later, not a condition.
3. **We build it, under our own name.** From Mozilla's Firefox ESR source, as **OSYR Browser** (in Spanish "Navegador
   OSYR"; in everyday texts "the browser"), with no Mozilla marks. Its About window says it is based on Mozilla Firefox
   ESR source and is not associated with Mozilla.
   - *Why not Mozilla's own:* its
     [Distribution Policy](https://www.mozilla.org/en-US/foundation/trademarks/distribution-policy/) allows handing out
     unaltered copies only ("you may not add any extensions to Firefox, change default settings"), and Mozilla refused
     a similar request from another distribution in March 2024. No request goes to Mozilla.
   - *Measured on the build server, in a container:* clean build 29 min 13 s, package 4 min 08 s, about 40 min for a
     release in all; at most 13.3 GiB of memory; 81 MB as `tar.xz`, 315 MB unpacked. Without PGO/LTO (the slower build
     that makes a faster program), which is being measured.
   - *Tried and not chosen:* renaming Mozilla's official program with a script. It works in about a minute, but it
     leaves a doubt about the Firefox Terms of Use and some names inside that cannot be changed.
4. **Everything is signed together.** The browser is part of the image and of the OSYR release. The owner's one hand
   signature covers it. No separate browser key, no separate update channel, nothing fetched daily.
5. **Everything is joined on Sundays.** Not one OSYR release for each Mozilla release: the browser is built in the
   existing Sunday build, together with the package review and the image. An extra build in the middle of the week is
   made only if the owner asks. The weekly build still never publishes by itself.
6. **The browser reopens windows and tabs by default;** it can be turned off in its settings.
7. **Personal certificates are imported once, into OSYR** (the person's own encrypted vault on their device, as today:
   nothing personal ever ships in the image), and **OSYR serves them** to the browser and to any other application that
   needs them. They are not imported into the browser. The bridge from the vault (PKCS#11 or equivalent) is therefore
   part of this work and must be ready before cog's code is removed. Its design is a security task: **done 28 December
   2026 (stage 4b); not built**.
8. **cog's open and pinned tabs become bookmarks.** cog's sign-ins are made again. The old data is removed one version
   later. **Changed on 30 December 2026:** the old browser's open and pinned tabs are **not** carried over to OSYR
   Browser (no migration to bookmarks): the person opens those pages again. The old profile folder and `history.tsv`
   stay on disk for one version and are removed later.
9. **The four fixes prepared as "v0.76.1"** (cancelled, never published) ship in v0.77.0.

### 2.2 Decided before and still standing

The ESR series; the vault is the only password store; no DRM; developer tools off; any extension from Mozilla's store,
with uBlock Origin included; private windows are never seen by the assistant; the assistant may read the browser's
history (asking first); Super+Left/Right change tab.

### 2.3 How permission would work (the planning proposal, subject to section 8)

- **Asked** in `lib/agent/core.py` `run_app`, beside `address_asked`, through `ui.ask_yes`: keyboard only, never by
  voice, no "always".
- **The text** is OSYR's own: the site from the tab's real address, never the page's title.
- **The grant** is short, kept in the link's private runtime folder (tab, origin, read or act, request id, expiry).
  Nothing goes to disk; it ends with the request, a change of site, or log-out.
- **Enforced in the link** (`app/browser_link.py`, for `pages`, `ask` and the tab operations), so no application path
  can skip it.
- **Exempt:** the vault's fill (its key is the yes) and the person's own terminal commands.
- **Unattended runs** (routines, no terminal) are refused.

## 3. Stages

All stages ship in **v0.77.0**. Each one is a step that leaves a working image. Removing a command makes the changelog
say "breaking" (on 0.x it raises the minor number, which v0.77.0 does).

### 3.0 Status on 28 December 2026 (`next-77` at `12d3190e`)

"Done" means read in the code and covered by tests with stand-ins at most. **No image has been built or booted with any
of it; `tests/vm-checks.sh` is unverified; nothing was tried on a real machine.**

| Stage 1 item | State |
|---|---|
| Recipe (`browser-build/`): our name, signatures required except in the browser's folder, `--disable-eme`, reopen by default, signature date in the `.json` | Done; a package was built in the container. PGO not measured |
| `package/osyr-browser` (hash-pinned tarball in `/usr/lib/osyr-browser/`), `package/osyr-browser-ext`, build check | Done in code; no image build |
| 1.2 paths, names, app id, policies in `/etc/osyr-browser/`, link and launcher checks | Done in code |
| 1.3 The browser built by the Sunday build | **Not done**: the weekly build only checks the pinned files are there, and the review reports Mozilla's version |
| 1.4 `release.json`, "old" after 35 days, `osyr update browser status\|notice` | Done in code (the notice says "If OSYR offers a new version...", without looking at the last OSYR check) |
| 1.5 Settings, extension, languages, no keys | Done in recipe and policy file; in an image **[not confirmed]** |
| 1.6 Same profile, old extension copy removed, newer-major refusal | Done in code. A profile of Mozilla's build opened by ours was tried by the recipe's `profile_compat.py` (README), not on a device |
| 1.6 Removing `/home/.osyr/firefox` after the new version is kept | Done in code (`osyr-old-firefox.service`); not run on a device |
| 1.7 Updater, timer, units, sudo rule, `share/osyr/firefox`, `now`/`rollback` retired | Done in code (the account stays, as planned) |
| 1.8 Upload of the browser's files by `scripts/publish.sh` | Done in code (`browser_publish`); not run |
| 1.8 VM section `[other-browser]` rewritten | Written, not run |

Of stage 2, "reopen windows by default" (with `reopens()` turned round) and Super+Left/Right (`lib/tabkey.py`; the
browser goes round at its first and last tab) are done; `PAGE_NOT_READABLE` and Super+P without the switch are not.
Stages 3 to 6 were not done then.

**Since then (30 December 2026):** stages 3, 4 and 5 are in code on the branch, tested with stand-ins only; stage 6 is
not done.

### Stage 0. Check what already ships, on a real laptop (no code)

- Workspace 2 placement; an address opened in a running Firefox; Super+P; Firefox back after log-out and after
  power-off.
- With the switch on: read, press, a private window in front.
- **Gate:** this covers the untested parts of v0.76.0. Stage 3 is not built into an image before it passes.

### Stage 1. OSYR Browser exists and is in the image

**1.1 How it enters the image. Recommended: a Buildroot package that installs our prebuilt tarball, pinned by hash.**

- The recipe is `browser-build/` on branch `osyr-browser-build` (`build.sh`, `inside.sh`, `mozconfig`, `patches/`,
  `debrand.py`). It checks Mozilla's signature on `SHA512SUMS` against the pinned key and the source's SHA-512, takes
  the translations at the exact revisions the signed source names, builds in a container, runs its checks and leaves
  `osyr-browser-<version>-<n>.tar.xz`, its hash and a small `.json` (version, source hash, recipe commit, build id).
- A new `package/osyr-browser/` takes that file (`.mk` with the version, `.hash` with its sha256, as `package/drawio`
  does with its release file) and installs it. The hash is in git, so the signed tag covers it; the installed files are
  in the image, so the signed manifest covers them.
- **Why not build it inside Buildroot:** it needs its own clang, Rust and Node, which the source of each release
  chooses; it would add 30 minutes and 13 GiB to every clean image build even when the browser did not change; and a
  failure of the browser would stop the image. Apart, a failed browser build leaves last week's browser and a good
  image.
- **What the package must check:** the program links only to libraries the image has (GTK 3 and the X11 client
  libraries stay in the defconfig for it), and needs no newer glibc than the image's. The trial build asks for glibc
  2.18 at most; the image has 2.44.
- **Where the file is:** the Sunday build puts it in Buildroot's download folder; publishing also puts it on the release
  server, so that anyone can build the image from the repository.
- **Licence:** the source is under the MPL 2.0, which asks us to tell people where the source of what they received is.
  The recipe and patches are in this public repository; the package's licence files and the help name them and
  Mozilla's source file.

**1.2 Where it lives. Decided: inside the read-only slot.** Proposed folder: `/usr/lib/osyr-browser/` (the tarball's own
top folder), root's, one copy for every person. The installer already copies the system from the running stick, so a new
disk has it with no network.

| Today | Becomes |
|---|---|
| `/home/.osyr/firefox/versions/<v>/firefox/firefox` and `firefox-bin`, owned by the account `osyr-firefox` | `/usr/lib/osyr-browser/osyr-browser` and `osyr-browser-bin`, owned by root |
| `installed()`, `running()`, `_ours()` in `lib/other_browser.py`; `firefox_program_ok()`, `firefox_launched_as()`, `FIREFOX_BASE`, `FIREFOX_ACCOUNT` in `app/browser_link.py` | The same checks against one fixed path of root's. The walk over every file at each start is no longer needed. `parent_program_replaced` can no longer happen: the program changes only with a restart |
| `etc/firefox/policies/policies.json` | `etc/osyr-browser/policies/policies.json`: the engine reads `/etc/<application name in small letters>`, and the recipe names it `OSYR-Browser`. `put_policies()` goes |
| `usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json` | **Stays there.** The engine has `/usr/lib/mozilla` and `~/.mozilla` fixed in its code, whatever the product's name |
| Extension `falken-browser@osyr.org`, installed by policy from `usr/share/osyr/firefox/` | Same identifier, so the host, the link and the vault do not change; where the file goes: 1.5 |
| App id and window class `osyr-other-browser` (`APP_ID`) | `osyr-browser`. To change together: `FIREFOX_APP_ID` in `app/browser_link.py` and `lib/passwords/daemon.py`, `FIREFOX_APP_IDS` in `lib/front.py` and `daemon.py`, `BROWSER_WINDOW` in `lib/drive.py`, `BROWSER_WINDOWS` in `lib/shellguard.py`, `OTHER_BROWSER_ID` in `lib/app.py`, the `.desktop` file and its `StartupWMClass`. The sway config has no window rule for it |
| `Other browser` and its translations (the `.desktop` file, `NAME`, `OTHER_BROWSER_SAID` in `lib/app.py`) | "OSYR Browser" / "Navegador OSYR"; the old names and "firefox" stay as words a person may say (section 5; "chrome" does not, decided 30 Dec 2026) |
| `zones.py`: `.local/share/falken` hidden whole; `BROWSER_CODE_DIRS` | Unchanged, plus `.osyr-browser` (the recipe's own user folder, used only if someone starts the program without the launcher) |
| Process names in `lib/slow.py` and `lib/memorder.py` | Add `osyr-browser` and `osyr-browser-bin` |

**1.3 How it is updated. Decided: with OSYR, on Sundays, one signature.**

*What a device does.* Nothing of its own. The browser changes when the person installs an OSYR image update and
restarts. The device never asks Mozilla or us about the browser. It is protected by what protects the image today: the
manifest signed by hand (namespace `osyr-image`, `update-signers`), the hash of every file, no older version, the
manifest's 90-day date. The assistant still cannot sign a release or touch the slot.

*What it costs, plainly.* A security fix by Mozilla waits:

1. until the next Sunday: up to 7 days, when Mozilla publishes just after the Sunday build has looked;
2. until the owner signs and it is published: the report arrives on Monday at 08:30;
3. until the person says yes to the update and restarts: the daily check only tells them.

During that time the device runs a browser with faults that are publicly known. ESR releases come about every two weeks,
with urgent ones between, so a normal month has some of those days. A skipped Sunday adds a whole week, and the weekly
build skips when: the server is off at the start time (it is not made up later), another build or QEMU runs, the
published image still waits for its night test, or **a release is half published and waiting for its signature** (for up
to 7 days, `HALFWAY_DAYS`). So leaving a candidate unsigned also delays the next browser.

*The Sunday build, in order* (`scripts/weekly-build.py`):

1. The package review, as today. It gains the kind `browser`: Mozilla's current ESR (`FIREFOX_ESR`, which
   `weekly-review.py` already reads) against `package/osyr-browser`. It is **safe** when it is the same ESR series and
   Mozilla's signature is good; a new series "needs a person". It is also built when Mozilla's version is the same but
   the recipe changed (our own fixes): that is what `-<n>` in the file name is for.
2. **The browser first**: `browser-build/build.sh <version> <folder>`. If it succeeds, the new version and hash are
   committed on the week's branch and the file goes to Buildroot's download folder.
3. **Then the image**, which packages it. `dirclean_plan()` already rebuilds a package whose folder changed. Today any
   safe update means a build from scratch (`mode = "full" if self.r["applied"]`): the browser alone must not, only
   Buildroot or the kernel.
4. The boot check, with a new part that opens the browser with no network. Today's `firstboot,system,falken` never
   starts it.
5. The report: which browser is in the candidate, which one is published, and **how many days Mozilla's fix has been
   waiting**. If the browser build failed, the image is built with last week's browser and the first line says so.

*In the middle of the week.* The daily 06:00 review notes the new ESR release and the day it was first seen in its
files, and names it once in the mail it already sends for new safe updates. It starts no build. The Sunday report
counts the days from that date. An extra build is made only if the owner asks: the same steps, run by hand.

*Time.* About 40 minutes more. On a normal Sunday (no new Buildroot or kernel) that fits. On a Sunday with a build from
scratch it does not: 23:00 + 40 min + 3 h 40 min = 03:20, and the updated build is stopped at 03:00 to leave time to
build back. **Recommended: start at 22:00** (the owner's hour is 23:00, so this needs a yes). The image build will be
shorter without WebKit; measure it after stage 6 before settling the hour. Building back never rebuilds the browser: the
previous file is kept.

*The container.* The recipe runs Docker. On the build server that needs root, and the weekly build by rule never uses
sudo. Recommended: podman without root, which is not installed there yet; putting the account in Docker's group would
give it root for good.

*Size of an update.* A file-by-file update can carry only the browser. `files_update()` in `lib/image.py` downloads
the files whose content changed: with a new browser and nothing else, 80 to 100 MB (an estimate from the 81 MB
package; `libxul.so` and the two `omni.ja` are nearly all of it) plus 1.1 MB for the list. That is under both limits
(2,000 files; half of `UPDATE_SIZE`, about 509 MB today). Publishing needs `OSYR_FILE_UPDATE=1`, as every release
does. `OSYR_UPDATE_KEEP` is not needed: it is only for new models, and the browser is not under
`usr/share/osyr/models`. The device still fills and checks the whole other slot, and restarts. When Buildroot changes
too, many files differ and the device may take the 1 GB download instead. On the server, 80 to 100 MB more of objects
for each of the two versions kept. `osyr update code` cannot carry the browser.

*Version number.* A release that only brings a new ESR of the same series and fixes is a FIX (`docs/VERSIONING.md`).

*Considered and not taken:* a browser signed apart (by hand, or with a key of its own on the server) and fetched daily.
It would cut the wait, but it is a second channel to protect, and a key on the server would let whoever controls the
server run code in every person's signed-in browser.

**1.4 What a device says when its browser is old.** The existing notice stays, computed with no network:

- The package installs `usr/share/osyr/browser/release.json`: version, source hash, recipe commit, and **when Mozilla
  signed that release** (the recipe must add this date to its `.json`; its signature check already sees it).
- `condition()` keeps the states `ok` and `late` (reasons `old-release` and `unknown-age`) and compares that date with
  today, using `image.today()`, which is never earlier than the image's own build. The states about downloads, failed
  checks, rollback and "held" go, with the network notices (`NET_TAG`, `QUIET_HOURS`, `watch_notice`).
- **Recommended limit: 35 days instead of 56** (`STALE_DAYS`). At 35 days two newer ESR releases should exist (14 days
  each) and one Sunday has passed. 56 was chosen to notice a network that hides new versions, which is no longer the
  question. The margin is small in long gaps: after 153.9.0 (8 December) the next release is planned for 8 January,
  31 days later, and a Sunday build plus the signature would come just in time.
- The words say what to do. If the last OSYR check found a new version: install it (`/update`). If not: the next OSYR
  version brings a newer browser, and until then be careful with sites you do not trust. It never refuses to start.
- Where: the notice at login and on opening, `osyr sys status`, `osyr update browser status`, the problem report.

**1.5 What changes because we control the build.**

| Subject | Today | With our build |
|---|---|---|
| Settings | All by policy | Off or changed in the build itself: updater, crash and data reporting, studies, first-run pages, sponsored tiles, promotions (the recipe already does this), and "reopen windows" (stage 2). The policy file keeps what must be **locked** or is a rule of OSYR: password manager off, developer tools and remote debugging off, DRM off, accounts off, where extensions may be installed from, downloads folder |
| Extensions with no signature | `xpinstall.signatures.required` locked **off** for all, because ours is unsigned | **Closed differently: the check goes back on for everything, and only what is inside the browser's own read-only folder is exempt.** The source has the options: `MOZ_REQUIRE_SIGNING=1`, `--with-unsigned-addon-scopes=app`, and `--allow-addon-sideload` (already the default in ESR); our file goes to `/usr/lib/osyr-browser/browser/extensions/`, and `extensions.enabledScopes` stays 5 (profile and application). It must also start enabled (`extensions.autoDisableScopes`). If that does not work, it becomes a built-in extension, at the cost of rebuilding the browser when it changes. **[not confirmed]** until tried. The recipe today does the opposite (signatures off): to change there |
| Safe Browsing (warnings about dangerous sites and downloads) | Works, with the keys in Mozilla's build | **Lost without a key:** the addresses it updates from need a Google key, and our build has none. Options: (1) *recommended:* ask Google for a key of our own, after reading its terms (free for non-commercial use **[not confirmed]**; the key is visible in the public build, as in everybody's); (2) do without, and rely on the lists of uBlock Origin, which cover part of it; (3) our own server in between, which would then see what people visit: not recommended. The tracking protection lists come from Mozilla and need no key |
| Location | Google's service, with Mozilla's key | A site that asks gets no location **[not confirmed]**. Recommended: leave it so in v0.77.0; the person can type the place |
| DRM | Off by policy | Off (decided earlier). Build with `--disable-eme` so that the code to fetch Widevine is not there; the recipe does not have it yet. Sites such as Netflix do not play, as today |
| Mozilla account and Sync | Off by policy | Stays off, now also in the build. OSYR's own sync does not include the browser |
| Languages | One language, the computer's, chosen at install | The seven in one package (`package-multi-locale`; `en-US es-ES fr ca de it pt-PT`), each person seeing the language of their session. No language packs, which are extensions and would need signing |
| Identity towards sites and the store | Firefox | The application identifier and the `Firefox/<version>` word sent to sites stay, so sites and Mozilla's extension store work. It is a technical word, not the product's name |

**1.6 Migration from "Other browser".** Recommended: **the new browser opens the same profile folder**, with no move
and no copy.

- Bookmarks, history, sign-ins, open tabs, settings and extensions are in `~/.local/share/falken/other-browser/profile`,
  in the same format for both programs. Keeping the path keeps `profile_dir()`, `profile_path()`, `firefox_profile()`,
  the hidden places in `zones.py` and the box as they are, and the previous system slot still finds it. A copy would
  double the space and split what the person does after a fallback.
- **Older and newer versions.** The engine refuses a profile last used by a newer **major** version; inside one ESR
  series (153.x) going back and forth is accepted (`CompareCompatVersions` in `nsAppRunner.cpp`). So a Mozilla copy a
  little newer than ours is no problem, nor is a fallback to the previous slot. When OSYR moves to a new ESR series, a
  fallback will be refused: the launcher must read `LastVersion` in the profile's `compatibility.ini` first and say it
  in plain words. It must never pass `--allow-downgrade` by itself.
- **Our extension.** The policy left a copy inside the profile (`extensions/falken-browser@osyr.org.xpi`). A copy in the
  profile wins over one in the browser's folder; with signatures checked again it would be disabled and hide the good
  one. The launcher removes that one file before the first start. Extensions from Mozilla's store are signed and stay.
- **Certificates and passwords:** none there (the vault has them).
- **Mozilla's copy** (`/home/.osyr/firefox`, 315 to 630 MB) is removed by the system, not by a person's program, once
  the new version has been kept (`osyr-boot-ok`): before that, a fallback would still need it. After a later, manual
  return to v0.76.0, that system uses cog or fetches Firefox again.
- cog's profile: stage 5.

**1.7 What is retired.** `lib/firefox_update.py`, `usr/lib/osyr/osyr-firefox-update`, `osyr-firefox-update@.service`
and its timer and preset line, `etc/tmpfiles.d/osyr-firefox.conf`, `etc/sudoers.d/zz-osyr-firefox` and its line in
`lib/secchecks.py`, `usr/share/osyr/firefox/` (the pinned key moves to `browser-build/keys/`; `min-version` goes),
`start_install()`, `wait_install()` and exit code 75, and `osyr update other-browser now` and `rollback`. `status` and
`notice` become `osyr update browser ...`; the old words answer with an explanation for one version. The account
`osyr-firefox` (uid 971) goes one version after the folder. A fault in one browser version is undone by going back to
the previous OSYR version.

**1.8 Work and checks.**

- **Files:** `package/osyr-browser/` (new), the extension's own package (split from `ext/`, no WPE dependency), the
  defconfig, everything in 1.2 and 1.7, `usr/bin/osyr-diag`, `lib/restore.py`, `scripts/weekly-build.py`,
  `scripts/weekly-review.py`, `scripts/publish.sh` (the browser's file and source notice).
- cog stays as the fallback in test images of this stage only; stage 5 removes it.
- **Build check:** the image has the browser, its extension and `release.json`, and the three versions agree.
- **Risks:** the wait described in 1.3; space until stage 6; a mark of Mozilla's left somewhere in a new ESR (the
  recipe's checks look for them); speed without PGO/LTO.
- **Real machine:** a fresh install with no network, open the browser; a laptop with v0.76.0 and Firefox in use: update,
  and find bookmarks, sign-ins, extensions and tabs; fall back to the other slot and open it again; fill a password;
  each of the seven languages; memory and speed beside Mozilla's build.

### Stage 2. The person's browser, complete

- Reopen windows by default, now as a default of the build (`browser.startup.page` 3). A default is not written in
  `prefs.js`, so `reopens()` must be turned round: yes unless the profile says another value. Otherwise `quit_in_order`
  treats everybody as someone who does not want windows back.
- Super+Left/Right in the browser; `PAGE_NOT_READABLE`; Super+P without the switch.
- **Files:** `lib/other_browser.py`, the restore code, `etc/sway/config`, the key helper, `app/browser_app.py` (small),
  `lib/passwords/daemon.py`, one line in the recipe.
- **Real machine:** log-out, restart, power cut, two windows on two workspaces.

### Stage 3. Permission each time, and the assistant moves to the browser

- Replace the switch with grants (2.3); `in_use()` always picks the browser;
  `osyr browser engine firefox on|off` answers with an explanation for one version and does nothing.
- **Files:** `app/browser_link.py`, `app/browser_app.py`, `lib/agent/core.py`, `usr/bin/osyr-chat` (`engine_request`),
  `lib/falkencli.py`, `lib/front.py`, `lib/translate.py`, News and Maps, the texts of section 5, the bench.
- **Risks:** too many questions; a slower first action if the host has to reconnect; the 4B model was tuned on today's
  texts.
- **Gates:** the security rulings (section 8), the owner's yes to each text (section 5), a bench run before and after,
  an independent review.

### Stage 4. The two things only cog does (4a and 4b are independent)

**4a. The Diagrams editor.** The browser with a temporary profile, a proxy to the helper, no session bus.

- **To prove:** it starts under the TCP-only Landlock domain; our extension's host from this second copy is
  refused quietly; `firefox_running()` in `onscreen.py` does not take the editor for the person's browser.
- **Real machine:** open, edit and save a diagram with the person's browser open and closed.
- **Status (28 December):** written and tested with stand-ins only (`diagrams_editor`, SECURITY.md 1b); the VM checks
  are `[diagrams-editor]` in `tests/vm-checks.sh`, not run yet. `firefox_running()` counts the editor's copy on
  purpose: it can only refuse more. cog stays as the fallback until it is removed. The
  change is to be made in the Falken repository too, or `scripts/falken-sync.sh` overwrites it.

**4b. Personal certificates: the vault serves the browser. Design of 28 December 2026 (security owner).**

The import stays as it is (`osyr passwords certificate import`, into the person's vault). What is new is the way from
the vault to the browser. Compared with cog this is a gain: there the vault handed the private key to the browser,
where it stayed in memory until the tab closed (SECURITY.md 13b); here **the key never leaves the vault's process**.

*The pieces.*

1. **A PKCS#11 module**, `/usr/lib/osyr/libosyr-vault-pkcs11.so` (new package `osyr-vault-pkcs11`, C, root's, built
   against p11-kit's `pkcs11.h`). The browser loads it by policy: `SecurityDevices: {"Add": {"OSYR vault": path}}`
   (the schema of 153.9.0esr has it). It holds no key and no secret: every call is a line to the vault's socket.
   Read-only token, no PIN (the vault's own window is the person's yes). It shows the person's certificates and their
   chains (public parts) and offers three ways to sign: RSA PKCS#1 v1.5, RSA-PSS (TLS 1.3 needs it) and ECDSA.
   Small and bounded on purpose, since it runs inside the browser's main process: fixed buffers, every length
   checked, the vault's answers parsed as if they were hostile, and a fuzz test of that parser.
2. **Which process loads it.** In 153.9.0esr third-party modules load in the main process
   (`security.utility_pkcs11_module_process.enabled` is false). The policy locks it false; a later ESR that moves
   them to a sandboxed helper needs this design looked at again (the release check fails if the default changes).
3. **Two new requests in the vault** (`daemon.py`), both only from the browser:
   - `certificate-tokens`: the certificates and chains, public parts only. Vault locked: an empty list.
   - `certificate-sign {id, how, digest}`: the signature, made inside the vault with OpenSSL (`ossl.py`). The key is
     never in an answer. The old `certificate` request (the one answer that carries the key) goes with cog in stage 5.
4. **Who the vault takes for the browser**: the kernel's word for the peer (SO_PEERCRED), same person, and the same
   rules the link already uses for the browser's main process (`browser_link.py` `firefox_program_ok`,
   `firefox_launched_as`): the root-owned program in `/usr/lib/osyr-browser`, started on the person's profile. One
   shared function, not a copy. Anything else: `NOT_BROWSER`, logged.
5. **Who names the site.** PKCS#11 does not say which site asks, so the vault's window cannot name it as it did with
   cog. The browser's own dialog does, for every new site (`security.default_personal_cert` stays "Ask Every Time",
   locked; its "remember" box off by default if the source has a preference for it). Then the vault's window asks,
   with a random letter as today: which certificate, "the browser asks to sign in with it", and as a hint the site of
   the tab in front (the link's `tabinfo`, said to be a hint).
6. **How long a yes lasts.** One yes per certificate, kept in the vault's memory only, until the vault locks, the
   browser's process ends or 8 hours pass; a no holds for 60 seconds. Each new site is still asked by the browser's
   dialog. Every signature is logged in fixed words (certificate id, way, count; never the site or the data) and
   more than 30 a minute are refused.
7. **Vault locked.** The token shows no certificate and the site gets none; the person unlocks the vault and loads
   the page again. (A notice from the vault was planned and withdrawn the same day: a locked vault has no process,
   and the module cannot tell a site's request from the browser's ordinary listing.)
8. **Other applications.** The module is ordinary PKCS#11, so another program could load it later; each one needs
   its own rule in point 4 and its own decision. None in v0.77.0.

*Rulings after the review of 28 December 2026.* The kernel's word for the peer names who connected, not who
writes: the module first says hello, the vault checks the browser and answers a number used once, and every piece of
the request must come from that same process (the kernel's credentials on each piece). "Started as the launcher starts
it" includes the environment (the launcher's names only, none of the assistant's marks, no `LD_*`); with it,
`DisableDeveloperTools` is what keeps Marionette off. A yes is also lost when the process runs another program in
place. A restart from inside the browser is not the browser for the vault until it is closed and opened again.

*What stays open (known limits, for SECURITY.md).*

- The vault signs a digest it cannot read: a browser main process taken over could have a document signed, not only
  a log-in. With cog the same process held the key itself.
- A program of the same person outside the assistant's guard can drive the browser (the accepted same-user limit).
- The assistant cannot say yes: both questions are the browser's and the vault's own windows, not page content.

*Order of work.* First a one-day trial with a throw-away module and a local TLS server, to confirm on the real build:
the policy loads the module, the server's certificate is checked before the token is asked (so an untrusted server
gets no question, as today), and what the browser does when the token empties. Then the module, the vault's two
requests, and the tests: native cases for the signatures (RSA and EC person keys; EC is untested today), the peer
rule and the yes memory; a VM section `[browser-clientcert]` rewritten for the new browser (yes sends the certificate,
Esc sends none, lock forgets the yes, the key is never written or answered, another program gets `NOT_BROWSER`).

- **Files:** `package/osyr-vault-pkcs11/`, `etc/osyr-browser/policies/policies.json`, `lib/passwords/daemon.py`,
  `vault.py`, `ossl.py`, `prompt.py` (a new question: a model never reads it, the person does), the checks in
  `scripts/check-osyr-browser.py`, tests, SECURITY.md 13b.
- **Gate:** stage 5 does not start until this works.
- **Real machine:** the person's own certificate on a public administration site that asks for it; vault locked;
  Esc at the vault's window.

### Stage 5. Remove cog from the code

**Status: done on a branch on 30 December 2026; not yet in an image.** The cog engine, its tab bar, patches, file
chooser, certificate helper, `engine` switch and keys are gone; the link lives as long as the browser does. The
independent review's two security fixes: reading aloud takes no picture while the screen is not to be pictured
(`A11Y_HIDDEN`), and the yes to see the tab list ends when another browser is accepted. No tabs are carried over
(decision 8, changed). Stage 6 is still to do: `external.mk` and the defconfig still build cog and WPE and apply the
deleted patches, so no image builds until it is done.

- Everything in 1.1, the tests and VM sections of section 6, help, website, docs and code guide.
- Give the link a new lifetime: today an open-only host does not keep it alive.
- **Migration:** none for tabs (decision 8 as changed on 30 December); `history.tsv` and the old profile folder stay
  for one version (so a fallback to the other system slot still works) and are removed later.
- **Real machine:** update a computer that has cog tabs open; fall back to the other slot.

### Stage 6. Remove WPE and cog from the image

**Done in the build configuration on 30 Dec 2026, not built yet.** The next image needs a clean target (README.md,
build notes).

- **First** check that the XPI has its own package with no WPE dependency (stage 1).
- Then drop the browser lines of `configs/osyr_x86_64_defconfig` (from "Browser: WPE WebKit" to before the draw.io
  lines), the cog and wpebackend-fdo hooks in `external.mk`, `board/osyr/patches/wpebackend-fdo`, and the cog rule in
  `scripts/weekly-build.py`.
- Build from a clean target (Buildroot does not uninstall files). Compare the resolved `.config` and the image's file
  list before and after.
- Extend the build check of stage 1: the image has no `cog` and no `libWPE*`.
- **Real machine:** the whole list of stages 0 to 5 once more on the final image.

## 4. Parallel work

| Can run together | Must wait |
|---|---|
| The recipe (`browser-build/`, its own branch), 1.1 (the package and the extension split), the weekly build and review, 4a (diagrams), 4b (bridge), bench and VM test drafts | The switch to the new paths and names (1.2, 1.4, 1.6, 1.7) needs a first file from the recipe |
| Docs and code guide per stage | Stage 2 after stage 1: both rewrite `lib/other_browser.py` |
| | Stages 1 (its part in `app/browser_link.py`), 3 and 5 one after the other: they rewrite `app/browser_app.py`, `app/browser_link.py` and `lib/agent/core.py`. One agent at a time on those three files |
| | 4a after the new program path exists; 4b against stage 2: both touch `lib/passwords/daemon.py`; merge stage 2 first |
| | Publishing needs stages 1 and 6 together (space, section 7) |

`tests/vm-checks.sh` and `docs/MILESTONE-0.md` collide in every branch: one integrator merges them. No browser build
runs at the same time as an image build: memory and processors.

## 5. Texts the model reads

Wording is a proposal. **Each one needs the owner's yes** before it is built.

| # | Place | Change | Owner's yes |
|---|---|---|---|
| T1 | `app/browser_app.py`, description of `open` | Drop from "This works in OSYR's own browser" on. Add: "It opens in the browser; the user is asked before a page is read" | needed |
| T2 | `app/browser_app.py` `OTHER_BROWSER` | Remove; "firefox" as a target still opens the browser (the model must understand the words) | needed |
| T3 | `app/browser_app.py` `NOT_ON_OSYR` | "OSYR has one browser, OSYR Browser, and this tool opens it. If the user says Firefox, they mean it." For the others, Chrome among them: "That browser is not on OSYR, and nothing was searched." | needed |
| T4 | `app/browser_app.py`, "opened in OSYR's own browser" | Remove | needed |
| T5 | `app/browser_app.py`, cog's stay hint and "no browser engine (cog)" | Remove | needed |
| T6 | `app/browser_app.py`, the `engine` capability | Remove with the switch | needed |
| T7 | `usr/bin/osyr-chat`, the "browser engine firefox on" line | Remove | needed |
| T8 | `lib/falkencli.py` `ENGINE_*` | Remove; the new permission question is OSYR's own text | needed |
| T9 | `lib/agent/core.py` `OPENED_NOT_FIREFOX` | Remove, with `firefox_notice` | needed |
| T10 | `lib/shellguard.py`, Firefox in the shell | "The browser is not in the shell's path. Open it with the browser tool (firefox means this browser). Do not install another." | needed |
| T11 | `lib/shellguard.py`, the tab bar and file chooser refusals; the focus one | Remove the first two; the third: "This moves the focus or a window of the browser" | needed |
| T12 | `app.py`, the list of applications | "Other browser" and the built-in "Browser" become one entry, "OSYR Browser" (es "Navegador OSYR"); `also_called` gives "the browser", "Firefox". A program the person installed in the box keeps its exact name | needed |
| T13 | `lib/front.py`, the refusal to read | "The user did not allow reading this tab" | needed |
| T14 | `lib/other_browser.py` `words`, `VAULT_REMINDER` | "the browser"; the two "old browser" sentences of stage 1.4; every sentence about fetching, installing or going back is removed, and the reminder too | needed |
| T15 | `apps/diagrams/diagrams_editor.py`, engine missing | "the browser that shows the editor could not be started" | needed |
| T16 | New: permission refused | "The user did not allow this. Do not ask again for this request; tell them it was not done." | needed |
| T17 | New: `PAGE_NOT_READABLE` | Text in OTHER-BROWSER-PHASE-B.md 3.1 | needed |
| T18 | `usr/share/osyr/help.md`, the browser sections | One browser section (what it is based on, how it is updated, what an old one means) and a new certificate section; the model reads it through `osyr doc` | needed |

**For the texts review:** the product is "OSYR Browser", in everyday texts "the browser"; "Firefox" is never the name of
OSYR's product. The word appears in two places only: the sentence that says what it is based on (About, help), and the
texts above that teach the model what a person means. **Decided by the owner, 30 Dec 2026:** the assistant is not told that "Chrome" means OSYR Browser. "Firefox" and "the
browser" are its names; "Chrome", "Google Chrome" and "Chromium" are browsers OSYR does not have, as in v0.76.0, with
Edge and Safari. Still to decide there: the product's name in the other five languages. v0.76.0's texts say "Firefox" or
"Other browser" in places (help, notices, application names, the changelog) and must be reviewed.

Before stage 3 a final search for "Firefox", "cog", "built-in browser" and "Other browser" is owed: not every hint in
`lib/passwords/cli.py` and `lib/drive.py` was checked.

## 6. Tests, bench and docs affected

- **Delete or cut down:** `browser_strip_cases`, `browser_icon_cases`, `tabbar_headless`, `cog_basics_engine`,
  `clientcert_engine` (keep its TLS test server for the bridge), `clientcert_cases` (keep the vault import part),
  `tests/data/cog_*`.
- **Rewrite:** `otherbrowser_cases` (most of it tests the installer) for the fixed path, the age notice and the
  migration (the leftover extension file, `LastVersion`); `hardening_cases` (the retired unit and sudo rule).
- **Port:** `browser_cases` and `browser_sealed_cases` to the fake Firefox already in `otherbrowser_engine_cases`.
- **Adapt:** `otherbrowser_*`, `front`, `stay`, `memorder`, `slowpc`, `app_desktop`, `appnames`, `shellguard`,
  `restore`, `agent`, `consent_slash`, `diagrams`, `weekly` (the browser first, no build from scratch for it alone, a
  failed browser build, the days waited).
- **VM sections to remove:** `[falken-browser]`, `[browser-popup]`, `[browser-title]`, `[browser-tabs]`,
  `[browser-bar]`, `[browser-clientcert]` (replaced by one for the bridge). `[browser]` is rewritten.
  `[other-browser-b]` becomes the main one and no longer needs `OTHER_BROWSER_NET=1`: the browser is in the image. In
  `[other-browser]` the installer's checks go and new ones come: it opens with no network, the policy is read from its
  new folder, only our extension loads unsigned, seven languages, no Mozilla name in its windows.
- **Bench:** a person who says "firefox" or "the browser" gets the browser (seven languages); "chrome" is a browser OSYR does not have.
  `browser-other-open`, `-address`, `-installed`, `-turn-on` and `app-desktop-browser-own`/`-other` change
  meaning. All `browser-*` and `front-this-page` families need a permission answer in `bench/driver.py`. New families:
  permission refused, permission given, unreadable page (in the seven languages).
- **Website and docs:** `web/about.html`, `web/help.html`, the changelog; README; ARCHITECTURE; SECURITY 1b, 6, 13b
  and 17 (rewritten: no trust chain to Mozilla on the device); BROWSER-PLAN and BROWSER-ENGINE-STUDY (mark as
  history); OTHER-BROWSER-PHASE-B; WEEKLY-BUILD.
- **Code guide, 7 languages:** falken-apps, the-box, everyday-tools, desktop, diagnostics, build-and-image,
  updates, tests-and-bench, assistant, guards, when-you-ask.

## 7. Image size and build

The free space was read from the v0.76.1 build's root filesystem (never published) on 27 December; the rest comes from
the docs, the trial build or is an estimate.

| Root filesystem of the image (7168 MiB) | Free | Free for programs that are not root |
|---|---|---|
| Today, with cog | 663 MiB | 304 MiB |
| With cog **and** the new browser (+300 MiB, 315 MB): stage 1 test images | about 363 MiB | about 5 MiB |
| After stage 6 (130 to 170 MB less, estimate) | about 490 to 525 MiB | about 130 to 165 MiB |

(ext4 keeps 358 MiB for root.) So it fits, but **an image with both browsers is not fit to publish**, and a test that
runs on the raw 7168 MiB disk may fail for lack of space. A stick or a virtual disk grows at the first start; an
installed disk has slots of 8 to 16 GiB, where there is room, and the checks of the installer (10 % margin) and of the
update still pass. The seven languages may add a few MB to the trial's figure **[not confirmed]**.

- What goes: WebKit's library alone is 114 MB. WOFF2, AVIF and JPEG XL add about 7.5 MB. cog, libwpe, wpebackend-fdo,
  the GStreamer plugins, libsoup, glib-networking and bubblewrap probably go too.
- GTK 3 (about 28 MB) stays for the browser, and draw.io (about 51 MB) stays.
- The raw image stays 7168 MB (fixed size). What people download grows by about 81 MB for the browser and shrinks by
  what WebKit weighs compressed **[not measured]**.
- Build: the slowest package goes (wpewebkit takes hours), and with it the WebKit security tracking and the cog
  patches. In its place, about 40 minutes for each new browser, outside Buildroot.
- Before dropping GStreamer: check that mpv keeps ffmpeg (the defconfig does not name it) and that the browser gets its
  H.264 decoder.

## 8. Security rulings pending

Rulings of 28 December 2026 (security owner), to be built in stage 3 unless said otherwise:

- **1:** yes. A grant is tab + origin + request + kind (read or act); it ends with the request, on any change of
  origin in that tab, and at log-out. Nothing on disk.
- **2:** yes. Listing tabs (titles and addresses) needs its own yes, once per request; with no yes the assistant gets
  only the count and the site name of the tab in front.
- **3:** inject on demand. The content script is no longer declared for every page: the extension injects it into a
  tab only after a grant for that tab, or at the person's own key (Super+P, the vault's fill). To verify in stage 3.
- **4:** the host stays "open-only" until a grant exists, and the link gates every request as well (both).
- **5:** accepted as today's limit (a program of the same user is outside what this protects against); the shell
  guard keeps blocking lines that clear or forge the assistant's environment variables, with a test.
- **6:** press-guard stays whole, for every site.
- **7:** the tab question names the provider and replaces the provider's general question; "send after a fill" stays
  a question of its own.
- **8:** accepted by the owner's decision of 27 December (the person's own tabs). Listed in SECURITY.md as a known
  loss.
- **9, 10:** closed (stage 1).
- **11:** accepted, on condition that the editor's browser starts under the TCP-only Landlock domain with a
  throw-away profile and that its host is refused by the link (stage 4a proves both).
- **12:** the owner's decision (it changes what a person is warned about): asked, not ruled here.

The questions as they were put (where the planning pass had a proposal it is written as such):

1. **Permission model:** is a grant tied to tab + origin + request enough, and does it end on any change of site?
   Proposal: yes.
2. **Tab list:** titles and addresses are private too. Should listing tabs need its own yes? Proposal: yes, once per
   request.
3. **What the extension may read with no grant:** today its content script sits idle in every http(s) page, even with
   the switch off. Alternative: inject it only after a grant or Super+P. Safer, but new code to verify.
4. **Host mode:** today the host is "open-only" with the switch off. Either keep that until a grant, or connect fully
   and let the link gate every request. The second is faster but trusts the link more.
5. **Who may create a grant:** any program of the same user could imitate the chat, the same limit as today's setting
   file. `by_assistant()` relies on environment variables; a line that clears them must stay blocked by the shell
   guard.
6. **press-guard stays whole:** every press asks, and the address rule after a read holds for the conversation. With
   all reading in the browser, that rule then applies to nearly every web conversation. Accept, or limit it to signed-in
   sites?
7. **Remote models:** up to three questions could stack (the provider may use the browser, the tab permission, send
   after a fill). May the tab question name the provider and replace the first?
8. **What is lost with cog:** a profile separate from the person's sign-ins (the biggest loss), one process group per
   tab, `osyr-file-pick`'s hidden-folder filter, and the vault's per-site certificate window. The browser has its own
   sandbox and site isolation.
9. **Unsigned extension: closed** (in code, 28 December). The build requires signatures for every extension except
   those in the browser's own read-only folder, covered by the release's signature (`MOZ_REQUIRE_SIGNING=1`,
   `--with-unsigned-addon-scopes=app`); the policy no longer turns the check off or installs ours. The recipe's checks
   try the rules headless; still to see in an image. The system's `mozilla/extensions` folders, root's only, are exempt
   too by Mozilla's code (not tested).
10. **A browser inside the image, and how it is updated:** closed by the owner's decisions 3 to 5 (our build, one
    signature, Sundays). The wait for Mozilla's fixes is a known cost of that decision (stage 1.3).
11. **The Diagrams editor:** its main barrier changes from WebKit's bubblewrap to the browser's own sandbox.
12. **Safe Browsing without a key:** may v0.77.0 ship without the lists of dangerous sites, or is a key of our own a
    condition (stage 1.5)?

## 9. Open points

- **Read aloud (Super+R) of a web page as text** in OSYR Browser is not done: today it is the local vision model's slow
  picture reading, or nothing without that model.
- **No memory limit for the browser** since `osyr-web.slice` went: `systemd-oomd` watches nothing now.
- **The browser's certificate dialog** appears once per connection.
- **The certificate bridge:** designed 28 December 2026 (stage 4b); not built.
- **For the owner:** start the Sunday build at 22:00 (stage 1.3); a Google key for Safe Browsing (1.5); 35 days for the
  "old browser" notice (1.4).
- **The container on the build server** without root (1.3).
- **For the recipe:** done: signatures required except in the browser's folder, `--disable-eme`, "reopen windows" as a
  default, the date of Mozilla's signature in its `.json`. PGO/LTO, when measured, counts against the Sunday's hours.
- **To try, not only to read:** our extension from the browser's folder with signatures on; a profile of Mozilla's build
  opened by ours, with its sign-ins; the browser on the image's own libraries (the trial ran in an Ubuntu container).
- **The first ESR change of series** (after 153): it needs a person, and the way back with a newer profile (1.6).
- Whether the browser runs under the Diagrams editor's Landlock domain (stage 4a); ffmpeg after GStreamer goes
  (section 7).
- The stage 0 checks on a real laptop.
- **The licence file in the recipe:** today `package/osyr-browser` adds `MPL-2.0.txt` and `SOURCE.txt` itself; the
  recipe's tarball should carry the licence.
- **libonnxruntime's RUNPATH in the recipe:** it is broken in the package; Buildroot rewrites it and `post-build.sh`
  puts the package's bytes back. Fix it at the source.
- **`publish.sh` must upload the browser's tarball and `.json`** to `OSYR_BROWSER_SITE`
  (`ccmai.org/osyr/releases/browser`); without it nobody else can build the image.
- **MPL source notice:** `SOURCE.txt` names Mozilla's source and our recipe at `recipe_commit`; check that this commit
  is public when the image is published. The help does not name the source yet, though 1.1 says it will.
- **Removal of `/home/.osyr/firefox`** after the new version is kept (1.6): written, not tried on a device.
- **PGO/LTO: not measured** (a whole PGO build has not been run).
- Later, not in this plan: the assistant's optional container space, the history
  for the assistant (decided, not yet scheduled).
