---
id: desktop
title: The desktop: sway, the bar, the look and accessibility
short: Desktop & look
summary: The graphical session after login: sway and its configuration, the top bar, themes and accent colours, notifications, the clipboard history, screens, idle and accessibility.
order: 100
kind: piece
files:
  - board/osyr/rootfs-overlay/etc/sway/
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-tabkey
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/tabkey.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/display.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screen.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/outputset.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screenlayout.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/a11y.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-a11y-take
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-idle
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/notify.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-notices
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/switcher.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-switcher
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/restore.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/editkeys.py
  - board/osyr/rootfs-overlay/usr/share/osyr/edit-keys.bash
  - board/osyr/rootfs-overlay/etc/inputrc
  - board/osyr/rootfs-overlay/etc/bash.bashrc
  - board/osyr/rootfs-overlay/etc/profile.d/osyr-keys.sh
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clipboard.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-clipboard-pick
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-menu
  - board/osyr/rootfs-overlay/usr/bin/osyr-term
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-term-open-link
  - board/osyr/patches/foot/
  - board/osyr/patches/wmenu/
  - board/osyr/patches/bash/
  - board/osyr/rootfs-overlay/usr/bin/osyr-status
  - board/osyr/rootfs-overlay/usr/bin/osyr-screenshot
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fontcache.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-screenrec
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-recbar
  - board/osyr/rootfs-overlay/etc/osyr/theme/
  - board/osyr/rootfs-overlay/etc/xdg/
  - board/osyr/rootfs-overlay/etc/fonts/local.conf
  - board/osyr/rootfs-overlay/etc/osyr/inputrc
  - board/osyr/rootfs-overlay/usr/share/X11/
  - package/mako/
  - package/swayidle/
  - package/grim/
  - package/slurp/
  - package/wtype/
  - package/wl-clipboard/
  - package/wl-mirror/
  - package/wf-recorder/
  - package/inter-font/
  - package/jetbrains-mono-font/
  - package/noto-emoji/
  - scripts/look-preview.sh
  - scripts/look-preview/
commands: [ui, a11y, clipboard, screen]
commit: 981e7eb9
---

## Why this piece exists {#why}

After the login ([[login-and-session]]) the person needs a screen they can work on: windows, a bar with the time and
the battery, notifications, a clipboard, a way to change the screen's size or lock it, and, for people who cannot
read a screen or see it well, ways to make it speak or bigger. OSYR builds all of this from small standard [[glossary#wayland|Wayland]]
programs, and glues them together with a few OSYR programs. Two rules shape the glue:

- **Fixed text only.** When a command changes the look, the keyboard or the zoom, it writes a configuration file from
  tables inside the code. Nothing the person (or the assistant) types is copied into a file that [[glossary#sway|sway]] or [[glossary#foot|foot]] reads.
- **The system's file wins.** Each program is started with the system's own settings file (for example `osyr-term`
  starts foot with `/etc/xdg/foot/foot.ini`), so a file left in the home folder cannot replace it whole.

Words used here: **Wayland** is the protocol between programs and the screen; **sway** is a Wayland *[[glossary#compositor|compositor]]* (the
program that places windows and draws the screen) and the desktop of OSYR; **foot** is the terminal; **mako** shows
notifications; **swayidle** runs commands after the computer has been idle. The lock screen itself is in
[[login-and-session]].

## The map of this piece {#map}

| Job | Program | OSYR's part |
| --- | --- | --- |
| windows, keys, workspaces | sway | {{file:board/osyr/rootfs-overlay/etc/sway/config}} |
| Alt+Tab | sway's events | `switcher.py`, `osyr-switcher` |
| windows that open again at login | sway, foot | `restore.py`, `osyr ui restore` |
| copy, paste, undo, redo | foot, wmenu, bash | `foot.ini`, `editkeys.py`, `edit-keys.bash` |
| the bar | sway's bar | `osyr-status` |
| the look | sway, foot, mako, swaylock | `theme.py`, `osyr ui theme`, `osyr ui accent` |
| the chat's start screen | the terminal | `welcome.py`, `osyr ui welcome` |
| notifications | mako | `notify.py` |
| clipboard history | wl-clipboard | `clipboard.py` |
| screens | sway outputs, wl-mirror | `display.py`, `screenlayout.py`, `outputset.py` |
| idle, lock, sleep | swayidle, swaylock | `idle.py`, `osyr-idle` |
| screen recording | wf-recorder | `screen.py` |
| accessibility | sway, foot, mako | `a11y.py` |

:::map
:::

## sway and its configuration {#sway}

{{file:board/osyr/rootfs-overlay/etc/sway/config}} is sway's main file, in the syntax of the i3 window manager. It sets the Super key as
the modifier (`$mod`, Mod4), the terminal (`$term` is `osyr-term`), the keyboard (`xkb_layout es` and key repeat), the
touchpad, and Xwayland (a helper that lets old X11-only programs run; it starts only when one asks). Then it
includes the look, binds the keys, and starts the session's helpers:

- **Keys.** Super+Enter opens a terminal; Super+C the assistant; Super+D a launcher (`osyr-menu`); Super+O asks for an
  address or a search and opens it in OSYR Browser (`osyr-web-prompt`; Super+T in a new tab); Super+Shift+B opens OSYR Browser ([[the-box#other-browser]]); Super+V the clipboard history; Super+F1 the help; Alt+Tab the window switcher ([[desktop#switcher]]); Print Screen, Shift+Print Screen and Super+Shift+S screenshots ([[desktop#screenshots]]); Super+Space (held) speaks to
  the assistant; Super+Left and Super+Right show the tab before or after when the focused window is OSYR Browser's, and
  move the focus on any other window ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/tabkey.py}}: it sends the
  browser its own Ctrl+PageUp or Ctrl+PageDown, so it goes round at the first and the last tab); Super+Ctrl+L locks the screen; Super+Shift+E logs out (`osyr-logout`, which asks first and lists
  the open windows, [[login-and-session#logout]]); the volume and brightness keys call `osyr audio` and `osyr ui`. Keys
  marked `--locked` also work on the locked screen: brightness, volume and mute, answering or hanging up a call,
  stopping a screen or meeting recording, and reading the screen aloud (which, there, says only that the screen is
  locked).
- **Rules for windows.** OSYR Browser has no rule: its launcher puts its window on workspace 2;
  the windows of Falken applications (foot windows
  named `falken-view`) open without taking the keyboard, so the person can go on talking ([[falken-apps]]); the
  password vault's window and the meeting's question window float on top of every workspace. Super+A runs
  `osyr-voice ask`, the floating prompt (app id `osyr-ask`), which floats in the middle of the screen and never opens on
  the locked screen ([[voice-anywhere#prompt]]).
- **Start-up** (`exec` lines): `osyr clipboard watch`, `osyr screen layout watch` (below, Screens), `osyr ui restore watch` ([[desktop#restore]]), `/usr/lib/osyr/osyr-switcher` ([[desktop#switcher]]), `osyr a11y apply` (`exec_always`: at every start and reload),
  `osyr-idle`, `mako`, the restore of reminders and routines, the microphone level, the notice of an unkept update, the
  notice that the browser is old (`osyr update browser notice`),
  and last the console window, `osyr-console`, in a terminal titled "OSYR".
- **Extra files.** The config ends by including `/etc/sway/config.d/*` (the system's: only
  {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}}) and `~/.config/sway/config.d/*` (the person's, and the files
  OSYR's commands write there: `10-osyr-keyboard.conf`, `30-osyr-theme.conf`, `40-osyr-a11y.conf`,
  `50-osyr-displays.conf`). Files are read in that order, so a later one overrides an earlier one: high contrast
  (40) always wins over the look (30).

`osyr-session` starts sway ([[login-and-session]]). The packages come from [[glossary#buildroot|Buildroot]]'s own sway, [[glossary#cage|cage]], foot and
wlroots (see `configs/osyr_x86_64_defconfig`) and OSYR's small ones in `package/` (below).

## Alt+Tab: the window switcher {#switcher}

*New in v0.75.0.* Alt+Tab goes through all the windows of the session, on every desktop, the most recently used first;
Alt+Shift+Tab goes backwards, letting go of Alt goes to the marked window, and Escape stays where you are. sway keeps
no list of recently used windows and cannot tell when Alt is let go after another key was pressed, so one small service
per session does both: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-switcher}}, which runs
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/switcher.py}}.

- It follows sway's window events and keeps the order in which the windows had the focus.
- The two keys are `nop` bindings (they start no program): sway tells the service through its `binding` event.
- The first press shows the list as a [[glossary#layer-surface|layer surface]] that takes the keyboard (a minimal
  Wayland client of its own, drawn with Pillow in the look's colours, at most `MAX_ROWS` = 12 rows at a time). When the
  compositor says Alt is up, the chosen window gets the focus on its desktop; a full-screen window that would hide it
  leaves full screen.
- If the list cannot be shown, each press focuses the next window at once. A list left open is closed after
  `MAX_OPEN_SECONDS` (60) and nothing changes.

Windows in sway's scratchpad are not listed, nor are the bars; OSYR Browser's window is labelled "Browser". The keys are not `--locked`, and the service also asks the lock: nothing switches on a
locked screen. Switches and failures are traced as `alttab`, never with a window's title.

## Your windows open again {#restore}

*New in v0.75.0.* After a restart, or a log-out and a login, the windows that were open come back on their desktops,
floating or full screen as they were. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/restore.py}} is both the
service (`osyr ui restore watch`, started by sway) and the command. It is on unless the person turns it off.

It restores three kinds of window: **terminals** with the person's shell (each in its folder) and the windows of the
**Falken applications** that have a view (Notes, Agenda, Mail, Photos, Documents, Sheets, Slides, Diagrams, Contacts,
Music, Videos; [[falken-apps]]).

**The third kind: OSYR Browser** (since v0.76.0). Of it only this is kept: that it was open, and for each of its windows the desktop, order, floating, full screen and focus; no screen, title, address or profile. It comes after the terminals and views: its launcher ([[the-box#other-browser]]) is started once, with no address, in its quiet mode, and told the first window's desktop when that is a number (`OSYR_OTHER_BROWSER_DESKTOP`). The browser reopens its own windows and tabs, as it does by default unless the person changed that; once the launcher has ended, the new windows are moved to the kept desktops in the order they came, as far as there are both. It is not started while it runs already. If the launcher's check finds no browser installed, its windows are dropped without a notice. The terminals and views are finished first, the focus too; the whole browser phase takes at most 40 seconds (`BROWSER_WAIT`). The browser is never a window that could not be opened: no notice and nothing kept apart, and a window that comes late is still put on its desktop. This start shows no notice of any kind (`OSYR_OTHER_BROWSER_RESTORE`).

**What does not come back:** what was written or running in a terminal, unsaved text, calls, recordings, programs of
the box and other programs, and a photo or a mail chosen by its number in a list. The chat opens by itself.

| Command | What it does |
| --- | --- |
| `osyr ui restore [status]` | on or off, and how many windows are kept |
| `osyr ui restore on` | turn it on (the default); windows that could not be opened are dropped |
| `osyr ui restore off` | turn it off and delete what is kept |
| `osyr ui restore pause` / `resume` | keep what there is and record no changes / record again |
| `osyr ui restore forget` | delete what is kept; the next change is recorded again |
| `osyr ui restore now` | open what is kept and is not open already |

These commands are the person's: the assistant's parser does not have them (`PERSON_COMMANDS` in `ui.py`).

**What is kept**, in `~/.local/state/osyr/session.json` (mode 0600, with the copy before it beside it): for each window
its kind, desktop, screen, order, floating, full screen and focus, and either the terminal's folder or what the view was
asked to show (which can include search words and names of notes, events, contacts and documents). Never a window's
title, a web address or a command line. `osyr backup` leaves these files out ([[everyday-tools#backup]]).

**When it is saved:** 2 seconds after sway's last window event (`DEBOUNCE`) and every 30 seconds (`EVERY`). Fewer
windows than before are saved only after 10 seconds of quiet (`SHRINK`), and nothing once a log-out or a shutdown is
seen: windows that close as the computer goes off are not the person's choice.

**The restore** runs once, at the start of the desktop:

1. It waits for the screens to be put back ([[desktop#screens]]; the layout service leaves a mark), for an unlocked
   screen, and, while a new system version is on trial, for that version to be kept ([[updates#trial]]). A version
   that was not kept opens nothing and records nothing.
2. It opens the windows one at a time, without giving them the keyboard, and moves each to its desktop. A terminal
   whose folder is gone, or is not the person's, opens in the home folder.
3. The window that had the focus gets it back only if the person touched nothing meanwhile.
4. A window that could not be opened is kept in a file apart and tried again at the next login or by `now`.

:::why
The file is treated as untrusted: whatever it says, only three things are ever started, each with a fixed argument list and no shell: the launcher of OSYR Browser, OSYR's terminal, and a Falken view for one of the listed read requests. And if the desktop goes down
during a restore or within 30 seconds after it (`GUARD`), it is not repeated by itself at every login: a notice offers
`osyr ui restore now`, and nothing is recorded until the person decides.
:::

## Copy, paste, undo and redo {#editkeys}

*New in v0.75.0.* The same keys work in every window, terminals included: Ctrl+C copies, Ctrl+V pastes, Ctrl+Z undoes
and Ctrl+Y redoes what you type. In a terminal Ctrl+C also stops programs, so it copies only when text is selected (and
clears the selection); with nothing selected it goes to the program. Ctrl+Shift+C and Ctrl+Shift+V do nothing any more.
A plain drag of the mouse selects text also in a program that takes the mouse (vim, htop); clicks and the wheel still
go to the program, Alt+drag is the program's and Ctrl+drag selects a rectangle.

| Where | How it is done |
| --- | --- |
| terminals | `foot.ini` and two patches to foot ({{dir:board/osyr/patches/foot}}): `0003` adds the action "copy only with a selection" (a held key does it once), `0004` the option `drag-selects` |
| the prompts at the top of the screen (Super+D, Super+O, Ctrl+L) | a patch to `wmenu` ({{file:board/osyr/patches/wmenu/0002-same-editing-keys.patch}}): Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+Z, Ctrl+Y; Esc closes. A password input is never copied |
| the shell's prompt | {{file:board/osyr/rootfs-overlay/usr/share/osyr/edit-keys.bash}} |
| the chat and the floating prompt | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/editkeys.py}} |

- **The shell.** The terminal turns Ctrl+Z into "suspend" before the shell can read it, so `edit-keys.bash` switches
  that off while the prompt waits and on again before a command runs: Ctrl+Z still suspends a running program. The
  undo and redo need the shell's usual (emacs) keys. Every interactive [[glossary#bash|bash]] reads the file:
  {{file:board/osyr/rootfs-overlay/etc/bash.bashrc}} (which bash reads only because of
  {{file:board/osyr/patches/bash/0001-system-bashrc.patch}}), {{file:board/osyr/rootfs-overlay/etc/profile.d/osyr-keys.sh}}
  for login shells, the `.bashrc` OSYR gives each person, and the box's shell, which is handed the text
  ([[the-box]]).
- **Pasted text waits for Enter.** With [[glossary#bracketed-paste|bracketed paste]] a line break inside a paste does
  not run anything. {{file:board/osyr/rootfs-overlay/etc/inputrc}} turns it on for every program that reads lines with
  [[glossary#readline|readline]], and `/etc/osyr/inputrc` for the chat. In the chat, `chatline.py` handles typing and
  pasting while the assistant works ([[assistant#waiting]]).
- **Questions.** `fresh()` in `editkeys.py` drops what was typed or pasted before a question, so only keys pressed after
  it answer it. It waits for 350 ms of silence (`QUIET`), longer than the keyboard's repeat delay (`repeat_delay 300` in
  `/etc/sway/config`): a key pressed just before the question and still held sends nothing until its first repeat, and
  an Enter held that way would have answered yes to a `[Y/n]` question. A longer delay set by hand, or that of another
  computer typing over SSH, is outside this guard. Since v0.76.0 the same rule covers the first start, the hardware
  test, the console you get on leaving the assistant, password prompts and the call window (how the `osyr` commands ask
  is in [[osyr-cli]]).
A paste that is still arriving is dropped up to its end mark, until 3 s pass with no byte, or 6 s after its start.

## Screenshots {#screenshots}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-screenshot}} takes the picture with `grim`, saves it in
`~/Pictures/Screenshots` (the 50 newest are kept) and traces the result.

| How | What you get |
| --- | --- |
| Print Screen | the whole screen, saved and copied to the clipboard |
| Shift+Print Screen, Super+Shift+S, `osyr ui screenshot --area` | a rectangle chosen with the mouse (`slurp`), saved and copied; Escape cancels |
| `osyr ui screenshot` | the whole screen, saved |

Only one rectangle is chosen at a time, the choice ends by itself after 120 seconds, and one under 5 pixels takes
nothing. The command `osyr ui screenshot` (not the keys, which are the person's own) refuses while a password may be on
the screen or a call shows video; with `--area` it looks again once the rectangle has been chosen. The clipboard
history does not keep pictures ([[desktop#clipboard]]).

## The bar: osyr-status {#bar}

sway runs a status bar. In `/etc/osyr/theme/sway.conf` the bar's `status_command` is
{{file:board/osyr/rootfs-overlay/usr/bin/osyr-status}}, one long-running Python process that prints a line every 5 seconds (or at once
when it gets the signal SIGUSR1, which voice and key commands send). In the dark and light looks it speaks swaybar's
JSON protocol, with colours and blocks; in the classic look it prints the plain one-line status of before.
It shows, when relevant: the camera and microphone in use, `● ASK` while the real floating prompt is up (only for the
window the chat started, `ask.live_window`), the assistant (ready, starting or off for the local model;
the provider and its model for a remote one), how full the chat's context is, network, volume, battery, temperature,
free memory and the time. The network uses `osyr.net`, the same helpers as `osyr net status` (`net.connection()`: `ip`
and iwd's objects over D-Bus, 15 s each; a new reason why it could not tell goes once to the bar's log). The words come in the system's language
(`theme.bar_words`). A remote assistant is named by
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#remote_label}} ("VPS QWEN4 35B": the provider and a short
model name, `short_model()`), which the chat's start screen uses too, so both name it the same way.

## The look: themes and accent {#look}

Four looks exist: `dark` (the default), `light`, `contrast` (high contrast) and `classic` (the old green phosphor,
bar at the bottom). There are eight accent colours (`blue`, `green`, `teal`, `orange`, `pink`, `purple`, `amber`,
`phosphor`). The person's choice lives in `~/.config/osyr/theme.conf` (`THEME=`, `ACCENT=`), written by
`osyr ui theme` and `osyr ui accent` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#theme_cmd}} and
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#accent_cmd}}); the installer also writes it, from the
stick's own, for the disk's first person ([[install-and-first-start#carry]]). `contrast` is not stored in `theme.conf`: it is the accessibility switch
(`osyr a11y contrast`) over one of the other looks, and `theme.effective()` combines them.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py}} holds the tables: `PALETTES` (colours of dark and light), `ACCENTS` (a colour for dark and one
for light), `ANSI` (the terminals' 16 colours), fonts (`UI_FONT` Inter, `TERM_FONT` JetBrains Mono, `MONO_FONT`
DejaVu Sans Mono) and the classic values. From these one function, `sway_text`, produces the text of sway's look
section; the default look's text is the file {{file:board/osyr/rootfs-overlay/etc/osyr/theme/sway.conf}}, between "generated" markers, and
a test checks that the file equals what the function writes. When the look changes, `apply_session`:

1. writes `~/.config/sway/config.d/30-osyr-theme.conf` (`write_sway`, through `atomic_write`: a temporary file then a
   rename, so a half-written file never exists; `changing()` takes a lock so two changes at once both stay);
2. rewrites the accessibility file, whose bar font follows the look;
3. reloads sway (bar included) when a file changed, and updates the gaps and borders of windows already open;
4. unless high contrast is on, recolours the open terminals with the standard colour escape sequences (OSC 4, 10, 11, 12) written to their own
   terminals (`recolour_terminals`);
5. tells [[glossary#mako|mako]] which mode to use (`makoctl mode`, `mako_mode`).

New terminals get their colours from `osyr-term`, which gives foot the palette as `-o` options. The lock screen reads
the same file ([[login-and-session]]). After each change `login.sync_later` copies the look to the login screen's
mirror ([[login-and-session#login-py]]). Outside a graphical session the change is saved and the command says "(from
the next login)".

### Fonts {#fonts}

Inter (interface) and JetBrains Mono (terminals) are single variable font files fetched by Buildroot packages
({{file:package/inter-font/inter-font.mk}}, {{file:package/jetbrains-mono-font/jetbrains-mono-font.mk}}); Noto Color
Emoji comes from {{file:package/noto-emoji/noto-emoji.mk}}. {{file:board/osyr/rootfs-overlay/etc/fonts/local.conf}} tells fontconfig that the
name "Inter" means "Inter Variable", and that DejaVu Sans Mono and then the colour emoji font are the fallbacks for
characters a font lacks. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fontcache.py#refresh}} runs `fc-cache` once after each new image (at login, from
`osyr-skel-sync`), because an updated image's new fonts had gone unseen behind a stale cache.

## The chat's start screen {#welcome}

What the chat shows when it opens is chosen like the look: `osyr ui welcome summary|greeting|brand`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#welcome_cmd}}), saved per person in
`~/.config/osyr/welcome.conf` (`WELCOME=`) and read strictly: anything else is `summary`, the default. `summary` greets
the person by the time of day and always shows three cards, also on a new, empty computer: TODAY (the next agenda
entries, or "Nothing today or tomorrow" and an example request), MAIL (the new mails of the local copy, or "Nothing new"
and when it was last checked, or "Not checked yet"; with no account, "No mail account yet" and `/mail account`) and THIS COMPUTER (the
assistant that answers, the network, the battery when there is one, the version or an update waiting); `greeting` shows four example requests; `brand` shows OSYR in block letters and
only the claims that are true on this computer (an encrypted home, no online account needed). The chat draws it with
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#screen}}.
- **Claims about privacy only when strictly true.** "Your conversations stay on this computer" and "Local model" are
  shown only when the chat's `strictly_local()` says so: the local model is the chosen assistant, no second provider
  is set up, and the chat is not on the local model only because the outside one failed. Otherwise the footer just
  names who answers.

- **Local data only, in half a second.** `Gather` reads each card in a thread of its own as soon as the chat starts,
  from what is already on the computer (the agenda's file through the Agenda application's reader, the mail folder
  and Mail's index, `power.battery()`, the update check's stored answer) and, in a thread of its own,
  `net.connection()`: two local programs (`ip`, and busctl asking iwd) with 1 s each (`NET_TIMEOUT`), never a request
  out; what it cannot tell is no line, never "Offline". What is not ready 0.5 s later is left out; a card that fails
  is left out and traced in the chat's log (`welcome_card`), and so is why a part could not be told (`partial`).
- **One name for the assistant.** The card and the footer name it with
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#assistant_label}}: a remote provider as the bar names it.
  The bar names no local model; the card names it by the short name of the file `llama.conf` gives (read, never asked
  of the server), and the footer says "Assistant on this computer".
- **One rule for the assistant's dot.** The bar and the footer under the prompt draw the same dot, worked out by {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#dot_tone}}: green when {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#local_only}} says nothing is set up to send a conversation out (the local model is the chosen assistant and there is no second provider); amber for an outside provider, for a second outside provider (the bar says "Assistant ready (+ server)", the footer "Assistant on this computer + server") and, in the bar, while the local model starts; red when the assistant does not answer. The footer makes no network call, so an outside provider is amber there (the bar alone goes red when it stops answering) and the footer is red when the chat fell back to the local model. In high contrast the dot is always yellow and the words say it. `strictly_local()` is `local_only()` plus "not on a fallback".
- **Redrawn on resize.** The start screen is drawn again when the window changes size at the first, empty prompt (`REDRAW` in `osyr-chat`), and the cards are read again, so a mail account saved meanwhile shows. If anything else was written to the screen at the start (a notice, the news) it is not redrawn, which would lose it. The mail account window the chat opens (`held_command`) says "Press Enter to close this window" and closes on Enter, in the system's language.
- **Calm, and never empty.** At most three lines under each label (`LINES`). A card line is a `Line`: too long for its
  box, it says the same in fewer columns (`short`: "Free today", "Bat 64 %"); a dim hint wraps over the free rows
  (`fit()`). Never cut: the battery (a long wifi name gives way, `fit_one()`), `/update` and `/mail account`; under 70
  columns `one_line()` cuts the other parts first and then leaves the battery out before an update notice. "Shall I read it to you?" is offered only when a card has something to read
  (appointments, new mail).
- **Text, not pictures.** Boxes are Unicode lines measured in terminal cells (`width()`: accents take one cell, CJK
  two), so borders stay straight with any name. Under 70 columns the cards become plain lines. `Style` takes the
  colours from the look: the accent in dark and light, only bold and the terminal's colours in high contrast and
  classic, nothing without a colour terminal.
- **Seven languages** in `TEXTS`. The classic look still types its old banner and a film quote first.

## Terminal, launcher and small programs {#small}

| Program | What it does |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/bin/osyr-term}} | starts foot with `/etc/xdg/foot/foot.ini` and the person's contrast and font size (`a11y.foot_command`); if anything fails it still opens plain foot. Its programs are ordinary ones when memory runs out (100, [[login-and-session#memory]]), except in the chat's own terminal |
| {{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} | foot's settings: font, padding, scrollback of 5000 lines, the dark palette; OSC 52 (a program reading or filling the clipboard) off and the terminal's own notices showing nothing, and the copy, paste and drag keys of [[desktop#editkeys]], because a program of the box runs in foot too ([[the-box#terminal]]); `pipe-visible` bound to a key no keyboard has (for reading aloud) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-term-open-link}} | what foot runs when a person picks a link in URL mode (`[url] launch` in `foot.ini`). Only `http://` and `https://` go on (foot hands a `file:` link over as a bare path, which the browser would search for on the web); an address with a space, a backslash, a character that does not show, a non-ASCII character, or more than 2000 characters is refused. Before anything opens, a prompt (`osyr-menu`) names the site ("not secure" for plain `http`) and holds the whole address as its only item: Enter opens it with `osyr browser open --target=ADDRESS --new-tab` (in OSYR Browser), Esc leaves, and typed text opens nothing. Every refusal is a desktop notice, because foot sends the program's output nowhere |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-menu}} | `wmenu` (or `wmenu-run` with `--run`) with the look's colours and font from `theme.menu_args`; if that fails, the classic colours. What it starts takes an ordinary program's place when memory runs out (100) |
| {{file:board/osyr/rootfs-overlay/etc/osyr/inputrc}} | the keys of the assistant's line editor (with undo and bracketed paste), read instead of `~/.inputrc` so a file in the home cannot change what a key types |
| `usr/share/X11/locale/` | the Compose table of libX11 (MIT licence), without which dead keys (accents) do not work with the Spanish layout |

**Links in a terminal without the mouse** (v0.74.0). A program that prints a long link wrapped over several lines (a sign-in
link) leaves the mouse no way to select it, and the mouse is the one thing the text of a terminal cannot be trusted
with: a program chooses the text. So `foot.ini` binds Ctrl+Shift+Y (`show-urls-copy`) to foot's URL mode, which puts a
letter label on every link on the screen; typing a label copies that link to the clipboard. Ctrl+Shift+O is foot's own key
for the same labels, and opens the link through `osyr-term-open-link` instead. Both are the person's own key presses and
foot does the copy itself, so the OSC 52 decision above stays: a program still cannot read or fill the clipboard. Two
of the patches to foot ({{dir:board/osyr/patches/foot}}) make the labels honest: `0001` makes each label carry the address the link really goes to
(the text a program prints for a link can say one address and point to another), and `0002` moves a label to the left
when the window's right edge would cut it. [[build-and-image#externalmk]] applies them. The labels can still cover each
other, which is why the opener asks first with a prompt that cannot be covered. The security reasoning is in `docs/SECURITY.md`, "The terminal".

## Notifications {#notify}

**mako** shows notifications; its settings are {{file:board/osyr/rootfs-overlay/etc/xdg/mako/config}}: the dark look by default, and the other
looks as *modes* (`theme-light`, `theme-classic`, and `a11y-contrast`, which comes after them so it wins). Critical
notices stay until closed. The camera's and the recording's notices go on the overlay layer, above full-screen
windows. One more mode, `call-share`, hides every other notice while a private call shares the whole screen.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/notify.py}} sends them without libnotify: `send()` calls `org.freedesktop.Notifications.Notify` through
`busctl`; a `replace` tag lets a new notice take the place of the old one. For several people on one computer it adds
`send_to_user` and the **administrators' queue**: `send_to_admin` shows an update or health notice to the person on
screen if that person is an administrator; otherwise `queue()` keeps it as a small file in `/var/lib/osyr/notices`
(at most 50). {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-notices}} (`osyr-notices show`, started by `osyr-session`) shows and removes
them when an administrator logs in; for anyone else it does nothing.

## Clipboard history {#clipboard}

`osyr clipboard watch` (started by sway) runs `wl-paste --watch osyr clipboard record`. Every text copy goes through
`record` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clipboard.py#record}}, which keeps the newest 30 (`MAX_ENTRIES`) in
`$XDG_RUNTIME_DIR/osyr/clipboard-history.json`, mode 0600, lost at logout unless `osyr clipboard history keep on`
(then `~/.local/share/osyr/clipboard-history.json`).
It never keeps a copy that looks like a password: one the source marks (types with "password", "sensitive" or
"secret" in the name), one made while a password manager's window has the focus (`MANAGERS`), or a single word shaped
like a key (`looks_secret`; it may skip an innocent word, which is the cheaper mistake). Texts over 100,000
characters and images are not kept. Super+V runs {{file:board/osyr/rootfs-overlay/usr/bin/osyr-clipboard-pick}}: it lists the history in the
launcher and puts the choice back on the clipboard; you then press Ctrl+V. (In this list Ctrl+C picks the entry, like Enter: its line is shortened, the entry is whole.) The assistant never gets the history except
through the chat's clipboard tool with short previews, and the `osyr clipboard` commands are refused to it.

## Screens {#screens}

`osyr ui display` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/display.py}}) lists, switches on and off, sets the resolution or scale, extends or mirrors
displays. It reads sway's outputs (`swaymsg -t get_outputs`) and applies each change at once (checked: see "Sway's yes is
not trusted" below); it also remembers it per monitor model (make, model and serial) in
`~/.config/sway/config.d/50-osyr-displays.conf`, so a monitor plugged in again comes back as it was. A setting that did not
take is not written there. A mode the screen does not offer is refused before sway is asked (`UI_BAD_MODE`): sway would
answer yes and fall back to the screen's preferred mode. sway cannot mirror, so `mirror` runs **wl-mirror**, a full-screen window on the target
display that copies the source. `osyr ui brightness` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py}}) asks [[glossary#logind|logind]] to set the backlight (never below
5 %: a black screen with no easy way back). `osyr ui keyboard` writes the keyboard file and tells sway at once; the
text console keeps the layout chosen at first start on purpose, because a passphrase typed with one layout cannot be
typed with another. `osyr ui clock` chooses a 12- or 24-hour clock for the bar and the lock screen.

### Sway's yes is not trusted {#verified}

*New in v0.72.0.* On the owner's
2014 laptop (an AMD graphics chip with the `radeon` driver, which has no atomic modesetting), sway answered
`success: true` to `output HDMI-A-1 position 1366 0`, its own log said the change failed, and `get_outputs` still showed
the old place. The remembered layout was put back without effect and the watcher then saved the wrong arrangement.
Since then every output setting that OSYR's own code sends goes through one function,
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/outputset.py#change}}: the remembered layout put back, every writer of
`osyr ui display`, `osyr screen on|off` and the accessibility zoom. Its steps:

1. It sends the commands; a command that sway refuses with an error is left alone and reported.
2. It looks at `get_outputs` again (up to `PATIENCE` = 1.5 seconds, because sway carries a command out a moment after it
   answers) and compares what was asked (on or off, mode, scale, transform, position) with what is there (`matches`). A
   mode is compared with the one sway picks from the screen's own list: the closest refresh rate of that size.
3. What did not take is sent **once more, inside a power sequence** that worked when done by hand: the power of every
   other lit screen off, `POWER_OFF_WAIT` (1 s), the commands, `CHANGE_WAIT` (2 s), their power back on (always, in a
   `finally`, and never to a screen that a `disable` of the sequence just turned off). The power is then read back: a
   screen still dark gets one more `power on`, and if it stays dark the log says `POWER_STILL_OFF`. The screen left lit
   is the first external one among those that did not take. With no other lit screen, the screen's own power is cycled
   instead; the code says that variant is untested on hardware.
4. It looks again and answers with a word: `DIRECT` (it took at once), `RECOVERED` (it took in the sequence), `FAILED`
   or `BUSY`. It never loops and never runs more than one sequence per call.

The answers a person or the assistant gets: `osyr ui display` says `SCREEN_NOT_CHANGED` ("the screens did not change,
nothing was saved", with the way out: unplug the monitor's cable and plug it in again, or restart with it connected);
`osyr screen on` says `SCREEN_NOT_ON` and `osyr screen off` says `SCREEN_NOT_OFF`; the zoom says `SCREEN_NOT_CHANGED` too
(below). A change that only needed the second try is just logged (`RECOVERED`).

Two processes must not run the sequence at once, and the watcher (below) must not save the half-done state. So every
change holds one `flock` on `screen-change.lock` in the session's own runtime folder (`$XDG_RUNTIME_DIR/osyr`); uses
inside one process are one. A change that cannot get it within `LOCK_WAIT` (15 s) sends nothing and answers `BUSY`: the
commands say `SCREENS_BUSY` ("Another change of the screens is running; nothing was changed"). Two small files in the same
folder carry facts between processes: `screen-failed.json` (the process id and a deadline `FAILED_KEEP` = 30 s ahead on
the machine's monotonic clock) says a change failed, and `screen-dark.json` lists the screens a sequence powered off,
until their power is back. If a sequence is cut short (SIGTERM is turned into an exception during it, so the `finally`
runs; SIGKILL cannot be), the list stays, and `recover_dark()` powers those screens on at the watcher's next start and
whenever no screen is lit (`DARK_RECOVERED`). Screens dark with no such list are the idle program's blanking
(`output * power off`, [[desktop#idle]]) and are left alone. The files are read as untrusted: they must be regular files of
the same user, small, and not links.

**The layout of the screens.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screenlayout.py}} (`osyr screen layout`)
remembers, for each *set* of connected screens, what the person made: every screen on or off, its mode, scale,
rotation and position, and which desktops (sway workspaces) are on which screen. A screen is known by its make, model
and serial number from `swaymsg -t get_outputs` (its connector name, such as `eDP-1`, when those are empty or
"Unknown"); a set is the sorted list of them, so a laptop alone and the same laptop at a desk with its monitor are two
layouts. The service is `osyr screen layout watch`, started by the sway configuration. It puts the remembered layout
back at the start of the desktop and whenever a screen is plugged in or removed, and it follows sway's own `output`
and `workspace` events (`swaymsg -t subscribe`), so every way of changing a screen is seen: `osyr ui display`, a
`swaymsg` command, or a desktop moved by hand. A burst of events is one save, taken `DEBOUNCE` (1.5) seconds after the
last (a change of the screens by OSYR itself holds the lock above, and the watcher does not save while another process holds
it: `WAIT_OWN_CHANGE`, and it looks again after the next quiet). `osyr ui display` also asks for a save at once (`note_change`), so a change is kept even when the watcher is not
running. The tick that sees a plug or an unplug applies the remembered layout of the new set and never saves first,
because sway's own placement of the desktops is not the person's choice; a `swaymsg reload`, which OSYR itself does for
the theme and the zoom, is taken the same way.

The remembered layout is put back through `outputset.change` too. If that change FAILED (its own, or another process's
`screen-failed.json`), what sway shows then is not the person's choice: while the screens stay exactly so, the watcher
saves nothing and logs `KEPT_AFTER_FAILED`, and the first change the person makes after it is saved as usual. If another
process held the lock and nothing was sent, the layout is put back again after the next quiet (`BUSY`).

Two rules keep it safe. A remembered layout that would turn every connected screen off is never applied (that part
is ignored), and after every apply, if no screen is on *and lit* (on with its power on), the screens OSYR itself darkened
get their power back and, if that is not enough, the internal one (`eDP`, `LVDS` or `DSI`) or else the first that is off
is turned on (`NONE_ON_FIXED`; `NONE_LIT` when screens are on, none is lit and OSYR can do nothing). And the file is untrusted: the state is `~/.config/osyr/screen-layouts.json` (0600, written whole and moved
into place; at most `MAX_SETS` = 16 sets, the one used longest ago is dropped), every field is checked on reading,
the sway commands are built as lists of arguments and never through a shell, and a file that is not ours or cannot be
read is set aside as `screen-layouts.json.bad`. When a screen appears that sway shows connected but inactive (seen on a
2014 laptop whose graphics driver refused to light a monitor plugged in with the session open), the watcher tries
once, for that appearance, the power sequence of `screencmd.bring_on` (below, now `outputset.change`), unless the remembered layout says the
screen is off (`Watcher.hotplug`). `osyr screen layout [show]` tells what is remembered for the screens
connected now and `osyr screen layout forget` forgets it; the log line has counts and the screens' make and model, never
a serial number or a workspace's name. The checks are in `tests/screenlayout_cases.py` (a pretend sway) and the
`[screen-layout]` section of `tests/vm-checks.sh` (the image's real sway, with its one virtual screen).

**Screens by name.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py}} is `osyr screen list|on|off|move`:
the person (or the assistant, by voice) names a screen in plain words, "laptop" (the internal one), "monitor",
"monitor 2", or sway's own name (`HDMI-A-1`). `list` gives each screen's short name, on or off, size and desktops; `off`
never turns off the last screen that is on; `move DESKTOP WHICH` moves a desktop (or `all`) to that screen. These are
reversible, so the assistant runs them without a question. They change sway at run time only (nothing is written to
the file of `osyr ui display`), and the watcher saves them as the person's choice. `on` checks that the screen really
came on; {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py#bring_on}} now asks `outputset.change` for it
(the sequence above: other screens' power off, one second, enable, two seconds, their power back on, always in a
`finally`). If that fails too, the answer is `SCREEN_NOT_ON`, never "done"; `off` is checked the same way
(`SCREEN_NOT_OFF`); and when another change holds the lock both say `SCREENS_BUSY`. `off` also refuses when the screen is the last one *lit*, not only the last one on (`SCREEN_LAST_ON`). The log has connector names and counts
only (`screen output`: `ON_RETRY`, `ON_RECOVERED`, `ON_FAILED`, and with a prefix for the caller: `LAYOUT_`, `DISPLAY_`, `ZOOM_`, `HOTPLUG_`, `FALLBACK_`;
`POWER_STILL_OFF`, `DARK_RECOVERED`, `SCREENS_BUSY`).

## Idle, lock and sleep {#idle}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py}} holds the settings, and {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} does the work:

| Command | Setting (in `~/.config/osyr/idle.conf`) | Default |
| --- | --- | --- |
| `osyr ui lock [minutes\|off]` | `LOCK_MINUTES` (1-240) | 20 |
| `osyr ui screen-off [minutes\|off]` | `SCREEN_OFF_MINUTES` (1-240) | 5 minutes after the lock |
| `osyr ui suspend [minutes\|off] [--battery\|--plugged]` | `SUSPEND_BATTERY_MINUTES`, `SUSPEND_PLUGGED_MINUTES` (5-480) | 30 each |
| `osyr ui suspend now` | none: sleeps at once | n/a |
| `osyr ui lid [suspend\|lock\|nothing] [--plugged]` | logind's, in `/etc/systemd/logind.conf.d/50-osyr-lid.conf`, written by a root helper; on battery the lid always suspends, only `--plugged` may lock or do nothing | suspend |

The file holds plain numbers only. `osyr-idle` reads it with `sed` (it never runs it), builds a **swayidle**
command line from it and `exec`s it; when a time changes, `idle.relaunch` starts swayidle again. Turning the lock
off needs the administrator's password. swayidle is built by {{file:package/swayidle/swayidle.mk}}.
The root helper behind the lid setting is called through {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#run_helper}}: `sudo -n` with no password, one JSON line back, and a failure answer (`ADMIN_FAILED`) if it cannot run or does not answer within `timeout` seconds (60 by default; other commands that need the same helper, such as `osyr bt reset`, pass a longer one, 150 against the helper's own 120).
Before suspending automatically, `osyr-idle suspend` asks `osyr ui idle-busy`, which refuses while a call, a screen or
meeting recording, voice recording, an update being written, or a program's sleep inhibitor is active
(`idle.busy`). A virtual machine never sleeps by itself. How the lock then happens is told in
[[login-and-session#lock]].

`osyr ui suspend now` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#suspend_now}}) puts the computer to sleep immediately. It runs `sudo -n /usr/bin/systemctl suspend`, the one command that `/etc/sudoers.d/zz-osyr-power` lets every person (the members of `osyr-people`) run without a password; the image has no polkit, so plain `systemctl suspend` answers "Access denied". The screen is locked by `osyr-sleep-lock.service`, which runs before every sleep ([[login-and-session#lock]]). The command returns when the computer wakes. With `--battery` or `--plugged` it answers `USAGE`; if sleeping fails it answers `SUSPEND_FAILED`.

## Screen recording {#recording}

`osyr screen record start|stop|status` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screen.py}}) records with **wf-recorder**
({{file:package/wf-recorder/wf-recorder.mk}}); `--area` uses **slurp** ({{file:package/slurp/slurp.mk}}) to choose a
region. The rules, from the module itself: a red band must be on screen the whole time (a second sway bar,
`osyr-rec`, defined in {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}} and kept right by
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-recbar}}); if it cannot be shown, nothing is recorded; and if it stops being shown, the
recording stops after a few seconds. The limit is 30 minutes by default and 240 at most, and it stops when under 1 GiB
is free. The video is a `.webm` in `~/Videos` (VP8 and Opus: no H.264, for licence reasons); the frame rate depends
on the processor. With more than one screen on, the screen with the focus is recorded (the first one when none has
it). The recorder is its own program, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-screenrec}}, which outlives the command.
`osyr-recbar`, woken after swaybar had stopped it while the band was hidden, lets one round pass before it judges, so
it does not hide the band of a recording that is just starting. The same band also shows during recorded meetings and private calls with camera or screen sharing.

## Accessibility {#a11y}

`osyr a11y` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/a11y.py}}) has `read`, `stop`, `zoom`, `contrast`, `font`, `apply` and `status`. Settings are in
`~/.config/osyr/a11y.json` (`zoom`, `contrast`, `font`).

- **Zoom** (1.0 to 3.0) multiplies each screen's own scale; the base scale is remembered per session. The scales go
  through `outputset.change` like every screen setting ([[desktop#verified]]); if a screen did not take its scale the
  command answers `SCREEN_NOT_CHANGED` ("the zoom is saved, but the screens did not change; it comes with the next
  login"), and `SCREENS_BUSY` when another change of the screens was running.
- **Contrast** writes `~/.config/sway/config.d/40-osyr-a11y.conf` (fixed text and numbers), reloads sway, signals the
  open terminals to switch palette, and sets mako's mode `a11y-contrast`.
- **Font** (8 to 32, steps of 2) changes the terminals and the bar.
- **Read** speaks the focused window or, with `--selection`, the selected text. The source depends on the window
  (`kind`): a terminal hands over its visible text by foot's `pipe-visible` key, which `a11y` presses with `wtype`; a
  nonce file makes sure a late answer of an earlier reading is not taken
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-a11y-take}}); any other window, OSYR Browser's included, is
  written out in the background by the local vision model. At most 8,000 characters are said. Before such a picture is
  taken, the rule of every picture of the screen applies: while a password may be on it (the vault's window, a password
  shown, a browser page the vault filled) or a call shows video, `read` refuses (`A11Y_HIDDEN`), because a page can draw
  the password it was given.

:::why
What is read aloud goes from the screen to the voice and never to the model: the command answers only with counts, and
its trace holds the same counts. On the locked screen `read` says only that it is locked
(`lockscreen.is_locked`, `lockscreen.spoken`), never what is behind it.
:::

## The Wayland helper packages {#packages}

Small programs built from `package/` by Buildroot (how a package is built: [[build-and-image]]): {{file:package/mako/mako.mk}}
(notifications), {{file:package/swayidle/swayidle.mk}} (idle), {{file:package/grim/grim.mk}} (screenshots),
{{file:package/slurp/slurp.mk}} (pick a region), {{file:package/wtype/wtype.mk}} (type and press keys through a
virtual keyboard; the reader and `osyr app type` use it), {{file:package/wl-clipboard/wl-clipboard.mk}} (`wl-copy`,
`wl-paste`), {{file:package/wl-mirror/wl-mirror.mk}} (mirror a display), {{file:package/wf-recorder/wf-recorder.mk}}
(record), and the three font packages above.

## Previewing the look {#preview}

{{file:scripts/look-preview.sh}} (with {{dir:scripts/look-preview/}}) builds PNG pictures of every look from the real
configuration files, in a Docker container with sway running headless. It needs Docker and is not part of the image or the
tests; the pictures are for the documentation.

## What this does not do {#limits}

- The look changes only fixed, listed values; there is no custom colour or font.
- Zoom and contrast apply to the running session; outside one they take effect at the next login.
- The clipboard keeps text only, and may drop an innocent single word that looks like a key.
- The windows that open again are terminals and the assistant's views only, without what was in them.
- Reading aloud works for terminals and, slowly, other windows (the browser's too) by the vision model; it does not read
  what is behind a lock.
