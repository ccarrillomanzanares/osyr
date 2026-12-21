---
id: the-box
title: The box: programs that are not in OSYR
short: The box
summary: Why the system has no package manager, and how osyr box keeps a Debian container per person for everything else, and how osyr app opens programs and types into them.
order: 120
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-other-browser
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-firefox-update
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update@.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update.timer
  - board/osyr/rootfs-overlay/etc/firefox/policies/policies.json
  - board/osyr/rootfs-overlay/usr/share/osyr/firefox/
commands: [box, app, update other-browser]
commit: 5abb2b9f
---

## Why this piece exists {#why}

OSYR's system is **replaced as a whole** by an update ([[updates]]): the files of the running system are an image, not
something a person edits one package at a time. So OSYR has no package manager (no `apt`, no `dnf`). [[glossary#buildroot|Buildroot]], the
tool that builds the image ([[build-and-image]]), does not make binary packages at all.

People still want more programs: a video player, a drawing tool, a Python module for a script. OSYR's answer is
**the box**: a container with Debian stable inside, where programs are installed with Debian's own package manager.
A **container** is a set of processes that see their own copy of the system's files while sharing the computer's
kernel. The program that runs it is **podman**, which works as the person, without root.

There is one box per person. It is made the first time something is installed. It lives in the person's own folder
(`~/.local/share/containers`), so a system update does not touch it. `box.py` does nothing about encryption itself:
on an installed disk the box is simply inside the person's encrypted home ([[people-and-homes]]); on the USB stick,
whose home is not encrypted, neither is the box.

:::why
The box keeps the system clean; it does not distrust the programs. A program in the box runs as the person, sees the
person's files, the screen and the sound, and can read and change the documents (the file's own header says so).
What it does *not* see are the folders that hold keys and passwords and OSYR's own state, as the next section shows.
:::

Three files make the piece:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}: the box itself, and `osyr box`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}: `osyr app list|run|stop`, opening programs (also OSYR's own).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}}: `osyr app type` and `osyr app key`, the keyboard of an open program.

All three are commands of the one `osyr` program ([[osyr-cli]]) and answer in the same result shape.

## What the box sees and does not see {#sees}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#make_container}} builds the box with one `podman create`.
Mounted in it:

- the person's home folder, at the same path (`-v $HOME:$HOME`);
- the session's runtime folder (`$XDG_RUNTIME_DIR`), which holds the [[glossary#wayland|Wayland]] screen, the sound and the session bus;
- `/etc/localtime`, read only; `/dev/dri` (graphics) if it exists; and the folder of the X11 sockets (`X11_DIR`,
  `/tmp/.X11-unix`) so that programs that only speak X11 can reach the session's Xwayland.

**Hidden** from it is the list `HIDDEN` in `box.py`, which comes from `HIDDEN_DIRS` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}: `.ssh`, `.gnupg`, `.password-store`, the keyrings,
OSYR's settings, conversations and logs, Falken's records, the box's own storage, and the folders where the other
browser finds programs to run or load (`BROWSER_CODE_DIRS`: `~/.mozilla/native-messaging-hosts` and its kin,
[[the-box#other-browser]]). Each is covered by an empty
in-memory folder (`COVER`, a small `tmpfs` mounted with `notmpcopyup`, so what is under it is not copied in). The same
is done for two folders of the session's runtime folder (`HIDDEN_RUNTIME`).

Two details make the cover hold:

1. Each hidden folder is **made before the box**, private, so a folder that appears later is covered too.
2. Each folder *above* a hidden one (`~/.config` above `~/.config/osyr`) is mounted onto itself
   (`folders_above_hidden`), because a mount point cannot be renamed. Without this, a program could rename `~/.config`
   and make a new `.config/osyr` that the assistant would then read.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#check_folders}} refuses (`BOX_BAD_FOLDER`) when one of these
folders is a link, a file or not the person's: the engine would put the cover where the link points and leave the
real name free.

:::note
The box also gets the session's environment (`env_args`: `WAYLAND_DISPLAY`, `DISPLAY`, the sound server, the language),
so that a window opens on the same desktop. It is the user's identity inside (`--userns=keep-id`).
:::

### The layout number {#layout}

What the box hides can change between OSYR versions. The box carries a label, `osyr.box.layout`, and `box.py` has
`LAYOUT` (now 3: layout 3 added the other browser's folders). A mount cannot be added to a box that exists, so when the label is lower than `LAYOUT`, the next
command that uses the box makes it again with {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#remake}},
keeping its programs (`ensure`). A box that only lacks the X11 folder is not made again by itself: `osyr box status`
and `osyr app run` point to `osyr box upgrade`, which remakes it by hand. A box gets its place when memory runs out
when it is made (`--oom-score-adj=700`, [[login-and-session#memory]]). Layout 3 came in the same release, so an
older box made again by itself gets that place too. A box of layout 3 made without it (only from a build between
the two) is never remade silently: `memory_place` reads the value with `podman inspect`, and the box's start and
`osyr box status` say that `osyr box upgrade` makes it again.

## Making the box again, safely {#remake}

`remake` is the careful part of `box.py`:

1. It looks at everything that can refuse first (a leftover old box, `BOX_UPGRADE_LEFTOVER`; the folders; the free
   room, about the box's size plus `MIN_FREE_MB`) so nothing is stopped for a remake that cannot end well.
2. It stops the box and saves it as an image (`podman commit`, name `KEEP_IMAGE`).
3. It builds the new box from that image under another name (`NEW`, `osyr-box-new`) and starts it.
4. Only then do the names change: the old box becomes `OLD`, the new one takes the name, the old one is deleted.

If anything stops it (an error, Ctrl+C, the chat's time limit), the old box is put back under its name. A command that
dies without the chance to do that is tidied up after by the next one
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#settle}} and `tidy`), so nobody is told "no box" while the
programs sit in a leftover. A lock file (`remake.lock`, `remake_lock`) allows one remake at a time; another command
gets `BOX_BUSY`. `osyr box upgrade` does it by hand.

## The commands of `osyr box` {#box-commands}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#register}} lists them:

| Command | What it does |
| --- | --- |
| `osyr box status` | whether the box exists and runs, what is installed, free space |
| `osyr box install NAME...` | makes the box if needed, then `apt-get install` inside it |
| `osyr box remove NAME...` | `apt-get remove --autoremove`; only what was installed through `install` |
| `osyr box search WORDS...` | `apt-cache search`, library and `-dev` packages sorted last |
| `osyr box list` | the programs asked for, and the applications found in the box |
| `osyr box run COMMAND...` | runs a command in the box (default time limit 120 s, `--timeout`) |
| `osyr box update` | `apt-get upgrade` in the box; its hint says this is not OSYR's update |
| `osyr box upgrade` | makes an older box again, keeping its programs |
| `osyr box convert FILE --to FORMAT` | converts a document with LibreOffice (next section) |
| `osyr box reset` | deletes the box and its programs, never the person's files; asks first |

Some details worth knowing:

- **Names are arguments, never shell text.** A program name must fully match `PACKAGE` (lowercase letters, digits,
  `+`, `.`, `-`) and a search word `SEARCH_WORD`; `check_names` refuses others with `BOX_BAD_NAME`. They are handed one
  by one to `apt-get` through `root(...)`. Inside the box, the only shell line left is a fixed loop with no outside
  word in it (`refresh_apps`).
- **"root" in the box is not root of the computer.** `root()` runs `podman exec --user 0`, an administrator inside the
  container only.
- **Package lists** are downloaded again when older than a day (`LISTS_MAX_AGE`); nothing is installed below
  `MIN_FREE_MB` (500 MB) free.
- **State** is in `~/.local/share/osyr/box/`: `installed.json` (what was asked for, not dependencies),
  `apps.json` (the applications found, see below), `lists`, `remake.lock`, and `run.out`/`run.err`.
- **Names people say, not Debian's.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#resolve}} runs before
  `apt-get`. A name that is not a Debian package (`is_package`, one `apt-cache show`) but is in the reviewed table
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box_names.json}} (25 names, for example `firefox` for `firefox-esr`,
  `python` for `python3`, `node` for `nodejs`) is replaced by the package the table gives. The box says so while it works
  (`firefox: installing Debian's firefox-esr`), the result lists it under `chosen`, and `installed.json` keeps the
  package name. `well_known` reads the table as data again: an entry whose name or target is not a valid package name is
  dropped. When the target is not in the box's Debian either, the answer is `BOX_NO_SUCH_PROGRAM` with `debian_name` and the
  table's note (for `telegram`, that Debian 13 does not carry `telegram-desktop` and that the web version works in the
  browser). A name that is already a package is never replaced.
- **Errors carry a hint for the model**: `install` of an unknown name returns `BOX_NO_SUCH_PROGRAM`. Its text lists up to
  five close names (`similar`, from `apt-cache search --names-only` for the name and then its two longest parts, with
  library, `-dev` and similar packages last; also in `data.similar`) and says to use "osyr box search"; a missing Python module in `run` suggests `python3-<name>` (there is no `pip` in this path).
- **`box run` and windows.** It runs the command with files for output, not pipes, and while it runs it watches the
  [[glossary#sway|sway]] windows ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#new_windows}}). If a window of the box
  appears, the command is left running on a workspace of its own and the result says `running`; otherwise it waits
  for the end. Output given to the model is cut to `OUT_MAX`.
- **Reading commands never create the box.** `search` with no box says `BOX_NOT_CREATED` and tells how to install.

### Converting documents {#convert}

The office programs of Falken ([[falken-apps]]) need PDF, Word and Excel copies. `osyr box convert` does it with
LibreOffice, but **not in the person's box**: the box sees the whole home. Each conversion runs in a
throw-away container made from an image `CONVERT_IMAGE` (made once, about 300 MB, only after
`osyr box convert --install`). That container has no network, a read-only system, no capabilities, 2 GB of memory, 256
processes, a time limit (`CONVERT_TIMEOUT`, 60 s), and LibreOffice runs with macros off (`CONVERT_PROFILE`). It sees
only a **copy** of the one file and an empty result folder. The result is copied out only if it exists and is not above
`CONVERT_MAX_OUT` (200 MB); the input may not exceed `CONVERT_MAX_IN` (100 MB). `convert_path` keeps both paths inside
the home and outside hidden, login and system places, and an existing file is never overwritten (`CONVERT_EXISTS`).

## Opening programs: `osyr app` {#app}

The assistant should not have to know where a program lives. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}
treats two sources alike:

- the system's own programs, from the `.desktop` files in `/usr/share/applications` (`system_apps`; the terminal
  `foot` is left out because the assistant lives in one);
- the box's programs, read from the `.desktop` files inside the box and saved in `apps.json`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#refresh_apps}}).

A `.desktop` file is the standard text file that says how to start a program (`Exec=`), its name and whether it is
hidden; `parse_desktop` and `app_entry` read it. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#find}}
resolves what the person says: by id, then by name, then by program, then by words contained; if several match it
answers `APP_SEVERAL` and asks which.

| Command | What it does |
| --- | --- |
| `osyr app list` | the built-in Falken applications first, then system and box programs, with `running` |
| `osyr app run NAME [FILE...]` | opens it on a workspace of its own |
| `osyr app stop NAME [--force]` | closes its windows as the window's own button would; `--force` ends the processes |

`run` picks the first free sway workspace from the third on (`FIRST_WORKSPACE`; the second is the browser's) and goes
there; Super+1 comes back to the assistant (`HOME_WORKSPACE`). A box program is started with `podman exec`. A program
that fails within `--wait` seconds (3) is reported with its error; one that only knows X11 and finds no display gets
`APP_NEEDS_X11` and a hint, which says to run `osyr box upgrade` if the box is old
(`x11_hint`). `stop` first closes windows (so the program may still ask to save), and kills processes only with
`--force` or when there was no window. `builtin()` lists the Falken applications so that "which browsers do you have"
does not answer "none".

## Typing into a program: `osyr app type` and `key` {#drive}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}} lets the assistant press keys in an open program. It uses
`wtype`, the virtual keyboard of Wayland. It has **no mouse and no view of the window**; the header says so.

Every call goes through {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py#act}}:

1. `target` finds the window and **refuses** (`TYPE_REFUSED`) a terminal (typing there would skip the shell's checks,
   [[guards]]), a Falken window (the person answers there), a window while the password vault's own window is up, and
   a window whose title looks like a password or login (`SECRET`; only the title is known).
2. It **asks the person**, showing what will be typed and where. In a terminal it asks yes/no; for the assistant it
   returns `CONFIRM_REQUIRED` with a token (a hash of the app and the text), which a second call passes as
   `--confirm`.
3. It focuses the window and checks sway really gave it the focus; if another window took it, nothing is typed.
4. It runs `wtype`, waits `LOOK_SECONDS` (1 s) so the person sees the result, and gives the focus back.
5. It reads the title again and reports a dialog the keys opened (`opened`).

Limits come from the file: at most `MAX_TEXT` (4,000) characters per call, no control characters but newline and tab,
keys only from the allowed set (`parse_keys`): letters, digits, F1 to F12 and the named keys, with ctrl, alt or shift,
never Super and never ctrl+alt together (those act on the session).

:::note
The answer's hint says typing is **not** saving: saving is another key press. The assistant cannot see the window, so it
is told to ask the person what is on screen. How the assistant uses these tools is in [[assistant]].
:::

## The other browser: a program OSYR downloads but does not build {#other-browser}

Some sites do not work in the Falken browser (cog, [[falken-apps]]). For them OSYR offers an **other browser**:
Mozilla's own Firefox ESR, unchanged. It is the one program outside the box that OSYR does not build, so it has its
own path. Its security releases come every two weeks, faster than images, so it is **not in the image**: the image
carries only its libraries, Mozilla's release key ({{dir:board/osyr/rootfs-overlay/usr/share/osyr/firefox}}, with a
version floor), its settings ({{file:board/osyr/rootfs-overlay/etc/firefox/policies/policies.json}}), the installer
and the launcher. The names a person reads say "Other browser", never the maker's mark.

The settings are Firefox's enterprise policies, copied next to each installed version. They switch off updates by the
browser itself, telemetry, studies, accounts and the browser's own password manager, and, since 21 Dec 2026 (the
owner's decision), they turn the developer tools off (`DisableDeveloperTools`) and install two extensions
(`ExtensionSettings`). The ad blocker uBlock Origin is fetched by Firefox itself, from Mozilla's own store over
https, the first time the browser opens, and Firefox checks Mozilla's signature of it. OSYR's own extension, the one
that lets the assistant work in the browser ([[falken-apps#firefox]]), is force-installed from a file of the image,
`/usr/share/osyr/firefox/falken-browser.xpi`; it is not signed by Mozilla, so the policy also sets
`xpinstall.signatures.required` to false (locked; this works only in the ESR release). Other extensions may be added
by the person, but only from Mozilla's store (`install_sources`). `tests/otherbrowser_cases.py` demands exactly this:
these two are the only installed extensions, and the developer tools are off. The policy also locks the preference `datareporting.policy.dataSubmissionPolicyBypassNotification` to true, so the browser's first-run welcome window (its maker's terms of use and privacy notice) is not shown: while it is open no tab can be changed, the assistant's included. The terms still apply to the program; telemetry stays off.

**The installer**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py}}, runs only inside
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update@.service}}, as its own account
`osyr-firefox`, which alone may write `/home/.osyr/firefox` (one copy for every person and both system slots).
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#run}} does one check:

1. It asks Mozilla for the current ESR number and refuses one older than what is installed or than the floor.
2. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#verify_signature}} checks the release's list
   of hashes with `gpg` against the pinned primary key (`PINNED`); the release's own key file may bring a new
   signing subkey, never another key.
3. The download's SHA-512 must match that list before anything is opened.
4. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#unpack}} takes only plain files and folders
   under `firefox/` (no links, devices, `..` or setuid bits) into a fresh folder.
5. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#set_link}} switches the `current` link in one
   rename and keeps the version before as `previous`, for
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#rollback}}.

Nothing is downloaded until a person opens it the first time; then
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update.timer}} checks daily. Every run writes
`state.json`, which the launcher, `osyr sys status` and the problem report read. It keeps the time Mozilla signed each installed release: one signed more than `STALE_DAYS` (56) days ago is reported as late even when every check calls it the latest, since a network that answers for Mozilla could otherwise freeze it.

**The launcher**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}} (Super+Shift+B, or
`osyr app run "Other browser"`, because it ships a `.desktop` file), starts it in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#launch}}: if it is missing it asks the installer
through one sudo rule and waits; it checks that every installed file belongs to `osyr-firefox`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#installed}}); it cleans the environment, uses a
profile under `~/.local/share/falken/` that the file tools never see ([[guards]]) and places the window on a free
workspace by its pid. Started by the assistant, it opens empty:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_address}} refuses an address then. It also refuses to start while one of the folders where the browser
would find programs to run holds anything
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#foreign_files}}): the other browser ships none. The
assistant has no tools inside it unless the person turns on a setting ([[falken-apps#firefox]]). `osyr update other-browser status|now|rollback` shows and drives the same state.

**Names.** Nothing in OSYR says "Firefox" in its own labels, but people and models do. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#said_other_browser}} recognises Firefox, Mozilla, Mozilla Firefox and Firefox ESR in any case (and "other browser" in the seven languages; a word more, such as "firefox beta", is not recognised), and `find` then picks the Other browser, unless an application with exactly that id exists. `osyr app list` shows its line as "Firefox" with its state: installed, not downloaded yet, being downloaded now, or not safe to open (`other_browser_state`, which changes nothing). When the launcher answers with code 75 (`INSTALLING`, it is being fetched) `osyr app run` says so and is not a failure. `osyr box install firefox` still works but its hint says OSYR already has Firefox as the Other browser ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}). The other browser's cache is kept beside its profile (`cache_dir`; the launcher sets `XDG_CACHE_HOME`), not in `~/.cache/mozilla`, where v0.69.0 left it. `own_processes` reads `/proc` once for the whole application list, which was slow with the browser open.

## What this does not do {#limits}

- The box is a convenience, not a security wall: a program in it runs as the person and can change their documents.
- `osyr app type` cannot know whether a window asks for a secret except by its title.
- Programs in the box are not updated by OSYR's update ([[updates]]); `osyr box update` does it, and only when asked.
- The other browser is not read or driven by the assistant unless the person turns that on; its trust chain is described in `docs/SECURITY.md`, layer 17.
