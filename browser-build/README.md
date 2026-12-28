# OSYR Browser

OSYR's browser, built by us from the source of Mozilla's Firefox ESR, under our own name. Not a Buildroot package
yet: this folder is the recipe, and putting the result into the image is a separate step.

It is based on Mozilla Firefox ESR source code. It is not associated with or endorsed by Mozilla, and it carries no
Mozilla name or logo as its own (what is left of them is listed below).

## Run

    DOCKER="sudo docker" browser-build/build.sh latest /path/to/workdir     # or a version: 153.9.0esr

Needs: Docker, about 25 GB free, 40 GB of memory and 14 processors (`JOBS`, `MEMORY` change that), and the Internet.
Nothing is installed on the host and nothing is published. `PGO=1` builds with profile-guided and link-time
optimisation (see "Times").

A run without `KEEP_OBJ` is **clean**: it unpacks the source again, empties the object folder and downloads the
compilers again. `KEEP_OBJ=1` reuses all three, only for working on the recipe; the source is reused only if its
`.prepared` mark (recipe commit, a hash of the recipe's source files, Mozilla's SHA-512) matches, otherwise it is
prepared again and the objects are thrown away.

In the work folder: `out/osyr-browser-<version>-<n>.tar.xz`, its `.sha512`, a `.json` manifest (version, SHA-512 of
Mozilla's source, date of Mozilla's signature, recipe commit, build date, build id, `incremental`, Rust and clang
versions) and `.checks/` (the report, screenshots and the list of texts that name Firefox or Mozilla). `KEEP_OBJ` and
`UPDATE_LOCK` results go to `out-dev/` instead: **only `out/` holds releases**. If a required check fails, nothing is
released: the package stays in `.checks/` with `.failed` added. `dl/` keeps the downloads, `cache/` the compilers and
translations, `src/` and `obj/` the last build (about 8 GB).

**Docker and sudo.** On this server Docker needs sudo, and the weekly build never uses sudo. The container runs with
`no-new-privileges` and without capabilities except CHOWN, DAC_OVERRIDE, FOWNER, SETUID and SETGID (writing into the
caller's folders, apt), and sees only `cache/`, `dl/`, `src/`, `obj/`, `logs/`, an empty result folder and the recipe
(read only), not the earlier releases. Rootless Podman (`DOCKER=podman`) is expected to run it unchanged: **not
tested** (Podman is not installed here). It would need `uidmap` (subordinate ids), `catatonit` for `--init`, and the
`cpu` cgroup controller delegated to the user for `--cpus`.

## What it downloads

| From | What | How it is checked |
|---|---|---|
| product-details.mozilla.org | the current ESR version (`latest`) | HTTPS only |
| ftp.mozilla.org/pub/firefox/releases | source tarball, `SHA512SUMS`, `.asc`, `KEY` | OpenPGP signature by the pinned key, then SHA-512 |
| github.com/mozilla-l10n/firefox-l10n | translations | the commit id written in the signed source |
| Mozilla's Taskcluster (`mach bootstrap`) | clang, Node, sysroot... | **`toolchains.lock`** (SHA-256 of each archive) |
| static.rust-lang.org (`rustup`) | the Rust version the source's own build tasks name (1.94.1 for ESR 153) | rustup's checksums, then **`toolchains.lock`** (SHA-256 of each file) |
| Docker Hub | the Ubuntu 24.04 base image | pinned by digest in the `Dockerfile` |
| Ubuntu | the container's apt packages | apt's signatures; versions are not pinned |

**What the signed source does not cover: the compilers.** The source says which toolchain tasks it wants, but the
SHA-256 `mach` compares each download with comes from Taskcluster's "chain of trust" record of that task, fetched
over HTTPS from Mozilla's servers, not from the signed source. So the recipe keeps its own record,
`toolchains.lock`, per ESR version, and stops when a download differs, or has no entry. It was first written from
what was downloaded on 27 December 2026: it protects against a later change, not against a bad first download.

**A new ESR** (also a point release) needs an entry: `UPDATE_LOCK=1 browser-build/build.sh <version> <workdir>`
writes it into `toolchains.lock` after a build that passes (that package goes to `out-dev/`). Look at the difference,
commit it, and build again. The same if Mozilla rebuilds a toolchain or removes an old one (Taskcluster keeps them for
about a year).

### The key

`keys/mozilla-release-key.asc` is a copy of the file OSYR's updater of the other browser already ships
(`board/osyr/rootfs-overlay/usr/share/osyr/firefox/mozilla-release-key.asc`), itself the `KEY` file of
<https://archive.mozilla.org/pub/firefox/releases/153.9.0esr/KEY>, downloaded on 20 December 2026. "Mozilla Software
Releases <release@mozilla.com>", primary key fingerprint

    14F2 6682 D091 6CDD 81E3  7B6D 61B7 B526 D98F 0353

pinned in `inside.sh` (the same as `PINNED` in `osyr/firefox_update.py`). The release's own `KEY` is imported on top
only to learn new signing subkeys: a signature counts only if the pinned primary key certifies the key that made it.
A new primary key stops the build.

## A new Mozilla release

`build.sh latest` picks up the current ESR; the translations' revisions come from inside its source. A point release
should need nothing. A new major ESR (about once a year) can need work, and the recipe stops rather than guess:

- a patch in `patches/` that no longer applies, or a file of `artwork.txt` that is gone: the build stops;
- new artwork with a fox or a logo under a new name is **not** detected: look at the new images by eye;
- new promotions, new feature names with "Firefox" in them: read `marks.txt` and the screenshots;
- run `check/profile_compat.py` (below).

## What is changed

- `branding/osyr/`: the name "OSYR Browser", vendor "OSYR", and artwork drawn by `gen_branding.py` from OSYR's mark
  (the green hexagon with a dot). Its default preferences (`pref/firefox-branding.js`, the name is fixed by the code):
  the computer's language, previous tabs reopened, no first-run pages, no promotion of Mozilla's services, help links
  to OSYR's help, no data reporting or studies, no over-the-air updates of the new-tab page. Policies and the person
  can change them.
- `patches/` (each says why at its top): 0001 vendor, profile folder, User-Agent token, no health report and no
  Normandy; 0002 the About dialog; 0003 no Mozilla bookmarks; 0004 the `--version` line; 0005 about:license and
  about:rights; 0006 the two offline help pages of the certificate error pages, which named Firefox.
- `debrand.py`, on the source and translations before the build: the images of `artwork.txt` become OSYR's mark;
  "Firefox" in translated texts becomes "OSYR Browser"; "Firefox View", "Firefox Suggest"... lose the brand. It stops if a feature name or one of the files it expects is
  not found in any of the seven languages, or if "Firefox" is left in a message it should have changed.
- The packaging step: removes `gmp-clearkey/`, the updater's and telemetry sender's files, and adds
  `distribution/policies.json` with `DisableDeveloperTools`; `media.eme.enabled` is locked off.
- `mozconfig`: no updater, no crash reporter, no telemetry reporting, no DRM (`--disable-eme`), extension signatures
  required except inside the browser's own folder, WASM and process sandboxes on (defaults), no API keys.

**No API keys** means: no Google Safe Browsing (no warnings for known phishing and malware sites, no download
reputation: a real loss of protection), and no network location (web sites asking for the position get nothing
unless the system gives one). Mozilla's tracking protection lists still update.

## For the image

- Unpack as `/usr/lib/osyr-browser/`; the program is `osyr-browser`. Window class / Wayland app id: `osyr-browser`.
- System policies: `/etc/osyr-browser/policies/policies.json` (from `Name=OSYR-Browser` in application.ini, in lower
  case). It **replaces** the package's `distribution/policies.json`, so the image's file must itself say
  `"DisableDeveloperTools": true`. `/etc/firefox` is **not** read. System preferences:
  `/etc/osyr-browser/defaults/pref/`.
- Profile: `~/.osyr-browser/`. A profile of Mozilla's build does not move by itself: pass `--profile <folder>` or move
  it.
- Native messaging manifests: `~/.mozilla/native-messaging-hosts/` and the system folder reported in the checks.
  Both paths are fixed in Mozilla's code and do not follow our name.
- Our own extension: `/usr/lib/osyr-browser/browser/extensions/<id>.xpi` (unsigned is fine there, and only there).
  An unsigned extension installed by a policy goes into the profile and is **refused**, so the current
  `force_installed` entry for it in the image's policies must go.
- By Mozilla's code (not tested), extensions in `/usr/lib/mozilla/extensions/` and `/usr/share/mozilla/extensions/`
  need no signature on Linux either: only root can write there.
- Updates come with the OSYR image (built by the weekly build, signed with the release): the browser's updater is off.

## Checks

`check/check.py` runs on the packaged result inside the container, headless: version line; no file names with
fox or mozilla; User-Agent received by a local web server; screenshots of fresh profiles (size, not blank); what the
browser says about itself (build constants, preferences, folders, languages); developer tools blocked; policies from
both places; extension signature rules (each refusal over two starts that must answer) and a native messaging round
trip; no file of Mozilla's branding folders; no "Firefox" in translated texts or in `.html`/`.xhtml` pages outside
`KEEP` of `debrand.py`, the disclaimer and the licences; no "Firefox"/"Mozilla" in our brand files. The sandbox lines
say what was compiled in; that the sandboxes run is not tested.

`check/profile_compat.py`, by hand: a profile made with Mozilla's own build (bookmark, history, cookie, password,
tabs, a signed extension, and an unsigned one installed by policy) is opened with ours. Run it in the build container:

    sudo docker run --rm --init --name osyr-browser-build -v FOLDER:/work/compat -v $PWD/browser-build:/recipe:ro \
      osyr-browser-build python3 -I -B /recipe/check/profile_compat.py /work/compat/<Mozilla's firefox folder> \
      /work/compat/<package> /work/compat/report

Result on 153.9.0esr (28 December 2026): everything is kept and it opens with no "older version" refusal (only the
major version is compared; the other build id just rebuilds the caches). **One thing for the image to do:** the
unsigned extension that the old policy installed **inside the profile** keeps working at first, hides the copy in
`browser/extensions/`, and is disabled at the browser's daily signature check, leaving no extension at all. Delete
`<profile>/extensions/<id>.xpi` when moving a profile to this browser; then the copy in the folder is used.

## Languages

en-US plus es-ES, fr, ca, de, it and pt-PT, inside the package (`mach package-multi-locale` with firefox-l10n), so
the computer's language is used and there are no language packs to sign. Mozilla's released language packs are not
used: they carry Firefox's name. Our own About sentence is in English in every language.

## Marks that remain

Measured on 153.9.0esr (`marks.txt` of each build lists every line). No file of Mozilla's branding folders is in the
package, and no brand name of ours is Firefox or Mozilla. What a person can still see or meet:

**Said on purpose:** "based on Mozilla Firefox ESR source code, not associated with or endorsed by Mozilla" (About,
about:license); the licences and about:credits (Mozilla's names and links).

**Texts** (all languages): "Firefox" in three places that mean Mozilla's product: importing data from Firefox, "get
Firefox for Android/iOS" (sync, which is off), USB debugging of Firefox on a phone. "Mozilla" in: certificate texts
("the Mozilla CA store"), add-on and extension blocking messages ("violates Mozilla's policies"), "official extension
created by Mozilla", the OpenH264 plugin's description, "suggestions from Mozilla" (off), "other protection tools
from Mozilla", two thank-you lines of onboarding (off), "Mozilla content" among process types, about:support's
"Mozilla location service key", "The Book of Mozilla" (about:mozilla), names of bookmark strings no longer used.
Product names kept as they are: Mozilla Thunderbird, Fakespot by Mozilla.

**Labels and names:** "Extended Support Release" in About; the font `TwemojiMozilla.ttf` (Twemoji Mozilla, the emoji
font); `Mozilla/5.0 ... Firefox/153.0` in the User-Agent (wanted); strings inside `libxul.so` and libraries named
`libmoz*`; built-in extensions with `@mozilla.org` ids (new tab, web compatibility...); the application id is
Firefox's (extensions and addons.mozilla.org depend on it); `/usr/lib/mozilla` and `~/.mozilla` for native messaging.

**Services and links that stay Mozilla's:** addons.mozilla.org (extension search and updates, its pages say
Firefox), Remote Settings (certificate and add-on block lists, tracking protection lists), some "learn more" links to
support.mozilla.org, about:studies and about:telemetry (empty). The default search engines carry the partner codes of
Mozilla's search configuration: **searches may be counted as Firefox's** (to decide: our own search policy).

**Artwork:** the 91 files of `artwork.txt` are replaced. Other Mozilla drawings without a fox or a logo stay (for
example the page illustration of about:license). Images with other names that showed a fox would not be detected.
The new-tab page and pages that only appear after sign-in or long use were not looked at (headless, the new-tab page
is blank with Mozilla's own build too).

**Source:** the MPL asks that the changed source be available to whoever gets the program: this folder plus Mozilla's
tarball is that source. It must be published with the first image that carries the browser (to check).

## Times

On this server (`--cpus 14 --memory 40g`), a clean run of commit `0a9c7a10` on 28 December 2026:

| Step | Time |
|---|---|
| verify (source already downloaded), unpack, translations, patches | 1 min 45 s |
| `mach bootstrap`, compilers downloaded again, Rust, lock check | 3 min 18 s |
| build | 30 min |
| package with the seven languages | 4 min 36 s |
| OSYR package | 30 s |
| checks | 5 min 20 s |
| **whole run** | **45 min 40 s** |

**PGO+LTO (`PGO=1`), as Mozilla ships: not finished, so not the default.** It runs headless in the container (with
`xvfb`): instrumented build 35 min, profile run about 4 min, optimised build up to the last link 25 min (65 min of
`mach build`). The link of `libxul.so` then failed because Rust 1.101 (LLVM 23) had been installed and the release's
clang is LLVM 21. The recipe now installs the Rust Mozilla builds with, which removes that cause; **a whole PGO build
has not been run since**. Expected: about 1 h 25 min for the run without the checks, under the 2 hour limit; the next
step is to run it once on a weekday, compare speed, and decide the default.
