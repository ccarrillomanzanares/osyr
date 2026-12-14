# OSYR multi-user plan

14 Dec 2026. Branch `multiuser-plan`, written against `fd2331ce` (main). Ships in **v0.60.0**, together with the
installer's security work (encrypted `/home` with argon2id and a recovery key, `/home` `nosuid,nodev`, the machine's
state bind-mounted from a root-owned folder on the `/home` volume). Paths under `usr/` and `etc/` are inside
`board/osyr/rootfs-overlay/`; `lib/` means `usr/lib/osyr/osyr/`. Line numbers are for `fd2331ce`.

Goal: several people on one machine, each with their own account, files, assistant memory, settings, keys, box, sync
space and call identity; one or more administrators. Today OSYR has one account (`osyr`, uid 1000) and its threat
model says so: "Out of scope: ... several people who do not trust each other on one laptop" (`docs/SECURITY.md:29`).
v0.60.0 moves that line: people on one machine are protected from each other; an administrator can read a person's
files only while that person is logged in (their home is encrypted with their own key otherwise). Owner's decisions
of 14 Dec are in section 4.1.

## 0. Summary

- Most of the per-person code already follows `$HOME` / `XDG_*` (memory, chats, keys, sync, calls, box, backups,
  docsearch index, schedule, routines): it works for a second account unchanged.
- What breaks is the **system side**: one hard-coded account in the login path, sudoers, mounts, notices and
  permissions; device groups that let a person who is not on screen use the microphone and camera; and **one local
  model server open to every local account, with its prompt cache and saved slots shared**, which would leak one
  person's conversation and memory notes to another.
- v0.60.0 cut (owner's answers of 14 Dec, section 4): **one person on screen at a time** (log out to switch),
  administrator vs ordinary person, a person list on the login screen, `osyr people`, a guarded shared model server,
  the start-up passphrase for the `/home` volume (the machine's shared state) **and each person's home encrypted with
  their own key, opened by their login password** (fscrypt v2, section 2.3). No automatic login on an installed disk.
  Fast user switching and two people using the model at once come later (section 3.3).

## 1. Inventory of single-user assumptions

Severity: **B** breaks with a second person (does not work, or works for the wrong person); **L** leaks between
people; **P** gives an ordinary person too much; **T** tests only.

### 1.1 The account itself

| Where | What | Sev | With a second person |
|---|---|---|---|
| `board/osyr/users.txt:7` | `osyr 1000 ... audio,video,render,wheel,systemd-journal`, password `=osyr` | P L | every account made like it is an administrator (`wheel`), reads every journal (`systemd-journal`), and opens the microphone, camera and sound card directly (`audio`, `video`) even when another person is on screen |
| `etc/subuid`, `etc/subgid` | only `osyr:100000:65536` | B | a second person's box (`podman` rootless) has no subordinate ids; `tests/vm-checks.sh:1524` checks only `osyr` |
| `lib/image.py:56-61` `COPY_FILES`/`COPY_DIRS` | no `etc/subuid`, `etc/subgid` | B | ranges given to added people are lost at the next image update (the new root's files hold only `osyr`) |
| `lib/image.py:825-859` `merge_accounts` | keeps added users (uid 1000-59999), their own groups and memberships | ok | already multi-user; new image groups (e.g. `osyr-people`) must exist in the image for membership to carry |
| `board/osyr/permissions.txt:20`, `etc/tmpfiles.d/osyr-greeter.conf:6` | `/home/osyr` 0700 by name | B | a new home gets the mode `useradd` gives (no `/etc/login.defs` in the overlay: check `HOME_MODE`); nothing re-closes it at start |
| `board/osyr/permissions.txt:11` | `/etc/osyr/diag.token` 0640 root:**1000** | B P | only `osyr`'s group can send a problem report |
| `board/osyr/post-build.sh:23-27`, `home/osyr/.bash_profile` | skeleton written into `/home/osyr`, no `/etc/skel` | B | a new account starts without `.bash_profile`, so tty1 login never runs `osyr-session` |
| `lib/skel.py:12,29`, `usr/lib/osyr/osyr-skel-sync` | per-home sync against `usr/share/osyr/skel` | ok | works per person once the first two files exist |
| `usr/bin/osyr-firstboot:28,74,232,252` | factory password `osyr` changed for the running account; does Wi-Fi, keyboard, AI advice | B | mixes machine steps (Wi-Fi, model choice, the factory password) with personal ones (language, keyboard); runs per home (`~/.local/state/osyr/firstboot-done`), so each new person would be asked the machine questions again |
| `lib/factorypw.py:12,168`, `usr/bin/osyr-install:83` | the factory password is the account's name `osyr` | B | refusal assumes one name |

### 1.2 Login, screen, session

| Where | What | Sev | With a second person |
|---|---|---|---|
| `usr/lib/osyr/osyr-getty:47,61-66` | `LOGIN_USER=osyr`, or one `LOGIN_USER=` in `install.conf` | B | exactly one person can log in on tty1 (autologin or the screen) |
| `osyr-getty:3-11,96-101` | autologin: always on the USB stick, once per start on an encrypted disk | P | the disk passphrase stops being an identity: whoever types it lands in the one account |
| `osyr-getty:201` → `/run/osyr/login-user`; `lib/login.py:544-557` `login_user()`; `usr/lib/osyr/osyr-greeter:471` | the screen shows one name, falls back to `osyr` | B | no person list, no way to pick |
| `lib/login.py:152`, `osyr-settings-root login-look`, `/var/lib/osyr/login-look.conf` (copied by `image.py:58`) | one look/language/keyboard for the screen, written by "the" person's session at every login | L B | the last person to log in sets the screen for everyone, and the screen shows that person's choice (minor leak) |
| `home/osyr/.bash_profile` (`[ "$(tty)" = /dev/tty1 ]`), `usr/bin/osyr-session:2` | the desktop only on tty1 | B | one desktop at a time; a second person cannot log in while the first is logged in (accepted for v0.60) |
| `etc/pam.d/greetd`, `login` | faillock + `pam_unix`; `pam_env envfile=/etc/locale.conf` | ok | per account already; language at login is the machine's |
| `etc/pam.d/greetd-greeter:6-8` | only `osyr-greeter` may run the screen | ok | |
| `lib/image.py:1332-1365` `logged_in`, `sway_answers` | any uid ≥ 1 session on tty1, any `/run/user/*` sway | ok | already per uid |
| `usr/lib/osyr/osyr-sleep-lock:6-11` | locks every desktop of uid ≥ 1000 | ok | already multi-user |

### 1.3 Privilege (sudo NOPASSWD, helpers, notices, mounts)

| Where | What | Sev | With a second person |
|---|---|---|---|
| `etc/sudoers.d/zz-osyr-{cron,disk,firewall,power,settings,share}` | every rule names the user `osyr` | B | a second person gets none of them (crontab, eject, suspend on low battery, time zone, lid, share) |
| `etc/sudoers.d/wheel` | `%wheel ALL` with password | ok | the administrator rule; ordinary people must not be in `wheel` |
| `lib/secchecks.py:942-955` `EXPECTED_NOPASSWD` | the list is `osyr|root|...` | B | `osyr security status` flags any new rule (by group) as unexpected |
| `usr/lib/osyr/osyr-automount:26-27,102,118` | mounts at `/run/media/osyr` with `uid=1000,gid=1000` | L B | a USB disk plugged in by person B is mounted as person A's, under A's name |
| `etc/sudoers.d/zz-osyr-disk`, `lib/disk.py:14` | eject only under `/run/media/osyr` | B | |
| `lib/notify.py:70` `send_to_user(user="osyr")`; callers `osyr-automount:90,110,120`, `osyr-diskwatch:36`, `osyr-printer-notice:58,61`, `lib/power.py:225`, `lib/update.py:512`, `lib/image.py:1530` | every system notice goes to `osyr` | B L | the person on screen does not see "disk connected", "update failed", "battery"; a disk label goes to a person who is not there |
| `usr/lib/osyr/osyr-crontab:8` | takes the user from `SUDO_USER` | ok | per person already |
| `usr/lib/osyr/osyr-share-port:10` | only a port of the caller's `osyr share` (`SUDO_UID`) | ok | per person already |
| `usr/lib/osyr/osyr-settings-root:3-20` | time zone, lid, power profile, model threads, update check pause, login look | P | machine-wide settings; see 2.6 for who keeps which |
| `lib/models.py:58,252`, `lib/image.py:69-73` | models and image updates need root (`sudo`, password) | ok | administrator only, as wanted |
| `usr/lib/osyr/osyr-factory-check` | lists accounts with the factory password | ok | per account |

### 1.4 The local model, voice, document search

| Where | What | Sev | With a second person |
|---|---|---|---|
| `usr/bin/osyr-llama:141-143` | `llama-server` on `127.0.0.1:8083`, `-np 2 --kv-unified`, no key | L | any local account (and any program of any person) can send requests, read `GET /slots`, and call `/slots/N?action=save|restore|erase` |
| `usr/bin/osyr-llama:157-161`, `etc/systemd/system/osyr-llama.service` (`CacheDirectory`) | saved slots in one folder of the service | L | `lib/agent/core.py:1024` puts the person's memory notes (`memory.prompt_block()`) in the system prompt with the local model; `usr/bin/osyr-chat:730-793` `warm_prefix` saves that prefix to a file named by a hash of it (`warmup.slot_name`). B can save slot 0 while it holds A's conversation, or restore a file holding A's notes. Prompt-cache reuse also gives a timing signal about A's text. `GET /slots` may show prompt text (to verify on the shipped llama.cpp) |
| `lib/image.py:994-1046` `carry_llama_slot` | the newest slot file goes to the new root | L | carries one person's notes as "the" warm prefix |
| `lib/docsearch.py:139` | reads `GET http://127.0.0.1:8083/slots` to see if the agent is busy | B | must keep working behind the guard (2.5) |
| `usr/bin/osyr-chat:70`, `lib/ai.py`, `lib/sys.py`, `lib/power.py`, `usr/bin/osyr-status`, `osyr-diag`, `osyr-hwtest` | clients of port 8083 | B | all go through the guard |
| `etc/systemd/system/osyr-embed*.{service,socket}` | embeddings on `127.0.0.1:8086`, stateless, `-np 4` | ok | nothing kept between requests; shared is fine |
| `osyr-llama-vision*` on 8085 | `-np 1`, no slot save | L (small) | prompt cache of the last image; erase on person change (2.5) |
| `lib/voice.py:666-689`, `lib/talk.py`, `lib/ptt.py` (`$XDG_RUNTIME_DIR/osyr`) | whisper and Piper run per session | ok | per person already |
| `etc/security/limits.d/osyr-audio.conf` (`@audio nice -11`), `etc/systemd/system/user@.service.d/osyr-audio-rt.conf` | priority by group `audio` | B | if people leave `audio` (2.6), the login session limit must follow another group |
| `/home/.osyr/models` (`lib/models.py:30`, both llama units' `BindReadOnlyPaths`) | shared models, root-written | ok | shared on purpose |

### 1.5 Per-person features (work as they are)

`lib/box.py:166` (`USER` falls back to `osyr`, only a default), box storage in `~/.local/share/containers`;
`lib/backup.py:38` (the person's own home); `lib/sync/sources.py:206`, `lib/sync/cli.py:91` (per home);
`usr/lib/systemd/user/osyr-{call,call-ring,sync,docsearch}.*` (user units; `call/daemon.py:110` listens on port 0,
no clash); `lib/schedule.py`, `lib/routine.py:1032`, `lib/remind.py` (user timers: they run only while that person is
logged in, `var/lib/systemd/linger` is carried but nobody lingers); `lib/clipboard.py:56-99`, `lib/trace.py:54`,
`lib/shell.py:19`, `lib/memory.py`, the vault (`usr/lib/osyr/osyr-vault`, per session); `lib/printing.py:532`
(`cancel -u $USER`). Nothing to change for v0.60 beyond the docs: with one person on screen at a time, another
person's calls do not ring and their reminders wait until they log in (say so in help.md).

### 1.6 Shared machine state

`/home/.osyr-update*`, `/home/.osyr-update.log`, `/home/.osyr-image-trial` (`lib/image.py:51,311,1314`,
`lib/update.py:56`): root's, machine-wide, correct. `var/lib/iwd`, `var/lib/bluetooth`: Wi-Fi and pairings are the
machine's (shared by everyone, like other desktops); `lib/net.py:326-340` connects through `iwctl` as the person, so
whoever iwd's D-Bus policy lets in can add or forget networks — verify for a second account. `var/spool/cron/crontabs`
one file per user, fine.

### 1.7 Tests that name the account (T)

`tests/vm-checks.sh` (30 lines: `:186-188` home 0700, `:1524` subuid, `:1727`, `:2240` `getty-finds-the-home`),
`tests/factory_cases.py` (23), `tests/shellguard_cases.py` (15), `tests/bench_cases.py` (14), `tests/sandbox_cases.py`
(10), `tests/login_cases.py`, `tests/hardening_cases.py`, `tests/secstatus_cases.py`, `tests/doubles/admin.py`,
`sandbox/session` (7), `scripts/login-preview/lock.sh:7-8`. Most use `/home/osyr` as a fixture, which stays valid
(the first person may keep the name, D1); the ones to change are listed with each package below.

## 2. Target design

### 2.1 Accounts and roles

- **Person**: uid ≥ 1000, member of group **`osyr-people`** (new, fixed gid in `users.txt`), home `/home/<name>`
  mode 0700, own subuid/subgid range (65536 each, allocated by `useradd`), no `wheel`, no `audio`, `video`,
  `systemd-journal`. Keeps `render` only if the GPU path needs it (sway goes through logind/libseat: check).
- **Administrator**: a person who is also in `wheel` (sudo with their own password, as today). Only an administrator
  can: add, remove, lock a person or make one administrator; install or update the system (`osyr update image`, `update
  code`), download or switch models (`osyr ai local get|use`), change the firewall, the machine's AI settings, the
  model threads, unlock a person's faillock, and read every journal. At least one administrator always exists
  (`osyr people remove` and `admin off` refuse the last one).
- **The first person** is made by `osyr-install` and is an administrator; the person types the user name (D1).
- New command **`osyr people`**: `list` (everyone may list names and roles, no more), `add NAME [--admin]`,
  `remove NAME` (asks each time: keep the encrypted home in `/home/.osyr-removed/`, or delete; D6), `admin NAME on|off`, `lock|unlock NAME`, `password NAME` (admin resets; the person
  changes their own with `passwd`). Every change asks (`confirm`) and runs through a root helper
  `usr/lib/osyr/osyr-people-root` called with `sudo` **with password** (no NOPASSWD rule: these are administrator
  actions; `password` is the reset of 2.3.4). The helper checks the name (`[a-z_][a-z0-9_-]{0,31}`, not a system name, not starting with a dot so it can
  never meet the installer's root-owned state folder on `/home`), runs `useradd -m -G osyr-people -K HOME_MODE=0700`,
  creates the encrypted home (`osyr-homekey create`, 2.3.2), copies the skeleton into it, sets the password (stdin,
  never on a command line), shows the recovery phrase once, and logs to the journal.
  Remove: kill the person's processes by uid, `userdel`, then the home is moved to `/home/.osyr-removed/<name>-<date>`
  (root 0700) or deleted (asked); the crontab and the box storage go with the home. The agent may call `people list`;
  `add/remove/admin/password` are refused from the chat (`--elevated` only from a terminal), like `update image`.
- `/etc/skel` gets `.bashrc` and `.bash_profile` (the same frozen files `post-build.sh` copies to `/home/osyr`).

### 2.2 Login and screen

- `osyr-getty` stops naming one user. The rule (D3, follows from D2): **no automatic login on an installed disk**, with
  one person or several: a home opens only with its person's password, and only the login can give it. The USB stick
  (no `install.conf`) stays as today: one person (`osyr`), home not encrypted, automatic login; `osyr people add` is
  refused there ("install OSYR first"). The "encrypted disk: autologin once per start" branch (`osyr-getty:6-8,96-101`)
  goes away.
- `osyr-getty` writes `/run/osyr/login-users` (names of `osyr-people` members, read from `/etc/passwd` and `/etc/group`,
  never from homes); the screen shows the list (arrows, Enter), then the password. One name: as today.
- The screen's look: the **machine's** look, written only by an administrator's session (`login-look` stays NOPASSWD
  but the helper accepts it only from a `wheel` member) — or language picked on the screen. Per-person look applies
  after login. (No per-person look on the screen: it would tell who uses the machine.)
- **Switching** (v0.60): log out, the screen comes back (greetd stays on tty1). The menu's "Log out" warns about
  unsaved work. Fast switching (a second session on another VT, `chvt`) is later (3.3).
- Lock: unchanged (swaylock as the person; `osyr-sleep-lock` already covers every desktop).
- `pam.d/greetd` and `login`: add `account required pam_succeed_if.so quiet user ingroup osyr-people` for the
  graphical path, so a system account can never get a desktop; root keeps the console only via the recovery entry.

### 2.3 Encryption and recovery (decided 14 Dec: both layers in v0.60)

Two layers:

1. **The `/home` volume** (the installer branch, as given): LUKS2, argon2id, the start-up passphrase asked by
   `systemd-cryptsetup`, and a recovery key. It protects what is shared by the machine and kept on that volume in
   the installer's root-owned state folder: Wi-Fi (`var/lib/iwd`), Bluetooth, the journal, the model's slot cache,
   **and the people's wrapped home keys (below)**. Everyone who starts the computer needs this passphrase: it is the
   household's, not a person's identity.
2. **Each person's home** (`/home/<name>`): encrypted with its own 256-bit key. Without the person's password (or
   their recovery phrase) its files and file names cannot be read, by another person, by an administrator while the
   person is logged out, or by someone who knows the start-up passphrase and boots the USB stick.

#### 2.3.1 The mechanism: compared

What our tree has (Buildroot at `~/osyr/build/buildroot`, read only): kernel `CONFIG_FS_ENCRYPTION=y`,
`CONFIG_FS_ENCRYPTION_ALGS=y` (`board/osyr/kernel/kernel_base.config:2966-2968`), `CRYPTO_XTS`, `CRYPTO_CTS`,
`CRYPTO_AES`, `CRYPTO_SHA512` built in (`:35,1783,1829,1980`; `AES_NI_INTEL` is a module, `:1784`), `KEYS=y`;
`package/fscryptctl` (v1.3.0, C, Apache-2.0, one binary, not in our defconfig); `package/linux-pam` 1.7.2 (in the
defconfig, `pam_exec` included); systemd **258.7** (`package/systemd/systemd.mk:22`) with `BR2_PACKAGE_SYSTEMD_HOMED`
available but off (`-Dhomed=disabled`), `userdb` off; `package/go` 1.27.2 (host Go: a Go package can be built);
no package of Google's `fscrypt` tool or of `pam_fscrypt`. In the image already: libcrypto (OpenSSL 3.6) with
argon2id and ChaCha20-Poly1305 through `lib/passwords/ossl.py:186-254` (the vault's primitives, tested).

| | **A. fscrypt v2 + `fscryptctl` + own small helper** | B. Google `fscrypt` + `pam_fscrypt` | C. systemd-homed (LUKS per home) |
|---|---|---|---|
| New in the image | `fscryptctl` (Buildroot package, one C binary), `usr/lib/osyr/osyr-homekey` (Python, ~400 lines), PAM lines | a Go package (CLI + `pam_fscrypt.so` built with cgo against Linux-PAM): we package it; Go runtime inside `greetd`, `login` and `sudo` processes | `homed`, `userdbd`, `pam_systemd_home`, `homectl`, libfdisk; probably polkit for `homectl` by people |
| Key from the password | argon2id (`ossl.argon2`, the installer's parameters) wraps a random key with ChaCha20-Poly1305 | its own argon2id "login protector" | LUKS2 key slot per home (argon2id) |
| Password change re-wraps | our helper, with the old and new password (2.3.3) | `pam_fscrypt` in the password stack | `homectl passwd` (built in) |
| Recovery | a recovery-phrase protector of our own (2.3.4) | its "recovery passphrase" | `homectl --recovery-key=yes` |
| Accounts | stay in `/etc/passwd`/`shadow`: every tool of 1.1-1.3 and `merge_accounts` keep working | same | records in `/var/lib/systemd/home/*.identity` + userdb NSS, uids 60001-60513: `osyr-getty`'s `/etc/passwd` reading, `merge_accounts`, factorypw, secchecks, `/etc/subuid` for podman, sudoers groups all to rework, and the identity folder carried across A/B |
| Storage | the home folder on the one `/home` ext4 (`-O encrypt`) | same | a LUKS loop file per home **inside** the LUKS `/home`: double encryption on old CPUs, a fixed size per home to grow and shrink, a filesystem inside a filesystem |
| Fit with the installer's single volume and A/B | direct | direct | poor |
| Size | M-L | L (new language toolchain in the build, review of a large external codebase in the login path) | L+ |

**Chosen: A.** It adds one small C tool that Buildroot already packages and a helper written with primitives the image
already has and tests; accounts stay where all of OSYR reads them; nothing runs in the login path but `pam_exec` and
our helper. B would bring a Go toolchain and a large module into every PAM process for the same result. C fights the
single LUKS volume, the A/B carry and every `/etc/passwd` reader. Rejected also: eCryptfs (deprecated), gocryptfs /
FUSE (a daemon per person, no package, slower).

#### 2.3.2 How it works

- **Filesystem**: the installer makes `/home`'s ext4 with `-O encrypt` (4 KiB blocks, the default). Policy **v2**
  (`fscryptctl set_policy`), contents AES-256-XTS, names AES-256-CTS (kernel defaults).
- **Keys**: `osyr people add` (root helper) makes a random 64-byte key, adds it (`fscryptctl add_key /home` with the
  key on stdin, never in argv), sets the policy on the new empty `/home/<name>`, copies the skeleton, then removes the
  key. It writes `<state>/homekeys/<uid>.json`, root 0600, in the installer's root-owned state folder on the `/home`
  volume (so both A/B slots see it, and it is under the start-up passphrase): the key identifier, and one entry per
  protector: `{kind: password|recovery, kdf: argon2id, salt, t, m, p, nonce, sealed}`. The key is never written in
  the clear.
- **Login** (`pam.d/greetd`, `pam.d/login`): after `pam_unix` succeeds, `auth optional pam_exec.so expose_authtok
  quiet /usr/lib/osyr/osyr-homekey unlock` (root, password on stdin; the helper reads `PAM_USER` and ignores accounts
  with no key file, e.g. the USB stick's `osyr` and system accounts). It unwraps the key and adds it to the `/home`
  filesystem. A wrong unwrap (cannot happen after `pam_unix` unless the two drifted, 2.3.3) is logged and the login
  goes on with a locked home, which `osyr-session` detects (`~` unreadable: ENOKEY) and shows "your home could not be
  opened: use your recovery phrase" instead of a broken desktop. An `account` line refuses a desktop to a person whose
  home stays locked.
- **Logout**: a drop-in on `user-runtime-dir@.service` (`ExecStop=` the helper `lock <uid>`), which systemd stops when
  the person's last session ends, removes the key (`fscryptctl remove_key`). logind must end the person's processes
  first: `KillUserProcesses=yes` for everyone (today only for `osyr-greeter`,
  `etc/systemd/logind.conf.d/osyr-greeter.conf:5-6`), so the box, PipeWire and timers do not keep files open; a key
  with files still busy is reported ("incompletely removed") and retried once after 5 s, then logged.
- **While logged in**: a v2 key is filesystem-wide, so the home is protected by its 0700 mode like today; root (an
  administrator) can read it then. Suspend keeps the key (the lock screen protects); locking homes on suspend is later.
- **Before login nothing reads a home**: checked list: `osyr-getty` only `stat`/`chmod`s the folder itself
  (`close_home`, `osyr-getty:118-140`; works on an encrypted folder); the screen never reads homes (`lib/login.py`, the look comes
  from `/var/lib/osyr/login-look.conf`); `tmpfiles` `z` lines touch only the folder's mode; `crond` would run a logged-out
  person's crontab against a locked home: `osyr-crontab` keeps working but the help says jobs run only while the person
  is logged in, and the job fails with a clear line in the journal; no linger (1.5). `osyr-factory-check`, `secchecks`
  (run by root with `sudo` from the person's own session), `osyr-sleep-lock` (only `/run/user`) do not read homes.
- **sudo/su into a locked home**: `sudo -u B` by an administrator gets encrypted names and ENOKEY: B stays private.
  The `sudo` PAM stack gets **no** unlock line (typing a password to sudo must never open a home). `su` is not used
  (root has no password; BusyBox lost its setuid bit, `permissions.txt`).

#### 2.3.3 Password change

The key's password protector must change with the password, so the password changes only through the helper:
`osyr-homekey passwd` (root, via `sudo` NOPASSWD for `%osyr-people`, the caller from `SUDO_UID`), old and new password
on stdin: unwrap with the old, verify, wrap with the new (same argon2id), write the key file atomically, then
`chpasswd` for that one account. `passwd` for people becomes a small wrapper calling it (shadow's `passwd` loses its
setuid bit in `permissions.txt`, like `chfn`/`chsh` today, and stays for root). `osyr-firstboot` (`:252`, `chpasswd`
through sudo) and `osyr people password` call the helper. If the two ever drift (an administrator ran `chpasswd`),
the next login cannot unwrap: the screen says to use the recovery phrase (2.3.4), which also re-wraps with the current
password.

#### 2.3.4 Recovery

- **The volume**: the installer's recovery key opens the `/home` volume (the machine). It opens no home.
- **A person's home**: at `osyr people add` (and at the first person's creation in the installer) the helper makes a
  **recovery phrase** (the same word format as `osyr backup`'s phrase, `lib/backup.py`) and adds a second protector
  sealed with it. The phrase is shown once, in a terminal only (never in the chat, never sent to a provider), and the
  person is asked to write it down; the creator can show it again only with the person's password
  (`osyr people recovery NAME` re-makes it). With the phrase: `osyr-homekey recover` (from the login screen's "forgot
  password" choice, or an administrator's terminal with the person present) unwraps, sets a new password and re-wraps.
- **No phrase, forgotten password**: an administrator can reset the password, and the home is **lost** (it cannot be
  read by anyone): `osyr people password NAME` says so and asks; the old home is moved aside encrypted (the person
  can still open it if they find the phrase) and a new empty one is made.
- An administrator escrow (a protector the administrators can open) would defeat the point of D2 against the
  administrator: not proposed (D8).

#### 2.3.5 Other parts

- **Box (podman rootless)**: its storage is `~/.local/share/containers` inside the encrypted home. **Risk**: rootless
  overlay with an upper directory on an fscrypt folder — not yet tried on our kernel. First task of package E is a
  QEMU spike: `podman run` with storage on an encrypted home. Fallbacks in order: `fuse-overlayfs` (needs packaging;
  `CONFIG_FUSE_FS=y` is there) or the `vfs` driver (slow, large).
- **Sync, calls, backups, docsearch, schedule**: run in the person's session, read plain files; nothing changes. A
  backup restores into the person's own (encrypted) home. Their timers stop at logout (as already said in 1.5).
- **`osyr update image`**: the key files live in the state folder on the `/home` volume, shared by both slots: nothing to
  carry. `merge_accounts` already carries `/etc/shadow`. The new image must keep `fscryptctl`, the helper, the PAM lines
  and the kernel options: a build check (`tests/buildchecks_cases.py`) and a vm check fail the release otherwise. Policy
  v2 is stable across kernels.
- **The model's slot cache** (on the state folder): saved prompts hold memory notes (1.4); they are per uid and root's
  (2.5), outside the person's encrypted home. Acceptable for v0.60 (same exposure as the journal: administrators and
  the volume passphrase); later they can move into `$XDG_CACHE_HOME` if measured cheap.
- **The journal**: not per-person encrypted; it already keeps no content (TRACES rule). Administrators only.
- **Migration**: the owner reinstalls. A machine updated with an existing plain `/home/osyr` keeps it plain and
  working (the helper skips accounts without a key file; `osyr security status` shows "home not encrypted" with the
  fix "reinstall, or `osyr people encrypt-home` later"). No in-place conversion in v0.60.

### 2.4 Shared vs private

| Shared (the machine's) | Private (each person's home) |
|---|---|
| system image and updates, apps in the base, models in `/home/.osyr/models`, firewall, Wi-Fi networks, Bluetooth pairings, printers, time zone, lid, power profile, model threads, the machine's AI choice (local/remote default), the login screen's look, the journal (administrators only) | memory notes, chats, digests, traces and logs (`~/.local/state/osyr`), settings, keys (`.ssh`, vault, backup secret, sync keys), box and its programs, sync space and devices, call identity and contacts, schedule/routines/reminders, crontab, docsearch index, remote provider keys (`/pair`), browser profile, mail |

A remote provider paired by one person is that person's (keys in their home); the machine's default AI is only
"local model" vs "ask each person".

### 2.5 The assistant: one model server, guarded

- **One `llama-server` for everyone** (16 GB laptop: the 4B with its context is ~4-5 GB; two copies would not fit
  with a desktop, a box and a browser). One person on screen at a time in v0.60, so there is no contention.
- **Guard** `osyr-llama-guard` (new, socket-activated, its own DynamicUser): `llama-server` moves to a unix socket in
  `/run/osyr-llama/` reachable only by the guard; clients connect to the guard on a unix socket
  `/run/osyr-llama-guard/llama.sock` (0666) — `SO_PEERCRED` gives the uid. Port 8083 stays as a TCP listener of the
  guard for compatibility during the change, with the uid found from `/proc/net/tcp` (as `osyr-share-port` does), then
  goes away once every client uses the socket. The guard:
  - passes `/completion`, `/v1/chat/completions`, `/tokenize`, `/props`, `/health`;
  - answers `GET /slots` itself with only `{id, is_processing}` (what `lib/docsearch.py:139` needs);
  - allows `/slots/N?action=save|restore` only with a file name that starts with the caller's uid
    (`u1001-<slot_name>`), refuses `erase` and any other name;
  - when the uid using slot N changes, **erases slot N first**, so cached prompt and KV of A are never reused for B
    (no timing signal, no continuation of A's text);
  - logs uid, path, result (no content) to the journal.
- `warmup.slot_name` gets the uid prefix; `osyr-llama:160` keeps the 3 newest **per uid**; `carry_llama_slot` carries
  the newest per uid (or nothing, once the installer moves the slot cache onto the `/home` volume: then it is shared by
  both slots and needs no carry; see 5).
- Vision (8085) and embeddings (8086) behind the same guard rules (vision: erase on uid change; embeddings stateless).

### 2.6 Privilege: today's NOPASSWD rules

Rules move from user `osyr` to groups; the helpers check the caller (`SUDO_UID`) themselves where it matters.

| Rule today (`osyr ALL=(root) NOPASSWD:`) | v0.60 |
|---|---|
| `osyr-crontab` | `%osyr-people` (own table, from `SUDO_USER`) |
| `osyr-automount eject *` | `%osyr-people`; the helper ejects only a disk mounted for the caller (`/run/media/<user>`) |
| `nft list ruleset` | `%osyr-people` (read only) |
| `systemctl suspend` | `%osyr-people` |
| `osyr-settings-root timezone *`, `lid *`, `power *` | `%osyr-people` (machine settings that every desktop lets the person at the keyboard change) — D4 |
| `osyr-settings-root llama-threads *`, `background *` | **`%wheel` only** (machine resources and updates) — D4 |
| `osyr-settings-root login-look *` | `%osyr-people`, helper writes only for a `wheel` caller, otherwise does nothing and says so |
| `osyr-share-port open|close *` | `%osyr-people` (already checks the caller's own listener) |
| (new) `osyr-homekey passwd` | `%osyr-people`: changes only the caller's password and re-wraps their home key (2.3.3) |

Other changes: `automount` mounts for the person of the **active session on seat0** (logind `seat0` `ActiveSession`
→ uid), at `/run/media/<user>` with that uid/gid; with nobody logged in it waits for a login. `notify.send_to_user`
without a user means "the person on screen"; update/fallback notices go to the person on screen if an administrator,
otherwise to the next administrator who logs in (a file in `/var/lib/osyr/notices/`). `diag.token` group becomes
`osyr-people`. Device access by logind's `uaccess` (active session only) instead of `audio`/`video` groups; the
`@audio nice -11` limit becomes `@osyr-people`.

### 2.7 Security status per person

`osyr security status` (`lib/secchecks.py`, `lib/secstatus.py`): machine checks (firewall, sudoers, setuid list,
update signers, boot) once, plus person checks for the caller (home 0700, own files). New checks: every home under
`/home` is 0700 and owned by its person; no account outside `wheel` has NOPASSWD beyond the table above (rewrite
`EXPECTED_NOPASSWD` `:942-955` to `%osyr-people|...` and `%wheel|...`); no person in `audio`, `video`,
`systemd-journal`; exactly the members of `wheel` are administrators and at least one exists; the model server is
reachable only through the guard (nothing but the guard listens on 8083/8085). An ordinary person sees machine
results but not other people's names in the details.

## 3. Work list

Sizes: S ≤ half a day of an agent, M ≈ a day, L several. Each package lists the files it **owns** (no other package
edits them); shared files have one owner and the others send it their lines. Tests: native cases in `tests/*_cases.py`
(`tests/run.py`) and QEMU checks in `tests/vm-checks.sh` (owned by M9; each package hands M9 its checks). Every agent
works in its own worktree from the same base commit; `git add` only its own files.

### 3.1 v0.60.0 — the first complete cut (built in parallel)

**M0 · Interfaces · S (first, ~2 h, the supervisor)** — owns `docs/MULTIUSER-PLAN.md` appendix "Interfaces": the group
name `osyr-people` and its gid; the helper commands and their stdin formats (`osyr-people-root add|remove|admin|lock|
password`, `osyr-homekey create|unlock|lock|passwd|recover|status`); the key-file format and path
(`<state>/homekeys/<uid>.json`, the state folder's path agreed with the installer branch); the guard's socket path.
Every other package codes against this text, so they can start together.

**E · Home encryption · L (new; Opus agent)** — owns `usr/lib/osyr/osyr-homekey` (new), `lib/homekey.py` (new),
`etc/systemd/system/user-runtime-dir@.service.d/osyr-homekey.conf` (new), `etc/systemd/logind.conf.d/osyr-greeter.conf`
(`KillUserProcesses` for people), `configs/osyr_x86_64_defconfig` (only `BR2_PACKAGE_FSCRYPTCTL=y`),
`board/osyr/kernel/osyr.fragment` (fscrypt options pinned), `usr/bin/passwd` wrapper (installed by a line it sends
M1 for `post-build.sh`), `tests/homekey_cases.py`. Uses `lib/passwords/ossl.py` as it is (argon2id, ChaCha20-Poly1305;
no edit). First task: the QEMU spike of 2.3.5 (podman storage on an encrypted home), result to the supervisor the
same day. Native tests: wrap/unwrap, wrong password, recovery phrase, re-wrap keeps the key id, key file written
atomically and 0600, no secret in argv or environment (the `secretargv` style), unknown user ignored, `lock` of a
busy key retried; a fake `fscryptctl` in `tests/doubles/`. QEMU: create a person, log in → home readable; log out →
`fscryptctl key_status` absent and names encrypted for root; `sudo -u` by an admin gets ENOKEY; password change then
login; recovery phrase login; admin reset without phrase → old home moved aside, new home works.

**M1 · Accounts core · M** — owns `board/osyr/users.txt`, `etc/subuid`, `etc/subgid`, `etc/skel/` (new),
`board/osyr/post-build.sh`, `etc/login.defs` (new: `HOME_MODE 0700`, `SUB_UID_*`), `usr/lib/osyr/osyr-people-root`
(new), `lib/people.py` (new), `etc/tmpfiles.d/osyr-greeter.conf`, `board/osyr/permissions.txt` (with `passwd`'s setuid
off), `tests/people_cases.py`. `people add` calls `osyr-homekey create` (E) between `useradd` and the skeleton copy, and
shows the recovery phrase; `remove` asks keep-or-delete each time (D6). Group `osyr-people`; people not in `audio`,
`video`, `systemd-journal`. Tests: names refused (dots, system names), last administrator, password and phrase never
in argv, remove keeps or deletes as answered; QEMU: add, log in, home 0700 and encrypted, `podman info`, remove.
Its lines for `lib/cli.py` and the chat go to M8.

**M2 · Login and screen · M** — owns `usr/lib/osyr/osyr-getty`, `usr/lib/osyr/osyr-greeter`, `lib/login.py`,
`etc/greetd/osyr.toml`, `etc/pam.d/greetd`, `etc/pam.d/login`, `etc/pam.d/sudo` (to assert it gets no unlock line),
`etc/systemd/system/getty@tty1.service.d/`, `usr/bin/osyr-session` (locked-home notice), `tests/login_cases.py`.
Person list; no automatic login on an installed disk (USB stick unchanged); the PAM lines of 2.3.2 (E's helper); a
"forgot password" choice that runs `osyr-homekey recover` on the screen; machine look written only by an
administrator. Tests: `--decide` with 0/1/2 people × stick/installed; PAM files' order checked by a case; QEMU: two
people, each in turn, wrong password, faillock per person, text fallback still unlocks the home.

**M3 · Privilege and devices · M** — owns `etc/sudoers.d/zz-osyr-*` (plus the new `zz-osyr-homekey`: `%osyr-people`
NOPASSWD `osyr-homekey passwd`), `usr/lib/osyr/osyr-settings-root`, `usr/lib/osyr/osyr-automount`,
`etc/systemd/system/osyr-automount@.service`, `lib/disk.py`, `lib/notify.py`, `usr/lib/osyr/osyr-printer-notice`,
`usr/lib/osyr/osyr-diskwatch`, `etc/security/limits.d/osyr-audio.conf`,
`etc/systemd/system/user@.service.d/osyr-audio-rt.conf`, `tests/settings_cases.py`, `tests/disk*_cases.py`. Per 2.6
(D4 answered: everyday settings for everyone). Tests: notify's active-session lookup with a fake logind folder;
QEMU: B's disk mounted as B; A logged out cannot open the microphone.

**M4 · Model guard · L (Opus agent)** — as before: owns `usr/bin/osyr-llama`, `etc/systemd/system/osyr-llama*`,
`usr/lib/osyr/osyr-llama-guard` (new) and units, `lib/warmup.py`, the `warm_prefix`/`local_post`/`BASE` functions of
`usr/bin/osyr-chat`, the model URL constants in `lib/docsearch.py`, `lib/ai.py`, `lib/sys.py`, `lib/power.py`,
`usr/bin/osyr-status`, `usr/bin/osyr-diag`, `usr/bin/osyr-hwtest`, `tests/llamaguard_cases.py`,
`tests/warmup_cases.py`. Per 2.5 (D5). QEMU: two people in turn, B refused A's slot file, slot erased on change.

**M5 · Update carry · S** — owns `lib/image.py`, `tests/image_cases.py`, `tests/update_cases.py`. `COPY_FILES` +=
`etc/subuid`, `etc/subgid`, `etc/login.defs`; `carry_llama_slot` per uid, or removed once the cache is on the state
folder; an image without `fscryptctl`/`osyr-homekey` is refused by `apply` on a machine that has key files (a home
would never open again). Tests: merge with two people keeps accounts, groups, ranges, crontabs; the refusal.

**M6 · First start split · S** — owns `usr/bin/osyr-firstboot`, `lib/factorypw.py`, `tests/factory_cases.py`. Machine
steps once per machine for an administrator; personal steps per person; password changes through `osyr-homekey
passwd`; a person added by an administrator must change the password at first login (through the helper, so the key
is re-wrapped).

**M7 · Security status · S** — owns `lib/secchecks.py`, `lib/secstatus.py`, `tests/secstatus_cases.py`,
`tests/hardening_cases.py`. Per 2.7, plus: each person's home has an fscrypt v2 policy and a key file with a recovery
protector ("no recovery phrase" is a finding for that person, with the fix `osyr people recovery`); `passwd` is not
setuid; `pam.d/sudo` has no unlock line.

**M8 · CLI, chat, help, docs · M** — as before (`lib/cli.py`, the chat's refused list, `help.md`,
`docs/ARCHITECTURE.md`, `docs/SECURITY.md` with the threat model of line 29 changed and a "People and their homes"
layer, `README.md`, web pages, `docs/MILESTONE-0.md`, `web/changelog.html`, bench families es+en: "who uses this
computer", "add my daughter as a user", "I forgot my password", "switch to another person"). The recovery phrase
never in the chat: a family checks the agent sends the person to the terminal.

**M9 · Tests and QEMU · M** — as before (`tests/vm-checks.sh`, `tests/run.py`, `tests/doubles/*` except E's fake,
`sandbox/session`, `scripts/login-preview/`), plus the QEMU image setup: installed-disk mode with an encrypted
`/home` (the installer branch's) and two people. Collects every package's checks.

**Order and parallelism.** M0 first. Then E, M1, M2, M3, M4, M5, M6, M7 at once (8 worktrees); M8 and M9 alongside.
Integration order: M0 → E + M1 → M2 → the rest. Dependencies: M1 and M2 call E's helper by the M0 interface (they
test against E's fake until E lands); M5 depends on the installer branch's state-folder path; M7 last for its lists.
Then an independent Opus review of the whole diff, with the encryption and PAM part reviewed on its own. Release:
MINOR, v0.60.0, "breaking" note (groups and rules of the `osyr` account change; new installs only get encrypted homes).

**Risks.** (1) Podman rootless overlay on an fscrypt home (spike first; fallback fuse-overlayfs, packaged by E).
(2) A home whose key cannot be removed at logout because a process still holds files (KillUserProcesses for people;
logged and shown in security status). (3) Password and key drifting apart if anything calls `chpasswd` directly
(only the helper may; M7 checks the PAM and the setuid bits; recovery phrase as the way back). (4) The installer and
this work landing on different state-folder paths (M0 fixes it with the installer branch). (5) A slow login on the A8
laptop: argon2id parameters measured there (target < 2 s), like the installer's.

### 3.2 Not in v0.60 but owed by the release notes

- Reminders, schedules, crontabs, sync and calls of a person who is logged out do not run (their home is locked).
- Wi-Fi networks and Bluetooth pairings are shared by everyone.
- The model's saved prompts and the journal are under the start-up passphrase, not a person's key.
- A machine updated (not reinstalled) keeps its plain `/home/osyr`.

### 3.3 Later versions

| Item | Size | Why later |
|---|---|---|
| Fast user switching (second session on another VT, lock A while B works) | M | logind seat switching, `chvt`, two sways; boot-ok and sleep-lock already per uid |
| Two people using the model at once | M | needs fast switching first |
| Lock homes on suspend (remove keys, ask the password on wake) | M | needs the session frozen first, like homed does |
| `osyr people encrypt-home` (convert a plain home in place) | M | the owner reinstalls; nobody else has a plain home yet |
| The model's saved prompts inside the person's home | S | measure the cost first |
| Linger per person | S | contradicts a locked home; only for people who choose it |
| Quotas, guest account, parental limits | M each | not asked yet |
| Removing TCP port 8083 entirely | S | after one version with every client on the guard socket |

## 4. Decisions

### 4.1 Answered by the owner (14 Dec 2026)

- **D1** The person types the first account's name at install (only a user name, no other personal data); existing
  machines keep `osyr`.
- **D2** Per-person encryption **already in v0.60**: each home opened by its person's password at login; the start-up
  passphrase stays for the shared system state on the LUKS volume. Mechanism chosen in 2.3.1: fscrypt v2.
- **D3** Follows from D2, confirmed here: **no automatic login on an installed disk**. The USB stick keeps its
  automatic login, one person, plain home (it is a try-and-install medium; `osyr people add` refuses there).
- **D4** Everyday settings for ordinary people (2.6).
- **D5** One shared model behind the guard (2.5).
- **D6** Removing a person: ask each time (keep in an administrator-only folder, or delete). A kept home stays
  encrypted: it can only be opened with that person's password or phrase.
- **D7** Switching = log out and log in.

### 4.2 Still open (two, short)

- **D8 · The recovery phrase.** (a, recommended) every person gets one at creation, shown once in a terminal, and must
  type back two of its words to finish; (b) offered but can be skipped; (c) none (a forgotten password always loses the
  home).
- **D9 · If podman cannot keep its storage on an encrypted home** (the spike in E). (a, recommended) package
  `fuse-overlayfs` and use it for the box; (b) podman's `vfs` driver (no new package, several times the disk and
  slower installs); (c) box storage outside the home in a per-person plain folder (loses the box's privacy).

## 5. What the installer branch must change now

1. **`mkfs.ext4 -O encrypt`** for `/home` (`usr/bin/osyr-install:351`), block size 4096 (the default; say it).
2. **The state folder**: a dot name (e.g. `/home/.osyr-state`, root 0700) and a subfolder `homekeys/` (root 0700)
   for E's key files; tell M0 the exact path. Code that lists homes (`osyr-install:365` `homes = sorted(...)`) skips
   dot-folders.
3. **The first account** (D1): ask a user name (checked like `osyr-people-root` does: `[a-z_][a-z0-9_-]{0,31}`, not a
   system name, no dot) and its password; create it in the target with the group `osyr-people` and `wheel`, then
   create its encrypted home **before** copying anything into it: `fscryptctl add_key` on the new `/home`, policy on the
   empty folder, copy (the USB home's settings, if kept), `remove_key`, key file written (password and recovery
   protectors, phrase shown once). Until E lands, the installer calls `osyr-homekey create` from the M0 interface; E
   ships it in the same release. The USB stick's `/home/osyr` is **not** copied as a whole any more (only chosen
   settings: language, keyboard, Wi-Fi go to the machine state).
4. **No automatic login**: `install.conf` stops meaning "autologin once" with `ENCRYPTED=yes`; write `ADMINS=<name>`
   (keep reading `LOGIN_USER=` for older installs).
5. **Argon2id parameters**: one set, measured on the A8 laptop, shared by the LUKS volume and E's protectors (E reads
   them from a constant both use, given in M0).
6. **The llama slot cache** on the state folder: root's, per uid inside (`slots/u<uid>-...`).
7. **The journal on the state folder**: fine; people are out of `systemd-journal` (M1).
8. **Wording**: the start-up passphrase is the household's ("everyone who starts this computer needs it"); each person
   also has a password and a recovery phrase for their own files; the volume's recovery key belongs to the
   administrator.
9. **`/home nosuid,nodev`**: good; do **not** add `noexec` (boxes and `~/bin` need it).

For ongoing work on main: no new `osyr` user name, uid 1000 or `/home/osyr` path in code (use `$HOME`, `SUDO_UID`,
logind's active session); new sudoers rules name a group; nothing that runs before login may read a home; new local
services that keep state between requests need a per-uid key from the start (like 2.5).
