---
id: guards
title: Guards: what the assistant may run, and the questions it asks
short: Guards & questions
summary: The fixed code between the model and the system: the shell classifier, the protected places, the yes/always/no question, administrator commands and the file tools' way back.
order: 90
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/edits.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/security.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence_exec.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/line_exec.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/no-editor
commands: [sys sudo, files undo]
commit: 981e7eb9
---

## Why this piece exists {#why}

The assistant is a small language model. It is useful because it can run commands, and it is dangerous for the same
reason: it can misread a request, copy a harmful command from a web page it read, or simply be wrong. So OSYR puts
**fixed code** between the model and the system. The model proposes; this code decides, and the person has the last
word. No part of that decision is made by the model, and the model cannot change it.

The code does three jobs:

1. **Classify** every shell command before it runs: let it pass, ask the person, or refuse it.
2. **Protect places**: keys, passwords, OSYR's own files and the files read at login are never touched in silence.
3. **Keep a way back**: files the assistant writes are saved first, and `osyr files undo` puts them back.

:::why
The classifier is a list of patterns, and a list can be dodged. It guards against the model's *mistakes*; it is not a
wall against a determined attack. Its own header says so ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}}). The real limits come from
elsewhere: the shell runs as the person, never as root; root needs `sudo` and the person's password; and the base
system is replaced as a whole by updates ([[security-hardening]]). The one rule that makes the list safe to use is: **anything the
classifier does not understand is asked about, never let through.**
:::

## Where it runs {#where}

Everything starts in `run_shell` in {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat#run_shell}}, the function behind the
assistant's `shell` tool ([[assistant]]). In order:

1. `shellguard.classify()` gives a verdict.
2. A block is returned to the model as an error with a hint; nothing runs.
3. If a file's content would go to a remote provider, the person is asked first.
4. A "confirm" verdict is checked against the saved permissions; if none fits, the person is asked.
5. If part of the command uses `sudo`, the password is checked (`security.verify`).
6. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py#run}} runs the command.
7. Every request is written to an audit line (`audit` in `shell.py`): command, class, answer, exit code.

The audit file is `~/.local/state/osyr/shell.log`. It stays on the computer and `osyr-diag` does not collect it.

## The classifier {#classifier}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#classify}} takes the command text, the current folder and the home folder, and returns a
dictionary. Its `class` is one of three words:

| Class | Meaning | What the chat does |
| --- | --- | --- |
| `pass` | it only reads | runs it without asking |
| `confirm` | it changes something, or cannot be analysed | asks the person |
| `block` | never run | does not run it; tells the model why |

A block also has a `code`, so the model knows what to do next: `BLOCKED` (dangerous), `INTERACTIVE` (needs a
keyboard), `USE_OSYR_TOOL` (use the `osyr` tool instead of the shell), `USER_ONLY` (only the person may do it),
`TOO_WIDE` (it would read a whole folder with a hidden place inside) and `USE_OTHER_COMMAND` (`dmesg`, which is closed
to ordinary accounts here: the hint names `journalctl -k`). The dictionary also lists the files whose
content would reach the model (`reads`), whether `sudo` is used (`root`), login files it would write (`login`) and
names it would send to the network that the person did not type (`sends`).

### The layers {#layers}

`classify` works in layers, from cheap and strict to detailed:

1. **Shape of the text.** More than 4,000 characters, or a character that does not show on screen (a carriage
   return, a control character, text-direction marks) is blocked: such characters could hide part of the command in
   the question the person reads.
2. **Raw patterns** (`RAW_BLOCK`): a fork bomb, code piped from `curl` or `wget` into a shell or interpreter, and
   OSYR's own control sockets are blocked wherever they appear in the text.
3. **Lexing** (`lex`, `scan`): the text is cut into simple commands the way bash would cut it, with its quotes,
   backslashes, `&&`, `|` and redirections. Brace words like `a{b,c}` are opened (`braces`). Substitutions
   (`` ` ``, `$(`), here-documents and loops make the command **opaque**: it cannot be read, so it asks. If an opaque
   command also names a hidden place, or looks like a disk format, a root shell or `rm -rf /`, it is blocked instead.
4. **Each simple command** (`classify_simple`): leading `sudo`, `env`, `nice`, `timeout` and variable assignments are
   peeled off (`strip_wrappers`; `sudo` sets `root`; an assignment other than a language or terminal setting makes the
   command ask). Then a long chain of checks, among them: editors and other
   programs that need a keyboard; shells with `-c` (the inner command is classified); people and sync
   commands, `osyr-diag`, `osyr-tabkey` (the program behind Super+Left and Super+Right, which types into the browser) and the call's camera and screen share (`USER_ONLY`); running `osyr release sign` or its script, and `ssh-keygen -Y sign` (`USER_ONLY`; reading the script is not refused); `osyr` itself (it goes through the
   `osyr` tool); package managers (OSYR has no `apt`; the hint says to use `/update` and the box, [[the-box]]); the
   clipboard and the screen (each has its own tool); disks, boot and `cryptsetup`; `kill`; `systemctl`; [[glossary#setuid|setuid]] bits;
   archives, printing, scanning, PDF forms and opening a file (redirected to the `osyr` tools).
5. **Writes** go through `check_write` (next section).
6. **Reads.** Only a command known to read can `pass`: one on the list of readers (`READERS`, with the exact options
   that are safe in `OPTIONS`), or one of the programs checked one by one (`find`, `sed`, `awk`, `journalctl`, `git`,
   `systemctl status`, `ip`, a `tar` listing...). An unknown option, a pager with options, `find -exec`, `sed` or `awk`
   with a script that could write or run something, a read of a device: all become `confirm`, and so does any program
   not known to be read-only.
7. **The whole line.** The worst verdict of the simple commands wins. A background `&`, several lines, a program
   started from a path (`./ls`), or an unknown variable also lower `pass` to `confirm`.

One block is tuned to a real failure of 21 December 2026: asked "is Firefox installed?", the model ran `which firefox`,
found nothing and tried to install it. The browser in OSYR is OSYR Browser, built from Firefox's code and not in the
shell's path ([[the-box#other-browser]]). So a command named `firefox` (or `mozilla-firefox`, `firefox-esr`,
`osyr-browser`), and `which`, `dpkg`, `apt`, `snap` and the like when they name it, are blocked with `USE_OSYR_TOOL`
and `FIREFOX_HINT`, which says to open it with the browser tool and not to install another. The same hint is added when
`osyr` is run in the shell to install or search for it, and also when the command comes after `exec`, `env` with options
or a redirection to a file (`firefox_led`).

### Signals, the voice and the desktop {#signals}

Since v0.71.0 the assistant can be reached from any window ([[voice-anywhere]]), and the chat takes words that arrive by
push to talk as the person's own. Three kinds of lines could fake that, so `signal_check` and its neighbours in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} decide them when the line is checked:

| The line | What happens |
| --- | --- |
| a signal to the chat or a process around it (`kill`, `pkill`, `killall` by number, name or pattern; `skill`, `snice`) | refused, `SIGNAL_REFUSED`: `protected_pids` looks at the chat itself, the chat named in its pidfile, their parents and their children |
| a signal whose target is chosen only when the line runs (`kill $X`, `kill $(pgrep ...)`, `xargs kill`, `find -exec kill`, a loop), or a target that is not a plain number (`+PID`, a number with spaces) | refused, `SIGNAL_REFUSED` |
| a line that sets `FALKEN_FRONT` or `FALKEN_STAY` | refused: they are the chat's own settings for the applications it runs ([[voice-anywhere#away]]) |
| `osyr-voice` in any form (also through `setsid`, `env`, `bash -c` or a pattern that may name it) | refused, `USER_ONLY`: the voice keys are the person's |
| `swaymsg`, `i3-msg` or `sway` with `exec` | refused, `USE_OSYR_TOOL`: it would start a program outside every check |
| `kill NUMBER` of another process | asked, with the words "it stops or signals a process; a signal to the assistant's own chat could make it take words as yours" (`SIGNAL_SAYS`) |
| a typing program (`wtype`, `ydotool`, `xdotool`...) | asked: it types or clicks into the windows as if it were the person |
| an interpreter's code or a script (`python3 -c`, `bash script.sh`) | asked, saying "it runs code that can do anything you can" (`RUNS_CODE`) |

The voice files (the inbox, the recording, the chat's pidfile) are in the hidden runtime folder, so a line that writes
or reads them is refused by the zones below ([[voice#ptt]]).

Two more refusals, both `USE_OSYR_TOOL`, protect the question about a page of the browser ([[assistant#after-firefox]]).
The browser's link serves a command the person typed without asking, and a program of the assistant only what the person
allowed. So a line may not set, empty or unset the variables that say it is the assistant's (`OSYR_CHAT_SESSION`,
`FALKEN_ASSISTANT`, `FALKEN_CALLER` and the rest of `MARKS`), and `osyr` is never run through a program outside the
fence or a terminal of the line's own making (`systemd-run`, `dbus-send`, `tmux`, `script`, `at`, `ssh localhost`...;
`OTHER_DOOR`), where it could pass for a command the person typed.

Some checks are tuned to real failures. `git` is read-only only if the repository's own settings cannot make git run a
program (`git_repo_runs`). A name that a lookup or a ping (`ping`, `dig`, `host`, `nslookup`, `getent`, `resolvectl`) would send to the
network, and that the person never typed, makes the command ask and is listed in `sends` (`lookup`, `sent`), because
a model that has read a secret could hide it in a host name. Number addresses of this computer or the home network do
not count.

### The plain line {#effect}

For heavy commands, `effect()` writes one plain sentence that is shown above the question and is computed from the
real files, never by the model: for example "This deletes 214 files (1.2 GB) in ~/Downloads", "This restarts the wifi:
it is off for a moment", "This turns the computer off", or, for `osyr-logout` and `swaymsg exit`, "This logs you out:
every window closes and anything not saved is lost" (`LOG_OUT`). It stops counting after 200,000 files or 2 seconds
(`COUNT_LIMIT`, `COUNT_SECONDS`).

## Zones and protected places {#zones}

Before, each program kept its own list of "places not to touch" and the lists disagreed. Now one file holds them:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}. It is read by the classifier, the write tool, `osyr files` and the box ([[the-box]]).
It has three sets:

| Set | Examples | What happens |
| --- | --- | --- |
| **HIDDEN** | `~/.ssh`, `~/.gnupg`, `~/osyr-keys`, password stores, `/etc/shadow`, `/etc/ssh`, Wi-Fi keys, shell histories, OSYR's own settings and conversations (`~/.config/osyr`, `~/.local/state/osyr`), the session's `/run/user/<uid>/osyr`, the folders where the browser finds programs to run (`~/.mozilla/native-messaging-hosts` and its kin, [[the-box#other-browser]]), the browser's own folders outside OSYR's (`~/.osyr-browser`, `~/.cache/mozilla`), podman's settings (`~/.config/containers`) | never read, never changed by the assistant |
| **LOGIN** | `~/.bashrc`, `~/.bash_profile`, sway and systemd user config, `~/.local/bin`, `~/.ssh/config`, and every file the session runs from the home (`SESSION_FILES`, `SESSION_DIRS`, also read-only in the box, [[the-box#session-files]]) | read freely; a write always asks, with a warning line |
| **SYSTEM** | `/etc/sudoers*`, `/etc/passwd`, `/etc/fstab`, `/etc/pam.d`, `/boot`, `/var/lib/osyr` | writes are blocked |

`hidden(path)` answers "keys", "own" or "app" (what an application keeps for itself, such as the notes' trash) or
nothing. A few things inside hidden folders may still be read: public keys (`.pub`), `known_hosts`, and the output
files OSYR itself tells the model to read (`OPEN`, `OPEN_OWN`). `hidden_inside(folder)` answers for a program about
to walk a whole folder, so `grep -r` over the home folder is blocked as `TOO_WIDE` and the hint tells the model to
name a narrower folder.

The classifier also sorts any path into a **zone** (`zone()` in `shellguard.py`):

- `user`: the home folder, the temporary folders and removable media (`/tmp`, `/var/tmp`, `/run/media`, `/mnt`,
  `/media`). Changes ask.
- `config`: `/etc`, `/var`, `/proc`, `/sys`, `/run`, `/srv`, `/home`. One file asks; these folders themselves, and
  a recursive change or delete near their top, are blocked.
- `base`: everything else, the system itself. Changes are blocked, because the system is replaced whole by updates.
- `dev`: `/dev`. Writing a disk device is blocked.

`check_write()` applies this to every destination. It first resolves `~`, `..` and symbolic links, so a link in the home
folder that points to `/etc` is seen as `/etc`. It blocks, among others: the assistant's own programs and log, hidden
places, SYSTEM files, `rm` of the whole home folder or of "everything in" a folder, recursive changes that would
reach other users' homes, and a folder move or delete that would also take a hidden place with it.

## Saved permissions: "yes, always" {#rules}

The question has three answers: yes, no, or **a** (always). The question is `ask()` in `osyr-chat`; it shows `[y/a/N]`
when an "always" is possible and `[y/N]` when not. Whatever else the person types is not an answer: it is sent to the
model as "what to do instead" (`declined` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/rules.py#declined}}). The one exception is a chat command (a line such as `/talk off`): `slash_answer` in `osyr-chat` counts it as a no, runs it as the chat command it is, and tells the model only that the person declined. The yes and no words are the same in OSYR's seven languages (see [[osyr-cli]]).

An "always" is saved in `~/.config/osyr/permissions.json` (`load`, `add`, `save` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}; the file is mode 0600). `/permissions` lists the rules, and `/permissions remove <number|all>`
takes them back. A rule is deliberately narrow. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#rule}} builds it as three things: the program,
its subcommand and the folder: "`git commit` in `~/project`". It refuses to build a rule, so the question comes every
time, for:

- administrator commands (`sudo`) and anything that cannot be analysed;
- lines that change things with more than one program;
- programs whose arguments can run or send anything (`NO_RULE`: `sed`, `awk`, `find`, `curl`, `ssh`, `ssh-keygen`, `ssh-add`, `gpg`, `rsync`, `dd`...);
- the home folder itself, anything outside the user zone, hidden or login places, and `.git` folders;
- `git` commands that are asked about because of the repository's settings.

Later, `allowed_by` accepts a command only if its rule has the same program and subcommand and sits inside a saved
folder. The same idea covers file writes (`{"write": folder}`) and sending files to a remote provider
(`{"send": folder, "provider": ...}`). Saved rules are ignored in a turn that came in by microphone, because a
microphone hears the room (`saved_rules` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.saved_rules}}).

For `osyr` commands the same idea applies with a different key (`always_key`), and some commands are on a list that is
**never** "always" (`NO_ALWAYS`: archive extract and create, `ai`, `update`, `box install`, `print`, `passwords`,
`backup restore`, screen recording...).

## What the person sees in the question {#question}

Before `Run '...'?` the chat can print up to four plain lines: "as administrator: your password may be asked", the
`effect` line, the login warning (`zones.login_note`: "This changes ~/.bashrc, which runs or is read every time you
log in"), and "This sends a name you did not type to the network". Then the question. The audit line records the
answer.

Reading or acting on a page of the browser has a question of its own, in words OSYR fixes, with the tab's real site and
no "always" ([[assistant#after-firefox]]).

## Files written by the assistant, and the way back {#edits}

Two tools, `write` and `edit`, change text files ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/edits.py}}). They are **off by default**: `osyr-chat`
turns them on only when `OSYR_WRITE=1` is set (the small model misused them in tests). `osyr files undo` works either
way.

A change goes in three steps, so the person sees it before it happens:

1. `plan_write` / `plan_edit` check the place with the same rules as the shell (`check_write`), refuse binary files,
   files over 100,000 characters, an `old` text that is missing or appears more than once, and return a short diff.
2. The chat shows the diff and asks `Change <file>?` or `Create <file>?`. An "always" here is `{"write": folder}`,
   offered only for ordinary folders of the user zone (`edits.rule`).
3. `apply` saves the previous version in `~/.local/state/osyr/undo/` (with the path, the time, and whether it needed
   root), then writes the whole file at once: a temporary file with a random name, never through a link, then
   `os.replace`. The last 20 changes are kept (`KEEP`).

`osyr files undo` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py#undo}}) puts the last saved version back, or deletes a file that was new. It is
asked every time, never "always", and tells the person which file and which change it takes back. A file the person's
account cannot write is written and restored with `sudo dd ... oflag=nofollow` after the password check.

## Administrator commands: `osyr sys sudo` {#sudo}

The assistant never has the administrator password. When a command uses `sudo`, the password is typed by the person,
in the chat's terminal, **to sudo itself**; neither the model nor the chat program sees it. Only the *time sudo
remembers it* is a setting, handled by {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/security.py}}:

| Value | The password is typed |
| --- | --- |
| `always` | for every administrator command, and forgotten at once |
| `task` | for the file tools: once for each thing the person asks (until the turn ends). An administrator **shell** command always asks again |
| `minutes` (the default) | for the file tools: once, and sudo remembers it for 5 minutes (`/etc/sudoers.d/00-osyr-defaults`). An administrator **shell** command always asks again |

The value is in `/etc/osyr/security.conf` (`SUDO_PASSWORD=`). A missing file gives the default; an unreadable or
mistyped value gives the **strictest** one, `always` (`parse`). The chat calls `verify()` before an administrator
command, `after_command()` after each tool call and `turn_ended()` when the turn ends.

Two points keep this honest. First, a command that was *not* approved as administrator runs in a new session with no
terminal (`run` in `shell.py`, `admin=False`), so it cannot use the password sudo remembers. Second, changing the
setting is itself guarded: `osyr sys sudo always|task|minutes` always asks the person for the password first (after
`sudo -k`), the chat never offers "always" for it, and the file is written only by the command's second half, started
under `sudo` with `--elevated`.

## The terminal fence and what a line leaves behind {#fence}

One fact caused two risks: a command of the model shares the chat's terminal with the person. A line could print a fake password question there or read the keys typed, and a job an administrator line left running could use the password sudo remembers for that terminal. Since v0.65.0 four layers answer this.

- **No key agent.** A line is started without `SSH_AUTH_SOCK` and `SSH_AGENT_PID`: the person's SSH agent would sign without asking for a passphrase. Nor does it get the request's ticket for the browser (`FALKEN_GRANT*`, `line_env`).
- **A line without administrator rights is fenced by the kernel.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence.py}} builds a Landlock ruleset that allows everything except the terminal devices (`/dev/pts`, `ptmx`, `tty`, and the chat's own console or serial device, found by its device number); {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence_exec.py}} applies it, with `no_new_privs`, just before bash starts. The kernel judges the file a path ends at, so no way of spelling a path gets round it. Where Landlock is missing or the launcher fails, the line does not run unless the person is asked about that very line, with no "always". The price: programs that make a terminal of their own (`tmux`, `screen`, `script`, `ssh -t`) and setuid helpers (`swaylock` or `podman` by hand) do not work from the assistant's shell; the `osyr` tools for the lock and the box are not fenced.
- **A line with administrator rights keeps the terminal**, because sudo needs it, so no fence is possible. `terminal_reach` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} refuses what it can read: a word that is or may be a terminal device (also built with variables, patterns, links or `$(...)`), and `sudo -S` and `-A`. This check is not complete; the person's approval of the line they are shown is the control.
- **Each administrator line runs in a control group of its own** (`_admin_line` and `end_line` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/line_exec.py}}): it is started through `systemd-run --user --scope`. When the line ends, or times out, or is interrupted, the chat makes the kernel end everything in the scope (`cgroup.kill`), sweeps the terminal's session for what the line started (`sweep`, `strays`), and runs `sudo -k`. Nothing an administrator line leaves keeps running or keeps the password, and that is why `task` and `minutes` no longer carry between two administrator shell commands. On the image, if no scope can be made the line is refused; a leftover that cannot be killed makes the next administrator line refuse. The chat itself is not dumpable (`protect_self`).
- **Lines that ask a program outside the fence to act** (`systemd-run --user`, `at`, a cron entry, `dbus-send`, typing keys) always ask (`swaymsg exec` is refused, [[guards#signals]]), never offer "always", and print why (`outside`). A `swaymsg` command that names a window of the browser (`osyr-browser`, and the ids it had before) asks too (`BROWSERS_REASON`), because the assistant's browser tools work on the browser window the person looked at last, and moving the focus would change that. `crontab`, `osyr-status` and `osyr-firstboot` call `sudo -n` themselves, which the fence would stop, so they run only in whole known shapes (`wrapper_shape`), in a session with no terminal.

Accounts are the person's own: the account tools and the files that define who exists and who administers (`useradd`, `passwd`, `usermod`, `/etc/passwd`, sudo's rules, `pam.d`...) are refused with `USER_ONLY`, and the model is told to point to `osyr people`. `account_line` reads the line the way bash will, and a backstop (`backstop`) refuses what it cannot read in full whenever the line would run with the rights.

Not covered: a fake password window drawn on the desktop; a leftover that moves itself into another control group and calls `setsid`; code an interpreter runs; and any program started outside the fence, which runs with all the person's rights.

## The editor that never opens: `no-editor` {#no-editor}

The assistant's shell has no keyboard. A program that opens an editor by itself (`crontab -e`, `git commit` with no
message, `systemctl edit`, `visudo`) would wait until the time limit. `run` in `shell.py` sets `EDITOR`, `VISUAL`,
`GIT_EDITOR`, `SYSTEMD_EDITOR` and `FCEDIT` to {{file:board/osyr/rootfs-overlay/usr/lib/osyr/no-editor}}, a five-line script
that prints what to do instead ("write the file with a command...") and exits with an error. The classifier blocks
the obvious cases up front (`wants_editor`, with hints such as `HINT_CRON` and `HINT_GIT_MESSAGE`); `no-editor` catches
the ones it did not see. `shell.py` also sets `LC_ALL=C`, no pager and no colour, so that output is the same in any
language, and trims what the model sees (2,800 characters of output, 700 of errors; the whole is saved to a file,
newest 20 kept).

## What this does not protect {#limits}

- **It is a list, not a wall.** A command it understands wrongly, or a program it does not know, is asked about; a
  determined person who says yes to everything is not stopped, and neither is a harmful command the person approves.
- **The person's own account.** Everything that runs does so as that person. It can delete that person's files once
  the person says yes.
- **Reads are only partly followed.** A pattern with more than 5,000 matches, or a path through `/proc/<pid>/cwd`, makes a
  command ask instead of being checked.
- **"Always" is a convenience** that widens what runs without a question; `/permissions` is how to review it.
- **The write tools are off by default**, and their questions follow the same rules as the shell's.

The shell is one of the doors. What an *application* (Notes, Mail) may do, and who is asked for it, is the Falken
host's job ([[falken-apps]]); the `osyr` commands have their own questions inside `osyr-chat`. The whole path of one
request is in [[when-you-ask]].
