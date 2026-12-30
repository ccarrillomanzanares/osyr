---
id: install-and-first-start
title: Installing to disk and the first start
short: Install & first start
summary: osyr-install erases a disk and lays out the two system slots and an encrypted /home; osyr-firstboot then asks the language, keyboard, time zone, password, network and assistant on the first start.
order: 30
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/bin/osyr-install
  - board/osyr/rootfs-overlay/usr/bin/osyr-firstboot
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/carry.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-factory-check
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.path
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.service
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/skel.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-skel-sync
  - board/osyr/rootfs-overlay/usr/share/osyr/skel/
  - board/osyr/rootfs-overlay/home/osyr/
  - board/osyr/rootfs-overlay/etc/login.defs
  - board/osyr/rootfs-overlay/etc/locale.conf
  - board/osyr/rootfs-overlay/etc/vconsole.conf
commit: 981e7eb9
---

## Why this piece exists {#why}

OSYR is delivered as one image that you write to a USB stick and start. That is enough to try it, but a stick is slow,
easy to lose, and has one fixed person with a password that everyone knows. To use OSYR every day it has to be on the
computer's own disk, with its own accounts and with the person's files encrypted. Two programs do that:

- **`osyr-install`** runs once, from the stick. It erases a disk of the computer and copies the system there.
- **`osyr-firstboot`** is the first-start questions. It runs the first time each person logs in.

The rest of this chapter follows them, and then the small files that go with them: the [[glossary#factory-password|factory password]] check, the
shell files of every person (`skel`), and a few defaults in `/etc`.

## The factory password {#factory}

The image ships with a known password: the account `osyr` and the account `root` both have the password `osyr`
(`FACTORY` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}; it is set in
{{file:board/osyr/users.txt}} and in the [[glossary#defconfig|defconfig]], see [[build-and-image]]). A known password is a hole, so three
places care whether it is still in force: the first-start questions, the installer, and `osyr sys status`.
They all use `factorypw.py`, which holds three things:

1. **The test.** `still_factory()` reads `/etc/shadow` (so it must be root) and checks the hash of each account in `ACCOUNTS`
   against the word `osyr`. Python 3.13 has no `crypt` module, so `matches()` calls the C library `libcrypt`, the one
   that [[glossary#pam|PAM]] itself uses, through `ctypes`. It answers true, false, or `None` when it cannot know.
2. **The rule for a new password.** `refusal(password, user)` returns `None` if the password is accepted, or one
   plain sentence. `refusal_code()` gives a code too (`CODES`: `LENGTH`, `FACTORY`, `NAME`, `KEYBOARD`, `REPEATED`,
   `COMMON`). The minimum is `MIN_LEN = 12` characters; the factory word, the user's own name, keyboard rows, one or two
   characters repeated, and a list of common passwords in the seven languages are refused. The comment says it is
   not a strength meter: it closes the doors that are open to anyone. A test checks that `MIN_LEN` equals
   `PASSWORD_MIN_LEN` in `multiuser.py`, because a person's password also locks their files.
3. **The flag.** `update_flag()` writes `/run/osyr/factory-password` with the *names* of the accounts that still have the
   factory password (never a secret), and a second empty file, `/run/osyr/factory-checked`, that means "the check was made".
   `warning()` reads the flag for `osyr sys status`; ordinary users cannot read the shadow file, but they can read
   the flag.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-factory-check}} calls `update_flag()`. It is started as root by
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.service}} at each start, and again by
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.path}} whenever `/etc/shadow` changes
(`PathChanged`: `passwd` and `chpasswd` replace that file, so the warning goes away as soon as the password is changed).

## The installer: osyr-install {#install}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-install}} is a Python program run as root from the stick
(`sudo osyr-install`). It **erases the whole disk it is given**, so most of its code is about being careful.

### What it refuses {#refuses}

- If `/etc/osyr/install.conf` already exists, this is an installed system, and it stops.
- If `root` still has the factory password (`factory_problem()`), it stops, because the system, including root's account,
  is copied to the disk. It tells the person to run `osyr-firstboot --force` or `sudo usermod -L root`.
- If a needed tool is missing (`sfdisk`, `mkfs.vfat`, `mkfs.ext4`, `cryptsetup`...) or the [[glossary#grub|GRUB]] files of the disk are not in
  `/usr/lib/osyr/boot`.
- The source disk, a read-only disk, or one under 24 GB (`MIN_DISK`) is marked unusable by `disks()` and cannot be
  chosen. `needed_space()` also refuses a disk where the system does not fit a slot or where less than 2 GiB would be left for files.
- Nothing is erased unless the person types the disk's name again (`--confirm` in scripts).

### The questions {#questions}

What was typed or pasted before a plain question is dropped, not taken as its answer (`yesno.typed`). In order: which disk; a summary of what is on it and the new layout; the disk name to confirm; **encrypt `/home`?** (Y by default);
if yes, the **start-up passphrase** (`passphrase_problem()`: at least `MIN_PASSPHRASE = 12` characters, not the same few
characters over and over, nothing made mostly of "osyr", a user name, common password words, keyboard rows or counting; length counts, not kinds of
characters); the **first person's** user name and password; and, if encrypted, the **recovery key**. The person has to
type back one group of the key, chosen at random (`show_recovery_key()`), before anything is erased. With
`--passphrase-file` the key is written to a new file instead (`--recovery-key-file`, mode 0600). The passphrase is for the household:
it is asked at every start, and each person still has their own password.

### What it builds {#layout}

`partition()` writes this layout with `sfdisk`, with a random disk signature (so a stick and an installed disk never
share one):

| Partition | Size | Content |
| --- | --- | --- |
| 1 | 256 MiB (`ESP_MIB`) | FAT32 `OSYR_EFI`: the UEFI GRUB, `grub.cfg` and the slot state ([[boot-and-slots]]) |
| 2 | one eighth of the disk, from 8 to 16 GiB (`slot_size()`) | root A, ext4, label `osyr-a` |
| 3 | the same | root B, ext4, label `osyr-b`, empty until the first update |
| 4 | the rest | `/home`, label `osyr-home` |

### The steps of `install()` {#steps}

1. **Free the disk** (`free_disk()`: unmount, close, swap off) and stop if anything is still in use, before touching the table.
   From this point `ERASED` is true, so a failure message can say that the disk no longer starts.
2. **Partition** and make the file systems.
3. **Encrypt `/home`** if asked: `luks_format()` runs `cryptsetup luksFormat` with the options from
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} (see below), the passphrase in key slot 0 and the [[glossary#recovery-key|recovery key]] in slot 1, both
   through a pipe, never a command line or a file. The home volume is then made with `mkfs.ext4 -O encrypt`, so that
   each person's folder can get its own key later ([[people-and-homes]]).
4. **Mount** the new root, the running system (a [[glossary#bind-mount|bind mount]] sees the root without what is mounted on top of it), the [[glossary#esp|ESP]] and the home. The bind of the running system is then made private (`mount --make-private`), so that what is mounted on it next does not cover the running system too.
5. **Hide what the big copy must not take.** Folders of that bind are covered by empty `tmpfs` mounts (file systems in memory):
   - what belongs to this start only: `/tmp`, `/var/tmp` (where services have their private temporary folders) and the
     journal (`VOLATILE_PLACES`). They arrive as empty folders, `/tmp` and `/var/tmp` open to everyone as usual
     (`temp_dirs()`). Copying them would fail: a service's folder goes when it stops, and journald renames and deletes
     its files;
   - the state that running services rewrite (`LIVE_STATE`: wifi, Bluetooth, crontabs, the model's cache and
     `/var/lib/osyr`), which is copied on its own afterwards;
   - if encrypted, the private places of `privstate.PLACES` (wifi, Bluetooth, crontabs, journal, model cache), which go
     to the encrypted volume and never to the clear disk ([[boot-and-slots#privstate]]). `make_private_places()` first
     creates those that no service has made yet, so that all are hidden; a link or a file in their way stops the
     installation.
6. **Copy the system** with `cp -a`, with a percentage. The USB's `/home` is not copied. The masks are then removed and
   `copy_live()` copies the state folders one by one; encrypted, `privstate.fill()` puts the private ones into
   `/home/.osyr-state` instead. The USB's wifi networks are thus carried over. In both, a folder in which a file
   vanished or was replaced during the copy is copied again, `VANISH_TRIES` tries in all at most (3, in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}). The model's saved prompts are not
   copied: their folder arrives empty. Any other copy error stops the installation.
7. **Make the first person** inside the new system (`first_person()`, with `chroot`): it removes the USB's `osyr` account,
   makes the state folder, and calls `people.create_account()` with `admin=True`. That makes the account, the encrypted home and
   the [[glossary#recovery-phrase|recovery phrase]]. The person typed this password themself, so the key file's `must_change` stays off (unlike
   `osyr people add`). The person is an administrator ([[people-and-homes]]).
   Then **carry the stick's first-start answers** (`carry_first_start()`, see [[install-and-first-start#carry|below]]), if the stick's first
   start was finished.
8. **Configure the root** (`configure_root()`): `/etc/crypttab`, a line in `/etc/fstab`, and `/etc/osyr/install.conf`
   (see below).
9. **Install GRUB** (`install_grub()`): the first 440 bytes of `boot.img` into the first sector (the partition table is left
   alone), the BIOS core in the gap before partition 1, `BOOTX64.EFI` on the ESP, and the `grub.cfg` and `grubenv` made by
   `slots.grub_cfg()` and `slots.grubenv("a")` ([[boot-and-slots]]).
10. **Sync and clean up.** Everything mounted is unmounted again in `finally`. During the copy, screen locking is paused
    (`/run/osyr/no-idle`), because the screen once went black at the end of a long copy.

Afterwards the person sees the recovery phrase and types two groups back (`check_phrase()`, up to five rounds). With
`--user-phrase-file` the phrase is written to a new file instead.

The files it writes in the new root:

| File | Content |
| --- | --- |
| `/etc/crypttab` | `home UUID=... none luks,tries=0`: systemd asks for the passphrase on the console at start, and again if it is mistyped (root is locked, so emergency mode would not help). There is no `discard`, which would tell anyone with the disk which blocks are empty. |
| `/etc/fstab` | `/dev/mapper/home` (or the plain UUID) on `/home`, ext4, `defaults,nosuid,nodev` |
| `/etc/osyr/install.conf` | `DATE`, `DISK_ID` (the signature), `SLOT=a`, `MODEL`, `ENCRYPTED=yes\|no`, `ADMINS=<name>`. Mode 0644: names and an id, no secret. Many programs read it to know "this is an installed disk". |

Nobody is logged in automatically on a disk: the login screen asks ([[login-and-session]]).

### The stick's answers go with the first person: carry.py {#carry}

The stick's home is not copied, but what its first start asked should not be asked twice.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/carry.py}} keeps an explicit list, and only that list is carried:

| Answer | File in the home |
| --- | --- |
| language | `~/.config/osyr/lang` |
| keyboard | `~/.config/sway/config.d/10-osyr-keyboard.conf` |
| look | `~/.config/osyr/theme.conf` (and the sway file made from it), and `~/.config/osyr/welcome.conf`, the chat's start screen ([[desktop#welcome]]) |
| assistant | `~/.config/osyr/ai.json`: the providers, **with their API keys**, the active and second one, the temperature |

The machine's answers (its language, time zone, console keyboard, wifi) are already in the system copy. Nothing else
of the stick's home goes: not the chats, notes, mail or browser data.

The installer treats the stick's home as data its account could have shaped. `carry.read_file()` opens each file from
the home down, one name at a time, without following a link, and accepts only a regular file under a size bound;
each file is then parsed (a language and a keyboard from the first start's own lists, the look's own names, `ai.json`
field by field: everything `osyr ai` could have written passes, anything it could not have written is refused, such
as an address that is not `http(s)` or a key with a control character). A hard link is refused too. What is written
is made from the values that passed, never the bytes read; anything wrong in `ai.json` leaves the whole file behind,
and no error there, not even a file nested too deep for the JSON parser, can stop the installation.

A provider that the conversations would be sent to (the active or the second one), or one marked insecure, is not
used on the disk without the person's yes. Before erasing anything, the installer shows each one with the sentence
`osyr ai use` shows ("Your conversations will be sent to ...", and "without checking the server's certificate" for an
insecure one) and asks once, Enter meaning yes. With a no, or in a scripted install (`--user`), the providers are
carried but the disk starts with the local model: `active` is `local`, `second` is `off`, and no `insecure` flag goes.

Writing needs the new home open: it is encrypted with the person's own key ([[people-and-homes]]). The installer
checks that the home has its encryption policy, runs `osyr-homekey open` with the person's password on standard input
(as the login's PAM module does), writes each file 0600 (new folders 0700) owned by the person through a temporary file
renamed into place, and then takes the key away itself through the kernel, whatever happened around `open` (a
timeout, Ctrl+C, an error). It never uses the helper's `close` or `lock`: they end every process of the person's uid.
Three things keep the stick's own session out of the new home while its key is loaded: every mount of the target
lives under the installer's folder `/run/osyr-install`, made root's 0700 whatever the umask (a folder left there that
is not root's stops the installation before the disk is touched); the first person never gets the uid of the stick's
account (`first_person()` records it as given before removing the account, so they get the next one); and
`osyr-homekey create` hands the home to the person only after its key is gone again. If an unmount or the key's
removal fails at the end, the installer says so and tells the person to turn the computer off before leaving it.

When the stick's first start was finished, the installer also writes the machine flag
`/var/lib/osyr/machine-setup-done`, and the person's `firstboot-done` when everything answered was carried. It says in
one line what it carried, with the provider in use and its host. If something could not be carried, it says which and why, the installation goes on, and the
first start on the disk asks again. If the stick's first start was never finished, nothing is carried.

### The encryption parameters: diskcrypt.py {#diskcrypt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} is 33 lines and only holds the parameters, so that no
default of a newer `cryptsetup` can change them silently: LUKS2, the cipher `aes-xts-plain64` with a 512-bit key (XTS
splits it, so AES-256 for the data), and the key derivation `argon2id`. Its memory and time are left to `cryptsetup`
(`PBKDF_MEMORY_KIB = None`), which measures the computer and caps the memory by its RAM, so a 4 GB computer from 2014 can
still open the disk, in about 2 seconds. `format_options()` and `pbkdf_options()` give the command-line options;
`osyr-install` and `osyr security status` both use them.

:::note
The root partitions are not encrypted: OSYR boots without an initramfs, so the kernel must read the root by itself
([[boot-and-slots]]). Only `/home` is encrypted, and the system's personal state is moved there.
:::

## The first start: osyr-firstboot {#firstboot}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-firstboot}} is started by `osyr-console`, the window on the first
workspace, before the assistant ([[desktop]]). It does nothing if the person's flag file
`~/.local/state/osyr/firstboot-done` exists, unless run with `--force`. It writes that file when it ends well; the
installer writes it too, for the first person, when it carried every answer of the stick's first start
([[install-and-first-start#carry|above]]), so that person is asked nothing again.

Every question is answered only by keys pressed after it (`ask` in the program, through `yesno.typed`; v0.76.0). The
"Press Enter" of the first notice is asked again while keys keep coming, and a "[Y/n]" question then counts as no.

It works in one of two **modes**, from `mode()`:

- **stick**: no `install.conf`, or an account that is not in `osyr-people`. One run, with the old steps.
- **person**: an installed disk. There are *personal* steps for every person, and *machine* steps only for an administrator
  when the machine has not been set up (the root-owned flag `/var/lib/osyr/machine-setup-done`).

| Mode | Steps, in order |
| --- | --- |
| stick | language, keyboard, time zone, password, network, assistant |
| person | password (only if an administrator chose it for them), language (their own), keyboard, look, their own assistant; then, for an administrator on a machine not yet set up: language (the machine's), time zone, network, assistant |

Each step is a function. What they do:

- **Before you start:** a notice that OSYR is in development, can make mistakes, and that you should not give it sensitive data. The chat shows it once more only to a person with no record of this step (no `firstboot-done` flag, for example a chat opened before the first start ran), then remembers it (`welcome.disclaimer_due()`, [[desktop#welcome]]).
- **Language** (stick, machine): writes `/etc/locale.conf` through `sudo`. A person's own language goes to `~/.config/osyr/lang` (`LANG=xx_YY`), read by
  `osyr-session`. The seven languages are in `LANGUAGES`.
- **Keyboard:** writes `~/.config/sway/config.d/10-osyr-keyboard.conf` and tells sway; on the stick it also writes `/etc/vconsole.conf`.
- **Time zone:** one of twelve zones or a typed name; it links `/etc/localtime` with `sudo`.
- **Password** (`set_password`, stick): it **cannot be skipped**. It asks for a new password that passes `factorypw.refusal()`, sets it with `chpasswd`
  (through `sudo -S`, the password on standard input), and then **locks root** (`usermod -L root`). If it ends without that, the flag
  is not written and the question comes back at the next start. Ctrl+D leaves; Ctrl+C asks again.
- **Password** (`personal_password`, person): only when an administrator made this person's first password
  (`must_change_pending()` through `osyr-homekey status`). It runs `osyr-homekey passwd` with the old and the new
  password on standard input, because the password also locks the person's files and its key must be re-wrapped
  ([[people-and-homes]]). Never `chpasswd`. The same password again is refused (`SAME_PASSWORD`). The helper also
  replaces the recovery phrase the administrator saw, and the step shows the person's own new one and asks two groups
  back (`people.own_phrase_step`; see [[people-and-homes#must-change]]). When no password change is due but a phrase
  is still owed (the `phrase-due` reminder of a first login cut short), `owed_phrase_step` asks the password and makes
  a new phrase; left empty, it comes back later and never blocks the first start. It is asked once per login:
  `osyr-session` asks it before the desktop and exports `OSYR_MUST_CHANGE=done`, which this step inherits, so a phrase
  skipped there waits for the next login.
- **Network:** shows the wifi networks (`osyr net wifi scan`), asks for one, and connects. The password goes with
  `--password-stdin`.
- **Look:** dark, light or classic, with `osyr ui theme`.
- **Assistant:** `osyr ai advise --measure` measures how fast the local model runs and shows where it should run
  ([[model-server]]). Nothing changes unless the person asks (`osyr ai pair`). A person's own assistant step only
  offers to connect a model of their own; its key stays in their home.

Secrets never go on a command line. The program also writes one line to the trace when it ends
(`trace.timed("firstboot")`), saying "finished" or which steps failed, never what was typed
([[diagnostics]]). A step that fails does not repeat the whole first start: it prints how to run it again, and
the two password steps are the only ones that do come back.

## The shell files: skel {#skel}

Every person's home starts with two files, `.bashrc` and `.bash_profile`, from one source:
{{dir:board/osyr/rootfs-overlay/usr/share/osyr/skel/}}. `post-build.sh` installs them to `/etc/skel`, which
`osyr-homekey create` copies into each new encrypted home, and to `/home/osyr` for the stick ([[build-and-image#postbuild]]).

- `.bash_profile` reads `.bashrc`, and if no graphical session is running and the terminal is `/dev/tty1`, it runs
  `exec /usr/bin/osyr-session`. This is how a login on the first console becomes a desktop ([[when-you-log-in]]).
- `.bashrc` sets a coloured prompt and two aliases, `ls` with colours and `chat` for `osyr-chat`, only in interactive shells, and loads Tab completion of the `osyr` command ([[osyr-cli#completion]]) and Ctrl+Z / Ctrl+Y to undo and redo what you type at the prompt ([[desktop]]).

Files in a home are the person's, and root must never write there: a link planted in a home could make root change
something else. So updates cannot change these files directly. Instead,
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-skel-sync}} runs **as the person**, called by `osyr-session` at
each login, and calls `sync()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/skel.py}}. It follows the same
three-way rule as the code updater, with three copies of each file: the shipped one now (*new*), the shipped one
copied last time (*base*, kept in `~/.local/state/osyr/skel-base`), and the person's file (*current*):

| Case | Result |
| --- | --- |
| the person's file equals the new one | `current`: nothing to do |
| the person's file equals the base (never changed) | `installed`: the new one is written |
| only the person changed it | `kept` |
| both changed, or the base is unknown | `conflict`: the person's is kept, and the new one is saved as `<file>.osyr-new` |
| the person deleted it | `kept`: not brought back, as long as the shipped file has not changed since; if it has, the new one is written (`installed`) |
| the file is a link, or something that is not a file | `skipped` (a link is the person's own arrangement, for example a dotfiles tool) |

`osyr-skel-sync` also rebuilds the person's font cache once per image (`osyr/fontcache.py`), and it never stops the
session from starting.

The folder {{dir:board/osyr/rootfs-overlay/home/osyr/}} holds **frozen** copies of the same two files. They must never be
edited or removed: a system whose updater is older than `skel/` would see them gone from the new tree and delete them from the
person's home, and `.bash_profile` is what starts the session. `FROZEN` in `skel.py` has their hashes, so a file that is still one of them
counts as untouched.

## Defaults in /etc {#etc}

Three small files that the installer and the first start work with:

- {{file:board/osyr/rootfs-overlay/etc/locale.conf}}: `LANG=es_ES.UTF-8`, so the system starts in Spanish until a person or an
  administrator chooses another language.
- {{file:board/osyr/rootfs-overlay/etc/vconsole.conf}}: `KEYMAP=es`, the Spanish keyboard on the text consoles. On the stick the first start
  rewrites it; on an installed disk the person's keyboard choice goes to sway only.
- {{file:board/osyr/rootfs-overlay/etc/login.defs}}: what the shadow tools (`useradd` and others) read. Here:
  `HOME_MODE 0700` (a new home is closed to others), user and group numbers from 1000 to 59999 (the same
  range as `FIRST_UID` and `LAST_UID` in `multiuser.py`), `SHA512` password hashes, and the ranges for the numbers that rootless
  containers use (`SUB_UID_*`, `SUB_GID_*`, see [[the-box]]).

## What this does not do {#limits}

- It does not install onto a disk next to another system: the whole chosen disk is erased.
- Only `/home` is encrypted. The root of the installed system is a copy of the public image.
- The start-up passphrase belongs to the household: whoever knows it can start the computer, but not open a person's
  home, which needs that person's own password.
- A forgotten passphrase can only be replaced by the recovery key, which OSYR does not keep.
