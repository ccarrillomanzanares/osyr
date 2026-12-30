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
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wlsec.py
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-pulse.service
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-mic-pulse.service
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/wireplumber.service.d/osyr-config.conf
  - board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse.conf
  - board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse-mic.conf
  - board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-mic-pulse.conf
  - board/osyr/rootfs-overlay/usr/share/wireplumber/
  - board/osyr/rootfs-overlay/usr/share/containers/osyr/
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-other-browser
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/oldfirefox.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-old-firefox
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-old-firefox.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-other-browser-quit@.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-session-end.target
  - board/osyr/rootfs-overlay/etc/systemd/system/session-.scope.d/osyr-session-end.conf
  - board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-other-browser.conf
  - board/osyr/rootfs-overlay/etc/osyr-browser/
  - board/osyr/rootfs-overlay/usr/share/applications/osyr-browser.desktop
commands: [box, app, update browser, update other-browser]
commit: 5207964c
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
The box keeps the system clean first. A program in the box runs as the person, sees the person's files, shows windows
and plays sound, and can read and change the documents (the file's own header says so). What it does *not* see are the
folders that hold keys and passwords, OSYR's own state, and the session's own sockets, through which it could act
outside the box, as the next section shows.
:::

Three files make the piece:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}: the box itself, and `osyr box`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}: `osyr app list|run|stop`, opening programs (also OSYR's own).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}}: `osyr app type` and `osyr app key`, the keyboard of an open program.

All three are commands of the one `osyr` program ([[osyr-cli]]) and answer in the same result shape.

## What the box sees and does not see {#sees}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#make_container}} builds the box with one `podman create`;
what it sees is the list of {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view_args}}:

- the person's home folder, at the same path (`-v $HOME:$HOME`);
- in place of the session's runtime folder (`$XDG_RUNTIME_DIR`), **a folder of its own** (`VIEW`, next section);
- `/etc/localtime`, read only; `/dev/dri` (graphics) if it exists; and the folder of the X11 sockets (`X11_DIR`,
  `/tmp/.X11-unix`) so that programs that only speak X11 can reach the session's Xwayland.

**Hidden** from it is the list `HIDDEN` in `box.py`, which comes from `HIDDEN_DIRS` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}: `.ssh`, `.gnupg`, `.password-store`, the keyrings,
OSYR's settings, conversations and logs, Falken's records, the box's own storage, podman's own settings
(`~/.config/containers`), and the folders where the browser finds programs to run or load (`BROWSER_CODE_DIRS`: `~/.mozilla/native-messaging-hosts` and its kin,
[[the-box#other-browser]]). Each is covered by an empty
in-memory folder (`COVER`, a small `tmpfs` mounted with `notmpcopyup`, so what is under it is not copied in). `~/osyr-keys`, a folder of keys for the shell and the file tools, is the one the box does not cover.

Two details make the cover hold:

1. Each hidden folder is **made before the box**, private, so a folder that appears later is covered too.
2. Each folder *above* a hidden one (`~/.config` above `~/.config/osyr`) is mounted onto itself
   (`folders_above_hidden`), because a mount point cannot be renamed. Without this, a program could rename `~/.config`
   and make a new `.config/osyr` that the assistant would then read.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#check_folders}} refuses (`BOX_BAD_FOLDER`) when one of these
folders is a link, a file or not the person's: the engine would put the cover where the link points and leave the
real name free.

:::note
The box's variables are built from nothing (`env_args`; `podman exec` passes none of the caller's): the screen, the
sound server, the language. There is no `SWAYSOCK` and no agent socket; the session bus is switched off by name
(`DBUS_SESSION_BUS_ADDRESS=disabled:`), so desktop notices of the box's programs are not shown; `WAYLAND_DISPLAY` is
set only when the sandboxed socket exists; git in the box keeps its settings in `~/.config/osyr-box/gitconfig`
(`GIT_CONFIG_GLOBAL`). It is the user's identity inside (`--userns=keep-id`).
:::

### The session's folder: an allow-list {#view}

The session's runtime folder holds the session bus, the user manager's socket, sway's control socket, PipeWire's
sockets and OSYR's own files (the voice inbox among them). A program that reached them could start programs outside the
box. So since layout 4 the box gets `$XDG_RUNTIME_DIR/osyr-box`, mounted where the session's folder is, and
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view}} puts only two things in it each time the box starts
(after emptying it):

- `pulse/native`, a hard link to the socket of the box's **own** sound server (below), never the session's;
- `wayland-0`, a hard link to a Wayland socket that sway treats as **sandboxed**.

Nothing that appears later in the session's folder is seen from the box. `box.py` touches the folder only through
folders opened without following links, because the box's programs can write there.

The sandboxed socket is made by {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wlsec.py#sandboxed_socket}}, a few
lines of Python that speak the Wayland wire protocol directly: they ask sway, through the
`wp_security_context_manager_v1` protocol, for a listening socket whose clients are marked as sandboxed (engine
`org.osyr.box`, app id `osyr-box`). sway then hides from those programs the privileged protocols: typing or pointing
for the person, copying the screen, reading the clipboard without the focus, the list of all windows, panels above
everything, the lock screen. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#wayland_listener}} makes one such
socket per sway (by sway's process id), in OSYR's own folder, and reuses it. When sway refuses, the box gets no
Wayland socket at all and its programs fall back to X11.

### The sound: a server of its own {#sound}

The session's PulseAudio socket (served by `pipewire-pulse`) loads any module a client asks for, and a module runs
outside the box. So the box's `pulse/native` is the socket of
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-pulse.service}}, a user unit `box.py` starts when needed
(never enabled). It loads no module a client asks for (`pulse.allow-module-loading = false`), reads only the image's
settings (`PIPEWIRE_CONFIG_DIR=/usr/share/pipewire`) and plays into the same sound graph. When it cannot start, the box
gets no sound, never the session's socket.

One constant, `MICROPHONE` in `box.py` (`False` since v0.71.0, the owner's decision: the box's programs play sound but
cannot record; no command turns it on: what opens the microphone is a grant for one program, below), chooses its settings file:
{{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse-mic.conf}} (sound out and in) or
{{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse.conf}}, whose clients come with access `osyr-box`;
the WirePlumber script {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/scripts/client/osyr-box-access.lua}}
(loaded by {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/wireplumber.conf.d/50-osyr-box.conf}}) then gives
them no capture node. WirePlumber itself reads only the image's settings and scripts
({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/wireplumber.service.d/osyr-config.conf}}), so a file in the home
cannot give capture back. The choice is written in `$XDG_RUNTIME_DIR/osyr/box-pulse.env`, which the box does not see;
when that file names the other one (a session started with the switch the other way), the server is started again.

*New in v0.72.0.* One program can still be given the
microphone, by a second sound server that is not the box's: see "The person's terminal, the camera and the microphone"
([[the-box#terminal]]).

### Files the session runs: read-only {#session-files}

A program of the box writes in the home as the person, and some files of the home are run outside the box later: by
bash, sway, the user manager, the sound server, git. Those places are listed in `zones.py` (`SESSION_FILES`,
`SESSION_DIRS`: `.bashrc`, `.profile`, `.config/sway`, `.config/systemd`, `.config/autostart`, `.config/pipewire`,
`.gitconfig` and more) and `view_args` mounts each one onto itself **read-only** in the box.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#session_places}} makes a missing one first, so the mount has
a place: empty, except `.bash_profile` and `.inputrc`, made with what bash and readline would read without them
(`MADE_CONTENT`). A link there stops the box with `BOX_BAD_FOLDER`. `~/.local/bin` and `~/.local/lib` stay writable on
purpose: nothing of the session runs from them.

### podman's settings {#podman}

Without help, podman also reads settings from `~/.config/containers`, where a file could give the next container a
hook that runs outside it or mount any folder into it. Every podman call of OSYR runs with
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#podman_env}}: `CONTAINERS_CONF`, `CONTAINERS_STORAGE_CONF`
and `REGISTRY_AUTH_FILE` point at the image's files in {{dir:board/osyr/rootfs-overlay/usr/share/containers/osyr}}, and
variables that would send podman elsewhere are dropped (`PODMAN_ENV_DROP`). What the variables cannot close is closed by
hiding `~/.config/containers` from the box. The pinned
{{file:board/osyr/rootfs-overlay/usr/share/containers/osyr/containers.conf}} also tells the box's network (pasta)
not to map the computer's own address into the box (`--map-guest-addr none`). A folder that is not empty there is
noted once per start in the log (`BOX_PODMAN_CONFIG_IGNORED`).

### The layout number {#layout}

What the box hides can change between OSYR versions. The box carries a label, `osyr.box.layout`, and `box.py` has
`LAYOUT` (now 4: layout 3 added the browser's folders, layout 4 the box's own runtime folder and the
read-only session files). A mount cannot be added to a box that exists, so when the label is lower than `LAYOUT`, the next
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
gets `BOX_BUSY`. A remake is refused, with nothing stopped, while a program of the box runs (`BOX_PROGRAMS_OPEN`,
naming them) or has the camera (`BOX_CAMERA_IN_USE`) or the microphone (`BOX_MICROPHONE_IN_USE`, v0.72.0). `osyr box upgrade` does it by hand.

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
| `osyr box shell [FOLDER]` | a terminal inside the box, for the person only (next section) |
| `osyr box term PROGRAM...` | one program of the box with a terminal, for the person only; `--camera` gives it the camera, `--microphone` the microphone (v0.72.0); `--camera --microphone` both in one container (needs both permissions) |
| `osyr box camera [allow\|forget PROGRAM [FILE]]` | which programs of the box may use the camera, for the person only |
| `osyr box microphone [allow\|forget PROGRAM [FILE]]` | which programs of the box may use the microphone, for the person only (v0.72.0) |
| `osyr box repair-home PATH...` | files of the home a program of the box gave to another owner, the person's again |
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

### The person's terminal, the camera and the microphone {#terminal}

`osyr box shell` and `osyr box term` open the box in the person's own terminal: `shell` runs bash with the prompt
`(box)` and OSYR's undo and redo keys (Ctrl+Z, Ctrl+Y, [[desktop#editkeys]]; `shell_rc` sends their text along, because the box does not see
the file), `term` runs one program (for example a command-line tool that wants a terminal). Both use
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#terminal_session}} (`podman exec -it`, in a folder inside the
home) and both are **refused to the assistant**: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#person_only}}
answers `USER_ONLY` when the input is not a terminal or the chat's variable `OSYR_CHAT_SESSION` is set.

The box itself never has the camera. The person may give it to **one program**: `osyr box camera allow PROGRAM`
records the file it resolves to inside the box (for an interpreter such as `python3`, the script file, never the
interpreter alone) in `camera.json`, a file the box does not see; `osyr box term --camera PROGRAM` then starts it.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} runs it in a second, short-lived container
(`osyr-box-camera`) on the box's own files, read-only, without network, with the home read-only except the folder it
was started in (`camera_writable`), a runtime folder of its own and only the chosen camera, as `/dev/video0`. One at a
time (a lock). A desktop notice says when it starts and ends, the bar shows `● CAM`, and `camera.log` gets a line at
both ends. When the program has ended, `box.py` looks for any process of the person's that still has the camera open
(`camera.holders`, by the device itself) and says so in a notice that stays (`BOX_CAMERA_STILL_IN_USE`).

**The microphone, the same way** (*new in v0.72.0*). The box's own sound
server cannot record (`MICROPHONE = False`), and it cannot tell its clients' programs apart, so a permission "for one
program" could not be kept inside the box. So the grant is for a program started apart.
`osyr box microphone allow PROGRAM` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_allow}}) writes the
program, or for an interpreter the script file, in `microphone.json` (0600, hidden from the box); `forget` takes it
back, and `osyr box microphone` alone lists them. Both are the person's alone
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#microphone_refused}}: `USER_ONLY` for the assistant or without a
terminal, and the chat refuses the command before it runs). `osyr box term --microphone PROGRAM` then calls
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_session}}. It builds the camera's kind of container
(`osyr-box-mic`: the box's files read-only, no network, the home read-only except the folder it was started in, one at a
time by a lock, no camera) with a view of the session's folder of its own
(`VIEW_MIC`, made by `camera_view(..., mic=True)`). The view's `pulse/native` is the socket of
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-mic-pulse.service}}, a second sound server started for the
run and stopped when the program ends. Its settings
({{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-mic-pulse.conf}}) load no module a client asks for and make
its clients come with access `osyr-box-mic`; the WirePlumber script `osyr-box-access.lua` gives them the real
microphones (a capture node of a sound card or Bluetooth device) and hides every other capture node, a virtual or
unclear one included. That socket is linked into that one container's view and nowhere else, so the box's programs
never have a path to it. A notice says when the microphone is given and when it is back, `microphone.log` gets a line at
each end (program and times, never what was heard), and `osyr box status` says who may have it and whether it is in use.
It is not shown on the bar (`● TALK` and `● REC` are OSYR's own recordings). It does not stop the program from recording
what the speakers play, as every program of the box already can, or from passing what it heard on through the folder it
may write in. A remake, `reset` or an upgrade of the box is refused while it runs (`BOX_MICROPHONE_IN_USE`).

**Both together.** A program that needs the camera and the microphone, such as a video call, gets both with
`osyr box term --camera --microphone PROGRAM`. Until v0.72.0 this was refused with `USAGE`; now it calls
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} with `with_mic=True`. The program needs **both**
permissions, each from its own list: without the camera's the answer is `BOX_CAMERA_NOT_ALLOWED`, without the
microphone's `BOX_MICROPHONE_NOT_ALLOWED`, each with the command that allows it. Both locks must be free (`BOX_CAMERA_IN_USE`,
`BOX_MICROPHONE_IN_USE`), so nothing starts unless both are. It is one container (`osyr-box-camera`, the camera's kind) that
gets the camera node and the view of the microphone's own sound server (`VIEW_MIC`). Each permission keeps its own
notice, log line (`camera.log`, `microphone.log`) and trace, and when the program ends the microphone's sound server is stopped
and both marks are removed. If the microphone's view cannot be made, the server is stopped and the refusal is logged.

A program run as the box's administrator can give files of the home to another owner, so the person can no longer
open them; `osyr box repair-home` gives them back (`podman unshare chown`), only inside the home and never the box's
own storage.

The terminal itself is set against what a program inside can ask of it:
{{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} turns off OSC 52 (reading or filling the clipboard) and makes
the terminal's own notices show nothing.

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
| `osyr app list` | the built-in Falken applications first, then the browser and the other system and box programs, with `running` |
| `osyr app run NAME [FILE...] [--desktop N]` | opens it on a desktop of its own, or on the one named (`--desktop` is v0.72.0). A name of two words not in quotes (`osyr app run OSYR Browser`) is joined back into one name (`name_in_words`) |
| `osyr app move APP DESKTOP` | moves its windows to a desktop (v0.72.0) |
| `osyr app where [APP]` | says which desktop and screen its windows are on; alone, every desktop (v0.72.0) |
| `osyr app stop NAME [--force]` | closes its windows as the window's own button would; `--force` ends the processes |

`run` picks the first free sway workspace from the third on (`FIRST_WORKSPACE`; the second is the browser's) and goes
there; Super+1 comes back to the assistant (`HOME_WORKSPACE`). A box program is started with `podman exec`. In the
v0.72.0 `run` also says where the window really is, as {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#await_windows}}
reads it from sway (up to `WINDOW_WAIT`, 4 seconds; `DESKTOP_WAIT`, 15, with `--desktop`): see [[the-box#desktops]]. A program
that fails within `--wait` seconds (3) is reported with its error, and the person is taken back to the workspace they
were on (`back_to`; before, always to the assistant's); one that only knows X11 and finds no display gets
`APP_NEEDS_X11` and a hint, which says to run `osyr box upgrade` if the box is old
(`x11_hint`). `stop` first closes windows (so the program may still ask to save), and kills processes only with
`--force` or when there was no window. For the browser,
whose windows are gone before it has finished writing what it brings back next time, `stop` waits up to `ENDING_WAIT` (15
seconds) for it to end. `builtin()` lists the Falken applications so that "what apps do you have" does not answer with
the box's programs only.

A name of several words typed without quotes is a trap for the command parser, which takes every word after the first for a file
(on 22 Dec 2026 `osyr app run Other browser` answered `APP_NO_SUCH_FILE`). So `run` first calls
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#name_in_words}}: if the first "file" is no address and no file that
exists, it tries the first word joined with the next ones, longest first, and when the words together mean the browser (`said_browser`) or are exactly an application's id or name, they become the application and the rest stay its files. If a file
really is missing, the hint now says so and tells how to give a program's name (its id from `osyr app list`, or in quotes).

## Where the windows are, and moving them {#desktops}

In v0.72.0. A **desktop** here is one of sway's workspaces (Super+1 to Super+5; a
desktop lives on one screen, named as `osyr screen list` names it: `laptop`, `monitor`, `monitor 2`). It is **on show**
when it is the one a screen displays. [[glossary#desk]] is the number a person says. The reason for this code is a real
failure (22 Dec 2026): a person asked for the browser "on desktop 2", the result said nothing of desktops, and the
model answered that it was there, falsely and twice more after being corrected. Since then every result that opens a
program says where its window is, read from sway, never assumed.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py}} does the work for the chat's commands, the Falken
applications and the browser tools:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#look}} reads sway's tree, workspaces and outputs once
  into a `View`; it reads only a window's container id, pid, app id, desktop and screen, never its title.
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#View.where}} gives `{"desktop", "screen", "desktop_shown"}`
  (a window in sway's scratchpad is on no desktop) and {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#where_pid}}
  the place of a process (of several windows, the one looked at last, by sway's focus order, never the first in the tree).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#target}} turns what was said into a desktop: a number 1 to
  `MAX_NUMBER` (5; one that does not exist yet is made, since the keys stop at 5), the number or name of a desktop that
  exists, or a screen's name (the desktop shown there). Anything else is `APP_NO_DESKTOP`; a screen that is off says so.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#move}} sends containers to the desktop and then reads sway
  again until all of them are there, at most `VERIFY_WAIT` (1.5 s). Sway's own "success" is never believed (it said so on
  the project's radeon laptop for moves that did not happen): the result is `APP_MOVE_FAILED`, with where the windows
  really are.

`osyr app move` and `osyr app where` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#move}},
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#where}}) take what the person named: an application, `chat`,
`front` (the window in front) or `browser`. The words "to desktop number" in front of the number, in the seven
languages, are not part of the name (`split_move`). The results carry the place as data fields (`desktop`, `screen`,
`desktop_shown`, and `windows` when they are on several desktops), `osyr app list` adds `desktops` and `screens` to a
running program, and the browser tools' results carry them too ([[falken-apps#browser]]). Nothing is remembered: a
program moved stays there for the session, and opens on a desktop of its own at the next start. The errors:

| Code | When |
| --- | --- |
| `APP_NO_SESSION` | no sway to ask |
| `APP_NO_DESKTOP` | not a desktop (or a screen that is off) |
| `APP_NOT_RUNNING` | the program has no window |
| `APP_MOVE_FAILED` | sway did not put the windows there; the result says where they are |
| `APP_WINDOW_GONE` | the window closed while it was moved |
| `APP_FRONT_GONE`, `APP_FRONT_NONE` | the window in front is gone, or there is none besides the chat |
| `APP_OWN_WINDOW` | OSYR's own private window (the vault, a question): never moved |

Three decisions in `app.py` are worth knowing:

- **What "the browser" means.** It is always OSYR Browser, and so is "Firefox"
  ([[the-box#other-browser-main]]): `run`, `move` and `where` all use that one meaning. Its window can be moved to any
  desktop, like any other program's.
- **The frozen front window.** `front` and `this window` mean the window frozen when the request began, not the live
  focus, which by then may be the chat's own window. The chat gives each `osyr app` command that window in the
  environment variable `OSYR_FRONT_WINDOW` (`FRONT_ENV`; [[voice-anywhere#front-env]]), and `front_window` reads it again
  with `still_there`: the same window, or `APP_FRONT_GONE`. See [[glossary#front-window-freeze]].
- **A new window, not an old one.** `run` records the program's windows before the start, so that only a new window is
  the one it opened. A program that has no window yet answers `window_seen: false` and the hint "do not open it again"
  (`not_seen`), never a guessed place. [[glossary#place]] is the name of these fields.

## Typing into a program: `osyr app type` and `key` {#drive}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}} lets the assistant press keys in an open program. It uses
`wtype`, the virtual keyboard of Wayland. It has **no mouse and no view of the window**; the header says so.

Every call goes through {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py#act}}:

1. `target` finds the window and **refuses** (`TYPE_REFUSED`) a terminal (typing there would skip the shell's checks,
   [[guards]]), a Falken window and the floating prompt (`osyr-ask`; the person answers there), a browser window (the
   browser tools are used instead), a window while the password vault's own window is up, and a window whose title
   looks like a password or login (`SECRET`; only the title is known). A browser's title is never told to the
   assistant (`told_title`): a page sets it.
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

## OSYR Browser: the browser inside the image {#other-browser}

OSYR has one browser, **[[glossary#osyr-browser|OSYR Browser]]**. It is OSYR's own build of the source of Firefox ESR, Mozilla's long-support
release ([[build-and-image]] says how it is made). It is part of the system image, in `/usr/lib/osyr-browser`: one copy for every person,
owned by root, in a system nobody edits. Nothing is downloaded on the computer to install or update it, and there is no separate updater: a newer browser
comes with a newer OSYR image ([[updates]]). A code update (`osyr update code`) does not bring one.

This section explains how it is started, watched for age and closed. What the assistant may do in it, and the
extension it works through, are in [[falken-apps]]. Some file names still say "other browser" (`other_browser.py`,
`osyr-other-browser`, the profile's folder), from the time when OSYR had a second one.

**Its settings** are the policy file
{{file:board/osyr/rootfs-overlay/etc/osyr-browser/policies/policies.json}}, which the browser reads from the image. It
switches off updates by the browser itself, telemetry, studies, accounts, the browser's own password manager and saved
cards, and the developer tools (`DisableDeveloperTools`). It also:

- installs the ad blocker uBlock Origin (`ExtensionSettings`), which the browser itself fetches from Mozilla's store;
  the policy also allows installing extensions from that store (`install_sources`); an extension must be signed;
- loads the password vault's module for personal certificates (`SecurityDevices`, [[everyday-tools#passwords]]);
- switches off the browser's own changing of its processes' place when memory runs out
  (`dom.ipc.processPriorityManager.enabled`, locked), so that the place OSYR gives it stays
  ([[login-and-session#memory]]).

OSYR's own extension is not named there: it ships in the browser's own folder, `browser/extensions/`, the one place
from which the build takes an extension without a signature. Two defaults that a policy cannot set are in
{{file:board/osyr/rootfs-overlay/etc/osyr-browser/defaults/pref/osyr.js}}; both are about certificates.

**The launcher**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}} (Super+Shift+B, or
`osyr app run "OSYR Browser"`, because it has a `.desktop` file,
{{file:board/osyr/rootfs-overlay/usr/share/applications/osyr-browser.desktop}}), is the only way the person's browser is
started (the Diagrams editor runs a separate copy with a throw-away profile, [[falken-apps#drawio]]): there is no
`osyr-browser` in `/usr/bin`. Each time, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#launch}}:

1. checks the program ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#installed}}): its folder,
   every folder above it, its two programs and `application.ini` must be root's, real (no links) and writable by nobody
   else. If not, it is not started (`UNSAFE_INSTALL`); if the image has no browser, a notice says so (`NOT_INSTALLED`);
2. says so when the version is old (below);
3. makes the person's profile, private, in `~/.local/share/falken/other-browser/profile`, with the cache beside it. The
   assistant's file tools never see that folder ([[guards]]);
4. refuses to start while one of the folders where the browser would find programs to run holds anything
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#foreign_files}}): OSYR Browser uses nothing
   there;
5. if a copy already runs, brings it to the front. If not, it refuses a profile last used by a newer major version
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_profile_version}}), because an older
   browser could damage it, and starts the program with a cleaned environment
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#clean_env}}) and `--no-remote`;
6. places the window on desktop 2, the browser's (`place`, by the process id).

Started by the assistant, it gets no address, though last time's windows and tabs still come back if the browser is set
to reopen them (the default):
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_address}} refuses an address then.

**When it is old.** The image carries `/usr/share/osyr/browser/release.json`, with the date Mozilla signed that release.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#condition}} calls the browser late when that was
more than `STALE_DAYS` (35) days ago, or when the date cannot be told. The person then gets a notice at login and each
time they open it, and `osyr sys status` has a line. It is never refused for its age.

| Command | What it does |
| --- | --- |
| `osyr update browser status` | its version and whether it is old |
| `osyr update browser notice` | the notice at login (the sway config runs it) |

The old words `osyr update other-browser` only answer `COMMAND_MOVED`.

**One placer for its window.** With `osyr app run "OSYR Browser" --desktop N`, `app.py` passes the desktop in
`OSYR_OTHER_BROWSER_DESKTOP` (`DESKTOP_ENV`) and the launcher is the **one placer** of its window
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#asked_desktop}} reads it; `place` moves the window
and then reads sway again to log where it is). `run` waits for the launcher (`LAUNCHER_WAIT`, 25 s) and only checks
where the window is: it never moves it a second time. A copy that is already running is only brought to the front, and
the result says `already_open`; with `--desktop`, `run` then moves its windows itself. `run` gives the program it starts
an environment with neither `OSYR_FRONT_WINDOW` nor (except for this launcher) `OSYR_OTHER_BROWSER_DESKTOP`. If the
launcher has not ended after that wait and a desktop was asked, no place is read, since it may still move the window:
the answer is the not-seen one (`window_seen` false, the hint names `osyr app where`), never `APP_MOVE_FAILED`. `place`
moves every window of the launcher's process, not only the first; when the browser is bringing back the windows of last
time it also waits for the later ones ([[the-box#other-browser-quit]]).

**Computers that had the downloaded copy.** From v0.69.0 to v0.76.0 each computer downloaded Mozilla's own Firefox to
`/home/.osyr/firefox`. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/oldfirefox.py}} removes that folder, and
nothing else, once the running system version is the kept one: until then a return to the previous version must still
find its copy. {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-old-firefox.service}} runs it, started when
`osyr-boot-ok` ends ([[updates#trial]]). The person's profile stays the same one; before a start the launcher takes out
of it the copy of OSYR's extension that those versions put there
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#remove_old_extension}}).

### What "the browser" means, and how links reach it {#other-browser-main}

People and models say "the browser" or "Firefox". Both mean OSYR Browser:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#said_browser}} recognises "the browser" in the seven
languages, its own name, "other browser", Firefox, Mozilla, and Firefox ESR, in any case. "Chrome" is not one of them: OSYR does not have that browser. A word more
("firefox beta") is not recognised, and the exact id or name of an installed program wins, so
`osyr app run firefox-esr` opens the one of the box. The answer then says what it is ("Firefox is OSYR Browser: it is
open on…"). `osyr app list` puts it before the other programs, with those names and its state, installed or not safe to
open (`other_browser_state`, which changes nothing). `osyr box install firefox` still works, but its hint says that OSYR
already has it.

"Open the browser", Super+O, Super+T, a link picked in a terminal, `osyr browser open` and the web links of other
programs all go to it, starting it if it is closed.

- **Links of other programs.** {{file:board/osyr/rootfs-overlay/etc/xdg/mimeapps.list}} names
  {{file:board/osyr/rootfs-overlay/usr/share/applications/osyr-link.desktop}} as the program for `http` and `https`
  links; it runs `osyr-other-browser --link ADDRESS`.
- **`--open ADDRESS`** is how the person's own requests from the browser tools' side arrive. When the browser cannot be
  started the launcher says why and ends with 1, and the caller answers `BROWSER_NOT_OPEN`.
- **A copy that already runs** is brought to the front and given the address as a new tab through OSYR's extension,
  because the browser is started with `--no-remote`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#hand_over}}; it waits up to `HAND_WAIT`, 8
  seconds, for the extension's host). If it fails, a notice asks to type the address in its window; the address is never
  put on the clipboard. `--open` then ends with `NOT_HANDED` (4).
- **One launcher at a time** looks for a running copy and starts one
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#start_lock}}, a lock file in the session's runtime
  folder), or two links at once would start two copies on one profile.
- **Addresses.** The launcher first makes the address plain ASCII
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#ascii_url}}). The host name may hold an underscore
  (names on a home network), and an `@` is refused only before the end of the host, not later in the path or the query.
- **The quiet mode** (the person spoke from another window) sets `OSYR_OTHER_BROWSER_STAY`: the browser is started or
  given the address without moving the person.

### Closing it in order, so its windows come back {#other-browser-quit}

*New in v0.75.0.* OSYR Browser opens the windows and tabs of last time again when it starts, unless the
person turns that off in its settings. A log-out or a power-off used to spoil it: every program got SIGTERM (the signal that asks a program to end) at the same
moment, and Firefox ESR 153 dies of it at once, without writing down its open windows. When its windows are closed one
after another, it ends by itself and saves them all. OSYR therefore closes its windows before the session ends, in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#quit_in_order}}:

1. it finds the person's own running copy (`_ours`: their process, this profile, the program in `/usr/lib/osyr-browser`). If
   there is none it returns at once;
2. it reads whether the last windows are to come back (`reopens`: yes, unless the profile's `prefs.js`, which it never
   writes, says otherwise) and, if so, keeps in memory the browser's own last save of them (`recovery.jsonlz4`);
3. it asks sway to close every window of that process, and waits as long as they go on closing (if sway is already gone, OSYR Browser is
   ending by itself, and SIGTERM comes only after 5 seconds, `NO_SCREEN`);
4. if no window closes for 3 seconds (`STUCK`), usually because a page asks "leave this page?", it sends SIGTERM, and
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#put_back}} puts the save from step 2 back in place of a later one that has
   only the windows left. What changed after that save is missing. For a person who does **not** reopen their windows
   it asks a second time before SIGTERM, because after an unclean end OSYR Browser would bring back windows they chose not
   to see;
5. it waits 15 seconds in all at most (`QUIT_WAIT`) and never sends SIGKILL. The log gets one line, with codes and
   counts only.

Three moments call it:

| When | Who calls it |
| --- | --- |
| "Log out" | `osyr-logout`, before sway ends ([[login-and-session#logout]]) |
| the desktop ended in another way | `osyr-session`, before it exits |
| the computer is turned off or restarted, however it was asked | the unit {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-other-browser-quit@.service}} |

The unit runs as the person, not as root, and does its work when it is **stopped**
(`ExecStop=osyr-other-browser --quit`, `TimeoutStopSec=20`). The user manager of each person who logs in brings one along
({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-other-browser.conf}}). The rest is only an order. systemd stops things in the
reverse of the order it starts them, so the unit starts after
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-session-end.target}}, and every login session
({{file:board/osyr/rootfs-overlay/etc/systemd/system/session-.scope.d/osyr-session-end.conf}}) and every text console comes before that
target. At a power-off OSYR Browser is closed first, while sway still runs, and the sessions are stopped after it.

**Gathering the windows again.** At the next start OSYR Browser opens each window on the desktop the person is looking at in
that moment. `launch` asks {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#restores}} before it starts the browser: will
windows come back, because of the setting or because the last end was unclean? If so, `place` goes on after the first
window until none has come for 4 seconds (`SETTLE`), 20 seconds in all at most, and moves each one, once, to the
browser's desktop. A window the person then takes elsewhere stays there.

Reopening the windows is a default of OSYR's build, not a policy: the person can turn it off, and OSYR never writes the
setting. The other windows
of the desktop, OSYR's own, have their own way of coming back ([[desktop#restore]]). Since v0.76.0 `osyr ui restore` also
starts the browser at login when it was open; a launcher started by the restore (`OSYR_OTHER_BROWSER_RESTORE`) with no address
shows no notice.

## What this does not do {#limits}

- The box is a convenience, not a full security wall: a program in it runs as the person and can change their documents.
  It cannot reach the session's bus, sway's control socket or the session's sound server, but it can open a window that
  looks like OSYR's own (sway draws no mark on it), and X11 programs of the box are not held apart from each other.
- Git run outside the box in a folder a program of the box could write runs what that program put in `.git/config` or
  its hooks; `docs/SECURITY.md`, section 4, has the full list of what the box can and cannot do.
- `osyr app type` cannot know whether a window asks for a secret except by its title.
- Programs in the box are not updated by OSYR's update ([[updates]]); `osyr box update` does it, and only when asked.
- When a window of the browser did not close in time, its windows come back as they were at the browser's last save,
  not at the last second; and if it does not end within the 15 seconds, OSYR does not wait longer.
- A security fix of the browser reaches a computer only with a new OSYR image; until then the notice about its age is all
  there is.
- The assistant reads a page of the browser or acts on it only with the person's yes ([[falken-apps#grants]]).
