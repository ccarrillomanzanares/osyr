# Firefox as the only browser (plan for v0.77.0)

27 December 2026. Written against `main` at `fb656ee8`. A plan only: nothing in it is built yet, and v0.76.0 is still
the published version. Paths under `usr/` and `etc/` are inside `board/osyr/rootfs-overlay/`; `lib/` means
`usr/lib/osyr/osyr/`, `app/` means `usr/lib/falken/apps/browser/`, `ext/` means `package/falken-browser-ext/`.

**Purpose:** remove cog (and WPE WebKit) and make Firefox the only browser, without losing what the person or the
assistant can do today.

How far to trust it: the statements about today's code come from a planning pass that read the code and the docs; the
main ones were checked again (the three branches, `ext/Config.in`, `the_browser()`, `reopens()`, the start-page
policy, the extension's content script, the diagrams engine). Line numbers are for `fb656ee8`. What says **[not
confirmed]** is inferred or an estimate. No build, image, VM or real machine was used to write this.

The related documents: [BROWSER-PLAN.md](BROWSER-PLAN.md) (the cog browser), [BROWSER-ENGINE-STUDY.md](BROWSER-ENGINE-STUDY.md)
(why Firefox ESR), [OTHER-BROWSER-PHASE-B.md](OTHER-BROWSER-PHASE-B.md) (the assistant in Firefox).

## 0. Summary

- v0.76.0 already makes an installed Firefox "the browser", and can let the assistant drive it behind a switch that is
  off by default. What is missing: Firefox arriving by itself on a new computer, permission for each use, the two things
  only cog does (the Diagrams editor and personal certificates), and then the removal itself.
- The branches `fx-main-a` (routing), `fx-person-open` (a person's address as a new tab) and `press-guard` (every
  press asks) are already in `main` and in v0.76.0: there is nothing to merge. All three were tested with stand-ins
  only, never on a real desktop.
- **Build trap:** `ext/Config.in` depends on `BR2_PACKAGE_WPEWEBKIT` and `BR2_PACKAGE_COG`, and that package also
  builds Firefox's `falken-browser.xpi`. Dropping WPE before splitting the package would silently remove the Firefox
  extension from the image.
- **Today a fresh install with no network would have no browser** without cog: `the_browser()` answers "cog" when
  Firefox is not in place, and every failure path falls back to cog.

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
| `lib/other_browser.py` | Fallback to cog; `browser_desktop()` | No fallback; always workspace 2 |
| `package/drawio` | Only its description | Keep the package |

News (`news_app.py`), Maps (`maps_app.py`), the page reader in `lib/translate.py` and `usr/lib/osyr/osyr-term-open-link`
also open or read through the browser. They keep working through the application but must pass the new permission.

### 1.2 The assistant in Firefox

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

### 1.3 Firefox at run time

- **First open:** the launcher starts the installer through one sudo rule, says it is being downloaded (about 85 MB)
  and opens Firefox when ready. With no network it retries once after 5 s, then says it could not be installed. It is
  not retried by itself unless a person asked before.
- **Daily timer:** does nothing on a computer where nobody asked for Firefox.
- **A failed update check** ("could not be updated (NET_FAILED...)"): the installed version keeps working. v0.76.0
  retries for about 10 minutes and stays quiet for 48 hours or 3 failed days. Not yet seen on a real computer.
- **Window restore:** `reopens()` reads `browser.startup.page = 3` from the profile's `prefs.js`, and no policy sets
  it. `osyr ui restore` starts Firefox at login, but its tabs return only if the person turned that setting on, or
  the last end was not clean. cog brought its tabs back by itself.

## 2. Decisions

### 2.1 The owner's (25 to 27 December 2026)

1. **cog is removed; Firefox is the only browser.** "Open the browser" opens it. In OSYR's own texts it is "the
   browser": they carry no Mozilla marks. The model must still understand a person who says "firefox" as the browser
   (a point for the texts review, section 5). This plan and other developer documents name it.
2. **The assistant works in the person's own Firefox tabs.** It is off until the person asks for something, and it asks
   permission each time it reads or acts in a tab: one yes is reading one tab for the request just made; every press,
   tick or send still asks on its own, as already ships; sending, paying and deleting keep their usual confirmations.
   The risk of the assistant acting where the person's accounts are signed in was already accepted when cog was to be
   the only browser. A separate container space is an optional extra for later, not a condition.
3. **OSYR does not distribute the browser,** as agreed on 20 December 2026
   ([BROWSER-ENGINE-STUDY.md](BROWSER-ENGINE-STUDY.md)): each computer downloads Mozilla's own file from Mozilla,
   checked and updated daily, and OSYR prepares it there. Mozilla's
   [Distribution Policy](https://www.mozilla.org/en-US/foundation/trademarks/distribution-policy/) allows handing out
   unaltered copies only ("you may not add any extensions to Firefox, change default settings"), and Mozilla refused a
   similar request from another distribution in March 2024. A copy inside the image, considered on 27 December, is
   withdrawn. No request goes to Mozilla for now.
   **New in this plan:** the download starts by itself at the first network connection, not at the first open, and is
   retried until it is installed. Until then "open the browser" says plainly that it is coming, or that it needs a
   connection.
4. **Firefox reopens windows and tabs by default;** it can be turned off in Firefox.
5. **Personal certificates are imported once, into OSYR** (the person's own encrypted vault on their device, as today:
   nothing personal ever ships in the image), and **OSYR serves them** to Firefox and to any other application that
   needs them. They are not imported into Firefox. The vault-to-Firefox bridge (PKCS#11 or equivalent) is therefore
   part of this work and must be ready before cog's code is removed. Its design is a security task: **design pending
   (security owner)**.
6. **cog's open and pinned tabs become bookmarks.** Sign-ins are made again. The old data is removed one version
   later.
7. **The four fixes prepared as "v0.76.1"** (cancelled, never published) ship in v0.77.0.

### 2.2 Decided before and still standing

Firefox ESR; the vault is the only password store; no DRM; developer tools off; any extension from Mozilla's store,
with uBlock Origin included; private windows are never seen by the assistant; the assistant may read Firefox's history
(asking first); Super+Left/Right change tab.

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

### Stage 0. Check what already ships, on a real laptop (no code)

- Workspace 2 placement; an address opened in a running Firefox; Super+P; Firefox back after log-out and after
  power-off.
- With the switch on: read, press, a private window in front.
- **Gate:** this covers the untested parts of v0.76.0. Stage 3 is not built into an image before it passes.

### Stage 1. The browser arrives by itself

- A run that starts at the first network connection, without anybody asking, and is retried while the browser is not
  installed (after a lost connection, at each new one and from the timer). The daily timer then works on every computer,
  not only where somebody asked.
- The same signature, hash and version-floor checks as today, and the same account and folder (`/home/.osyr/firefox`).
- "Open the browser" before it is there says one of two things: it is coming, or it needs a connection.
- **Files:** `lib/firefox_update.py` (the first-connection run; `RETRY_PAUSES`), its units, a network trigger and preset,
  `lib/other_browser.py` (`condition`, `words`, `start_install`, `the_browser`), `[other-browser]` in
  `tests/vm-checks.sh`. No new package and nothing added to the image.
- cog stays as the fallback in this stage only; stage 5 removes it, and from then on there is no fallback.
- **Risks:** a computer that has never been online has no browser (nor anything to browse, except what needs one
  locally, such as the Diagrams editor); the installer does not copy the stick's home, so an installed disk downloads
  it again; about 85 MB fetched without being asked, also on a connection that is paid by volume.
- **Real machine:** a fresh install with no network, "open the browser"; then connect, wait, and open it again; a
  connection cut during the download.

### Stage 2. Firefox as the person's browser

- Reopen windows by default through an unlocked policy (`Homepage.StartPage`). `reopens()` must learn that default,
  because a policy default may not appear in `prefs.js` **[not confirmed]**; otherwise `quit_in_order` treats the
  person as someone who does not want windows back.
- Super+Left/Right in Firefox; `PAGE_NOT_READABLE`; Super+P without the switch.
- **Files:** `etc/firefox/policies/policies.json`, `lib/other_browser.py`, the restore code, `etc/sway/config`, the key
  helper, `app/browser_app.py` (small), `lib/passwords/daemon.py`.
- **Real machine:** log-out, restart, power cut, two windows on two workspaces.

### Stage 3. Permission each time, and the assistant moves to Firefox

- Replace the switch with grants (2.3); `in_use()` picks Firefox whenever it is installed;
  `osyr browser engine firefox on|off` answers with an explanation for one version and does nothing.
- **Files:** `app/browser_link.py`, `app/browser_app.py`, `lib/agent/core.py`, `usr/bin/osyr-chat` (`engine_request`),
  `lib/falkencli.py`, `lib/front.py`, `lib/translate.py`, News and Maps, the texts of section 5, the bench.
- **Risks:** too many questions; a slower first action if the host has to reconnect; the 4B model was tuned on today's
  texts.
- **Gates:** the security rulings (section 8), the owner's yes to each text (section 5), a bench run before and after,
  an independent review.

### Stage 4. The two things only cog does (4a and 4b are independent)

**4a. The Diagrams editor.** Firefox with a temporary profile, a proxy to the helper, no session bus.

- **To prove:** Firefox starts under the TCP-only Landlock domain; our extension's host from this second Firefox is
  refused quietly; `firefox_running()` in `onscreen.py` does not take the editor for the person's browser.
- **Real machine:** open, edit and save a diagram with the person's Firefox open and closed.

**4b. Personal certificates: the vault serves Firefox. Design pending (security owner).**

- The import stays as it is (`osyr passwords certificate import`, into the person's vault). What is new is the way
  from the vault to Firefox and to any other application that needs a certificate.
- The starting point is the feasibility note in OTHER-BROWSER-PHASE-B.md section 5 (a PKCS#11 module loaded by
  policy, the private key never leaving the vault; 6 to 10 agent-days with tests against a local TLS server). It is
  not a design: nothing there is decided. It notes that PKCS#11 does not say which site asks, so the vault's window
  could not name it.
- **Files:** to be set by the design; at least a new package, `etc/firefox/policies/policies.json` and
  `lib/passwords/daemon.py`.
- **Gate:** stage 5 does not start until this works.
- **Real machine:** the person's own certificate on a public administration site that asks for it; vault locked;
  Esc at the vault's window.

### Stage 5. Remove cog from the code

- Everything in 1.1, the tests and VM sections of section 6, help, website, docs and code guide.
- Give the link a new lifetime: today an open-only host does not keep it alive.
- **Migration:** open and pinned tabs become a folder in `~/Bookmarks.html`; `history.tsv` stays; the old profile is
  kept for one version (so a fallback to the other system slot still works) and removed in the next.
- **Real machine:** update a computer that has cog tabs and pins open; find them in the bookmarks; fall back to the
  other slot.

### Stage 6. Remove WPE and cog from the image

- **First** split the XPI into its own package with no WPE dependency.
- Then drop the browser lines of `configs/osyr_x86_64_defconfig` (from "Browser: WPE WebKit" to before the draw.io
  lines), the cog and wpebackend-fdo hooks in `external.mk`, `board/osyr/patches/wpebackend-fdo`, and the cog rule in
  `scripts/weekly-build.py`.
- Build from a clean target (Buildroot does not uninstall files). Compare the resolved `.config` and the image's file
  list before and after.
- Add a build check that the image has the XPI and has no `cog` and no `libWPE*`.
- **Real machine:** the whole list of stages 0 to 5 once more on the final image.

## 4. Parallel work

| Can run together | Must wait |
|---|---|
| Stage 1 (updater, units), 4a (diagrams), 4b (bridge), the XPI package split, bench and VM test drafts | Stage 2 after stage 1: both edit `lib/other_browser.py` |
| Docs and code guide per stage | Stages 3 and 5 one after the other: both rewrite `app/browser_app.py`, `app/browser_link.py` and `lib/agent/core.py`. One agent at a time on those three files |
| | 4b against stage 2: both touch `lib/passwords/daemon.py`; merge stage 2 first |

`tests/vm-checks.sh` and `docs/MILESTONE-0.md` collide in every branch: one integrator merges them.

## 5. Texts the model reads

Wording is a proposal. **Each one needs the owner's yes** before it is built.

| # | Place | Change | Owner's yes |
|---|---|---|---|
| T1 | `app/browser_app.py`, description of `open` | Drop from "This works in OSYR's own browser" on. Add: "It opens in the user's browser; the user is asked before a page is read" | needed |
| T2 | `app/browser_app.py` `OTHER_BROWSER` | Remove; "firefox" as a target still opens the browser (the model must understand the word) | needed |
| T3 | `app/browser_app.py` `NOT_ON_OSYR` | "That browser is not on OSYR, and nothing was searched. OSYR has one browser, and this tool opens it. If the user says Firefox, they mean it." | needed |
| T4 | `app/browser_app.py`, "opened in OSYR's own browser" | Remove | needed |
| T5 | `app/browser_app.py`, cog's stay hint and "no browser engine (cog)" | Remove | needed |
| T6 | `app/browser_app.py`, the `engine` capability | Remove with the switch | needed |
| T7 | `usr/bin/osyr-chat`, the "browser engine firefox on" line | Remove | needed |
| T8 | `lib/falkencli.py` `ENGINE_*` | Remove; the new permission question is OSYR's own text | needed |
| T9 | `lib/agent/core.py` `OPENED_NOT_FIREFOX` | Remove, with `firefox_notice` | needed |
| T10 | `lib/shellguard.py`, Firefox in the shell | "The browser is not in the shell's path. Open it with the browser tool (firefox means the same browser). Do not install it." | needed |
| T11 | `lib/shellguard.py`, the tab bar and file chooser refusals; the focus one | Remove the first two; the third: "This moves the focus or a window of the browser" | needed |
| T12 | `app.py`, the list of applications | "Other browser" and the built-in "Browser" become one entry, "Browser"; "firefox" stays a name the model resolves to it | needed |
| T13 | `lib/front.py`, the refusal to read | "The user did not allow reading this tab" | needed |
| T14 | `lib/other_browser.py` `words`, `VAULT_REMINDER` | "the browser"; "it is coming" and "it needs a connection"; remove the reminder | needed |
| T15 | `apps/diagrams/diagrams_editor.py`, engine missing | "the browser that shows the editor is not installed yet" | needed |
| T16 | New: permission refused | "The user did not allow this. Do not ask again for this request; tell them it was not done." | needed |
| T17 | New: `PAGE_NOT_READABLE` | Text in OTHER-BROWSER-PHASE-B.md 3.1 | needed |
| T18 | `usr/share/osyr/help.md`, the browser sections | One browser section and a new certificate section; the model reads it through `osyr doc` | needed |

**For the texts review:** OSYR's own texts say "the browser" and carry no Mozilla marks, while "firefox" from a person
must keep meaning the browser; the texts above that quote the word to the model are there for that only. v0.76.0's texts
already say "Firefox" in places (help, notices, application names, the changelog) and must be reviewed.

Before stage 3 a final search for "Firefox", "cog", "built-in browser" and "Other browser" is owed: not every hint in
`lib/passwords/cli.py` and `lib/drive.py` was checked.

## 6. Tests, bench and docs affected

- **Delete or cut down:** `browser_strip_cases`, `browser_icon_cases`, `tabbar_headless`, `cog_basics_engine`,
  `clientcert_engine` (keep its TLS test server for the bridge), `clientcert_cases` (keep the vault import part),
  `tests/data/cog_*`.
- **Port:** `browser_cases` and `browser_sealed_cases` to the fake Firefox already in `otherbrowser_engine_cases`.
- **Adapt:** `otherbrowser_*`, `front`, `stay`, `memorder`, `slowpc`, `app_desktop`, `appnames`, `shellguard`,
  `restore`, `agent`, `consent_slash`, `diagrams`, `weekly`.
- **VM sections to remove:** `[falken-browser]`, `[browser-popup]`, `[browser-title]`, `[browser-tabs]`,
  `[browser-bar]`, `[browser-clientcert]` (replaced by one for the bridge). `[browser]` is rewritten.
  `[other-browser-b]` becomes the main one; today it runs only with `OTHER_BROWSER_NET=1`, so it still needs the
  download. New cases: first connection, retry, and the two answers before it is installed.
- **Bench:** `browser-other-open`, `-address`, `-installed`, `-turn-on` and `app-desktop-browser-own`/`-other` change
  meaning. All `browser-*` and `front-this-page` families need a permission answer in `bench/driver.py`. New families:
  permission refused, permission given, unreadable page (in the seven languages).
- **Website and docs:** `web/about.html`, `web/help.html`, the changelog; README; ARCHITECTURE; SECURITY 1b, 13b and
  17; BROWSER-PLAN (mark as history); OTHER-BROWSER-PHASE-B; WEEKLY-BUILD.
- **Code guide, 7 languages:** falken-apps, the-box, everyday-tools, desktop, diagnostics, build-and-image,
  tests-and-bench, assistant, guards, when-you-ask.

## 7. Image size and build

All sizes come from the docs or are estimates; no image was opened **[not confirmed]**.

- WebKit's library alone is 114 MB. WOFF2, AVIF and JPEG XL add about 7.5 MB. cog, libwpe, wpebackend-fdo, the
  GStreamer plugins, libsoup, glib-networking and bubblewrap probably go too: 130 to 170 MB less, unpacked.
- GTK 3 (about 28 MB) stays for the browser, and draw.io (about 51 MB) stays.
- The raw image stays 7168 MB (fixed size); the download shrinks. The browser is not in the image: each computer
  fetches about 85 MB from Mozilla at its first connection.
- Build: the slowest package goes (wpewebkit takes hours), and with it the WebKit security tracking and the cog
  patches.
- Before dropping GStreamer: check that mpv keeps ffmpeg (the defconfig does not name it) and that Firefox gets its
  H.264 decoder.

## 8. Security rulings pending

For the security owner. None is answered; where the planning pass had a proposal it is written as such.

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
   all reading in Firefox, that rule then applies to nearly every web conversation. Accept, or limit it to signed-in
   sites?
7. **Remote models:** up to three questions could stack (the provider may use the browser, the tab permission, send
   after a fill). May the tab question name the provider and replace the first?
8. **What is lost with cog:** a profile separate from the person's sign-ins (the biggest loss), one process group per
   tab, `osyr-file-pick`'s hidden-folder filter, and the vault's per-site certificate window. Firefox has its own
   sandbox and site isolation.
9. **Unsigned extension:** `xpinstall.signatures.required` is locked off. Accepted "for now" on 21 December; is it
   still acceptable for the only browser?
10. **Withdrawn:** it was about a copy of the browser inside the image, and there is none.
11. **The Diagrams editor:** its main barrier changes from WebKit's bubblewrap to Firefox's sandbox.

## 9. Open points

- **The certificate bridge:** design pending (security owner), stage 4b.
- **Mozilla's name:** closed by decision 3 (nothing distributed, no marks in OSYR's texts, no request for now). Still
  to do: v0.76.0's texts already say "Firefox" in places and must be reviewed.
- The download at first connection on a connection paid by volume: nothing is decided about waiting or asking (stage 1).
- Whether a policy default shows in `prefs.js` (stage 2); whether Firefox runs under the Diagrams editor's Landlock
  domain (stage 4a); ffmpeg after GStreamer goes (section 7).
- The stage 0 checks on a real laptop.
- Later, not in this plan: Mozilla's signature on the extension, the assistant's optional container space, the history
  for the assistant (decided, not yet scheduled).
