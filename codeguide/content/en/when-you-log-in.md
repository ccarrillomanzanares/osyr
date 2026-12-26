---
id: when-you-log-in
title: What happens when you type your password on the login screen
summary: Step by step from the list of names to your desktop: osyr-getty, greetd, the screen drawn in a terminal, the PAM checks, your home's key going to the kernel, and osyr-session starting sway.
order: 310
kind: journey
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty
  - board/osyr/rootfs-overlay/etc/greetd/osyr.toml
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py
  - board/osyr/rootfs-overlay/etc/pam.d/greetd
  - board/osyr/rootfs-overlay/etc/security/faillock.conf
  - package/osyr-pam-home/src/pam_osyr_home.c
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-session
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py
  - board/osyr/rootfs-overlay/usr/share/osyr/skel/.bash_profile
  - board/osyr/rootfs-overlay/etc/sway/config
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py
pieces: [login-and-session, people-and-homes, desktop]
commit: da29697d
---

This journey is the everyday login on an **installed** OSYR: the computer has started, the encrypted `/home` volume
is open, and the login screen shows the people of the computer. (On the USB stick there is no password: its one
person is logged in automatically, step 1 below.) The names in bold are the programs that act at each step.

## Before you touch a key {#before}

1. **osyr-getty** runs on the first console, [[glossary#tty1|tty1]], in place of the usual `agetty`
   (`getty@tty1.service.d/autologin.conf` starts it). It decides how people log in: on the USB stick, an automatic
   login as `osyr`; on an installed disk, always a password. See {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}.
2. It waits for a real graphics card, up to 45 seconds (`gpu_ready`): on a slow computer the card can appear after the
   login has started.
3. It runs `osyr-homekey sweep`, which removes from the kernel the key of every person who is not logged in, and
   makes sure every home folder is mode 0700 (`close_home`). Nothing here reads inside a home.
4. It writes the list of people to `/run/osyr/login-users`, read from `/etc/passwd` and `/etc/group` only, and starts
   **greetd** with {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.
5. [[glossary#greetd|greetd]] starts the screen, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}, as the account
   `osyr-greeter`: an account with no password, no home and no network access. The screen first puts a filter on its
   own system calls (`restrict_sockets` in `login.py`), then starts **cage** (a one-window graphical display) with the
   **foot** terminal full screen, and draws the login screen inside it: the logo, the clock, the list of names. Its
   colours, language and keyboard come from `/var/lib/osyr/login-look.conf`, a copy the last session wrote; the screen
   never reads anyone's home. The list of names is read again every 2 seconds, so a person added or removed meanwhile shows at once ([[login-and-session#greeter]]).
6. The screen touches a "ready" file every 5 seconds. **osyr-getty** watches it: if the screen does not appear
   within 3 minutes, or stops answering for 60 seconds, it stops greetd and gives the plain text login instead. There
   is always a way in.

## You choose your name and type your password {#type}

7. You pick your name with the arrows or Tab and press Enter (with one person, the screen goes straight to the
   password). Each character shows as one asterisk.
8. When you press Enter, the screen calls `login()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#login}}.
   It talks to greetd over a local socket with small JSON messages: `create_session` with your name, then, when greetd
   asks for the secret, `post_auth_message_response` with your password. The screen forgets the password right after.

## The checks: PAM {#pam}

greetd hands the password to [[glossary#pam|PAM]], the Linux library that runs the checks listed in
{{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}}. The console's `login` uses the same list.

9. **auth**, in order:
   - `pam_faillock.so preauth`: is this account locked after too many wrong passwords? If so,
     **osyr-login-locked** prints the reason in your language and the login stops. The limits are in
     {{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}}: 10 wrong passwords within 15 minutes lock the
     account for 5 minutes.
   - `pam_unix.so` compares the password with `/etc/shadow`. A wrong one is counted (`pam_faillock.so authfail`) and
     greetd answers `auth_error`. The screen says so and, after the third wrong password, waits before the next try
     (`backoff` in `login.py`: 5, 10, 15 ... up to 30 seconds).
   - `pam_faillock.so authsucc` clears the count.
   - `pam_osyr_home.so stash` keeps a copy of the password in PAM's memory for step 13
     (`pam_sm_authenticate` in {{file:package/osyr-pam-home/src/pam_osyr_home.c}}). The copy is wiped on every path.
10. **account**: the account is not locked or expired; you are a member of `osyr-people` (a system account never gets
    a desktop); and `pam_osyr_home.so check` runs `osyr-homekey check`, which looks at your [[glossary#key-file|key file]]
    ([[people-and-homes#key-file]]). A missing or damaged key file does not stop the login here: your session will
    open locked, and say so (step 13).
11. The screen asks greetd to `start_session` with the command `/usr/bin/osyr-session --login`, writes its "session"
    file (so osyr-getty stops watching it), says it is starting and ends.

## Your home opens {#open}

12. greetd now opens the session. PAM's **session** steps run: limits, environment, your language from
    `/etc/locale.conf`, then `pam_systemd.so`, which registers the session with [[glossary#logind|logind]] (the part of systemd that
    knows who is logged in where), makes your runtime folder `/run/user/<uid>` and starts your own service manager
    (`systemd --user`). That manager reads its list of services now, while your home is still locked: what you
    enabled in it is not visible yet (step 14 makes up for it).
13. Last, `pam_osyr_home.so open` runs **osyr-homekey open** and writes the kept password to its standard input. In
    `cmd_open` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_open}}) the helper:
    - checks the account again;
    - unseals your home's key with the password ([[glossary#argon2id|argon2id]], then ChaCha20-Poly1305: about 2 seconds on purpose);
    - checks that the key's identifier matches your key file and your home's own encryption policy (`give_key`);
    - adds the key to the kernel. From this moment the files in `/home/<you>` can be read.

    If any of this fails, the session still opens, but with `OSYR_HOME_LOCKED=1`, and step 14 shows a notice instead
    of your desktop.

## Your desktop starts {#desktop}

14. **osyr-session --login** runs from `/usr`, not from your home
    ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}}). With a locked home it shows "your home could not be
    opened", waits for Enter and ends the session. If an administrator set your password (`OSYR_MUST_CHANGE=1`), it
    first asks you for a new one, not the same again, and then shows your own new [[glossary#recovery-phrase|recovery phrase]], which you type back
    in part (`forced_change_main`, [[people-and-homes#must-change]]); from then on the administrator's password and
    phrase no longer open your home (the home's own key stays the same: [[people-and-homes#limits]]). If a phrase is still owed from such a first login cut short, it asks for that
    only. Then, in the background, **osyr-user-units** has your service manager read its list again, now that your
    home is open, and start what you enabled and it has never started: your own services and timers, `osyr schedule`,
    the call listener if you turned it on (`to_start` in
    {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#to_start}}, [[login-and-session#user-units]]).
    It also makes the folder where WirePlumber keeps your volumes and sound devices, and restarts WirePlumber once if
    it failed on that folder because it started before your home was open
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#wireplumber_state}}).
    Then it starts your login shell.
15. Your shell reads `~/.bash_profile` (shipped in {{file:board/osyr/rootfs-overlay/usr/share/osyr/skel/.bash_profile}}),
    which, on tty1, starts `osyr-session` again, this time for the desktop. It reads your language, updates your shell
    files (`osyr-skel-sync`), copies your look to the login screen in the background (`osyr-login-sync`), waits for the
    graphics card, picks a renderer, and starts **sway** with {{file:board/osyr/rootfs-overlay/etc/sway/config}},
    its output kept in a log that cannot grow without limit (`osyr-logcap`, [[login-and-session#logcap]]).
16. [[glossary#sway|sway]] starts the bar, notifications, the clipboard watcher, the service that remembers the layout of the screens ([[desktop#screens]]), the one that opens the windows of your last session again (`osyr ui restore watch`, [[desktop#restore]]), the window switcher of Alt+Tab (`osyr-switcher`, [[desktop#switcher]]) and the browser's tab bar (`osyr-tabbar`, [[falken-apps#tabbar]]), shows a notice if the other browser could not be kept current ([[the-box#other-browser]]), and opens `osyr-console` on the first workspace:
    the first-start questions if this is your first login, then the assistant ([[desktop]], [[assistant]]).

## When you log out {#logout}

17. You press Super+Shift+E (or type `osyr-logout` in the launcher). **osyr-logout**
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py}}) lists your open windows, since their unsaved work
    is lost, with "Cancel" first. When you pick "Log out", it writes a marker in `$XDG_RUNTIME_DIR/osyr/`, so that the windows that close from then on are not recorded as closed; then it closes the other browser, Firefox, in order if it is
    open, so that its windows can come back next time (at most 15 seconds, [[the-box#other-browser-quit]]), and tells sway to exit.
18. sway ends. **osyr-session** finds the marker and exits instead of leaving a shell on tty1 (a shell is left only
    when sway failed to start, or after any failure on the USB stick; on an installed computer a desktop that
    crashes ends the session the same way). It was started with `exec`, so your login ends with it. Then
    `pam_osyr_home.so` runs **osyr-homekey close**. If you have no other session open, it asks your remaining programs
    to end, gives them up to 5 seconds, kills what is left and removes your key from the kernel: your home is locked
    before the login program ends ([[people-and-homes#sweep]]). greetd shows the login screen again, and osyr-getty runs the sweep once more, in case anything was left.
    See [[login-and-session#logout]].

:::why
Each program here does one small job and holds as little as it can. The screen has no privilege and never sees your
home; greetd and PAM, which are standard and well reviewed, decide whether the password is right; the PAM module only
carries the password from one step to the next; and the one program that handles keys, `osyr-homekey`, gets the
password only after every check passed. If the graphical part breaks, the text login of step 6 still works.
:::

The pieces in more depth: [[login-and-session]] and [[people-and-homes]]. What happens if you forgot the password:
[[when-you-forget-your-password]].
