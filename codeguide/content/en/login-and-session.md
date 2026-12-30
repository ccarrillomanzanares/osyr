---
id: login-and-session
title: The login screen, the session and the lock screen
short: Login & session
summary: Who logs in and how: osyr-getty on tty1, the greetd login screen drawn in a terminal, the PAM stacks, osyr-session starting sway, the person's own services once the home is open, logging out, and the lock screen.
order: 40
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py
  - board/osyr/rootfs-overlay/etc/greetd/osyr.toml
  - board/osyr/rootfs-overlay/etc/pam.d/greetd
  - board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter
  - board/osyr/rootfs-overlay/etc/pam.d/login
  - board/osyr/rootfs-overlay/etc/pam.d/system-auth
  - board/osyr/rootfs-overlay/etc/security/faillock.conf
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-locked
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-sync
  - board/osyr/rootfs-overlay/usr/bin/osyr-session
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-logcap
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logcap.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console
  - board/osyr/rootfs-overlay/usr/bin/osyr-logout
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py
  - board/osyr/rootfs-overlay/etc/profile.d/osyr-home.sh
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-user-units
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py
  - board/osyr/rootfs-overlay/etc/systemd/user-preset/10-osyr.preset
  - board/osyr/rootfs-overlay/etc/osyr/greeter/
  - board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/
  - board/osyr/rootfs-overlay/etc/systemd/system/user-970.slice.d/
  - board/osyr/rootfs-overlay/etc/systemd/logind.conf.d/osyr-greeter.conf
  - board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-greeter.conf
  - package/greetd/
  - scripts/login-preview.sh
  - scripts/login-preview/
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-lockimage
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-sleep-lock
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-sleep-lock.service
  - board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/osyr-sleep-lock.conf
  - board/osyr/rootfs-overlay/etc/swaylock/config
  - package/swaylock/
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/memorder.py
  - board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-memorder.conf
  - board/osyr/rootfs-overlay/etc/systemd/user.conf.d/
  - board/osyr/rootfs-overlay/etc/systemd/user/
  - board/osyr/rootfs-overlay/etc/systemd/oomd.conf.d/
commit: 5207964c
---

## Why this piece exists {#why}

After the computer starts, someone has to decide who is allowed to use it, and then start that person's desktop. On
OSYR this has to work in three different situations:

- on the **USB stick**, where there is one person, `osyr`, and no password: the desktop should simply appear;
- on an **installed disk**, where every person has a password and an encrypted home ([[people-and-homes]]): a login
  screen must list the people, check the password and hand it on to the program that opens the home;
- when something **breaks** (no graphics card, the graphical screen crashes): there must still be a way in.

A second job sits next to the first: when a person leaves the desk, or the computer sleeps, the screen must lock, and
the locked screen must say what to do.

The design is a chain of small programs, each doing one job and trusting as little as it can. The whole event, step
by step, is told in [[when-you-log-in]]; this chapter explains each piece of the chain and where it lives.

## The chain at a glance {#chain}

| Piece | File | Runs as | Job |
| --- | --- | --- | --- |
| `osyr-getty` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}} | root | decides how people log in on tty1, starts greetd, watches it, falls back to the text login |
| greetd | {{file:package/greetd/greetd.mk}} | root, then the person | the login daemon: talks to PAM and starts the session |
| `osyr-greeter` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} | `osyr-greeter` | the screen itself: cage and foot, the list of names, the password field |
| `login.py` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} | both sides | what the screen and the consoles share: the look, the words, the greetd client |
| PAM stacks | {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} and others | inside greetd | check the password, count failures, open the session |
| `osyr-session` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} | the person | the first program of the session: notices, then sway |
| `osyr-console` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} | the person | the window sway opens first: first-start questions, then the assistant |
| the lock screen | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py}}, swaylock | the person | the screen when idle or asleep |

### Words used here {#terms}

- **tty1** is the first text console. On OSYR it is where the login is shown, even when the picture on it is
  graphical.
- **greetd** is a small login daemon. It does not draw anything: a separate program (the "greeter") asks it, over a
  local socket, to log someone in.
- **PAM** is the Linux library that runs the checks of a login: a list of modules in a file under `/etc/pam.d/`.
- **cage** is a minimal graphical display that shows one program full screen. **foot** is a terminal. The login
  screen is a text program drawn inside [[glossary#foot|foot]] inside [[glossary#cage|cage]].
- **sway** is the desktop ([[desktop]]); **swaylock** is the program that locks it.

## Deciding how to log in: osyr-getty {#getty}

On a normal Linux, a program called `agetty` shows "login:" on [[glossary#tty1|tty1]]. OSYR changes that with a systemd drop-in,
{{file:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/autologin.conf}}: it runs `osyr-getty` in
place of `agetty`, with `Restart=always` and `RestartSec=0`, so when it ends systemd starts it again at once. This is
how the login screen comes back after a person logs out.

`osyr-getty` is a shell script. Its first decision is **installed or not**: the disk counts as installed when
`/etc/osyr/install.conf` exists or `/etc/fstab` mounts `/home`.

- Not installed (the USB stick): it runs `agetty --autologin osyr`. This is the old behaviour, unchanged.
- Installed: always a password, with one person or several.

For an installed disk it then chooses the screen (`screen_choice`): graphical, or the text login with a reason. The
text login is chosen when the kernel line has `osyr.login=text`, when a graphical failure already happened at this
start (`/run/osyr/greeter-failed`), when [[glossary#greetd|greetd]], the greeter, cage, foot or the config are missing, when the
`osyr-greeter` account does not exist, or when nobody is listed. The same decisions can be printed without changing
anything: `osyr-getty --decide`, `--decide-screen`, `--people` and `--home` (the tests and `osyr-hwtest` use them).

Who is listed comes from `listed`, which calls `multiuser.people()` ([[people-and-homes#roles]]). It reads only
`/etc/passwd` and `/etc/group`, never the inside of a home. If it finds nobody (a machine whose accounts lost the
group), it falls back to the names that `install.conf` gives in `ADMINS=` and `LOGIN_USER=`.

:::why
Every failure ends in the plain text login, never in a console without a password and never in a locked-out
computer. That is why `osyr-getty` is a shell script with few dependencies: it is the last line of defence, so it must
work when Python programs, graphics or greetd do not.
:::

### Before the screen appears {#getty-before}

For the graphical path, `graphical()` does these steps in order:

1. Waits for a real graphics card, up to `GPU_WAIT` = 45 seconds (`gpu_ready`). It skips the firmware's simple
   framebuffer (`simpledrm`, `efifb`...) because on some computers the real driver replaces it a few seconds later, and
   a screen drawn on the old one dies. If nothing else comes, it uses the simple framebuffer; if there is no card at
   all, it gives up (code 2).
2. Runs `sweep`: `osyr-homekey sweep` (limited to `SWEEP_WAIT` = 30 seconds) removes the keys of everyone who is not
   logged in ([[people-and-homes]]).
3. Runs `close_homes`: each home folder is made mode 0700, and OSYR's own folders inside it are closed too
   (`ownfolders.py`). Nothing is read inside a home.
4. Writes the list of names to `/run/osyr/login-users` (`write_users`).
5. Removes the old ready, session and recover marks, and starts greetd with
   {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.

### Watching the screen {#getty-watch}

Then `osyr-getty` stays and watches greetd. It waits for the screen's **ready file**; if the screen has not shown in
`SHOW_WAIT` = 180 seconds, it stops greetd. After that, every 2 seconds it checks that the ready file was touched
within `STALE` = 60 seconds (the screen touches it every 5 seconds, `HEARTBEAT` in `osyr-greeter`). A stale file
means the screen froze: greetd is stopped. While a person is logged in, the screen's **session file** exists and
the watch pauses. When the ready file comes back after a session, the people's homes are swept again and the list is
rewritten.

If greetd ends or is stopped, `osyr-getty` records why (`no-graphics-card`, `cannot-write-run`,
`greetd-ended-N`, `screen-not-shown`, `screen-stopped`) in `/run/osyr/greeter-failed`, ends the screen's leftover
processes (`loginctl terminate-user osyr-greeter`), puts tty1 back in text mode, prints "the login screen is not
available (why); log in here." and runs `agetty`.

There is one case that is not a failure: **"Forgot your password?"**. When the person picks it, the screen writes its
recover file and ends. `osyr-getty` sees it, and runs the recovery console on this very tty, as root
(`recover_console` in `login.py`, see below). Afterwards it exits, and systemd starts it again, so the screen comes
back.

## greetd and its configuration {#greetd}

greetd is built by [[glossary#buildroot|Buildroot]] from {{file:package/greetd/greetd.mk}} (version 0.10.3, only the daemon, written in
Rust). Its configuration, {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}, says these things: use virtual
terminal 1; use the [[glossary#pam|PAM]] service `greetd` for the person's session; run `/usr/lib/osyr/osyr-greeter` as the user
`osyr-greeter` with the PAM service `greetd-greeter`. greetd is not a systemd service of its own:
`osyr-getty` starts it as a child.

### The screen's own account {#greeter-account}

The login screen runs as `osyr-greeter` (uid 970, `board/osyr/users.txt`): no password, no home, shell `/bin/false`.
Three more files limit it:

- {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}}: greetd opens this account's session without asking
  anything, but still calls PAM's credential step. The stack succeeds only for `osyr-greeter`
  (`pam_succeed_if.so user = osyr-greeter`), so no other account can be logged in this way.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/user-970.slice.d/osyr-greeter.conf}}: no IP network
  (`IPAddressDeny=any`), at most 400 MB of memory and 128 tasks, and only terminals, graphics and input devices.
- {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-greeter.conf}}: creates `/run/osyr-greeter` (mode 0750), the
  screen's working folder, and sets every home in `/home` to mode 0700.

{{file:board/osyr/rootfs-overlay/etc/systemd/logind.conf.d/osyr-greeter.conf}} sets `KillUserProcesses=yes`: when a
session ends, nothing of that user is left running. For the screen's user this cleans up; for the people it works
beside `osyr-homekey close`, which ends their programs itself before it locks the home ([[people-and-homes#sweep]]).

## The screen: osyr-greeter {#greeter}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} is one Python file with three modes.

**The launcher** (no argument, `launch`). It first applies a filter on its own system calls
(`restrict_sockets` in `login.py`): from then on, it and everything it starts can create only Unix and netlink
sockets, and `io_uring` is refused. Netlink is how the screen reads the Wi-Fi name from the kernel without any IP
network (`wifi_ssids`). It then reads the look, picks the keyboard layout, asks `osyr-gpu-probe` whether the graphics
card works (if not, `WLR_RENDERER=pixman`, drawing with the processor), and starts
`cage -d -s -- foot -c /etc/osyr/greeter/foot.ini ... osyr-greeter --screen`. If cage fails, it tries once more,
drawing with the processor (pixman): when it failed before the screen showed, or when the graphics card went away
under a screen that had shown. The foot options carry the person's colours; the file
{{file:board/osyr/rootfs-overlay/etc/osyr/greeter/foot.ini}} has the font, full-screen mode and a dark fallback.

**The screen** (`--screen`, class `Screen`). It reads the people with `login.login_users()`, shows the logo as a
sixel picture (a way to draw an image in a terminal), the names, the password field, the clock, the version and the
network name. Arrow keys or Tab choose a name; Enter on the last item, "Forgot your password?", ends the screen on
purpose. In the field each character shows as an asterisk, and Esc goes back to the list. On Enter, `Screen.submit`
calls `login.login()` and, after the third wrong password, waits (`login.backoff`: 5, 10, 15 ... at most 30
seconds, on top of PAM's own delay). Every step goes to the journal (tag `osyr-greeter`), never the password.

The screen reads the list of people again every `PEOPLE_EVERY` = 2 seconds: `screen` is given `login.login_users` as `people`, so a person added or removed with `osyr people` shows without restarting the computer. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter#Screen.refresh_users}} keeps the old list when the new one is empty (so there is always someone to log in as) or equal. If the person whose password is being typed was removed, the screen goes back to the list; the choice stays on the same name. A failure to read the list is written to the journal once per kind of error, and the list stays as it was.

**The preview** (`--preview THEME ACCENT LANG`): the same screen without greetd. {{file:scripts/login-preview.sh}} runs it
in a container to make the pictures of the login and lock screens for the documentation (it needs Docker and is not
part of the image).

### What the screen shares with the rest: login.py {#login-py}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} holds what both the screen and the text consoles need.
Apart from the logo picture, drawn with Pillow, it uses only the standard library and OSYR's own modules.

- **The mirror.** The screen must look like the person's desktop (theme, accent, language, keyboard), but it must
  never read a person's home. So the person's own session copies four settings into a system file,
  `/var/lib/osyr/login-look.conf` (`MIRROR`). The program {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-sync}}
  does it at each login (`osyr-session` runs it in the background), and the look's commands call
  `login.sync_later` after each change. `sync` writes through the root helper `osyr-settings-root login-look`, and
  `mirror_text` refuses anything outside the fixed lists, so nothing a person types reaches the file. `read_mirror`
  reads it strictly: anything unknown becomes the default. Before the first login, `screen_look` takes the language
  from `/etc/locale.conf` and the keyboard from the console's keymap.
- **The words.** `WORDS` holds the screen's messages in seven languages; `colours` holds the palette of each look
  ([[desktop]]).
- **The greetd client.** `Greetd` speaks to greetd's socket (`$GREETD_SOCK`): a 4-byte length in the machine's byte
  order, then JSON. `login()` runs one try: `create_session`, then `post_auth_message_response` with the password,
  then `start_session` with the command `/usr/bin/osyr-session --login`. It returns `ok`, `wrong` or `error`. A
  question that this screen cannot answer (a visible prompt, a second secret) cancels the session.
- **The text consoles around a login** (see "When something is wrong with the home or the password" below).

## The checks: the PAM stacks {#pam}

PAM stacks are lists of lines; each line names a module and says what to do with its answer. OSYR ships these:

| File | Used by | Note |
| --- | --- | --- |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} | the person's session through the login screen | the full check, below |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/login}} | the text console and the stick's autologin | the same stack as `greetd` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}} | the screen's own session | succeeds for `osyr-greeter` only |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/system-auth}} | `passwd`, `chpasswd` and the shadow tools | plain `pam_unix` |

Two logins using one stack means they always check the same way. In `greetd` and `login` the order is:

1. **auth**: `pam_faillock preauth` (is the account locked?); if so `pam_exec` runs `osyr-login-locked` and the login
   stops; then `pam_unix` checks the password; a wrong one is counted (`authfail`), a right one clears the count
   (`authsucc`); then `pam_osyr_home stash` keeps the password in memory for the session step. The `[success=1 ...]`
   jumps count lines of one type; the tests recompute them (`tests/login_cases.py`).
2. **account**: not locked or expired; the person is in the group `osyr-people`; and `pam_osyr_home check` looks at
   their [[glossary#key-file|key file]]. A missing one does not refuse the login: `check` passes, `open` below cannot open the home, and the
   session opens locked (`osyr-session --locked-home` says so).
3. **password**: for a person, a password change through PAM is denied (`pam_deny`), because changing it must also
   re-wrap the home's key: that is done only by `osyr-homekey`.
4. **session**: limits, environment (including the language from `/etc/locale.conf`), `pam_systemd` (registers the
   session with [[glossary#logind|logind]] and makes `/run/user/<uid>`), and last `pam_osyr_home open`, which unlocks the home. The
   module is explained in [[people-and-homes]].

{{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}} sets the lock: `deny = 10` wrong passwords within
`fail_interval = 900` seconds lock the account for `unlock_time = 300` seconds. Root is never locked. The tally is in
`/run/faillock`, so a restart clears it. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-locked}} prints the
"locked" message in the person's language (read from the mirror, never from the home), writes a line to the system
log, and always exits 1.

## The session: osyr-session and osyr-console {#session}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} is a shell script that runs twice in a login.

- **`osyr-session --login`**: what greetd starts. It lives in `/usr`, not in the person's home, so it can run even
  when the home did not open. If `OSYR_HOME_LOCKED=1` (set by the PAM module), it shows the "your home could not be
  opened" notice and ends. Then its function `forced_change` runs the first-login steps: if `OSYR_MUST_CHANGE=1` (an
  administrator made or reset the password), a password of the person's own and a recovery phrase of their own
  (`forced_change_main`; leaving it empty or running out of tries ends the session); otherwise, if the reminder file
  `~/.local/state/osyr/phrase-due` is there, only the phrase still owed (`phrase_due_main`, which never ends the
  session). It then exports `OSYR_MUST_CHANGE=done`, so nothing runs twice, starts `osyr-user-units` in the
  background (below) and starts the person's login shell.
- **`osyr-session`** (from `~/.bash_profile` on tty1): reads the person's language, creates `~/.local/state/osyr`
  with mode 0700, updates the shell files (`osyr-skel-sync`), starts `osyr-login-sync` and `osyr-notices show` in the
  background, waits for the graphics card, runs `osyr-gpu-probe` (without a usable 3D driver it sets
  `WLR_RENDERER=pixman`, because the processor's threads are needed by the model), and starts
  `sway -c /etc/sway/config`. If sway fails with "Found 0 GPUs" or "Failed to create renderer", it retries once. The
  log is `~/.local/state/osyr/sway.log` (below, "A log that stays small"). How it ends is in "Logging out" below.
- **`osyr-session --first-login`**: only the first-login steps, for a login on a **text console** (tty2, the serial
  line, tty1's text login). {{file:board/osyr/rootfs-overlay/etc/profile.d/osyr-home.sh}}, which `/etc/profile` reads
  before the person's own files, runs it when the PAM module set `OSYR_MUST_CHANGE=1` or the `phrase-due` reminder is
  there; leaving the password empty (or Ctrl+D) logs out, as on the screen. Ctrl+C and Ctrl+\ are ignored during
  these steps (the file starts the helper from a subshell that ignores them, then `exec`): a login shell whose child
  died of Ctrl+C would stop reading `/etc/profile` and give a shell, which would skip the change. When the PAM module set `OSYR_HOME_LOCKED=1`, the same
  file prints the "home could not be opened" notice instead, goes to `/`, and leaves the console open, because an
  administrator may need it for repairs. With the home open, after those steps if there were any, it starts
  `osyr-user-units` in the background, as the screen's path does. It does nothing in a graphical terminal
  (`WAYLAND_DISPLAY` set), in a shell that is not interactive, or once `OSYR_MUST_CHANGE=done`.

#### A log that stays small: osyr-logcap {#logcap}

`sway.log` holds sway's output and the error output of every program sway starts. After one resume from sleep, one
graphics error was repeated 18,567 times, 3.7 MB in an afternoon. So `osyr-session` starts sway through
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-logcap}} (code in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logcap.py}}), in its function `run_sway`:

- a line is compared without its time stamp and with its numbers blanked (`key_of`); the first `REPEAT_FIRST` (5)
  times it is written as it came, after that it is only counted, and a line "(the next line repeated, N more
  times so far: ...)" is written when the count reaches 10, 100, 1000..., and "(a line repeated N more times in all:
  ...)" at the end for the others;
- the file stops growing at `CAP` (1 MiB; one line, naming the log file, says so); the last `TAIL_LINES` (200) lines go on in `sway.log.tail`, rewritten every
  few seconds and at the end, so the end of a long session is still there;
- the log is the person's own file (0600, never followed through a link); a write that fails stops the log, never sway.
  SIGTERM, SIGHUP, SIGINT and SIGQUIT are passed on to sway.

The exit code is sway's, so the retries above still work. `osyr-logcap` makes a "ready" file once sway has started:
a failure before that (the helper is missing or cannot run, or code 125, the log could not be opened) is the helper's
own, and `osyr-session` then starts sway writing the file itself, as before. Once sway has started, this fallback
never starts it a second time.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} is what sway runs in its first window ([[desktop]]): it
starts `osyr-firstboot`, and if that finished, the assistant `osyr-chat` ([[assistant]]) in a loop. Leaving the
assistant offers Enter to open it again, or `shell` to stay in a terminal. Since v0.76.0 what was typed or pasted
before that offer, or before a shell is opened, is dropped (`drop_waiting`), and a pasted line waits for Enter.

### The person's own services: osyr-user-units {#user-units}

`pam_systemd` starts the person's systemd user manager (`systemd --user`) and waits for it, and only then does
`pam_osyr_home open` add the home's key, about three seconds later. When the manager starts, it reads its unit folders
and works out what `default.target` wants: with the home still locked it cannot read `~/.config/systemd/user`. So the
services and timers a person made, the `systemctl --user enable` links (also to units shipped in
`/usr/lib/systemd/user`, such as `osyr-call-ring` or `osyr-sync.timer`; those two have an `[Install]` section for
that and stay off for everyone through {{file:board/osyr/rootfs-overlay/etc/systemd/user-preset/10-osyr.preset}}), every `osyr schedule`, and
`~/.config/environment.d` were invisible at login, and a shipped unit whose condition looks in the home
(`osyr-call.service`) was skipped. Seen on a laptop on 17 Dec 2026: two enabled units started only after a
`systemctl --user restart` by hand.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-user-units}} (code in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py}}) repairs that once the home is open. It runs as the
person, never as root, and never when `OSYR_HOME_LOCKED=1`:

1. `systemctl --user daemon-reload`: the manager reads its folders, the links and `environment.d` again.
2. `to_start` walks what `default.target` pulls in (Wants, Requires, Upholds) through every unit that runs or is still
   waiting to start, and keeps each unit that this manager has **never** started: inactive, no job queued, and
   `InactiveExitTimestampMonotonic` equal to 0 (systemd keeps that time across a reload).
3. One `systemctl --user start --no-block` for each of those units, so one that cannot even be queued (it requires a
   unit that does not exist) fails alone. The names are read with systemd's quoting undone by `names_of`: an escaped
   name, such as a template's instance made with `systemd-escape`, comes in double quotes with its backslash doubled.
4. `wireplumber_state` mends the sound settings. WirePlumber (the program that chooses the sound devices and keeps
   their volumes) starts with the manager, before the home opens; it could not make `~/.local/state/wireplumber`
   ("Required key not available") and did not try again, so volumes, the microphone level and the default device were
   forgotten at every login (seen on a laptop on v0.72, 22 Dec 2026). Now the folder is made here (0700), and
   WirePlumber is restarted **once** (`--no-block`) only when the journal of its current run (its `InvocationID`,
   read by `journal_has_failure`) shows that failure (`WP_FAILED`). No failure in the journal: it is left alone, so
   a later login of the same boot never restarts a healthy WirePlumber. The login screen's WirePlumber belongs to
   another account and is not touched.

Nothing starts twice: a unit that runs, a oneshot that already ran, a unit that failed and one the person stopped all
have a time and are left alone. A plain `systemctl --user start default.target` was tested and rejected: it ran a
finished oneshot again and did not start the new timers, because `timers.target` was already active. Two logins at
the same moment take turns on a lock in `$XDG_RUNTIME_DIR/osyr`. It runs once per login: the first login shell exports `OSYR_USER_UNITS=started`, so a nested
`bash -l` or a tmux window does not run it again, and `sudo -i` (root) never runs it. The result is one `user-units`
line in `tools.log` ([[diagnostics]]) with counts only, for example `ok OK "3 started, 0 failed, 0 skipped"`, or
`partial PARTIAL` when a unit failed; skipped counts names that are not unit names, and ", walk cut" says the
1000-unit bound ended the walk; ", wireplumber restarted" (or "restart_failed") is added when step 4 restarted it.
If OSYR's own code cannot even be loaded, the program still leaves
`user-units fail IMPORT` through `osyr-trace`. An error never stops the login. Started from the tree, for example by a test on a developer's
computer, it does nothing unless the test asks (`OSYR_USER_UNITS_TREE=1`), so it never touches the developer's own
manager.

### Logging out {#logout}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-logout}} (code in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py#main}}) is what Super+Shift+E runs ([[desktop]]), and it can
also be typed in the launcher (Super+D). It asks first, in the person's language, with the launcher's menu
(`osyr-menu`): "Cancel" is the first line, then "Log out", then the titles of the open windows (`windows()` reads
sway's tree; at most `MAX_LISTED` = 8, then "and N more"), because their unsaved work is lost. Escape or "Cancel"
changes nothing. On "Log out", `close_browser()` first has OSYR Browser close its windows in order while
they still have a screen, so that they can come back next time ([[the-box#other-browser-quit]]): it waits at most 15
seconds, not at all when that browser is not running, and a failure is written in the log (`BROWSER_STILL_RUNNING`,
`BROWSER_QUIT_FAILED`) but never stops the log-out. Since v0.76.0 the marker file named next is already written before that (`mark()`), so what closes is not recorded as closed. Then `leave()` writes a marker file, `$XDG_RUNTIME_DIR/osyr/logout` (mode 0600, never
through a link), and runs `swaymsg exit`; if sway does not take it, the marker is removed again and a notice says the
session is still open. A failed `exit` still counts as told when sway no longer answers right afterwards (`sway_answers()` asks `swaymsg -t get_version` up to three times): sway often ends before it sends its reply to `exit`, and without this the marker would be removed although the session was ending. `osyr-logout --now` skips the question. Outside the desktop it refuses (exit 2,
`NOT_IN_DESKTOP`).

When sway ends, `osyr-session` decides what happened. It removes any old marker before sway starts and times how
long sway ran:

| How sway ended | What `osyr-session` does |
| --- | --- |
| the marker is there (a real file, not a link) | the person logged out: it exits |
| exit code 0 after at least `QUICK` = 10 seconds (`OSYR_SESSION_QUICK`): `swaymsg exit` typed by hand, logind ending the session | the same: it exits |
| on an installed computer (`/etc/osyr/install.conf` is there): sway ran at least 10 seconds and then failed (a crash) | it says "the desktop stopped" with the log's path, writes a trace (`session crash-end`), waits 5 seconds and exits: the session ends, the home locks and the login screen comes back |
| sway failed to start or ended within 10 seconds, or any failure on the USB stick | a shell on tty1 with the log's path and "Type 'exec osyr-session' to retry", the only way to repair, never a login loop |

A desktop that ended without `osyr-logout` (the second and third rows) did not close the browser first. That
browser is then ending by itself and writing down its open windows, so `osyr-session` waits for it (`browser_quit`,
the same 15 seconds at most) before it exits, since the end of the session stops every program at once. After
`osyr-logout` it does not wait a second time. When the computer is turned off or restarted, a system unit does this
work before the sessions are stopped ([[the-box#other-browser-quit]]).

Since `~/.bash_profile` started `osyr-session` with `exec`, its exit ends the login: PAM closes the session
(`osyr-homekey close` ends the person's programs and removes the home's key, unless they have another session open, [[people-and-homes#sweep]]) and greetd
shows the login screen again, which `osyr-getty` sees as the ready file coming back (see "Watching the screen"). On the USB stick the automatic login starts the desktop again.

A crash on an installed computer ends the session because a shell left on tty1 with the home open would be a way
around the lock screen (a sway that crashes under swaylock). A desktop that never came up still gets the shell, since
it is the only way to repair from the screen; it is no loop, because the login screen asks a password again. On the
USB stick every failure gets the shell: its automatic login would start a crashing desktop again and again. Before
v0.60.0, Super+Shift+E ran `swaymsg exit` and always left a shell on tty1, logged in, for whoever came next.

## When something is wrong with the home or the password {#consoles}

Four small text screens live in `login.py`, in the screen's language, as plain terminal programs (`Console` reads an
answer with a timeout and without echo for secrets; echo is turned off before the question is shown, so what is
typed after it appears is neither shown nor lost):

| Screen | Started by | When | What it does |
| --- | --- | --- | --- |
| `locked_main` | `osyr-session --locked-home` | the home did not open | says so, and waits for Enter; the session ends |
| `forced_change_main` | `osyr-session` | the password was set by an administrator (`OSYR_MUST_CHANGE=1`) | asks the current and new password (twice; the same one again is refused, `SAME_PASSWORD`), then calls `osyr-homekey passwd`, then shows the person's own new recovery phrase and asks two groups back (`own_phrase_step`, [[people-and-homes#must-change]]); 5 tries |
| `phrase_due_main` | `osyr-session` | a recovery phrase still owed (`phrase-due`) | asks the password, `osyr-homekey recovery` makes a new phrase, shown and typed back; left empty, it comes back at the next login; 3 tries; never ends the session |
| `recover_console` | `osyr-getty`, as root | "Forgot your password?" | asks the name, the recovery phrase and a new password and calls `osyr-homekey recover`; 3 tries |

Before it recovers anyone, `recover_account_ok` asks PAM's `osyr-recover` account stack ({{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}},
[[people-and-homes]]) whether the account may be recovered at all, through the C library with `ctypes`. After a
successful recovery `reset_faillock` clears the failure count, so the wrong tries of the forgotten password do not
lock out the new one. Secrets go only to the helper's standard input and are never logged.

## The lock screen {#lock}

The same look is used again when the screen locks. Locking happens in three situations:

| When | Who asks | File |
| --- | --- | --- |
| idle time (20 minutes by default) | `swayidle`, started by `osyr-idle` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} ([[desktop]]) |
| a key, or logind's lock (the lid, `loginctl lock-session`) | `osyr-idle lock-now` (Super+Ctrl+L), `osyr-idle lock-fast` | same |
| before every sleep | `osyr-sleep-lock`, run by systemd | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-sleep-lock}} |

All three end in the same way: `osyr-idle` runs `osyr-lockimage`, then `swaylock` with the person's look
({{file:board/osyr/rootfs-overlay/etc/swaylock/config}} for the default dark look; other looks have their file in
`/etc/osyr/theme/`). `swaylock` is built from {{file:package/swaylock/swaylock.mk}} (version 1.8.6, PAM enabled).

**The picture.** swaylock draws a ring but no text. To tell the person what to do, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-lockimage}}
calls `lockscreen.render` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py#render}}), which draws a
picture with Pillow in the layout of the login screen: the logo, the person's name, the ring's place, "Locked · Type
your password and press Enter.", and a bottom line with the version, the lock time and the network. The text is in
seven languages (`WORDS`). It shows nothing private. The time is the moment of locking, not a live clock, and it says
so ("Locked at 14:32"). If drawing fails, `osyr-idle` locks without the picture: a lock never waits on a picture.

:::why
One could patch swaylock to draw a clock and text. The module's own explanation for not doing it: swaylock is the
program that guards the session, so a patch in it (C code) risks leaving the person in front of a screen with no way in. A
separate picture, made by a small Python program and shown by an unmodified swaylock, keeps the guard small. The
price is that the clock is not live.
:::

**Is it locked?** `lockscreen.is_locked` fails closed: it says "locked" if the marker file
`$XDG_RUNTIME_DIR/osyr/locked` exists, if a swaylock of this person is running, or if it cannot tell. The screen
reader ([[desktop]]) uses it so that it never reads out what is behind the lock.

**Locking before sleep.** swayidle's own "before sleep" hook cannot work here: without polkit, logind does not give
the person a sleep inhibitor, so the lock used to come after waking up. Instead, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-sleep-lock.service}}
runs as root before `sleep.target` (pulled in by
{{file:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/osyr-sleep-lock.conf}}). The program finds every
sway of a person (uid 1000 or more), asks each, as that person, to run `osyr-idle sleep-lock`, and waits until
swaylock writes its ready file with a swaylock of that desktop running (`Desktop.locked`). If sway cannot be asked, it
uses `loginctl lock-sessions`. It waits at most `WAIT` = 8 seconds (`OSYR_SLEEP_LOCK_WAIT`); then the computer
sleeps anyway, and the journal says "screen NOT locked": a laptop at 3 % must not die awake.

## When memory runs out {#memory}

When a laptop runs out of memory, the kernel ends the program with the highest score: its size plus its
`oom_score_adj`. On a 7 GB laptop with seven browser tabs it once ended the sound and the session's message bus before
the large web page that held the memory, because systemd gives every user service 200. Now each kind of program has
its place, written in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/memorder.py}}: OSYR Browser first (800, set
by its launcher, like the diagrams editor's engine and the embedding model), then the box (700), the models (600 and 500),
ordinary user services and what the person or the assistant runs (100), system services (0), and last the session
(-100) and the screen locker (-200). The browser writes 0 for its own main process as it starts, so its 800 is given a
second time once it runs: to the person's browser by the extension's native host ([[falken-apps#firefox]]), to the
Diagrams editor's copy by a small program of the editor ([[falken-apps#drawio]]). The browser's own later changes are
off by policy.

A program may raise its value, and lower it only down to a floor that root gave one of its parents. So the floors are
set from the system side: the login on tty1 at -200 ({{dir:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/}}),
the person's user manager at -100
({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-memorder.conf}}), the user services' default at
100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user.conf.d/}}), and the message bus, PipeWire and WirePlumber at -100
({{dir:board/osyr/rootfs-overlay/etc/systemd/user/}}). `osyr-session` puts sway at -100 before starting it, and
`osyr-idle` puts swaylock at -200. If swaylock is ended anyway, sway keeps the screen locked, and `osyr-idle` starts a
new locker, which takes the lock over. Everything sway starts inherits its -100, so the programs a person or the
assistant runs raise themselves to 100 at their start (`memorder.at_least`): the terminal (`osyr-term`, except the one
that runs the chat), the launcher (`osyr-menu`), every `osyr` command, the assistant's command lines and the Falken
applications. One runaway program is then ended before the models and the session, never after them.

**systemd-oomd**, which can act before the kernel has to choose, keeps its limits in
{{dir:board/osyr/rootfs-overlay/etc/systemd/oomd.conf.d/}} (swap 90 % full, or stalled on memory 40 % of the time for 15
seconds) for units that ask to be watched. None of OSYR's units does, so it is the kernel that chooses. The problem
report's `oom.txt` ([[diagnostics#diag]]) lists what either of the two ended.

## What this protects, and what it does not {#limits}

- The login screen cannot read a home and has no IP network; its look comes from a system copy of four settings.
- Wrong passwords are limited by faillock (10 in 15 minutes, 5 minutes' wait) and by the screen's own waits.
- A failure of the graphical login always ends in a text login with a password, never in an open console.
- The USB stick has **no password**: its one person is logged in automatically. That is deliberate (see
  [[people-and-homes]]).
- The faillock tally is kept in `/run`, so restarting the computer clears it.
- The lock before sleeping waits at most 8 seconds. If sway does not answer in time, the computer sleeps unlocked, and
  only the journal records it.

The whole path in one story: [[when-you-log-in]]. The desktop that starts at the end: [[desktop]].
