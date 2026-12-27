# OSYR Browser

OSYR's browser, built by us from the source of Mozilla's Firefox ESR, under our own name. Not a Buildroot package
yet: this folder is the recipe, and putting the result into the image is a separate step.

It is based on Mozilla Firefox ESR source code. It is not associated with or endorsed by Mozilla, and it carries no
Mozilla name or logo as its own (what is left of them is listed below).

## Run

    DOCKER="sudo docker" browser-build/build.sh latest /path/to/workdir     # or a version: 153.9.0esr

Needs: Docker, about 25 GB free, 40 GB of memory and 14 processors (`JOBS`, `MEMORY` change that), and the Internet.
Nothing is installed on the host and nothing is published. `PGO=1` builds with profile-guided and link-time
optimisation (see "Times"). `KEEP_OBJ=1` reuses the previous object folder and source tree: only for working on the
recipe.

In the work folder: `out/osyr-browser-<version>-<n>.tar.xz`, its `.sha512`, a `.json` manifest (version, SHA-512 of
Mozilla's source, date of Mozilla's signature, recipe commit, build date, build id) and `.checks/` (the report,
screenshots and the list of texts that name Firefox or Mozilla). If a required check fails, nothing is released: the
package stays in `.checks/` with `.failed` added. `dl/` keeps the downloads, `cache/` the compilers and translations
(delete it any time), `src/` and `obj/` the last build (about 8 GB).

**Docker and sudo.** On this server Docker needs sudo, and the weekly build never uses sudo. The script only uses
`build` and `run` with ordinary options (`--init --name --cpus --memory -v -e`), no privileges, so rootless Podman
(`DOCKER=podman`) is expected to run it unchanged: the base image has its full name and the results are handed to the
work folder's owner as seen from inside. **Not tested** (Podman is not installed here). It would need `uidmap`
(subordinate ids), `catatonit` for `--init`, and the `cpu` cgroup controller delegated to the user for `--cpus`.

## What it downloads

| From | What | How it is checked |
|---|---|---|
| product-details.mozilla.org | the current ESR version (`latest`) | HTTPS |
| ftp.mozilla.org/pub/firefox/releases | source tarball, `SHA512SUMS`, `.asc`, `KEY` | OpenPGP signature by the pinned key, then SHA-512 |
| github.com/mozilla-l10n/firefox-l10n | translations | the commit id written in the signed source |
| Mozilla's build servers (`mach bootstrap`) | clang, Node, sysroot... | `mach` checks them against the source's own list |
| static.rust-lang.org (`rustup`) | the Rust version the source's own build tasks name (1.94.1 for ESR 153) | rustup's checksums |
| Ubuntu 24.04 | the container's base packages | apt |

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
- `patches/` (each says why at its top): vendor, profile folder, User-Agent token, no health report and no Normandy;
  the About dialog; no Mozilla bookmarks; the `--version` line.
- `debrand.py`, on the source and translations before the build: the images of `artwork.txt` become OSYR's mark;
  "Firefox" in translated texts becomes "OSYR Browser"; "Firefox View", "Firefox Suggest"... lose the brand.
- `mozconfig`: no updater, no crash reporter, no telemetry reporting, no DRM (`--disable-eme`), extension signatures
  required except inside the browser's own folder, WASM and process sandboxes on (defaults), no API keys.

**No API keys** means: no Google Safe Browsing (no warnings for known phishing and malware sites, no download
reputation: a real loss of protection), and no network location (web sites asking for the position get nothing
unless the system gives one). Mozilla's tracking protection lists still update.

## For the image

- Unpack as `/usr/lib/osyr-browser/`; the program is `osyr-browser`. Window class / Wayland app id: `osyr-browser`.
- System policies: `/etc/osyr-browser/policies/policies.json` (from `Name=OSYR-Browser` in application.ini, in lower
  case; it replaces `distribution/policies.json`). `/etc/firefox` is **not** read. System preferences:
  `/etc/osyr-browser/defaults/pref/`.
- Profile: `~/.osyr-browser/`. A profile of Mozilla's build does not move by itself: pass `--profile <folder>` or move
  it.
- Native messaging manifests: `~/.mozilla/native-messaging-hosts/` and the system folder reported in the checks.
  Both paths are fixed in Mozilla's code and do not follow our name.
- Our own extension: `/usr/lib/osyr-browser/browser/extensions/<id>.xpi` (unsigned is fine there, and only there).
  An unsigned extension installed by a policy goes into the profile and is **refused**, so the current
  `force_installed` entry for it in the image's policies must go.
- Updates come with the OSYR image (built by the weekly build, signed with the release): the browser's updater is off.

## Checks

`check/check.py` runs on the packaged result inside the container, headless: version line; no file names with
fox or mozilla; User-Agent received by a local web server; screenshots of fresh profiles; what the browser says about
itself (preferences, folders, languages); policies from both places; extension signature rules and a native messaging
round trip; no file of Mozilla's branding folders anywhere in the package; no "Firefox"/"Mozilla" in our brand files.

`check/profile_compat.py`, by hand: a profile made with Mozilla's own build (bookmark, history, cookie, password,
tabs, a signed extension, and an unsigned one installed by policy) is opened with ours. Run it in the build container:

    sudo docker run --rm --init --name osyr-browser-build -v WORKDIR:/work -v $PWD/browser-build:/recipe:ro \
      osyr-browser-build python3 -I -B /recipe/check/profile_compat.py /work/<Mozilla's firefox folder> \
      /work/out/<package> /work/compat

Result on 153.9.0esr (27 December 2026): everything is kept and it opens with no "older version" refusal (only the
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

On this server (`--cpus 14 --memory 40g`), clean, 27 December 2026:

| Step | Time |
|---|---|
| download, verify, unpack, translations, patches | 1.5 min |
| `mach bootstrap` with the cache filled | 0.5 min (3.5 min the first time) |
| build | 27 min |
| package with the seven languages | 4.5 min |
| checks | about 13 min |
| **whole run** | **about 47 min** |

**PGO+LTO (`PGO=1`), as Mozilla ships: not finished, so not the default.** It runs headless in the container (with
`xvfb`): instrumented build 35 min, profile run about 4 min, optimised build up to the last link 25 min (65 min of
`mach build`). The link of `libxul.so` then failed because Rust 1.101 (LLVM 23) had been installed and the release's
clang is LLVM 21. The recipe now installs the Rust Mozilla builds with, which removes that cause; **a whole PGO build
has not been run since**. Expected: about 1 h 25 min for the run without the checks, under the 2 hour limit; the next
step is to run it once on a weekday, compare speed, and decide the default.
