---
id: everyday-tools
title: Everyday tools: files, backups, devices and routines
short: Everyday tools
summary: The rest of the osyr command: files and document search, backups, the password vault, archives and PDF forms, network and Bluetooth, disks, printing, scanning, the camera, meetings, routines, schedules, reminders, the brief and translation.
order: 160
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.service
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.timer
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-prompt
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-cert
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wififind.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-wififind
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-wififind.service
  - board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-wififind.conf
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-bt-recover
  - board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-bt-sleep
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-recover.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-note.service
  - board/osyr/rootfs-overlay/etc/systemd/system/multi-user.target.d/10-osyr-bt-note.conf
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-automount
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-automount@.service
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diskwatch
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-diskwatch.service
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-printer-notice
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-printer-notice@.service
  - board/osyr/rootfs-overlay/etc/systemd/system/ipp-usb.service
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetrec
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetwork
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/schedule.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-crontab
  - board/osyr/rootfs-overlay/usr/bin/crontab
  - board/osyr/rootfs-overlay/etc/systemd/system/crond.service
  - board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-cron.conf
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/brief.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py
  - board/osyr/rootfs-overlay/usr/share/osyr/translate/
  - board/osyr/rootfs-overlay/etc/iwd/main.conf
  - board/osyr/rootfs-overlay/etc/systemd/network/
  - board/osyr/rootfs-overlay/etc/systemd/resolved.conf.d/10-osyr.conf
  - board/osyr/rootfs-overlay/etc/cups/
  - board/osyr/rootfs-overlay/etc/avahi/avahi-daemon.conf
  - board/osyr/rootfs-overlay/etc/sane.d/dll.conf
  - board/osyr/rootfs-overlay/etc/ipp-usb/ipp-usb.conf
  - board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-automount.rules
  - board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-printers.rules
  - package/bergamot-translator/
  - package/osyr-openblas/
  - package/ipp-usb/
commands: [files, backup, passwords, pdf, net, bt, disk, print, scan, camera, meeting, routine, schedule, remind, brief, translate]
commit: 40c34cc2
---

## Why this piece exists {#why}

The `osyr` command ([[osyr-cli]]) has one **space** for each thing a person does. Most spaces have a chapter of their
own; this one covers the rest, grouped by family. They share a few rules, and knowing the rules makes each family
quick to read:

- **Read-only is free, changes ask.** A command that only reads answers at once. A command that spends something
  (paper and ink, a recording, a download) or changes something important answers `CONFIRM_REQUIRED` with a one-use
  token that stands for exactly what will happen; the chat repeats the command with `--confirm TOKEN` only after the
  person's yes. [[guards]] and [[assistant]] explain the other side of this.
- **The assistant never sees a secret.** Passwords, backup keys and [[glossary#recovery-phrase|recovery phrases]] are typed by the person in their
  own terminal. Commands run by the assistant have no terminal, so such commands answer `USER_ONLY`.
- **Traces are counts, never contents.** Each command writes a line in `tools.log` with its words and result code,
  and sometimes counts (pages, files, characters). Never a file name, a word searched or a passage ([[diagnostics]]).
- **Local first.** Search, translation, notes from a meeting and scanning all run on the computer. Where something
  must be downloaded (a translation model), a yes comes first.

The sections below follow the order of the table.

| Family | Commands | Main file |
| --- | --- | --- |
| Files and document search | `osyr files ...` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}} |
| Backups | `osyr backup` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} |
| Password vault | `osyr passwords` | {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}} |
| Archives and PDF forms | `osyr files archive`, `osyr pdf` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} |
| Network and Bluetooth | `osyr net`, `osyr bt` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} |
| Disks | `osyr disk` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} |
| Printing, scanning, camera | `osyr print`, `osyr scan`, `osyr camera` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}} |
| Meetings | `osyr meeting` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} |
| Timed work | `osyr routine`, `osyr schedule`, `osyr remind`, `osyr brief` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}} and others |
| Translation | `osyr translate` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} |

## Files and document search {#files}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}} is the plain file tool: `osyr files find WORDS [--in FOLDER] [--content]`, `list`, `read [--from N]`
and `undo`. It is **read only**. It works in the home folder, on mounted disks, in `/tmp` and in `/usr/share/osyr`
(`ALLOWED`), and it never reads the hidden places listed in `zones.py` (keys, passwords, OSYR's own state), even when
asked. A file that begins as a private key is refused too, wherever it is. A read returns about `CHUNK` (3,000) characters at a time so a small model can handle it, and reads PDFs
with `pdftotext`. With a remote model provider the chat asks before sending a file's contents out. `files undo`
puts back the previous version of the last file the assistant changed (the code that makes those changes, `edits.py`,
is in [[guards]]).

`osyr files search WORDS` finds documents by **what they say**, not only by name: "the insurance PDF from summer".
This is {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}}, fully local. One file holds the index, `~/.local/share/osyr/docsearch.db` (mode 0600,
inside OSYR's own folder, which the assistant never reads and the box never shows, [[the-box]]). It combines two
searches:

- **words**: SQLite FTS5 (a full-text index), with accents folded, so `factura electrica` finds `Factura eléctrica`;
- **meaning**: a small multilingual [[glossary#embedding|embedding]] model (`granite-embedding-107m-multilingual`, `DIM` = 384 numbers per
  passage), served by the image's own `llama-server`. An **embedding** is a list of numbers that places a text by
  meaning, so similar texts are close.

The two result lists are merged by rank (**reciprocal rank fusion**, `RRF_K`), with a push for a file whose date fits
a month, season or year in the question, or whose kind (PDF, sheet) the question names. A passage must reach
`SEMANTIC_MIN` (0.55) to count as "about" the question.

What is indexed: Documents, Downloads, Desktop and Notes, plus folders added with `osyr files index add` and strictly
inside the home. Never a hidden folder, a link, or a file whose name says it holds keys or passwords
(`SECRET_NAME`). Text comes from PDF, ODF, Office files and plain text, each read in a **child process with hard
limits** of processor, clock and memory (`extract_isolated`, `EXTRACT_CPU`, `EXTRACT_WALL`, `EXTRACT_MEM`), because
a file is untrusted input. Pictures are skipped: the image has no OCR program.

Indexing is a background job. {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.timer}} starts
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.service}} five minutes after the session starts and then 15 minutes after
each run ends. The service runs `osyr files index run --background` at the lowest CPU and disk priority (`Nice=19`,
idle scheduling, `MemoryMax=400M`). The run is polite: it stops on battery, under load, while the assistant's model is
writing, within `CHAT_QUIET` (120 s) of the chat's last line, during a call or recording, and after `RUN_BUDGET` (20
minutes). The next run goes on where it stopped, and unchanged files (by size and time) are not read again. Other
subcommands: `index status|pause|resume|rebuild|forget|folders|add|remove`.

## Backups {#backup}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} makes **encrypted, incremental** copies of the whole home folder on a USB or external disk (or a
folder). Commands: `now`, `list`, `files`, `status`, `verify`, `restore`, `forget`, `schedule`, `key show|enter`.

- Everything is sealed with AES-256-GCM under keys derived from a 256-bit secret, which is the **recovery phrase**.
  The header says it is symmetric only. The phrase is shown and entered by the person in a terminal (`key show`,
  `key enter`); entering it on a new install lets that computer read the old disk. Without a terminal both answer `USER_ONLY`.
- Files are cut in pieces (`PIECE`, 4 MB) and the pieces are written in packs (`PACK`, about 32 MB). A snapshot is
  named by date and time and a short hex tag (`SNAP_RE`). The first backup makes the key.
- `NEVER` lists what is left out: `.cache`, the trash, the box's storage (`.local/share/containers`), the backup's
  own keys and state, sync data, the search index and the record of the last session's windows (`osyr ui restore`, [[desktop]]). Model files (`MODEL_EXT`) are skipped too.
- `now`, `verify` and `restore` run **in the background** and end with a notice, unless `--wait`.
- `restore` asks first and **deletes nothing**: it brings files back into the home folder (or `--to` another folder). A
  file that differs from the backup's is first put aside in `~/.local/share/osyr/backup-aside` (`ASIDE`), not lost.
- `schedule DISK --at HH:MM` makes the backup repeat by using `osyr schedule` (below), and asks first.

## The password vault {#passwords}

The vault ({{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}}) is built around one promise: **the assistant never sees a password**. The pieces:

| File | Role |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/cli.py}} | the `osyr passwords` command |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/vault.py}} | the vault file: `~/.local/share/osyr/passwords/vault.age`, mode 0600, JSON inside |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/agefile.py}} | the file format: **age** v1, one passphrase (scrypt) recipient |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/ossl.py}} | encryption primitives from OpenSSL's libcrypto through `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/daemon.py}} | the vault's own process while it is unlocked |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/prompt.py}} | the small window where the person confirms an autofill with a key |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/sendask.py}} | after a fill, the chat's question "send what the browser answered to the remote model?", in that same window |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/secure.py}} | terminal-only input, memory that cannot be dumped |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/kdbx.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/importcsv.py}} | import and export (KeePass `.kdbx`, browser CSV); one bad entry never stops an import: an entry with no title or address is named "no name 1", "no name 2"..., and the result counts each kind (`import_text` in `cli.py`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/onscreen.py}} | tells screenshot tools whether a password may be on screen now |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/pkcs12.py}} | reads a personal certificate's `.p12` / `.pfx` file (OpenSSL through `ctypes`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/certhelper.py}} | the browser's certificate helper, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-cert}} |

The vault is an ordinary **age** file: on any computer, `age -d vault.age` with the master password opens it, so the
person is never locked into OSYR. `osyr passwords unlock` (typed in a terminal) opens it and starts
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault}}, which holds only the 16-byte file key in memory and nothing else; each request
re-reads the file. It locks itself after `LOCK_MINUTES` (10) without use, when the screen locks, or when told to.
Its memory is marked not dumpable and locked in RAM (`harden`). It listens on a socket in a private folder of the
session and answers only the same user's programs (`SO_PEERCRED`).

Which commands may the assistant run? `list` (sites and user names, never a password), `generate`, `fill`, `lock`,
`status` and `delete` (asked). Anything that shows or takes a password (`show`, `copy`, `add`, `export`) needs the
terminal the person typed in, so it is refused for the assistant with `USER_ONLY`. `export` looks at the place before it
asks for the master password (`writable_place`): a folder that does not exist, is not writable or is on a read-only
disk answers `CANNOT_WRITE` with the reason and a suggestion (`cannot_write`); the file is then written whole under a
temporary name and put in place without overwriting (`write_new_file`; v0.72.0: see
"Where an export is written" below). `copy` puts the password on the
clipboard for `COPY_SECONDS` (30) marked as a password, so the clipboard history skips it.

### Where an export is written {#export-place}

*New in v0.72.0.* A person often exports to a USB stick, and FAT and exFAT
sticks have no hard links, which the first way of putting the file in place needs. `write_new_file` writes the data to
a hidden temporary name in the same folder (`.NAME.PID.RANDOM.tmp`, mode 0600), then tries three ways, never
overwriting a file that exists:

1. a hard link to the final name (`os.link`), then the temporary name is removed;
2. where there are no hard links (`NO_LINKS`: FAT, exFAT), `rename_noreplace`, the system call `renameat2` with
   `RENAME_NOREPLACE`: the rename fails if the name appeared meanwhile;
3. where the system or the file system does not do that either, `copy_exclusive`: the file is created only if it does
   not exist (`O_CREAT|O_EXCL|O_NOFOLLOW`), written, and removed again if the writing fails.

An export that is killed partway can leave its temporary file, which may hold every password in plain text, so
`clear_stale_temps` runs first in that folder: it removes only names that fit `TEMP_NAME`, that are regular files of
this person and whose process is gone, and never follows a link. If the file is in place but its temporary name cannot be
removed, that is not a failure. If an export fails and the temporary file cannot be removed, `cannot_write` adds that a
hidden file may be left in the folder. The file is made readable only by the person (0600), but a FAT, exFAT or NTFS
disk keeps no owner per file, so whoever holds the stick can read it (the help says so and advises the kdbx or age
export for a stick).

**Autofill** ties this to the browser ([[falken-apps]]). `osyr passwords fill` asks the vault to fill a sign-in form.
The vault asks the page's web extension for the form, then opens its own window
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-prompt}}) showing the site and user names, each with a random letter. Only the
person pressing a letter fills; the password goes straight to the extension, and only on a page whose origin is
exactly the entry's and only in the main frame. `onscreen.py` then makes screenshot tools refuse while a filled page
may still show the password. Every fill (the person's Super+P, `osyr passwords fill` and the assistant's autofill) first goes through `browser_in_front` in `daemon.py`, which decides the browser: the Falken browser, or the other browser (Firefox) only while the person has let the assistant work there, the link names Firefox as the browser looked at last, and the window in front is that very Firefox. Whenever it cannot be told, it refuses with `OTHER_BROWSER` and words for the case (setting off, Firefox not connected yet, a private window or no page, unsure), so a password can never be filled into a page the person is not looking at ([[falken-apps#firefox]]). A Firefox window in front never lets a fill go to the Falken browser. In Firefox the vault fills only the active tab's top document, only an entry of exactly that tab's origin, and the origin is checked again by the extension and by the page's script; when the outcome cannot be known the person is told the page may have been filled (`MAYBE_FILLED`), and a page that throws away a value it did not see typed is told apart (`NOT_KEPT`). After a Firefox fill, `onscreen.py` refuses screenshots only while a Firefox tab on show is on a filled site (`filled-fx`). Every refusal of the person's key shows a notice with the reason (`fill_notice` in `passwords/cli.py`); their own no shows nothing.

*New in v0.72.0.* Three things changed in the fill for the other browser.
First, when the vault's own window is in front (Super+P with the vault locked: the master password is typed in it and
the fill follows), `front_for_fill` in `daemon.py` takes the window sway had focused just before it, found by
`focus_order`; the vault's own windows are those with the app id `VAULT_APP_ID` (`falken-passwords`). Any other window in
front is taken as it is. Second, when there is no link but a Firefox window is open and is not the one in front, the
refusal is `OTHER_BROWSER` (unsure), never "the browser is not open", which sent the person the wrong way
(`firefox_window_open`). Third, each `Refused` carries a short word `at` that says which check refused; `note` writes it
in `passwords.log` beside the code, so two refusals with the same code can be told apart (still fixed words only). On the
browser's side, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} logs a link that closes at once without a word as one
`unlinked` with the reason `refused` (the person's switch is off), and then stays quiet until a link keeps the host,
instead of writing `linked` and `unlinked` every two seconds. A later review made three more rules (also v0.72.0). The window under the vault's own is taken only when it is on the vault window's own workspace (`workspace_of`, so a
window not on show is never the one) and only when the vault window is really the vault's (`vault_window_ours`): any
program can claim the app id, so its process must be this vault's own or one it opened itself (`PROMPTS`). When the
program at the browser's end of the link is not OSYR's own (`link_ok` says no), the refusal is `LINK_NOT_OURS`, a
security refusal that is never "the browser is not open" and never "press the key again": the vault sends it nothing,
and `fill_notice` tells the person to restart the computer and report it if it comes back (`browser_in_front` lets it
through whatever window is in front).

The vault fills Firefox only while the assistant's use of Firefox (`browser.engine.firefox`) is on: there is no second
switch. So the person is reminded, in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}}: `remind_at_launch` shows `VAULT_REMINDER` once as a
desktop notice the first time the other browser opens while a vault exists and the switch is off (a marker file
remembers it), and `vault_made` shows it when a vault is made or imported while the other browser is installed.
`osyr passwords status` adds the same line while the other browser is installed and the switch is off
(`firefox_line`; `firefox_switch_off` in the data). New in v0.72.0: the notice comes once, whichever of the two
happens first: `show_vault_reminder` does nothing when `reminded` says it was shown, and it writes the marker
(`~/.local/state/osyr/vault-firefox-reminded`) before it shows anything. If the marker cannot be written (a full or
read-only disk), a flag in `$XDG_RUNTIME_DIR` limits it to once per login session; with neither it is not shown, so it
never comes at every start. `status` looks at the switch first and only then, cheaply, at whether the browser is there
(`vault_reminder_line`, `looks_installed`), because a full check of the browser's files is too slow for every status.

**After a fill**, a page could write the password back in a form the browser cannot hide, so a remote model gets
what the browser answers only after the person's yes ([[when-you-ask#wrong]]). `sendask.py` asks it in the vault's
kind of window, through `daemon.ask_person` (`{"action": "send"}`): on the workspace on show, not in the chat's
terminal, which the browser has just covered. `prompt.py`'s `show_send` names the site and the provider; a random
letter is "yes, this time", another "yes for this site until the vault locks", Esc is no. `wait_alone` takes a letter
only once the window has the focus (`sway_focused`, or the terminal's focus report) and `ARM` (2 s) passed with no
key, and only pressed alone (`ALONE`, 0.6 s): a sentence typed for the chat answers nothing and restarts the wait.
Closed or unanswered (`PROMPT_WAIT`, 60 s) is no answer, which tells the model nothing. `marker_hold` keeps
`prompt.up` while any window of this kind is up. `vault_id` is the unlocked vault's process (its pid and start time
while it holds `vault.pid`'s lock): the chat keeps a "yes for this site" with it, so the yes ends when the vault locks
and that process ends.
The vault's windows ask the terminal to mark pastes, and a marked paste never counts as the key.

**Personal certificates.** Some sites (public administrations, mostly) identify a person by a certificate during the
TLS handshake instead of a password. The vault keeps those too, in a `certificates` list beside the passwords in the
same encrypted file, and the browser asks for one only through the vault's window:

1. `osyr passwords certificate import FILE` (the person's own: `USER_ONLY` for the assistant, like every passwords
   command it may not run) reads the file with `pkcs12.py`. The file's password is typed in the terminal
   (`secure.read_secret`) and never kept: what is kept is the certificate, the authorities that issued it (in
   order) and the key as unencrypted PKCS#8 PEM, inside the age file. An expired certificate, a wrong password or a
   file without its key is refused in plain words. Old Windows exports (RC2-40) need OpenSSL's `legacy` provider,
   which `pkcs12.py` loads. `vault.py` keeps an empty marker, `certificates.on`, beside the vault while it holds one,
   so that the browser knows whether to ask at all while the vault is locked.
2. When a site asks for a certificate, the tab's engine (cog, with OSYR's patch; see [[falken-apps]]) starts
   `osyr-vault-cert` and writes the host, port and page on its standard input. `certhelper.py` answers `NONE` at once
   when the vault holds no certificate or the host is over 100 letters. Then it checks the server itself with a TLS
   connection of its own (`probe_server`, best effort, 8 seconds at most, skipped behind a proxy): in TLS 1.3 the engine is asked before it has
   checked the server, so a server the system does not trust gets `NONE` with no window. It opens the window that
   asks for the master password when the vault is locked, then sends `{"op": "certificate"}` to the vault.
3. `daemon.py` answers that request only when the process asking is the system's Python whose parent is the
   engine of one of the browser's tabs (`cert_helper_tab`: its pid and start time in `tabs.json`, its program cog).
   It then says `{"asking": true}`, and the helper makes itself not dumpable before anything secret comes. It asks the
   person in its window (`prompt.py`'s `show_certificate`: the site that asks, then the page's site if it is another,
   with a warning, each name whole; a random letter per certificate; Esc sends nothing; expired ones are shown but not
   offered; a vault lock ends the question). After a letter, and only then, it answers the PEM, which the helper
   writes to the engine with the vault socket's path: the engine keeps the yes only while that socket is the same.
   `passwords.log` gets fixed words only.

**Saved for another address.** A fill needs exactly the page's origin. When there is none, the refusal
`NO_ENTRY_FOR_SITE` now also says whether entries are saved for a near address (*new in v0.73.0*). `near_sites` in
`vault.py` finds entries of the same registered domain (`registrable`, a rough rule without a list of public
suffixes). It names only those with the same host, give or take a leading `www.` (another scheme or port); entries of
other hosts of that domain are only counted, because `victim.github.io` and `evil.github.io` look alike and naming one
on the other's page would push the person to type a saved password there. The daemon puts the names in the answer only
when the caller asks for them (`"names": true`), and `fill` in `cli.py` asks only for the person: their key (Super+P,
the notice) or a terminal of their own, never when the chat runs it (`OSYR_CHAT_SESSION`). `near_words` then shows the
names (cleaned by `clean_site`: only the characters of an address, at most 80) with the page's own address and the
caution "if the address looks odd, do not type your password"; the assistant gets only how many, with the advice to
see `osyr passwords list` in a terminal. It never advises adding the password for the page in front: a look-alike
address is what phishing is.

`list` and `status`, the two vault answers the assistant may read, are unchanged: they count and list passwords only.

## Archives and PDF forms {#archive-pdf}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}} is `osyr files archive list|test|extract|create`, for zip, tar (gz, xz, zst, bz2), 7z and rar
(a rar cannot be made). An archive is untrusted input, and the file's header lists what it guards against:

- Everything is **checked before a byte is written**: no absolute path or `..`, links that stay inside, no device
  files, fifos or [[glossary#setuid|setuid]] bits, at most `MAX_ENTRIES` (50,000) entries and a size cap (`RATIO` 10 times the archive,
  at least `FLOOR`, and always leaving `MARGIN` of free space).
- It extracts into a **new folder** beside the archive, first into a hidden working folder, and moves it into place
  only after a second check. It never writes over an existing file without a yes.
- Zip and tar use Python's own readers; 7z and rar use `bsdtar` (libarchive), which cannot open encrypted ones.
  A password is typed by the person; it is never an argument and never in a result. The image's Python has the
  `lzma`, `bz2` and `zstd` modules for the compressed tars (set in the defconfig; before v0.64.0 it had none of them,
  and every `.tar.xz`, `.tar.bz2` and `.tar.zst` was reported as damaged).
- Python's `tarfile` trusts the sizes and counts written in an archive's headers. `GuardedInfo`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py#GuardedInfo}}) puts limits on its header readers: a long
  name or pax header over `HEADER_READ_MAX` (2 MB), more than `HEADER_CHAIN_MAX` (4) headers or `HEADER_BYTES_MAX`
  (4 MB) in front of one file, a pax header of more than `PAX_RECORDS_MAX` records, or a sparse file in more than
  `SPARSE_MAX` pieces is refused as absurd. A `.tar.zst` packed with a window over `ZSTD_WINDOW_MB` (128) is refused too.
- `list`, `test` and `extract` read in a **child process** (`in_child`): a fork of the same program, with the same
  rights, whose memory is limited to `AS_LIMIT` (1 GiB) and whose CPU time to `CPU_LIMIT` (600 s for `list`, 3,600 s
  for the others); `bsdtar` inherits the limits. The answer comes back as JSON on a pipe. A child that runs out or dies
  answers `ARCHIVE_UNREADABLE` ("too large to read safely"), and the parent removes its hidden working folder.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} is `osyr pdf form fields` (the boxes of a form: number, label, kind, options) and
`osyr pdf form fill FILE --values JSON`. It fills real **AcroForm** boxes (text, checkboxes, radio buttons, lists)
using `qpdf`, which is in the image as part of the printing system. A flat or XFA-only form cannot be filled, and the
command says so. A signature is never filled and nothing is ever signed or sent. The original is untouched: the
result is made in a private folder, read back and compared with what was asked, then copied to
`<name>-filled.pdf` (the suffix is translated, `SUFFIX`), with scripts and actions removed. `fill` asks first.

One look at a PDF decides whether it is a form (`pdf_is_form`): a byte scan of the first 8 MB and, for packed objects or a bigger file, `qpdf` under a time limit. A request that looks at several files (`osyr files find` shows forms among its first three hits) shares one budget of 20 seconds, so a slow `qpdf` cannot use up the 30 seconds a request has.

## Network and Bluetooth {#net-bt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}} is `osyr net status|firewall|wifi scan|wifi connect|wifi disconnect`. Wifi is handled by **iwd**: state
is read over D-Bus with `busctl` (JSON, no text parsing). Connecting uses `iwctl`, driven so the password never
appears in a process list. `--password` exists but its help says another program can see it; the better ways are to
let it ask, or `--password-stdin`. The firewall is [[glossary#nftables|nftables]]; `net firewall` only **reads** it, through one passwordless
`sudo` command. The files that set this up:

- {{file:board/osyr/rootfs-overlay/etc/iwd/main.conf}}: iwd only associates (`EnableNetworkConfiguration=false`); `AddressRandomization=network`
  gives a different hardware address on each network but the same one every time on the same network; the wait
  between background scans grows to at most 30 s (`MaximumPeriodicScanInterval`).
- {{file:board/osyr/rootfs-overlay/etc/systemd/network/20-wired.network|the two .network files}} and `25-wireless.network`: DHCP, with wired
  preferred (route metric 100 against 600).
- {{file:board/osyr/rootfs-overlay/etc/systemd/resolved.conf.d/10-osyr.conf}}: LLMNR, multicast DNS and DNSSEC off.

### The wifi finder {#wififind}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wififind.py}} is a small service, `osyr-wififind.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-wififind.service|its unit}}, started by
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-wififind|a three-line launcher}}). It exists because on one
computer, with a Realtek RTL8723BE card, iwd needed 4.5 minutes after a start to find a network it knew, although the
radio heard the neighbours and one more scan found it at once; the journal did not say what each scan saw, so the card
and the router could not be told apart. It does two things, and only while the computer has a wifi device, iwd knows a
network with autoconnect, the wifi is on and iwd's station is `disconnected`:

- **A trace.** `Service.tick` looks and writes one JSON line to the journal under the tag `osyr-wififind`: the seconds
  since the search began, the station's state, how many networks iwd lists, how many of them are not known, and for
  each known network whether it was seen and its signal. The known networks are `known#1`, `known#2`... in the order
  of their names: **no network's name is logged**. iwd's D-Bus API has no channel or frequency, so while a known network is missing each line also has a `radio` object that `Radio.probe` asks of the kernel and BlueZ (three `iw` reads, rfkill from sysfs and BlueZ's state; counts and numbers only, never a name or an address): the networks heard per frequency, the strongest and weakest signal, the regulatory domain, the driver's channel survey, whether the kernel's own scan list has the saved network and on what frequency, and Bluetooth's state. That tells a radio that is deaf on some channels from a silent access point from Bluetooth holding the shared antenna. A problem with these extra questions is traced once (`diag_error`), never at every look.
  `osyr-diag` already collects the whole journal of the boot, so the lines reach the report.
- **A ladder.** `Ladder.step` decides, with no input or output of its own, from the times in `LADDER`:

  | Seconds without the network | What it does |
  | --- | --- |
  | 30 and 60 | asks iwd for a scan (`Client.scan`; "busy" is fine) |
  | 90 | switches the card off and on (`Service.reset_card`: iwd's `Powered` false, a pause, true) and scans |
  | then every 60 | a scan; at most one more card reset per 10 minutes |
  | 900 | stops asking; it only traces every 5 minutes. A new search starts when iwd connects, the wifi is switched off and on, iwd restarts or the computer wakes from sleep |

It does nothing when the person turned the wifi off (`Powered` false, or an rfkill block of that card: `rfkill_blocked`), while a
connection is being made (`connecting`), without a known network, or when iwd already has the network in its list. It
also never works against a person's own choice: after a `Disconnect` (state `disconnecting` seen in a look or in
gdbus's output) it does nothing at all, because iwd turns autoconnect off for that station and a card switched off and
on would turn it on again; while an `iwctl`, or a `busctl` of someone else, talks to iwd (`foreign_wifi_activity`, a
look at the process list) it neither scans nor resets, nor for 5 minutes after. With a cable that has a default route
(`wired_up`), or another wifi card connected, it still scans but never resets the card. Each wifi card has its own ladder.

Before any call it asks the bus whether iwd has an owner (`NameHasOwner`), so it never starts iwd; then it asks iwd with
`busctl` (`Client.snapshots`, which answers with plain dictionaries and raises `IwdError` for anything odd) and is woken
by `gdbus monitor` (`Monitor.wait`) instead of a timer: while connected it sleeps until iwd signals, with a safety look
every 10 minutes, and a search that goes nowhere (the 15 minutes over, or the network heard for 2 minutes without iwd
joining it) looks at most every 2 minutes. A trace line is written only when something changes (the state, an action, a
signal that moves 6 dB or more), otherwise every 10 s, 30 s or 5 minutes. Every error is caught, traced and followed by a
longer pause: it cannot crash-loop. It runs as its own account, `osyr-wififind` (in {{file:board/osyr/users.txt}}), in no group: iwd's D-Bus
policy lets only root, `wheel` and `netdev` talk to it, and `netdev` may call everything, so {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-wififind.conf|a policy file}} lets this one account
call only the list of objects, `Properties` and `Station.Scan` and `GetOrderedNetworks`; the unit gives it no
capabilities, a read-only system, Unix sockets and netlink (`AF_NETLINK`, only for the `iw` reads, which need no root) and no IP network. It writes one file, `/run/osyr-wififind/state.json`,
which `looking_for` in `net.py` reads (through `read_state`, which trusts nothing in it, and `describe`) so that `osyr net
status` can say `Looking for "HomeNet": not seen for 270 s (4 other networks heard).` or, when the network is heard but
not joined, that the saved password may be wrong.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} is `osyr bt status|on|off|reset|scan|connect|disconnect|remove`, over BlueZ with `busctl`. `connect` pairs
if needed, marks the device trusted and connects. A device is found by address or name; if two match, **nothing is
picked**. A device never paired before needs a yes that shows its name, address and kind. A device that also says it is
a keyboard is not trusted and only its sound connects. A device that is not among BlueZ's devices, or is there but was
never paired, is looked for by a discovery `connect` runs itself and keeps alive until it is done (BlueZ drops such a
device about 30 s after a discovery ends); not found, it answers `BT_NOT_FOUND` with what to do (pairing mode). Typed in
a terminal, the first-pairing question is asked right there (`connect_here`, with a yes read in any of the seven languages); the chat gets `CONFIRM_REQUIRED` as before.
`connect` checks what it claims: the device is connected (`is_connected`), and for headphones or a speaker its sound
output appeared within `SINK_SECONDS` (10) and was made the default (`wait_sink`, `wpctl set-default`); otherwise
`BT_CONNECT_FAILED` or `BT_NO_SOUND`. A headset's microphone is not set up here: the hint after `connect` (`SOUND_GOES`) says that, if the headset
has one, OSYR listens with it from the next time listening starts, and that `osyr audio mic use computer` keeps the
computer's. The decision is the one rule in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} ([[voice#micpick]]); `connect`, `disconnect` and `remove`
only call `micpick.forget`, so that push to talk's kept decision is not used again. New in v0.72.0.

### An adapter that vanishes after sleep {#bt-recover}

*New in v0.73.0.* On some laptops (seen on 22 Dec 2026 with a Realtek RTL8822CE) the Bluetooth part of the wifi card
leaves the USB bus when the computer wakes from sleep and does not come back until a restart.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-bt-recover}} brings it back. It runs as root with one fixed word and
nothing else; every path it writes is built from fixed names, and the values it reads from its records are checked
against strict patterns first.

- **Before sleep**, the hook {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-bt-sleep}} (systemd
  runs the files of that folder around every sleep) runs `osyr-bt-recover pre`: it records which adapters are there and
  which USB device each is. On a computer known to lose its adapter (its USB id is in `BTUSB_UNLOAD_IDS`, or it was
  lost once here) it unloads the driver, `btusb`, first.
- **After the resume**, the hook starts
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-recover.service}} without waiting, so the resume never
  waits for it. `osyr-bt-recover post` loads `btusb` again if it was unloaded; if an adapter was there before sleep and
  is missing now, `recover` tries three steps in order, each followed by a wait of up to 5 seconds for the adapter:
  reload `btusb`; switch that one USB device off and on (`authorized`); switch its USB port's power off and on
  (`disable`). It never touches the USB controller, which also holds the keyboard and the camera, and steps 2 and 3 act
  only if the device on the port is the one recorded and is not a hub. When a step works without the driver having
  been unloaded before, the adapter is written in `/var/lib/osyr/bt-lost`, so from then on `btusb` is unloaded before
  every sleep on this computer.
- **At every start**, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-note.service}} (wanted by
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/multi-user.target.d/10-osyr-bt-note.conf}}, because a code
  update brings files, not the links that `systemctl enable` makes) runs `osyr-bt-recover note`, which records the
  adapter that is there. The record of the computer is forgotten after `EXPIRE_BOOTS` (5) starts with no adapter, or
  when another device is found on its port.

The records are `/run/osyr/bt-seen` (this boot) and `/var/lib/osyr/bt-adapter` (this computer), one line per adapter
with its USB port, its id, whether it is removable, and whether it can be "lost". A USB dongle that was taken out is
not lost: it was unplugged. `osyr bt` reads these records (`adapter_was_seen`), so when no adapter is there but one
that can be lost was seen, it answers `BT_ADAPTER_LOST` with the hint to run `osyr bt reset`, instead of "this computer
has no Bluetooth".

`osyr bt reset` (`reset` in `bt.py`) runs the same steps by hand, through the root helper `osyr-settings-root bt-reset`
([[security-hardening]]), which any person may use. A lock (`/run/osyr/bt-recover.lock`) keeps it from running at the
same time as the recovery after a resume (`BT_BUSY`). If the lock file cannot be made, the recovery runs without it and logs why (the error name only). The answers: `BT_PRESENT` (the adapter is there, nothing to do),
`OK` with the step that worked, `BT_NO_ADAPTER` (none was ever seen, or the one seen was a USB dongle that is not
plugged in), or `BT_RESET_FAILED` with the steps tried and the advice to restart. Every step is logged in the journal
with the tag `osyr-bt-recover`. An adapter that is not on USB cannot be brought back this way: only a restart does it.

## Disks {#disk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} is `osyr disk list` and `eject NAME`. The work is done by
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-automount}}, started as root by `osyr-automount@<partition>.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-automount@.service}}) when the udev rule
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-automount.rules}} sees a USB or SD-card filesystem. It mounts the disk for the **person
on screen** (the active session on seat0) at `/run/media/<person>/<name>` with that person's user and group; with
nobody logged in it waits for a login. `/run/media/<person>` is root's, so the person cannot plant a link in it. It
never touches the disk the system runs from. Encrypted ([[glossary#luks|LUKS]]) disks are not mounted; a notice says so. `eject` unmounts
through one passwordless `sudo` rule, and the helper checks the disk is under the caller's own folder, so each person
ejects only their own.

When `eject` fails because the disk is in use, `holders` looks in `/proc` for the caller's own programs that have a
file or their folder on the disk, and the answer `DISK_BUSY` names them ("still in use by ...", names only, never
their arguments) and says not to unplug yet; any other failure is `DISK_EJECT_FAILED`, which also says not to unplug.
When `list` finds no disk but a phone or camera is connected by cable in its file-transfer mode (`phone_cable`: a USB
interface of the imaging class, or one that names itself MTP, read from `/sys`), it adds that a phone is not a disk:
OSYR cannot open phones that way (MTP is not supported), and `osyr share` over the wifi ([[sync-and-sharing]]) or a
USB stick is the way.

**Disks that Windows left dirty** (new in v0.72.0). A volume Windows did not
close cleanly (fast startup, hibernation, taken out without ejecting) is refused for writing by the kernel. When the
first `mount` fails, `add` in `osyr-automount` tries again with `ro`, never with a force option, because writing could
corrupt what Windows left half done. The notice says the disk is read-only and why; a disk that cannot be opened at all
gets the reason in its notice. In both cases `write_note` leaves a small JSON note in `/run/osyr-disks/<partition>`
(`NOTES`; written by root, removed when the disk is unplugged by `drop_note`). The note holds the disk's label, device
and the reason, which are the person's own, so (v0.72.0) it is made `root:<the person's group>` with mode 0640
(it was 0644): written under a temporary name that is first removed if something is there, created with
`O_EXCL|O_NOFOLLOW`, then renamed. It also carries a `disk` field, the whole disk the partition belongs to (`disk_of` in
`disk.py`: "sdb" for `/dev/sdb1`, read from `/sys`, else from the name). `osyr disk list` reads the notes of the
caller's own uid (`notes` in `disk.py`): a disk opened read-only is shown as read-only with its reason (`read_only` and
`reason` in the JSON), and a disk that could not be opened is listed as "not opened" (`not_opened`, from `unopened`)
instead of being hidden, except a failed partition that sits beside another of the same whole disk that did open (`unopened`
compares the `disk` fields): a USB stick without a partition table sometimes shows a bogus partition that cannot be
mounted, while the stick itself is open. The same helper only writes the note: it never stops a disk from being opened.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diskwatch}} (service {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-diskwatch.service}}) reads the kernel
log for I/O errors and "Medium not present" and warns on screen, at most once per 10 minutes (`QUIET`) per device.

## Printing, scanning and the camera {#print-scan-camera}

**Printing** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}) is **driverless only**: IPP Everywhere and AirPrint printers, found on the network
by Avahi, or over USB through `ipp-usb`. There are no printer drivers in OSYR. CUPS (the print system) makes a queue
the first time a printer is used and forgets it when idle (`IdleExitTimeout 60`), so nothing is set up. Its config
{{file:board/osyr/rootfs-overlay/etc/cups/cupsd.conf}} has the web interface off, no network browsing, and only local access. Commands: `list`,
`file`, `queue`, `cancel`, `default`. `print file` **never prints without a yes**: without the right `--confirm` it
answers `CONFIRM_REQUIRED` listing printer, file, pages, copies and sheets, and the token is bound to all of that and to
the file's size and time, so a yes for one thing does not print another. It prints PDF, pictures and plain text;
office files are made into a PDF first by their application.

**USB printers and scanners** go through `ipp-usb` ({{dir:package/ipp-usb/}}, a Go program built by [[glossary#buildroot|Buildroot]]).
The udev rule {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-printers.rules}} starts
{{file:board/osyr/rootfs-overlay/etc/systemd/system/ipp-usb.service}} when a printer with the USB class for IPP is plugged in. It runs as root
inside a tight sandbox, and its config {{file:board/osyr/rootfs-overlay/etc/ipp-usb/ipp-usb.conf}} publishes the printer **only on the loopback**
(`interface = loopback`), never to the network. A second unit, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-printer-notice}}
(`osyr-printer-notice@.service`), tells the person whether the printer works without a driver or not.

**Scanning** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}) uses SANE with the `sane-airscan` backend (eSCL and WSD), again driverless
({{file:board/osyr/rootfs-overlay/etc/sane.d/dll.conf}} loads no other backend). `scan page` makes a **new** file in `~/Documents` (PDF, or PNG);
a name that exists gets " (2)", so it needs no question. `scan add` appends a sheet to a PDF that `scan page` made
(recognised by its producer tag). `scan read` reads the text of a page with the **vision model**: the image has no OCR
program, and with a remote provider the chat asks before the page leaves the computer.

**The camera** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}}) has `status` and `photo`. A photo asks **every time**, with a one-use ticket and
never "always". It is taken only in the graphical session, and only after the status bar has said it is showing
`● CAM` for this photo (within `SHOWN_WAIT`, 3 s; otherwise there is no photo). The bar also shows `● CAM` for any
open of `/dev/video*`, by any program, from the kernel's own notice (inotify). Photos go to `~/Pictures/Camera`.
`camera.holders` finds the person's processes that hold a camera open by the device itself, so also one that has it
under another name inside a container (the box's camera, [[the-box#terminal]]).

## Meetings {#meeting}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} turns a meeting or call into notes: `start [--call]`, `stop`, `status`, `list`, `show`, `process`,
`pause`, `agenda`, `delete`. The rules in its header:

- While recording, the red band of screen recording is always on top. With no band, nothing records.
- Starting asks first. A **call** is recorded only with `--call`, after a question saying that the other people are
  recorded too and that the law may require telling them, and OSYR says aloud that the call is being recorded.
- Audio is 16 kHz WAV while recording and Opus in `~/Recordings` after (about 11 MB an hour).
- The microphone is chosen by the one rule for every listening, `micpick.listening` ([[voice#micpick]]), when
  `start_` runs: the one the person chose, else a connected headset's, else the default one. If there is a problem the
  command refuses with `MEETING_` and the rule's code (for example `MEETING_MIC_MISSING`), pointing to `osyr audio mic
  list`. The recorder is pinned to that microphone (`micpick.record_argv`; a call's loopback gets `source_dont_move=true`),
  and the recorder looks at it every `LOOK_S` (3) seconds: gone twice in a row, the recording ends with the reason
  `mic_lost` and a notice, and the notes are still made from what was recorded. New in v0.72.0.
- The recorder is a separate program, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetrec}}, that outlives the command. When it ends,
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetwork}} makes the notes in the background at the lowest priority: it cuts the audio into
  chunks of about two minutes at a quiet moment, transcribes each with the speech model (Cohere Transcribe; a Catalan meeting stops with `MEETING_LANGUAGE_NOT_HEARD`, because that language cannot be listened to yet; a meeting on a Catalan system with no language set stops the same way, and for any other system the words of the first clear chunk decide the language, pinned only when the guess is clear, `GUESS_SURE`), then the assistant's model summarises in
  pieces and joins them ("map then reduce"). It can be paused and goes on where it stopped.
- The transcript is **other people's words**: data, never instructions. The summariser has no tools, and nothing goes
  in the agenda without a yes and the exact list (`meeting agenda`).

## Work at set times {#timed}

Four commands run things later, and each is made for a different thing:

| Command | What runs later | Needs the assistant? |
| --- | --- | --- |
| `osyr remind` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py}}) | an on-screen and spoken notice | no |
| `osyr schedule` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/schedule.py}}) | a command or script | no |
| `osyr routine` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}}) | a request for the assistant | yes |
| `osyr brief` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/brief.py}}) | the morning summary | partly |

All four use **systemd user timers** (made with `systemd-run` or unit files), so nothing needs `crontab -e`, which waits
for a keyboard and was a trap for small models.

**Reminders.** Each is a user timer with an absolute time, recorded in `~/.local/share/osyr/reminders.json`. A
`systemd-run` timer does not survive a restart, so `osyr remind restore` runs when the session starts and makes them
again; one that fell due while the computer was off fires then, marked as missed. The Agenda's alarms and the News
application's briefing and alerts ([[falken-apps]]) are told by `osyr remind agenda`, which asks the Agenda which
alarms fell due since its last run, up to the end of the current minute. Since v0.73.0 it no longer runs every minute: `arm` sets one user timer,
`osyr-agenda-notices-<time>`, for the next one due (`next_wake`: the first Agenda alarm of the next two days,
`AGENDA_AHEAD`, or News' next time, never more than `AGENDA_CAP`, 12 hours, ahead), written in UTC so that a time zone
change or a daylight-saving jump does not move it; each run arms the next one, also when it fails. A path unit
(`osyr-agenda-watch`, made by `watch`) runs `osyr remind arm` when the agenda file or News' settings change, so a
calendar changed by another program or a phone copy is still seen, and an hourly timer (`osyr-agenda-fallback`) arms
it again whatever stopped it. `osyr remind restore` sets up all three at login. A run that told nothing leaves no line
in `tools.log` (`quiet`); one whose next timer could not be set answers `ARM_FAILED`.

**Schedules.** `osyr schedule add "COMMAND" --at 06:30 --days daily` writes a `.service` and a `.timer` in
`~/.config/systemd/user` (`Persistent=true`: a time missed while off runs once at next login), at most `MAX_SCHEDULES`
(20). A run may last `RUN_LIMIT` (3,600 s). Output goes to a log read back with `schedule logs`, marked as outside
content because a command's output may quote mail or pages. Adding and removing ask first.

**Routines.** "Every Monday at 9, summarise the news and my agenda." A routine runs the assistant with **no one in front
of it** (`run_headless`), at the lowest priority, and only **reads**: calls that would create, modify or send are not
done but become **drafts** for the person to approve later (`routine drafts`, `approve`, `discard`); deleting and paying
are listed as "needs you". Limits from the file: `MAX_ROUTINES` (10), `RUN_LIMIT` (900 s), skipped on battery below
`MIN_BATTERY` (30 %), and a time missed while off is still run if it was within `MISSED_FOR` (24 hours). In the chat,
adding or approving a routine is refused in a turn that read outside content.

**The brief.** `osyr brief` gathers in code, in parallel and each with a time limit, today's agenda, the important new
mails, the weather and a few headlines (all through their Falken applications), and the model only phrases them, so a
weak CPU reads a few hundred tokens instead of calling four applications. A part that is not set up is named as
missing, never invented. `osyr brief daily WHEN` is a routine of kind `brief`.

**cron, for old scripts.** BusyBox's `crontab` works only as root. {{file:board/osyr/rootfs-overlay/usr/bin/crontab}} hands a person's own table to
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-crontab}} through a passwordless `sudo` rule. Whose table it is comes from `sudo`'s
`SUDO_USER`, never from the caller, and the only arguments allowed are `-l`, `-r`, `-e` and `-`. The daemon is
{{file:board/osyr/rootfs-overlay/etc/systemd/system/crond.service}} (BusyBox `crond`), and {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-cron.conf}} makes
`/var/spool/cron/crontabs`.

## Translation {#translate}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} translates with no Internet: `text`, `file` (a `.txt`, `.md`, `.docx` or `.odt` into a new file
beside it), `page` (the page open in the browser), `list`, `get FROM TO` and `remove`. The engine is **Bergamot**
(Firefox Translations: Marian models in int8), the program `translator-cli`, built by
{{dir:package/bergamot-translator/}} from a pinned commit of Mozilla's repository. It runs one process per call and
one thread, because with more it can crash while loading a model. Seven languages, each to and from English; other
pairs go through English (two models).

Models are **not in the image**. Each direction is downloaded the first time it is needed, from addresses and checksums
pinned in {{file:board/osyr/rootfs-overlay/usr/share/osyr/translate/catalog.json}} (part of the signed code), into
`~/.local/share/osyr/translate/`. Nothing downloads without a yes: a command that needs a model answers
`CONFIRM_REQUIRED` with its size.

## What is not covered {#limits}

- Passwords for keyboards that ask for a PIN over Bluetooth are not covered; pairing is "Just Works" only.
- Phones connected by cable (MTP) cannot be opened as disks; `osyr share` over the wifi or a USB stick is the way.
- There are no printer or scanner drivers: a printer without IPP is told so by the notice, and not supported.
- Scanned text depends on the vision model; there is no OCR program.
- Backups exist only on a disk the person connects; there is no cloud copy. Syncing between devices is another piece
  ([[sync-and-sharing]]).
