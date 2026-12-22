# OSYR code guide — specification for writers and translators

The code guide is a static website that helps a person **understand the code of OSYR**: what each piece does, why it
exists, and which files to open. It is served at `https://ccmai.org/osyr/code/` and lives in this folder:

| Path | What it is |
| --- | --- |
| `codeguide/content/<lang>/<id>.md` | one chapter in one language (English, `en`, is the source of truth) |
| `codeguide/site/page.html` | the page template |
| `codeguide/site/guide.css`, `guide.js` | the look (that of `web/`, in four colour themes) and the only script (search, language and theme memory, map captions) |
| `codeguide/site/strings.json` | the interface words in the seven languages |
| `scripts/codeguide-build.py` | the builder and validator (Python standard library only, no network) |
| `tests/codeguide_cases.py` | its tests (`python3 tests/codeguide_cases.py`) |

Build and check:

```sh
python3 scripts/codeguide-build.py --check            # validate only, write nothing; exit 1 on any error
python3 scripts/codeguide-build.py                    # validate, then write the site to build/codeguide/
python3 scripts/codeguide-build.py --check --stats    # words per chapter and language
python3 scripts/codeguide-build.py --check --coverage # code files that no chapter lists in its files
python3 scripts/codeguide-build.py --check --strict   # warnings count as errors (use before publishing)
```

Open `build/codeguide/index.html` in a browser (it works from `file://`). The output folder is emptied at every build,
but only if it holds the builder's marker file; any other non-empty folder is refused.

## 1. The chapters

Every chapter already exists in English as a **stub** (`status: stub` in its front matter). The stub's front matter
is the authoritative plan: `id`, `title`, `short`, `summary`, `order`, `kind`, `files` (the scope), `commands` and,
for journeys, `pieces`. A writer replaces the stub's body, removes `status: stub`, adjusts the front matter if the
code says otherwise (then tells the coordinator), and sets `commit`.

Three chapters are written and are the **exemplars**: `start-here` (overview), `people-and-homes` (piece) and
`when-you-log-in` (journey). Read all three before writing. `commands` is generated; `glossary` is started.

**Scope rule.** A chapter explains the files in its `files` list. It may *mention* another piece's file in one
sentence, with a cross-link to that piece, but never explains it. When two chapters touch the same subject, the one
that lists the file owns the explanation. `build-and-image` lists `package/` as a whole: it explains how a package is
made and built, not what each program is for; each specific package (`package/greetd/`, `package/osyr-call-rtc/`...)
is explained by the chapter that lists it.

### 1.1 Overview

| id | Question it answers | Length |
| --- | --- | --- |
| `start-here` | What is OSYR made of, how do the pieces stack, where are they, how do I read this guide? (written) | 900-1,300 words |

### 1.2 Pieces (kind: piece)

Each answers "why does this exist, how does it work, and where is it?". Expected length 1,200-2,500 words unless
said otherwise.

| order | id | The question | Covers | Does not cover (goes to) |
| --- | --- | --- | --- | --- |
| 10 | `build-and-image` | How does this repository become `osyr.img`? | Makefile, Buildroot, the defconfig, `external.mk`, `package/` as a mechanism, `board/osyr/` scripts (post-build checks, genimage layout, users.txt, permissions.txt, kernel fragment), models downloaded at build | GRUB and boot (`boot-and-slots`); publishing and signing (`updates`) |
| 20 | `boot-and-slots` | What runs from the power button to the login, and how are two system slots chosen? | grub.cfg and grubenv, slots A/B (`slots.py`), growroot on the stick, the private state on `/home` (`privstate.py`), zram, early units | the update that fills a slot and the trial start (`updates`); the login (`login-and-session`) |
| 30 | `install-and-first-start` | How does OSYR get onto a disk, and what does the first start ask? | `osyr-install` (partitions, LUKS2 `/home`, the first person), `diskcrypt.py`, the factory password, `osyr-firstboot`, the shell files in `skel/` | the per-person home encryption (`people-and-homes`) |
| 40 | `login-and-session` | How does a person get from the login screen to a desktop, and how is the screen locked? | `osyr-getty`, greetd, `osyr-greeter`/`login.py`, the PAM stacks, faillock, `osyr-session`, `osyr-console`, the lock screen and sleep lock | what the home key does (`people-and-homes`); sway itself (`desktop`) |
| 50 | `people-and-homes` | How do several people share one computer safely? (written) | | |
| 60 | `osyr-cli` | How does the one `osyr` command work for both the person and the assistant? | `cli.py` dispatch and `register`, the result shape (`result.py`), errors and hints, help for the model, `osyr doc`, `osyr version`, the yes/no reader | each space's own work (its chapter); how traces are collected (`diagnostics`) |
| 70 | `assistant` | What happens inside the assistant during one turn? | `osyr-chat`, `agent/` (core, rules, apps, ui), providers (`ai.py`, `claude.py`, `llamaclient.py`), memory and digest, `/pair`, look, usage, warm-up; the tool list; application tools (as tools: `agent/apps.py`) | what the guards decide (`guards`); the model server (`model-server`); what an application does inside (`falken-apps`) |
| 80 | `model-server` | Where does the local model run and why is it behind a guard? | `osyr-llama`, `osyr-llama-guard`, the units and sockets, vision and embedding servers, `llama.conf`, `osyr ai local`, `gpu`, `advise` | how the chat uses it (`assistant`) |
| 90 | `guards` | Who decides what the assistant may run, and when are you asked? | `shellguard.py`, `zones.py`, `shell.py` (saved permissions), `edits.py` and `files undo`, `osyr sys sudo`, `no-editor` | the hardening of the system itself (`security-hardening`) |
| 100 | `desktop` | What is the desktop made of, and how is it themed and made accessible? | sway config, the bar, themes and accent, notifications, clipboard history, displays, idle, screen recording, a11y, fonts, the wayland helper packages | the lock screen (`login-and-session`); Falken views (`falken-apps`) |
| 110 | `falken-apps` | How does an application like Notes plug into OSYR? | `usr/lib/falken/` (host, view, MCP client, the apps), `falkencli.py`, capabilities, who is asked, views, undo, `falken-sync.sh`, draw.io, the browser extension | the chat's tool modes in depth (`assistant`) |
| 120 | `the-box` | Why no package manager, and how do extra programs run? | `box.py` (podman, hidden folders, remake), `app.py`, `drive.py` (`app type`/`key`) | |
| 130 | `voice` | How does OSYR hear and speak? | push to talk, dictation, conversation (`talk.py`), whisper.cpp, Piper/sherpa-onnx, echo cancelling, mic level, `osyr audio` | |
| 135 | `voice-anywhere` | How does the assistant hear, look and answer from any window? | `front.py` (the window in front, the `front` tool), `ask.py` and `osyr-ask` (the floating prompt, Super+A), away turns (`FALKEN_STAY`), questions asked where the person is | the voice itself (`voice`); the chat's turn (`assistant`) |
| 140 | `calls` | How do SIP and private calls work, from keys to sound? | `osyr/call/`, the call daemon, the page in `usr/share/osyr/call/`, `call-server.py`, TURN, the SFU (`sfu/`, Go), `osyr-call-rtc`/`capture`/`view` | the server's deployment on ccmai.org (mention only) |
| 150 | `sync-and-sharing` | How do a person's devices stay in step, and how are files sent to a phone? | `osyr/sync/`, `sync-server.py`, `share.py`, `lan.py`, `osyr-share-port`, `filekey.py` | |
| 160 | `everyday-tools` | What do the rest of the `osyr` commands do? (2,000-3,500 words; one section per family) | files and docsearch, backup, password vault, archives, PDF forms, net, bt, disks, print, scan, camera, meetings, routines, schedule (and the crontab wrapper), reminders, brief, translate | |
| 170 | `updates` | How does a new version arrive, and how is a bad one undone? | `update.py` (code by signed tags), `live.py`, `image.py` (manifest, file-by-file, trial, keep, rollback, the account merge), publish/sign/manifest scripts, update units, `osyr-boot-ok` | GRUB itself (`boot-and-slots`) |
| 180 | `security-hardening` | What protects the system itself, and how does `osyr security status` check it? | `secchecks.py`, `secstatus.py`, firewall, sysctl, sudoers, setuid list, uaccess, `ownfolders.py`, `seat.py`, `osyr-settings-root` | the assistant's guards (`guards`); home encryption (`people-and-homes`) |
| 190 | `diagnostics` | How does OSYR help when something goes wrong? | traces (`trace.py`), `osyr sys` (status, selftest, thermal, power, time, diagnose, fix), `osyr-hwtest`, `osyr-diag` and its receiver | |
| 200 | `tests-and-bench` | How is OSYR checked before and after a release? | `tests/` (native suites, doubles, `vm-checks.sh`, `run.py`), `bench/` (families, wordings, verifier, runs), `sandbox/`, the private-names check, this guide's builder | training itself (mention `docs/TRAINING-PLAN.md`) |

### 1.3 Journeys (kind: journey, "What happens when…")

Each follows one event across pieces, as **numbered steps**; every step names the program (in bold) and links its
file. 600-1,300 words. The `pieces` list drives the highlighted map at the top of the page.

| order | id | The event |
| --- | --- | --- |
| 300 | `when-you-press-power` | from the firmware to the login screen (USB stick and installed disk) |
| 310 | `when-you-log-in` | you type your password on the login screen (written) |
| 320 | `when-you-ask` | you ask the assistant to do something that changes the system |
| 330 | `when-you-speak` | you hold Super+Space and speak, until the spoken answer |
| 340 | `when-an-update-arrives` | the daily check finds a new image; apply, trial start, keep |
| 350 | `when-power-fails-during-update` | the power goes at each stage of an update; what the next start does |
| 360 | `when-a-person-is-added` | an administrator runs `osyr people add` until the new person's first login |
| 370 | `when-you-forget-your-password` | "Forgot your password?", the phrase, and the administrator's reset |
| 380 | `when-you-call` | "call Ana" until both hear each other (private 1:1 call) |

### 1.4 Reference

| order | id | What |
| --- | --- | --- |
| 900 | `commands` | every `osyr` command, generated from the parser (`:::commands`); only its short intro is written |
| 910 | `glossary` | the terms; each writer adds the terms their chapter introduces (see 4.4) |

## 2. The file format

One file per chapter and language: `codeguide/content/<lang>/<id>.md`, UTF-8, Unix line ends, no tabs.

### 2.1 Front matter

The file starts with `---`, a few `key: value` lines, and `---`. Lists are either `[a, b]` on one line or one
`  - item` per line. Quotes around a value are optional.

| Field | English | Translation | Rule |
| --- | --- | --- | --- |
| `id` | required | required | the file name without `.md`; lowercase words with dashes |
| `title` | required | required | at most 90 characters; the page's `<h1>` and `<title>` |
| `short` | pieces: required | required if English has it | at most 28 characters; the box label on the map |
| `summary` | required | required | one or two sentences, at most 320 characters; the page description and the search |
| `order` | required | omit (or equal) | a whole number; reading order: see section 1 |
| `kind` | required | omit (or equal) | `overview`, `piece`, `journey` or `reference` |
| `status` | only `stub` | omit (or equal) | `stub`: not written yet (warning, `noindex`, out of the sitemap). Remove it when you write the chapter |
| `files` | required for pieces and journeys | omit (or equal) | repo-relative paths of **tracked** files or folders the chapter explains (a folder ends with `/`); the "Files explained here" box |
| `commands` | optional | omit (or equal) | the `osyr` commands this chapter explains, as written after `osyr` (`people`, `ai local`); the command index links to the most specific match |
| `pieces` | journeys only | omit (or equal) | piece ids this journey passes through (highlighted on its map) |
| `commit` | required | required | the commit (7-40 hex) the text was checked against. English: the code commit you read. Translation: a commit that holds the English text you translated (the English chapter's own `commit` is fine). The builder warns when the English file changed since it, or, if that commit predates the file, when the English chapter's `commit` is not that commit or an ancestor of it |

### 2.2 The Markdown subset

Anything else is an error, so that every language renders the same way. Raw HTML is shown as text.

| Write | You get |
| --- | --- |
| `## Heading` · `### Heading` · `#### Heading` | section headings (`#` alone is refused: the title is the front matter's) |
| `## Heading {#anchor}` | a heading with a fixed anchor (lowercase, digits, dashes) |
| a paragraph, lines joined | a paragraph |
| `- item`, `1. item`, nested by indenting two spaces | lists (one paragraph per item; a numbered list may start at any number) |
| `` `code` `` · `**strong**` · `*emphasis*` | inline styles |
| ```` ```sh ```` … ```` ``` ```` | a code block (no colouring) |
| `\| A \| B \|` + `\| --- \| ---: \|` + rows | a table (`:` sets alignment; `\|` is a literal bar in a cell) |
| `[text](https://…)` | an outside link: **https only** |
| `[[id]]` · `[[id\|text]]` · `[[id#anchor]]` | a link to a chapter (its title in the reader's language), checked |
| `{{file:path}}` · `{{file:path#symbol}}` · `{{file:path\|text}}` | a link to a file on GitHub, checked: the path must be tracked; `#symbol` (`name` or `Class.method`) must be defined in it (Python `def`/`class`/constant, shell function, C function, Go `func`) |
| `{{dir:path}}` | a link to a folder, checked |
| `:::note` … `:::` | a "Note" box (paragraphs, lists, code inside; no headings) |
| `:::why` … `:::` | a "Why it is built this way" box |
| `:::map` … `:::` | the system map. Only `start-here` defines its layers, one per line: `Layer name \| id, id, "plain box"`; a translation of `start-here` translates the layer names and plain boxes and keeps the same ids in the same order. Elsewhere `:::map` + `:::` (empty) shows the same map |
| `:::commands` + `:::` | the generated command index (in `commands` only) |

Links to a heading of another chapter (`[[id#anchor]]`) need the target heading to carry an explicit `{#anchor}`;
**every translation must keep exactly the English chapter's explicit anchors**, so links work in every language.
Give explicit anchors to the main `##` headings of every chapter, and to every glossary term.

How paths are shown: a file under `board/osyr/rootfs-overlay/` is shown as on a running system (`/usr/lib/osyr/...`),
with the repo path as its tooltip and in the files box. Write the **repo path** in `{{file:…}}` and `files:`; in plain
text (code spans) write the running-system path when you talk about the system, the repo path when you talk about the
repository.

## 3. Style

- Audience: the project's owner, technical enough to run commands but not a programmer of this code, and any
  newcomer. Plain, concrete, short sentences, everyday words. No marketing, no "powerful", "seamless", "simply".
- **Why before how.** Open each piece with `## Why this piece exists {#why}` (or similar): the problem, then the
  design, then the details.
- Explain every term the first time it appears in a chapter, in a few words (PAM, logind, fscrypt, Wayland,
  podman...), and add it to the glossary.
- Name things as the code names them: file names, function names, command names, error codes, in code spans. Never
  invent a name.
- Numbers (timeouts, limits, sizes) only when read in the code, and say where (`TRIES_FREE` in `multiuser.py`). When
  a doc (`docs/*.md`) and the code disagree, **the code wins**; mention a real disagreement to the coordinator.
- Say what is **not** done or not protected when it matters (as `people-and-homes` does in "What this protects").
- No real person's name anywhere (say "the owner"); no names of the build server, no private paths, nothing from
  `local/`, `build/`, or any untracked file. Only what is in tracked files of this branch.
- Tables for comparisons and lists of commands; `:::why` for design reasons; `:::note` for side facts. At most one or
  two boxes per section.
- Link generously: every other piece mentioned gets a `[[id]]` the first time; every file explained gets a
  `{{file:…}}` the first time in a section.
- English is the source. Write it in plain international English (no idioms that do not translate).

## 4. Verifying claims

Every sentence about the code must be checked against the code at the `commit` you write in the front matter.

1. Work in your own git worktree of the branch (never in someone else's tree), read the files of your `files:` list,
   and follow the calls they make. Prefer the code over `docs/`; use `docs/ARCHITECTURE.md` and the plan documents to
   learn the *why*, then confirm in the code.
2. For each statement, know which file and line says it. Facts that are easy to get wrong: default values, the order
   of steps, who runs as root, what is asked of the person, what happens on failure.
3. Use `{{file:path#symbol}}` for the functions you describe: the builder checks the symbol is defined, which catches
   renamed functions later.
4. Run `python3 scripts/codeguide-build.py --check`; fix every error. Warnings that matter: "files changed since"
   (the code moved after your commit: re-read the diff, then update `commit`), missing anchors, pieces not on the map.
5. Do not run the system, QEMU or Buildroot to verify; read the code and its tests (`tests/*_cases.py` show the
   intended behaviour and are a good check of your understanding).
6. In your report to the coordinator, list anything you could not verify, and any place where the docs and the code
   disagree.

### 4.1 When the code changes later

`--check` warns for every chapter whose `files` changed since its `commit`. Re-read the diff
(`git diff <commit> -- <files>`), fix the text, and set `commit` to the commit you checked.

### 4.2 Committing

Add **only your own files** (`git add codeguide/content/en/<id>.md`), never `git add -A`. One commit per chapter or
per language batch, message `codeguide: <id> (<lang>)`.

### 4.3 The `commands` index

Generated by the builder from `build_parser()` in `usr/lib/osyr/osyr/cli.py`. To have a command point at your
chapter, list it in your `commands:` (most specific wins: `ai local` beats `ai`). `--check` warns about command spaces
that no chapter claims.

### 4.4 The glossary

`glossary.md` holds one `### Term {#anchor}` per term, alphabetical, each a sentence or two and a link to the chapter
where it matters. To avoid edit clashes, writers **do not edit `glossary.md` in parallel**: put the terms you need
(term, anchor, one-sentence definition, chapter) in your report; the coordinator adds them. You may already link
`[[glossary#anchor]]` for a term you propose (the check fails until it is added, which is the reminder).

## 5. Translations

- Languages: `en` (source), `es`, `ca`, `fr`, `de`, `it`, `pt`, in `codeguide/content/<lang>/`. A language appears on
  the site as soon as one chapter is translated. Chapters not yet translated are shown in English inside that
  language, with a notice, `noindex`, a canonical link to the English page, and they are left out of `hreflang` and
  the sitemap.
- A translation file has the **same file name** as the English one and a front matter of `id`, `title`, `short` (if
  English has one), `summary` and `commit` (the commit of the English text it translates). Leave out `order`, `kind`,
  `files`, `commands`, `pieces`, `status`: they are taken from English.
- Translate the prose, titles, summaries, table text and the map's layer names. **Never translate**: code spans,
  identifiers, file paths, command names, error codes, `[[ids]]` and `#anchors`, `{{file:…}}` paths, product names
  (OSYR, Falken, sway, greetd…). Keep explicit anchors identical (`{#key-file}`), even when the heading changes.
- Keep the structure: same headings, same lists and tables, same boxes, in the same order, so a reader can switch
  language and find the same place.
- Use the terminology OSYR already uses in that language: `board/osyr/rootfs-overlay/usr/share/osyr/help.md` and the
  translated strings in the code are the reference. Address the reader as the help does in that language.
- The interface strings are in `codeguide/site/strings.json` (all seven languages filled); fix them there.
- After translating, run `--check`: it verifies the id exists in English, anchors match, the map has the same shape,
  and warns when the English text changed after the translation's `commit`.

## 6. What the builder produces

```
build/codeguide/
  index.html               picks the language (saved choice, then the browser's, else English); a plain list without JS
  assets/guide.css, guide.js
  <lang>/index.html        contents with summaries
  <lang>/<id>.html         one page per chapter (every English chapter, in every language present)
  <lang>/search.js         the search index (titles, summaries, headings), loaded when the search box is used
  sitemap-fragment.xml     <url> entries with hreflang alternates, for the main sitemap
```

Pages work without JavaScript (the search box is then hidden). No external fonts, scripts or trackers; links are
relative, so the folder can be served from any path. `--base-url` (default `https://ccmai.org/osyr/code/`) is used only
for canonical, `hreflang` and the sitemap.

Deploying (the coordinator's job, not a writer's): copy `build/codeguide/` to the web root's `osyr/code/`, and merge
`sitemap-fragment.xml` into the main sitemap (its `<urlset>` must declare `xmlns:xhtml`). Before publishing, `--check
--strict` should pass with no stub left.

### 6.1 Colour themes

Four themes with the desktop's own names and palettes (`board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py`): `dark`
(blue accent), `light` (warm ivory), `contrast` (white and yellow on black) and `classic` (the guide's first look, green
on black, kept exactly). The palettes are CSS variables at the top of `guide.css`; every colour in the file comes from
them, and the print style is black on white in every theme.

- **Default.** Without a saved choice the page follows the system through CSS alone (it works without JavaScript):
  `light` for `prefers-color-scheme: light`, `contrast` for `prefers-contrast: more`, otherwise `dark`.
- **Chooser.** A `<select>` after the language links (five entries: Automatic, Dark, Light, High contrast, Classic
  green; words in `strings.json`, keys `theme_*`). `guide.js` shows it, applies the choice as `html[data-theme]` and
  keeps it in `localStorage` under `osyr-code-theme` (Automatic removes the key). Private mode is tolerated.
- **No flash.** A small inline script in `<head>`, before the stylesheet (`THEME_SCRIPT` in the builder; the root page has
  it too), sets `data-theme` and `theme-color` from the saved choice before the first paint. It is inline like the root
  page's language script: ccmai.org sends no Content-Security-Policy for `/osyr/`. If one is ever added, list the
  script's hash (`base64 of sha256(THEME_SCRIPT)`) in `script-src`; any edit of the script changes it.
- **Contrast.** Text is at least 4.5:1 on every surface it sits on (7:1 in `contrast`); focus rings and borders you must
  see are at least 3:1. `themes-contrast` in `tests/codeguide_cases.py` reads the palettes from the CSS and fails below
  those limits; `themes-in-css` checks that the system's variants equal the named ones and that no colour is written
  outside the palettes. Change a palette in both places (the named block and, for light and contrast, the `@media` one).
