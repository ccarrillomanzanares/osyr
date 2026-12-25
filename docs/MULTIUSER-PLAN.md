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
| `lib/voice.py:666-689`, `lib/talk.py`, `lib/ptt.py` (`$XDG_RUNTIME_DIR/osyr`) | the speech recogniser (asr-server; whisper until v0.63.0) and Piper run per session | ok | per person already |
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
  `remove NAME` (asks each time: keep the encrypted home in `/home/.osyr-removed/`, or delete; D6), `admin NAME on|off`, `lock|unlock NAME` (**not built in v0.60.0**: see the status in 3.1), `password NAME` (admin
  resets; the person changes their own with `passwd`), and `recovery` (a new phrase for yourself, 2.3.4). Every change asks (`confirm`) and runs through a root helper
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
- **Switching** (v0.60): log out, the screen comes back (greetd stays on tty1). Logging out is `osyr-logout`
  (Super+Shift+E, or by name in the launcher): it lists the open windows (their unsaved work is lost), "Cancel" first,
  then writes `$XDG_RUNTIME_DIR/osyr/logout` and runs `swaymsg exit`. `osyr-session` sees the marker (or a desktop
  that ran at least 10 s and closed with 0) and ends, so the login ends: PAM's close runs `osyr-homekey close` (the
  person's programs end, logind's `KillUserProcesses=yes` too, and the key is removed) and greetd shows the screen;
  `osyr-getty` sweeps. Only a desktop that failed (non-zero exit, or ended within 10 s) leaves the shell with the
  log's path on tty1 (16 Dec 2026: before, every end of sway left the person's shell there, home open). Fast switching (a second session on another VT, `chvt`) is later (3.3).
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
2. **Each person's home** (`/home/<name>`): encrypted with its own random key (64 bytes: fscrypt's AES-256-XTS). Without the person's password (or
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
| New in the image | `fscryptctl` (Buildroot package, one C binary), `usr/lib/osyr/osyr-homekey` (Python, ~400 lines), `pam_osyr_home.so` (~150 lines of C, our package) | a Go package (CLI + `pam_fscrypt.so` built with cgo against Linux-PAM): we package it; Go runtime inside `greetd`, `login` and `sudo` processes | `homed`, `userdbd`, `pam_systemd_home`, `homectl`, libfdisk; probably polkit for `homectl` by people |
| Key from the password | argon2id (`ossl.argon2`, the installer's parameters) wraps a random key with ChaCha20-Poly1305 | its own argon2id "login protector" | LUKS2 key slot per home (argon2id) |
| Password change re-wraps | our helper, with the old and new password (2.3.3) | `pam_fscrypt` in the password stack | `homectl passwd` (built in) |
| Recovery | a recovery-phrase protector of our own (2.3.4) | its "recovery passphrase" | `homectl --recovery-key=yes` |
| Accounts | stay in `/etc/passwd`/`shadow`: every tool of 1.1-1.3 and `merge_accounts` keep working | same | records in `/var/lib/systemd/home/*.identity` + userdb NSS, uids 60001-60513: `osyr-getty`'s `/etc/passwd` reading, `merge_accounts`, factorypw, secchecks, `/etc/subuid` for podman, sudoers groups all to rework, and the identity folder carried across A/B |
| Storage | the home folder on the one `/home` ext4 (`-O encrypt`) | same | a LUKS loop file per home **inside** the LUKS `/home`: double encryption on old CPUs, a fixed size per home to grow and shrink, a filesystem inside a filesystem |
| Fit with the installer's single volume and A/B | direct | direct | poor |
| Size | M-L | L (new language toolchain in the build, review of a large external codebase in the login path) | L+ |

**Chosen: A.** It adds one small C tool that Buildroot already packages and a helper written with primitives the image
already has and tests; accounts stay where all of OSYR reads them; nothing runs in the login path but a small PAM module of ours
(no crypto in it) and our helper (2.3.2). B would bring a Go toolchain and a large module into every PAM process for the same result. C fights the
single LUKS volume, the A/B carry and every `/etc/passwd` reader. Rejected also: eCryptfs (deprecated), gocryptfs /
FUSE (a daemon per person, no package, slower).

#### 2.3.2 How it works

**Unlock mechanism: a small PAM module of our own, `pam_osyr_home.so`, plus the helper `osyr-homekey`.** Weighed
against `pam_exec`:

| | `pam_exec.so expose_authtok` in `auth` | **`pam_osyr_home.so` (chosen)** |
|---|---|---|
| When the home opens | during `auth`, **before** `account` (expiry, lock, group) and before any session exists | in `open_session`, after `auth` and `account` passed: only for a login that really starts |
| Password | only `auth` can see it (`pam_exec` exposes the authtok in `auth` only) | `auth` stashes it with `pam_set_data` (a cleanup function zeroes it), `open_session` hands it to the helper on a pipe and drops it |
| Close | needs a separate hook | `close_session` asks the helper to lock |
| What must be repeated | the helper re-does account checks (shadow lock and expiry, `osyr-people`) and a failed `account` after it leaves a home open: a sweep must catch it | nothing for ordering; the helper still re-checks (defence in depth) |
| Cost | none to build | ~150 lines of C (no crypto: it only stashes and runs the helper), a Buildroot package `package/osyr-pam-home`, the pattern `pam_fscrypt` uses |

Chosen: the module, because the home must never open for a login that `account` refuses, and doing it in the order
PAM already guarantees is simpler to get right than repairing it afterwards. The crypto stays in one place, the helper
(Python started as `python3 -I`, tested natively). greetd and `login` keep one PAM handle from `auth` to
`open_session`, so the stash works (to confirm in E's first QEMU run; if not, fall back to `pam_exec` + checks +
sweep, which the helper supports anyway).

**PAM lines** (`pam.d/greetd`, `pam.d/login`; `pam.d/sudo` never): in `auth`, `optional pam_osyr_home.so stash`
**after** `pam_faillock.so authsucc` (so a refused or counted-failed login never reaches it; today's lines
`greetd:7-11`, the `[success=1 ...]` jump counts must be recounted and tested); in `account`, after `pam_unix`,
`required pam_osyr_home.so check` (refuses a person whose key file is missing or unreadable, so no desktop on a
locked home); in `session`, after `pam_systemd`, `required pam_osyr_home.so open` and its `close_session`. In
`password`: `pam_deny.so` for members of `osyr-people` (`[success=ignore default=1] pam_succeed_if.so user ingroup
osyr-people` then `pam_deny`), so nothing changes a person's password but the helper (2.3.3).

**The helper** `usr/lib/osyr/osyr-homekey` (root only; `#!/usr/bin/python3 -I`): `PR_SET_DUMPABLE 0`,
`RLIMIT_CORE 0` at start; secrets only in `bytearray`/ctypes buffers, zeroed after use (`ossl.zero`); the person is
taken only from `PAM_USER` (with `PAM_TYPE=open_session`) or, through sudo, from `SUDO_UID`; never from argv or the
environment otherwise. Keys go to the kernel by an **in-process ioctl** (`FS_IOC_ADD_ENCRYPTION_KEY`,
`FS_IOC_REMOVE_ENCRYPTION_KEY`, `FS_IOC_GET_ENCRYPTION_POLICY_EX`, `FS_IOC_SET_ENCRYPTION_POLICY` through
`fcntl.ioctl` on a bytearray), so no key ever passes through argv, environment or another process; `fscryptctl` is
shipped for the administrator's diagnosis and the tests only. Only root adds and removes keys (no user claims).

- **Filesystem**: `/home` ext4 with `-O encrypt`, 4 KiB blocks. Policy **v2**, contents AES-256-XTS, names
  AES-256-CTS, **padding 32** (file name lengths leak less). The image must have an accelerated AES: `AES_NI_INTEL`
  is a module (`kernel_base.config:1784`): E makes it built in, and `osyr security status` checks `/proc/crypto` shows
  `xts-aes-aesni` (otherwise logins and file access are several times slower, and the check says so).
- **Create** (`osyr-homekey create`, called by `osyr-people-root add` and the installer): `useradd -M` (no home made by
  useradd); then as root: `mkdir /home/<name>` 0700 root, random 64-byte key, add it, set the policy on the empty folder,
  `chown` to the person, copy the skeleton **with the key present**, write the key file, remove the key. Refuses if the
  folder exists, if a key file for that uid or name exists, or if the person is not in `osyr-people`. `osyr people add`
  passes `--must-change` (the administrator typed the password: the key file's `must_change` is set, 2.3.3); the
  installer does not (its first person typed their own).
- **Key file** (format and path in section 6): named by a random home id, holding `{v, uid, name, home, key_id,
  protectors[]}`; root 0600 in `<state>/homekeys/` (root 0700), written atomically (temporary file, fsync, rename)
  under `flock` on `<state>/homekeys/.lock`. Each protector is `{kind, kdf: {alg: argon2id, t, m, p: 1, salt}, nonce,
  sealed}`; `sealed` is ChaCha20-Poly1305 with **AAD** = `osyr-homekey|v|uid|name|home_id|key_id|kind|t|m|p|salt`, so a
  protector moved to another file, person or kind, or with lowered parameters, fails to open. Parameters have floors
  (`m ≥ 256 MiB`, `t ≥ 2`) and an unknown `v` or `alg` fails closed. After unwrapping, the helper computes the key
  identifier (HKDF-SHA512 as the kernel does, or the identifier the add ioctl returns) and requires it to equal
  `key_id` **and** the policy read from the home (`GET_ENCRYPTION_POLICY_EX`); otherwise it refuses and logs.
- **Unlock** (`open`): re-checks the account (not locked in shadow, not expired, in `osyr-people`), unwraps, verifies,
  adds the key. A failure leaves the home locked and `osyr-session` is never run from it: greetd/getty start
  `osyr-session --locked-home` (from `/usr`, not the person's `bash -l`), which shows "your home could not be opened:
  use your recovery phrase or ask an administrator" and offers to log out.
- **User units after the home opens** (17 Dec 2026, `usr/lib/osyr/osyr-user-units`, `lib/userunits.py`). The order
  above has a cost: `pam_systemd` starts the person's user manager (`user@UID.service`) and waits for it before
  `pam_osyr_home.so open` runs, so the manager reads its unit folders and computes what `default.target` wants while
  the home is still locked (about 3 s before the key is added: argon2id is slow on purpose). Seen on a laptop on
  v0.60/v0.61: two units the person had enabled did not start at login, only after a `systemctl --user restart` by
  hand. Everything of the person's in `~/.config/systemd/user` was invisible (their services, timers, paths, drop-ins,
  and the `systemctl --user enable` links, also to units shipped in `/usr/lib/systemd/user`, such as
  `osyr-call-ring`, `osyr-sync.timer` and every `osyr schedule`), as was `~/.config/environment.d`, and the conditions
  of the shipped units that look in the home were false (`osyr-call.service`, enabled for everyone, never started).
  The fix: once the home is open, and after the first-login password change when there is one, the session runs
  `osyr-user-units` as the person, in the background (the screen's `osyr-session --login`; a text console's
  `/etc/profile.d/osyr-home.sh`). It does `systemctl --user daemon-reload` (the manager reads the units, the links and
  environment.d again, now readable), then walks what `default.target` pulls in (Wants, Requires, Upholds) through
  every unit that runs or waits to start, and starts with `--no-block` each unit there that this manager has **never**
  started: inactive, no job, `InactiveExitTimestampMonotonic` 0 (kept across a reload), one `start --no-block` per
  unit. Names come from `systemctl show` with systemd's quoting undone (an escaped name such as a template's instance,
  `tpl@a\x2db.service`, keeps its own `\x2d`). Nothing starts twice: a unit that runs, ran (a finished oneshot),
  failed or was stopped by hand is left alone; two logins at once are serialised by a lock in `$XDG_RUNTIME_DIR/osyr`;
  it runs once per login (`OSYR_USER_UNITS=started` is exported, so a nested `bash -l` or a tmux window does not run
  it again), and a second login finds nothing to start. Never for a locked home (`OSYR_HOME_LOCKED=1`), for root
  (`sudo -i` included), or without a user manager (ssh: no `pam_systemd`). Its result is a `user-units` line in
  `tools.log` with counts only: `ok OK` or `partial PARTIAL` with "N started, M failed, K skipped" (skipped: names that
  are not unit names; ", walk cut" past 1000 units); `fail IMPORT` (written by `osyr-trace` when OSYR's own code
  cannot be loaded), `RELOAD_FAILED`, `SHOW_FAILED`. A unit that cannot even be queued (it requires one that does not
  exist) fails alone and is tried, and counted, again at each login: systemd keeps no mark to tell it apart. Known
  limits: a unit with `RefuseManualStart=yes` is not started (its own start was refused at login; it starts only when
  a unit that pulls it in starts); a mask the person made of a shipped unit takes effect at login only for the units
  not yet started then (the ones enabled for everyone start with the manager, before the home opens). The opt-in units
  shipped in `/usr/lib/systemd/user` that help tells people to enable (`osyr-call-ring`, `osyr-sync.timer`) have an
  `[Install]` section and are disabled by `etc/systemd/user-preset/10-osyr.preset` (`osyr-call-ring` had none until
  17 Dec 2026: `enable` made no link, so it never started at a later login). Left as it is: a unit that already runs is not restarted, so the person's
  drop-ins for it, and whatever it reads from the home only when it starts, wait for its next restart. PipeWire and
  WirePlumber (enabled for everyone) start with the manager, before the home opens: measured on a laptop on 22 Dec 2026,
  WirePlumber logged "failed to create directory ~/.local/state/wireplumber: Required key not available", never tried
  again, and "could not save stream-properties/default-routes" all session (volumes, the microphone's level, routes and
  the default device were not kept). `userunits.wireplumber_state()` (third step of the same run, as the person, once the
  home is open) makes the folder (0700) and restarts the person's WirePlumber ONCE, only when it is running and its
  journal of this boot shows that failure (at login nothing has played yet; no failure: left alone). The login screen's
  WirePlumber (another account) is not touched. Check: `tests/vm-checks.sh` (`audio-wireplumber-state-folder`,
  `audio-wireplumber-saves-state`), and a `user-units` line in `tools.log` with ", wireplumber restarted".
  Rejected: (a) opening the home before `pam_systemd` (the manager would see everything): the key would be loaded
  before the logind session exists, so the sweep could remove it under the login, and the key must not come earlier
  than it did; (b) a user unit that holds `basic.target` until the key is in: `pam_systemd` waits for the manager to
  reach `basic.target` before the session's `open` runs, so the login would hang; holding only `default.target` does
  not help either, since the units were loaded, and their links read, at the manager's start; (c) `daemon-reload` then
  `systemctl --user start default.target`: tested on systemd 259 (17 Dec 2026), it starts the new wants of
  `default.target` itself but runs again a oneshot that already ran, and does not pull the new wants of
  `timers.target`, already active (a person's timers stayed off); (d) a separate `osyr-home-ready.target`: the
  person's `enable` links name `default.target` and `timers.target`, so it would need a generator copying them, more
  moving parts for the same walk. No polling anywhere: the session already knows the moment the home opened.
- **Lock** (`close` and `lock <uid>`): kills the uid's remaining processes (`loginctl terminate-user` for `lock` and
  `reset` only, since 25 Dec 2026: `close` runs inside the session it closes and would be ended with it; SIGTERM to
  every process with that uid, cron jobs included (they run in `crond.service`, not in the person's session), up to 5 s
  for them to finish what they are writing, since 25 Dec 2026, then SIGKILL of every one there is), removes
  the key, and retries once after 2 s if the kernel says "files busy"; a home still busy is logged and shown by
  `osyr security status`. `KillUserProcesses=yes` for people (today only for `osyr-greeter`,
  `etc/systemd/logind.conf.d/osyr-greeter.conf:5-6`): logging out ends the person's terminal jobs too (help.md says so).
  The 5 s are for the whole run of the helper, a sweep of several people included. If the person logs in again in those
  5 s, `close` and `sweep` stop there: nothing is killed and the key stays, so a program of the old session that ignores
  SIGTERM goes on running in the new one (it is theirs, and ends with it). The longest log-out: 15 s for the other
  browser (`other_browser.quit_in_order`), 5 s here and 2 s if the home is busy.
  **Which sessions keep a home open** (`live_sessions`, 25 Dec 2026): every logind session of the person that is not
  closing, a second console or desktop and a `background` one included, except (a) the user manager's own (class
  `manager`), which logind keeps about 10 s after the last logout (`UserStopDelaySec`) and always with linger, and (b)
  for `close`, the session it is closing: the one led by the login program that runs it (`LEADER=` is the helper's
  parent), which logind's file still calls "active" at that moment. Until then `close` always answered "another session
  is open", and the home was locked only by the minute's sweep (measured in QEMU: 45-58 s after the logout). An ssh
  login has no logind session here (`/etc/pam.d/sshd` has no `pam_systemd`): it does not keep a home open.
- **Sweep** (`osyr-homekey sweep`): removes the key of every person who has a key file and **no logind session**
  (killing their leftover processes first). Runs when the login screen (re)appears (`osyr-getty` before starting
  greetd), on a 1-minute timer, and at boot. Locking never relies on `user-runtime-dir@` (lingering keeps it alive);
  people's linger is cleared at boot (`/var/lib/systemd/linger/<person>` removed) and `osyr security status` flags any.
- **Before login nothing reads a home**: checked list: `osyr-getty` only `stat`/`chmod`s the folder itself
  (`close_home`, `osyr-getty:118-140`; works on an encrypted folder); the screen never reads homes (`lib/login.py`,
  the look comes from `/var/lib/osyr/login-look.conf`); `tmpfiles` `z` lines touch only the folder's mode; `crond`
  would run a logged-out person's crontab against a locked home: the job fails with a clear journal line, and help.md
  says jobs run only while the person is logged in. `osyr-factory-check`, `secchecks` (run by root with `sudo` from the
  person's own session), `osyr-sleep-lock` (only `/run/user`) do not read homes.
- **sudo/su into a locked home**: `sudo -u B` by an administrator gets encrypted names and ENOKEY. The `sudo` PAM stack
  gets **no** line of the module (typing a password to sudo must never open a home); a case tests that. `su` is not
  used (root has no password; BusyBox lost its setuid bit, `permissions.txt`).
- **Memory hygiene**: zram stays without a backing device (no writeback to disk); no disk swap and no hibernation in
  OSYR (either would write keys to disk: `osyr security status` flags a swap partition or file).
- **Suspend** keeps the keys in memory; the lock screen protects (help.md says so). Locking homes on suspend: later.

#### 2.3.3 Passwords

- **Strength**: a person's password is now also the key to their files on disk (an offline guess against argon2id).
  The helper refuses passwords under 12 characters, the factory one, the user name and the 10,000 most common
  (`lib/factorypw.py` already has the refusal logic: extended there); `osyr people add` and the installer say "this
  password also locks your files: choose a long one".
- **Argon2id**: `p = 1`, `t = 3`, `m` measured on the A8 laptop for about 2 s (target 512 MiB-1 GiB), the same set as
  the installer's volume (one constant, section 6).
- **Change** (`osyr-homekey passwd`, root via sudo NOPASSWD for `%osyr-people`, the caller from `SUDO_UID`): old and
  new password on stdin; unwrap with the old (counts as a failed attempt in a per-uid rate limit: 5 per 15 min, then
  1 per minute, so it is no faster oracle than the login); check strength; **add** the new protector (file written),
  then `chpasswd` for that account, then **drop** the old protector (file written). A crash between steps leaves both
  protectors or the old password valid: never a home that no password opens. `passwd` for people is a wrapper calling
  it; shadow's `passwd` loses its setuid bit and the `password` PAM lines deny people.
- **Never shadow expiry for people** (`chage -d 0` would make PAM ask for a new password that the helper never sees).
  A forced change (a person made by an administrator, `create --must-change`, or reset by one) is a flag in the key
  file (`must_change`): `osyr-session` and `osyr-firstboot` ask for it through the helper at the first login.
  `osyr security status` checks no person has shadow ageing fields set.
- **The first change gives the person their own phrase too** (16 Dec 2026). The administrator knew the first password
  and saw the first recovery phrase (`add` and `reset` show it to them), so changing only the password would leave
  the home open to that phrase. While `must_change` is set, `osyr-homekey passwd` (the authority, as root; every
  front end goes through it): refuses a new password equal to the current one (`SAME_PASSWORD`, nothing changes, the
  flag stays; not counted as a failed try); and its last write, the one that drops the administrator's password
  protector and clears the flag, also puts a recovery protector of a **new** phrase in place of the old one. One
  atomic write: there is never a cleared flag with the administrator's phrase still in force. The new phrase is
  given once on fd 3 (through sudo, which closes fd 3, in the JSON answer, taken out of the result by
  `call_helper`), only after that write (a phrase shown is one that works). The front ends (`osyr-session`'s forced
  change on the screen or a text console, `osyr-firstboot`, the `passwd` wrapper) show it once and ask two groups
  back, the same step as `add` and `osyr people recovery` (`people.confirm_phrase`, through `people.own_phrase_step`).
  Crash order: before the last write, the flag is still set and the administrator's password or the new one opens
  (as for any change), with the administrator's phrase: the next login asks again (a password different from the
  current one). After it, the person's new password opens the home in every case. If the new phrase is never typed
  back (Ctrl+D, a power cut, the helper's answer lost), a reminder in the person's own home
  (`~/.local/state/osyr/phrase-due`, written by the front end **before** the helper, removed once the phrase is
  typed back) makes the next login ask the password and make another phrase (`osyr-homekey recovery`); left empty,
  it never ends the session. A second key-file flag was not chosen: key files live on `/home`, shared by both
  slots, and the other slot's helper refuses unknown fields (it would stop opening every home after a rollback);
  the reminder is the person's own convenience, not a lock (the helper already took the administrator's phrase
  away). A voluntary change (flag not set) is as before: no new phrase. `recover` (the forgotten-password console)
  keeps `must_change` as it was: the phrase used may be the administrator's, so the first-login change still
  comes.
- **Every login asks it, not only the screen** (16 Dec 2026): a text-console login (tty2, the serial line, tty1's
  text login) reads `/etc/profile.d/osyr-home.sh` from `/etc/profile`, before the person's own files: with
  `OSYR_MUST_CHANGE=1` (from the PAM module, `login`'s stack) or a phrase still owed it runs
  `osyr-session --first-login` (the same steps; leaving the password empty logs out, as on the screen); with
  `OSYR_HOME_LOCKED=1` it shows the locked-home notice and the console **stays open** (an administrator may need it
  to repair things: never a lock-out). The screen's path sets `OSYR_MUST_CHANGE=done` before the login shell, so
  nothing runs twice. Limits that remain: SSH (`sshd`'s PAM stack has no `pam_osyr_home`, so no flag; off by
  default) and a person who edits nothing but skips their own first login keep the administrator's password and
  phrase in force until that first login; an administrator who changes the system (root) is outside this promise.

#### 2.3.4 Recovery

- **The volume**: the installer's recovery key opens the `/home` volume (the machine). It opens no home.
- **A person's recovery phrase**: made at creation (the same format as `osyr backup`'s phrase: 14 groups of 4
  characters, `lib/backup.py`), sealed as a second protector, shown once in a terminal only (never in the chat, never
  to a provider). To finish, the person types back two groups chosen at random (D8). `osyr people recovery` (with the
  person's password) makes a new phrase and **replaces** the old protector (the old phrase stops working). The phrase
  `osyr people add` and `osyr people password` show the administrator is **temporary**: the person's first
  password change replaces it (2.3.3), and both commands say so.
- **Using it**: the login screen's "forgot password" choice switches to a text console with its own narrow PAM service
  `osyr-recover` (no `pam_unix` auth; the helper asks the user name and phrase, rate-limited like `passwd`, then a new
  strong password; it adds a new password protector, runs `chpasswd`, drops the old password protector). An
  administrator can run the same in a terminal with the person present.
- **No phrase, forgotten password**: an administrator resets the password and the home is **lost**: `osyr people
  password NAME` says so and asks; the old home **and its key file** are moved together to `/home/.osyr-removed/`
  (still openable with the phrase if it turns up), and a new empty home is created.
- No administrator escrow (it would defeat D2 against the administrator).

#### 2.3.5 Other parts

- **Box (podman rootless)**: its storage is `~/.local/share/containers` inside the encrypted home. **Risk**: rootless
  overlay with an upper directory on an fscrypt folder is untried on our kernel. E's first task is a QEMU spike;
  fallbacks in order: `fuse-overlayfs` (to package; `CONFIG_FUSE_FS=y`), then the `vfs` driver (D9).
- **Sync, calls, backups, docsearch, schedule**: run in the person's session on plain files; nothing changes. A backup
  restores into the person's own encrypted home. Their timers stop at logout.
- **`osyr update image` and A/B rollback**: key files live in the state folder on the `/home` volume, shared by both
  slots. Accounts (`passwd`, `shadow`, `group`, `subuid`, `subgid`) live in each root: a rollback to the previous slot
  must not lose a person made or a password changed since. So: (a) the key-file format is versioned and v0.60's reader
  is the floor; (b) `apply` refuses an image older than 0.60 (or without `osyr-homekey`, `pam_osyr_home.so`, the kernel
  options) on a machine that has key files; (c) `rollback` and `keep` copy the account files and the subordinate ranges
  from the running slot to the target (`merge_accounts` in that direction too), so both slots agree; (d) `people add`,
  `remove`, `admin` and password changes mount the other slot and mark it stale, so the next boot into it merges
  first (a removal also takes the person out of its account files at once; see below). A merge adds people and unites the members of other groups, but in `wheel` and
  `osyr-people` the source's membership replaces the target's for every person the source has, so `people admin X
  off` holds on both slots, in either direction; `remove` takes the person out of the other slot at once
  (`drop_account`). That takes the source as the newer side. When both slots changed since they last agreed (both
  carry the stale mark, e.g. a change on each side whose carry failed), neither is: for a person both have, `wheel`
  and `osyr-people` keep them only if both sides do (least privilege: a demotion on either side holds, a promotion
  must be made again), and the people removed on either side stay removed (the merge at a start drops this side's
  own removals that never reached the other slot, as well as the other's). If that would leave `wheel` with no
  person (a promotion on one side, the only other administrator demoted on the other; the people the merge drops right after do not count), every person either side had
  as an administrator stays one, and the update log says so. A person's password is the one changed last (shadow's
  last-change day; on the same day the side that ran most recently wins: at a start the other slot, the one that ran last; in `apply`, `keep` and `rollback` the running one; the key file on `/home` opens with that newest password), said in the update log by side, never with the hash.
  A merge or a removal cut by a power cut is simply run again at the next start: each account file is replaced whole
  and flushed to the disk, `passwd` last (shadow, gshadow, group first), so until `passwd` changes the slot is as
  before; a person in `passwd` with no `shadow` line there (a cut run's) counts as added: the source's password, own
  group and memberships.
  Every change is written down BEFORE it is made (`people.accounts_note`, before useradd, userdel, gpasswd and
  chpasswd, in `osyr people` and in `osyr-homekey` passwd, recover and reset (a reset that fails after its chpasswd
  puts the old password back, `chpasswd -e` on stdin, with the old home and key file); a note for a change that then fails is
  harmless; a removal's note names the uid and is turned into a plain `<slot> -` if userdel fails with the person still in `/etc/passwd`; a userdel that fails after
  taking them out of it keeps the removal note, so the other slot drops them too, and says `PARTLY_REMOVED`), in
  `/home/.osyr-accounts/pending` (root's folder 0700, file 0600, synced: on the `/home` volume both slots see, as the
  update trial record, and never while `/home` is not mounted; when the note cannot be written there (not mounted, read-only,
  full) `people remove` and `admin off` are refused before they change anything (`NOTE_NOT_WRITTEN`) and the other
  changes go on, their note carried from memory: the other slot is marked all the same; one line per change, `<slot> -` or `<slot> <removed
  name> <uid>`; a line not exactly so is left out and logged as a warning with its line number and at most 40 plain characters
  of it; a file over 1 MiB is refused whole and kept, and the error names it and says what to do: look at it, move it
  out of the folder, restart, and check the people on both systems). The carry runs in a
  `finally` (Ctrl-C does not skip it) and the note goes only once the carry is done (taken notes wait in
  `pending.taking` until then, and the next take adds the new ones to them). So nothing is lost to a power cut, a killed `osyr
  people` or an update holding the slot: the next account change carries what this system wrote down, and every
  start runs `osyr update image accounts` (osyr-accounts-merge, before any login) when a note is there. At a start,
  notes written on the OTHER system (a change on A, apply writes B, the power goes before apply carried it, B starts)
  mean this system is the older one: the other slot's accounts are merged into it and its removed people dropped
  (only the account with that uid: a person made later with the same name stays); notes of this system go to the
  other slot. `apply` does the first before it writes over the other slot. A note of the other system found by a
  later change at run time is left for the next start: merged then, not now, where it would undo the change just
  made. While `update image` uses the other slot (`apply` holds `/run/osyr-update-slot.lock` while it writes and
  merges into it; `keep` and `rollback` hold it too while they read, merge into and arm that slot, taken before
  `/run/osyr-update.lock` as apply does, and refuse at once with `UPDATE_IMAGE_BUSY` while apply has it; rollback lets
  go of it while its question waits and checks again after; `apply` never changes what was chosen for the next start
  and never writes the slot that starts next: it refuses with `UPDATE_IMAGE_TRIAL` while the running system is a new
  version not kept yet, and with `UPDATE_IMAGE_RESTART_FIRST` while a keep or rollback waits for the restart, both
  logged as "later"; a trial record of the running system left behind once grubenv already starts it with nothing
  armed, as when the power goes after confirm wrote grubenv, is no trial: confirm at the next start, or apply, removes
  it and logs it, and a record that cannot be removed is said in the update log and in the command's result), a change waits at most 5 s and the update carries the note once it lets go of it, so a half-written slot
  is never mounted. `keep` and `rollback` also bring this system up to the other slot's account changes before they
  merge into it, as `apply` does. On the USB stick there is one
  slot: nothing is written down.
- **Migration**: the owner reinstalls. A machine updated with a plain `/home/osyr` keeps it plain and working (no key
  file: the module does nothing); `osyr security status` says "home not encrypted: reinstall". No in-place conversion.

#### 2.3.6 What this protects, said honestly (SECURITY.md and help.md)

Your home is safe **from anyone who holds the computer while you are logged out** (with or without the start-up
passphrase), and **from an administrator who did not change the system before your next login**. While you are logged
in, an administrator can read your files (root sees the unlocked home), and an administrator can change the system so
that it captures your password at your next login. If you do not trust an administrator of this computer, do not log
in on it. The start-up passphrase protects the machine's shared state (Wi-Fi, Bluetooth, the journal, the model's
saved prompts); it is the household's.

### 2.4 Shared vs private

| Shared (the machine's) | Private (each person's home) |
|---|---|
| system image and updates, apps in the base, models in `/home/.osyr/models`, firewall, Wi-Fi networks, Bluetooth pairings, printers, time zone, lid, power profile, model threads, the machine's AI choice (local/remote default), the login screen's look, the journal (administrators only) | memory notes, chats, digests, traces and logs (`~/.local/state/osyr`), settings, keys (`.ssh`, vault, backup secret, sync keys), box and its programs, sync space and devices, call identity and contacts, schedule/routines/reminders, crontab, docsearch index, remote provider keys (`/pair`), browser profile, mail |

A remote provider paired by one person is that person's (keys in their home); the machine's default AI is only
"local model" vs "ask each person".

### 2.5 The assistant: one model server, guarded

- **One `llama-server` for everyone** (16 GB laptop: the 4B with its context is ~4-5 GB; two copies would not fit
  with a desktop, a box and a browser). One person on screen at a time in v0.60, so there is no contention.
- **Exposure today, on every machine**: `GET /slots` on `127.0.0.1:8083` returns the slots' prompt text, and
  save/restore work for any local caller, including the DynamicUser services of the image. M4 fixes this for single-
  person machines too.
- **`osyr-llama`**: `--cache-ram 0` (no host-memory prompt cache shared across requests), and `--slot-save-path` only
  when the machine has one person (D16, decided by the coordinator: slot saving OFF on machines with more than one
  person; the first answer after a login is then slower).
- **Guard** `osyr-llama-guard` (new, socket-activated, its own DynamicUser): `llama-server` moves to a unix socket in
  `/run/osyr-llama/` reachable only by the guard; clients connect to `/run/osyr-llama-guard/llama.sock` (0666),
  `SO_PEERCRED` gives the uid. Port 8083 stays one version as a guard listener (uid from `/proc/net/tcp`, as
  `osyr-share-port` does; established connections only, root over TCP unknown), then goes. Limits (review of 14 Dec
  2026): 16 connections per uid of the 64, the whole request in 60 s, a client that stops reading for 30 s is
  dropped (and the slot freed), an answer at most an hour, and a slot stays with its last user 10 s after their
  request before another person's takes it (tiny requests cannot keep erasing it). The guard:
  - passes `/completion`, `/v1/chat/completions`, `/tokenize`, `/props`, `/health`, and **sets `id_slot` itself on every
    request** (the chat slot or the look/diag slot, chosen by the guard from the request kind, never by the client);
  - answers `GET /slots` itself with only `{id, is_processing}` (what `lib/docsearch.py:139` needs): llama-server's own
    answer includes prompt text;
  - when the uid using a slot changes, **erases the slot first** (no reuse of A's cached prompt for B, no timing signal);
  - `save|restore` (one-person machines only): file names must start with the caller's uid (`u1001-<slot_name>`), and
    saving a slot last used by another uid is refused; `erase` and other names refused;
  - logs uid, path, result (no content) to the journal.
- `warmup.slot_name` gets the uid prefix; `osyr-llama:160` keeps the 3 newest per uid; `carry_llama_slot` carries the
  newest per uid, or nothing once the cache is on the state folder.
- **Said plainly** (help.md, SECURITY.md): the model's saved prompts, which include your memory notes, are kept
  outside your encrypted home, under the start-up passphrase only; on a machine with more than one person they are not
  saved at all.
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
| `osyr-settings-root llama-threads *`, `power-limit *`, `background *` | **`%wheel` only** (machine resources, the processor's sustained power limit and updates) — D4 |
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
reachable only through the guard (nothing but the guard listens on 8083/8085); the home-encryption checks of M7
(policy, recovery protector, linger, ageing, loaded keys, swap, AES-NI). An ordinary person sees machine
results but not other people's names in the details.

## 3. Work list

Sizes: S ≤ half a day of an agent, M ≈ a day, L several. Each package lists the files it **owns** (no other package
edits them); shared files have one owner and the others send it their lines. Tests: native cases in `tests/*_cases.py`
(`tests/run.py`) and QEMU checks in `tests/vm-checks.sh` (owned by M9; each package hands M9 its checks). Every agent
works in its own worktree from the same base commit and `git add`s only its own files.

### 3.1 v0.60.0 — the first complete cut (built in parallel)

**Status, 16 Dec 2026.** All packages (M0 to M9 and E) are built, merged on branch `v060` and pass the native suites.
QEMU (15-16 Dec): the full run of the USB system passed except `talk-barge-in-cuts` (speech starts too slowly without
KVM), and the installed disk with two people, its updates, rollbacks and account carry passed (`ONLY=update-image`
38 of 38 after the test's own faults were fixed); see MILESTONE-0.md. Not tried on real hardware yet. Not built, although 2.1 lists them: `osyr people
lock` and `unlock` (the CLI has `list`, `add`, `remove`, `admin`, `password`, `recovery`; `osyr-homekey lock` only
ends a person's programs and removes their key, inside `remove` and `add`'s undo). The user documentation does not offer them.

**M0 · Interfaces · S (first, ~2 h, the supervisor)** — owns section 6 of this file (the interface below, made final
with the installer branch's state-folder path and the measured argon2id `m`). Every other package codes against it.

**E · Home encryption · L (Opus agent)** — owns `package/osyr-pam-home/` (new: `pam_osyr_home.c`, `.mk`,
`Config.in`, and its line in `external.mk`/`Config.in`), `usr/lib/osyr/osyr-homekey` (new), `lib/homekey.py` (new),
`etc/pam.d/osyr-recover` (new), `etc/systemd/system/osyr-homekey-sweep.{service,timer}` (new),
`etc/systemd/logind.conf.d/osyr-greeter.conf` (`KillUserProcesses` for people), `configs/osyr_x86_64_defconfig`
(only `BR2_PACKAGE_FSCRYPTCTL=y` and the new package), `board/osyr/kernel/osyr.fragment` (fscrypt options pinned,
`CRYPTO_AES_NI_INTEL=y`), `usr/bin/passwd` wrapper (installed by a line sent to M1), `tests/homekey_cases.py`,
`tests/pamhome_cases.py`, `tests/doubles/fscrypt_fake.py`. Uses `lib/passwords/ossl.py` unchanged.
First task: QEMU spike of the box on an encrypted home and of greetd keeping one PAM handle (result the same day).
Native tests: wrap/unwrap; AAD binding (a protector moved between files, persons or kinds, or with lowered params, fails);
floors and unknown `v` fail closed; key id mismatch with stored `key_id` or with the home's policy refused; atomic
0600 write under flock; create refuses existing folder, uid or name; `passwd` order (crash after each step leaves a
working password) and its rate limit; recovery replaces the old protector; strength refusals; no secret in argv or
environment, `PR_SET_DUMPABLE` 0 and `RLIMIT_CORE` 0 checked from `/proc/self`; user taken only from `PAM_USER` with
`PAM_TYPE`; account re-checks (locked, expired, not in `osyr-people`); sweep removes keys of uids without a session and
kills their processes; busy key retried and reported. The C module: stash cleared on every path (auth fail, no
session, `pam_end`), tested with `pamtester` (Buildroot package, test image only) or a native harness. QEMU: create,
log in → readable; log out → key absent, names encrypted for root; cron job of a logged-out person cannot read the
home; `sudo -u` by an admin → ENOKEY; password change then login; recovery from the text console; admin reset without
phrase → old home and key file moved together; `/proc/crypto` shows `xts-aes-aesni`.

**M1 · Accounts core · M** — owns `board/osyr/users.txt`, `etc/subuid`, `etc/subgid`, `etc/skel/` (new),
`board/osyr/post-build.sh`, `etc/login.defs` (new: `HOME_MODE 0700`, `SUB_UID_*`), `usr/lib/osyr/osyr-people-root`
(new), `lib/people.py` (new), `etc/tmpfiles.d/osyr-greeter.conf`, `board/osyr/permissions.txt` (shadow's `passwd`
setuid off), `etc/systemd/system/osyr-linger-clear.service` (new: people's linger removed at boot),
`tests/people_cases.py`. `people add`: `useradd -M -G osyr-people` then `osyr-homekey create` (E) then the recovery
phrase confirmation (two groups typed back); `remove` asks keep-or-delete each time (D6) and moves the key file with the
home; `password NAME` is the reset of 2.3.4. People never get shadow ageing fields. Tests: names refused (dots, system
names, existing), last administrator, no `chage` fields, password and phrase never in argv, remove moves home and key
file together; QEMU: add, log in, home 0700 and encrypted, `podman info`, remove. Lines for `lib/cli.py` go to M8.

**M2 · Login and screen · M** — owns `usr/lib/osyr/osyr-getty`, `usr/lib/osyr/osyr-greeter`, `lib/login.py`,
`etc/greetd/osyr.toml`, `etc/pam.d/greetd`, `etc/pam.d/login`, `etc/pam.d/sudo`,
`etc/systemd/system/getty@tty1.service.d/`, `usr/bin/osyr-session` (`--locked-home`, the forced password change via
the helper), `tests/login_cases.py`. Person list; no automatic login on an installed disk (USB stick unchanged); the
PAM lines of 2.3.2 in the stated places; `osyr-getty` runs `osyr-homekey sweep` before (re)starting greetd; a locked
home starts `osyr-session --locked-home` from `/usr`, never the home's `bash -l`; the "forgot password" choice opens
the `osyr-recover` text console. Tests: a case that parses each PAM file and checks the order (module after
`pam_faillock authsucc`, `account check` after `pam_unix`, `session open` after `pam_systemd`, `password` deny for
people) and recomputes every `[success=N]` jump; `pam.d/sudo` has no module line; `--decide` with 0/1/2 people ×
stick/installed; QEMU: two people in turn, wrong password, faillock per person, a locked home lands in the notice.

**M3 · Privilege and devices · M** — owns `etc/sudoers.d/zz-osyr-*` (plus new `zz-osyr-homekey`: `%osyr-people`
NOPASSWD `/usr/lib/osyr/osyr-homekey passwd`), `usr/lib/osyr/osyr-settings-root`, `usr/lib/osyr/osyr-automount`,
`etc/systemd/system/osyr-automount@.service`, `lib/disk.py`, `lib/notify.py`, `usr/lib/osyr/osyr-printer-notice`,
`usr/lib/osyr/osyr-diskwatch`, `etc/security/limits.d/osyr-audio.conf`,
`etc/systemd/system/user@.service.d/osyr-audio-rt.conf`, `tests/settings_cases.py`, `tests/disk*_cases.py`. As before
(2.6, D4). QEMU: B's disk mounted as B; A logged out cannot open the microphone.

**M4 · Model guard · L (Opus agent)** — owns `usr/bin/osyr-llama` (`--cache-ram 0`; slot saving only with one
person), `etc/systemd/system/osyr-llama*`, `usr/lib/osyr/osyr-llama-guard` (new) and its units, `lib/warmup.py`, the
`warm_prefix`/`local_post`/`BASE` functions of `usr/bin/osyr-chat`, the model URL constants in `lib/docsearch.py`,
`lib/ai.py`, `lib/sys.py`, `lib/power.py`, `usr/bin/osyr-status`, `usr/bin/osyr-diag`, `usr/bin/osyr-hwtest`,
`tests/llamaguard_cases.py`, `tests/warmup_cases.py`. Per 2.5; fixes the `/slots` exposure for every machine. Tests:
the guard sets `id_slot` whatever the client sends; `GET /slots` reduced (no prompt field); erase on uid change;
save refused for a slot last used by another uid; save/restore refused on a machine with two people; unknown paths
refused; `--cache-ram 0` present. QEMU: two people in turn; a DynamicUser service cannot reach llama-server directly.

**M5 · Update and rollback · M** — owns `lib/image.py`, `lib/update.py` (the image-apply checks only),
`tests/image_cases.py`, `tests/update_cases.py`. The people's ranges go by `merge_subids` (not in `COPY_FILES`: a copy over the merge would carry a range it refused;
`etc/login.defs` is always the new image's: OSYR never writes it at run time);
`apply` refuses an image below 0.60 or without `osyr-homekey`, `pam_osyr_home.so` or the kernel options when key files
exist; `rollback`/`keep` merge accounts and ranges into the target slot; a "stale accounts" mark merged at the next boot
into a slot (2.3.5); `carry_llama_slot` per uid or removed. Tests: merge with two people both ways; downgrade
refused; rollback after `people add` keeps the person.

**M6 · First start split · S** — owns `usr/bin/osyr-firstboot`, `lib/factorypw.py`, `tests/factory_cases.py`. Machine
steps once per machine for an administrator; personal steps per person; every password change through `osyr-homekey
passwd`; the strength rule (12 characters, common-password list, not the name, not the factory one) lives in
`factorypw.py` and E's helper calls it; the `must_change` flag handled at first login. An install from a stick whose
first start was finished writes both flags (section 5, item 3): neither the machine steps nor the personal ones are
asked again on the disk.

**M7 · Security status · S** — owns `lib/secchecks.py`, `lib/secstatus.py`, `tests/secstatus_cases.py`,
`tests/hardening_cases.py`. Per 2.7, plus: each person's home has a v2 policy matching its key file; a recovery
protector exists (finding with fix `osyr people recovery`); no person lingers; no person has shadow ageing; no key
of a logged-out person is loaded (and "busy" homes); `passwd` not setuid; `pam.d/sudo` without the module; no disk
swap, no hibernation, zram without writeback; `/proc/crypto` has `xts-aes-aesni`; the slot cache is empty on a
machine with two people.

**M8 · CLI, chat, help, docs · M** — `lib/cli.py`, the chat's refused list, `help.md`, `docs/ARCHITECTURE.md`,
`docs/SECURITY.md` (threat model line 29 and a "People and their homes" layer with the honest claim of 2.3.6),
`README.md`, web pages, `docs/MILESTONE-0.md`, `web/changelog.html`. help.md also says: the password is now a disk
password; suspend keeps the home open; logging out ends running terminal jobs; crontabs and timers run only while
logged in; the model's saved prompts are outside the personal encryption. Bench families es+en: "who uses this
computer", "add my daughter as a user", "I forgot my password" (sends the person to the login screen's choice, never
asks for the phrase in the chat), "switch to another person".

**M9 · Tests and QEMU · M** — `tests/vm-checks.sh`, `tests/run.py`, `tests/doubles/*` except E's, `sandbox/session`,
`scripts/login-preview/`, the QEMU setup: installed-disk mode with the encrypted `/home` and two people. Collects every
package's checks.

**Order and parallelism.** M0 first. Then E, M1, M2, M3, M4, M5, M6, M7 at once (8 worktrees); M8 and M9 alongside.
Integration: M0 → E + M1 → M2 → the rest. M1 and M2 test against E's fake until E lands; M5 needs the installer
branch's state-folder path (M0); M7 last for its lists. Then an independent Opus review of the whole diff, with E +
M2 (PAM) reviewed on their own. Release: MINOR, v0.60.0, "breaking" note.

**Risks.** (1) Podman on an fscrypt home (spike first; D9). (2) greetd not keeping one PAM handle (fallback:
`pam_exec` + checks + sweep). (3) Busy homes at logout (kill, retry, report). (4) Password and key drifting
(the helper is the only way; PAM `password` deny; recovery phrase). (5) A/B slots disagreeing on accounts (M5).
(6) A slow login on the A8 (argon2id measured there; AES-NI built in).

### 3.2 Not in v0.60 but owed by the release notes

- Crontabs, timers, sync and calls of a person who is logged out do not run (their home is locked); logging out ends
  running terminal jobs.
- Wi-Fi networks and Bluetooth pairings are shared by everyone.
- The journal and, on one-person machines, the model's saved prompts are under the start-up passphrase only.
- An administrator can read a logged-in person's files (2.3.6).
- A machine updated (not reinstalled) keeps its plain `/home/osyr`.

### 3.3 Later versions

| Item | Size | Why later |
|---|---|---|
| Fast user switching (second session on another VT, lock A while B works) | M | logind seat switching, `chvt`, two sways |
| Two people using the model at once | M | needs fast switching first |
| Lock homes on suspend | M | the session must be frozen first, like homed does |
| `osyr people encrypt-home` (convert a plain home) | M | the owner reinstalls |
| The model's saved prompts inside the person's home | S | measure the cost first |
| Quotas, guest account, parental limits | M each | not asked yet |
| A new key for the home at the first password change of a person an administrator added or reset (today only the wraps change: an administrator who copied the key file, or the unwrapped key, before that first login keeps access) | M | re-encrypting a home is a long copy; found by the v0.60.0 review, 16 Dec 2026 |
| Removing TCP port 8083 entirely | S | after one version with every client on the guard socket |

## 4. Decisions

### 4.1 Answered (14 Dec 2026)

- **D1** The person types the first account's name at install (only a user name); existing machines keep `osyr`.
- **D2** Per-person encryption in v0.60, opened by the login password; the start-up passphrase stays for the shared
  state. Mechanism: fscrypt v2, `pam_osyr_home.so` + `osyr-homekey` (2.3).
- **D3** No automatic login on an installed disk. The USB stick keeps one person, a plain home and automatic login.
- **D4** Everyday settings for ordinary people (2.6).
- **D5** One shared model behind the guard (2.5).
- **D6** Removing a person: ask each time; a kept home stays encrypted, moved with its key file.
- **D7** Switching = log out and log in.
- **D16** (coordinator) Model slot saving off on machines with more than one person; the slot cache is outside the
  per-person protection, and the docs say so.

- **D8** Every person gets a recovery phrase at creation, shown once in a terminal, and must type back two of its 14
  groups to finish (mandatory).
- **D9** If podman cannot keep its storage on an encrypted home (E's spike): package `fuse-overlayfs` for the box.

## 5. What the installer branch must change now

1. **`mkfs.ext4 -O encrypt`** for `/home` (`usr/bin/osyr-install:351`), block size 4096 (say it explicitly).
2. **The state folder**: a dot name (e.g. `/home/.osyr-state`, root 0700) with `homekeys/` (root 0700); give M0 the
   exact path. Code that lists homes (`osyr-install:365`) skips dot-folders.
3. **The first account** (D1): ask a user name (`[a-z_][a-z0-9_-]{0,31}`, not a system name, no dot) and a password
   with the strength rule of 2.3.3 ("this password also locks your files"); create it with `useradd -M` in
   `osyr-people` and `wheel`, then `osyr-homekey create` in the target (the home made by the helper, the key present
   while the skeleton and any chosen settings are copied), then show the recovery phrase and ask two groups back.
   The USB stick's `/home/osyr` is **not** copied whole any more. Only the answers of the stick's first start are
   carried (17 Dec 2026, after a report from the owner's laptop: the disk's first start asked everything again):
   `osyr/carry.py` keeps the list (language `~/.config/osyr/lang`, keyboard `10-osyr-keyboard.conf`, look
   `theme.conf` and its sway file, the assistant `~/.config/osyr/ai.json` with the providers' keys). Each file is read
   from the stick's home without following links, regular and under a size bound, parsed and rewritten; written 0600
   (folders 0700), the person's, into the new home while `osyr-install` holds it open (`osyr-homekey open` with the
   person's password, as PAM does; the key taken away by the installer itself through the kernel, never by the
   helper's `close`/`lock`, which end every process of the uid: the new person's uid is usually the stick's 1000).
   Only when the stick's first start was finished: then the machine flag (`/var/lib/osyr/machine-setup-done`) is
   written too, and the person's `firstboot-done` when nothing answered was left behind (otherwise the disk's first
   start runs, with the carried answers as what is there now). `osyr-firstboot --force` still asks everything.
   After the independent review (17 Dec 2026): nothing in the carry can stop the installation (every error, a JSON
   nesting too deep for the parser and Ctrl+C included, is said, logged and the install goes on); the installer's
   folder `/run/osyr-install`, under which every mount of the target lives, is root's 0700 whatever the umask (a
   folder left there that is not root's is refused before the disk is touched); the first person never gets the
   stick account's uid (the installer records it as given before removing the account, so `people.next_uid` gives the
   next one: no live process of the stick's session shares the new person's uid; `image.drop_stick_user` already
   removes the image's own `osyr` at updates, so nothing expects 1000); `osyr-homekey create` hands the home to the
   person only after its key is gone again; the key of the carried-into home is removed whatever happens around
   `open`; an unmount or key removal that fails at the end is said (and the person told to turn the computer off).
   A provider that conversations are sent to (active or second) or one marked insecure is used on the disk only if
   the person says yes to the installer's question (the sentence of `osyr ai use`, asked before erasing; a scripted
   install never asks): otherwise the providers are carried with active `local`, second `off`, no `insecure`.
4. **No automatic login**: drop "autologin once" for `ENCRYPTED=yes`; write `ADMINS=<name>` (keep reading
   `LOGIN_USER=` from older installs).
5. **Argon2id**: one parameter set (`p=1`, `t=3`, `m` for ~2 s on the A8), shared by the LUKS volume and the
   protectors, in the constant named in section 6.
6. **The llama slot cache** on the state folder: root's, per-uid names; empty when there are two people.
7. **No swap partition, no hibernation**; zram as today (no writeback).
8. **Wording**: the start-up passphrase is the household's; each person has a password (a disk password now) and a
   recovery phrase for their own files; the volume's recovery key belongs to the administrator.
9. **`/home nosuid,nodev`**: good; do **not** add `noexec`.

For ongoing work on main: no new `osyr` user name, uid 1000 or `/home/osyr` path in code (use `$HOME`, `SUDO_UID`,
logind's active session); new sudoers rules name a group; nothing that runs before login may read a home; new local
services that keep state between requests need a per-uid key from the start (like 2.5).

## 6. Interface (M0, pinned in code on 14 Dec 2026)

The interface lives in **`lib/multiuser.py`** (M0's; no package edits it: a change goes through the coordinator
together with this section). It holds names and rules only, no crypto and nothing that needs root. Tests:
`tests/multiuser_cases.py`. Stand-ins for the packages' own tests: the `osyr-homekey` stub (final command line,
every command answers `NOT_IMPLEMENTED`) and `tests/doubles/homekey_fake.py` (the same interface, state in a folder,
no root). Callers run the helper only through `multiuser.call_helper()` (secrets on stdin, phrase on fd 3, the
program given as an argument so tests pass the fake; no environment override on purpose).

**Paths and names** (constants of `lib/multiuser.py`)

| What | Value | Owner, mode |
|---|---|---|
| State folder | `STATE` = `/home/.osyr-state` (= `privstate.STORE`, checked by a test) | root 0700 |
| Key files | `HOMEKEYS/<home_id>.json`, `HOMEKEYS` = `/home/.osyr-state/homekeys`, `home_id` 32 lowercase hex (`keyfile_path()`) | root 0600 in root 0700 |
| Lock for key files | `KEYFILE_LOCK` = `HOMEKEYS/.lock` (`flock`) | root 0600 |
| Rate-limit state | `TRIES/<uid>.<command>` (passwd, recover, recovery: each its own; `open` is not limited, PAM checked the password), `TRIES` = `/run/osyr-homekey/tries`; 5 failures in 900 s, then one a minute | root 0600 |
| Removed homes | `REMOVED/<name>-<YYYYmmdd-HHMMSS>/` (`removed_name()`), `REMOVED` = `/home/.osyr-removed`, its key file beside it | root 0700 |
| Helper | `HELPER` = `/usr/lib/osyr/osyr-homekey` (`#!/usr/bin/python3 -I`), library `lib/homekey.py` (E) | root 0755 |
| PAM module | `PAM_MODULE` = `/usr/lib/security/pam_osyr_home.so`; recovery console's service `osyr-recover` | root 0644 |
| People's group | `GROUP` = `osyr-people`, `GID` = **990** (free: the v0.59 image's system groups are 100-115, `osyr-greeter` 970; M1 adds it to `users.txt`) | |
| People's uids | 1000-59999 (`image.merge_accounts`); `people()`, `admins()`, `one_person()` read `/etc/passwd` and `/etc/group` only | |
| Account names | `name_refusal()`: `[a-z_][a-z0-9_-]{0,31}`, not a system name, not `systemd-*`/`osyr-*` (`osyr` alone allowed), not an existing account or group; codes `BAD_NAME`, `SYSTEM_NAME`, `EXISTS` | |
| Login list | `LOGIN_USERS` = `/run/osyr/login-users`, one name per line, by uid (M2) | |
| Others | `NOTICES` = `/var/lib/osyr/notices` (M3), `STALE_ACCOUNTS` = `/var/lib/osyr/accounts-stale` (M5), `LINGER` (M1) | |
| Argon2id | `KDF` = `{t: 2, m: 327680 KiB, p: 1}` (`KDF_MEASURED = True`: 2.15 s per try on the A8, measured 14 Dec 2026; first pinned as a placeholder of t 3, 768 MiB); floors `t ≥ 2`, `m ≥ 262144`, `p = 1`; ceilings `t ≤ 20`, `m ≤ 4 GiB` | E measured; `diskcrypt.PBKDF_MEMORY_KIB` stays `None` (cryptsetup tunes the volume itself, 4 threads) |
| fscrypt policy | `POLICY`: v2, AES-256-XTS contents, AES-256-CTS names, padding 32; master key 64 bytes | |
| Passwords | `PASSWORD_MIN_LEN` = 12 (the rule itself: `factorypw.py`, M6) | |

**Commands** (`multiuser.COMMANDS`; root only; every secret on stdin, one per line, UTF-8, never in argv or the
environment; one JSON line on stdout `{"ok": bool, "code": "...", ...}`; exit 0 only on ok, 2 for `USAGE`, 1 for any
other code)

| Command | Called by | Person from | Stdin | fd 3 | Data on success |
|---|---|---|---|---|---|
| `create USER [--must-change]` | `osyr-people-root add` (with `--must-change`: `must_change` set; the phrase is temporary), installer (without) | argument | password | the recovery phrase, once | `user, uid, home_id` |
| `open` | module `open_session` | `PAM_USER`, `PAM_TYPE=open_session` | password | | `encrypted, must_change` |
| `check` | module `account` | `PAM_USER`, `PAM_TYPE=account` | | | `encrypted` |
| `close` | module `close_session` | `PAM_USER`, `PAM_TYPE=close_session` | | | |
| `lock USER` | `osyr-people-root` | argument | | | |
| `sweep` | `osyr-getty`, `osyr-homekey-sweep.timer` (1 min), boot | everyone without a logind session | | | `locked, busy` |
| `passwd` | `passwd` wrapper, `osyr-firstboot`, `osyr-session` | sudo, `SUDO_UID` | old, new | while `must_change`: the new phrase (through sudo: `phrase` in the answer) | while `must_change`: `SAME_PASSWORD` for the same one; the phrase replaced and the flag cleared in one write (2.3.3) |
| `recover` | `osyr-recover` console, admin terminal | stdin | user, phrase, new | | (`must_change` kept as it was) |
| `recovery` | `osyr people recovery` | sudo, `SUDO_UID` (self only; no argument) | password | the new phrase | |
| `reset USER` | `osyr-people-root password` | argument (admin) | new password | the new phrase | `moved_to` (`must_change` set) |
| `status [USER]` | `osyr security status` | argument or everyone | | | `people: [{user, uid, home, home_id, encrypted, key_loaded, policy_ok, protectors, must_change, busy}]` |

`check` and `open` answer **ok with `encrypted: false`** when there is nothing to open (a user outside
`osyr-people`; a plain home with no key file: the USB stick, a machine updated from before 0.60). For an encrypted
home whose key file is gone, `check` passes too (decided 14 Dec 2026) and `open` answers `NO_KEYFILE`: the session
starts locked and shows the locked-home notice. A failed `open` still lets the session start, locked (below). The
PAM module's `account` step also lets a damaged key file (`BAD_KEYFILE`), one below the floors (`PARAMS_TOO_WEAK`)
and a helper that cannot run pass (review of 14 Dec 2026: otherwise everyone, the USB stick's person included, is
shut out); `open` then fails closed and the session starts locked.

Result codes (`multiuser.CODES`): `OK`, `NO_KEYFILE`, `BAD_SECRET`, `RATE_LIMITED`, `WEAK_PASSWORD`, `ACCOUNT_LOCKED`,
`NOT_A_PERSON`, `KEY_MISMATCH`, `POLICY_MISMATCH`, `UNKNOWN_VERSION`, `PARAMS_TOO_WEAK`, `BAD_KEYFILE` (malformed key
file), `EXISTS`, `BUSY`, `IO`, `USAGE` (bad arguments or called the wrong way), `NOT_IMPLEMENTED` (the M0 stub only),
`SAME_PASSWORD` (`passwd` while `must_change`: the administrator's password again).

**Key file** (UTF-8 JSON, written atomically, `dump_keyfile()`; `validate_keyfile()` fails closed on unknown fields,
an unknown `v` or `alg` → `UNKNOWN_VERSION`, below the floors → `PARAMS_TOO_WEAK`, anything else → `BAD_KEYFILE`;
1-4 protectors, at least one `password`; two of a kind only between adding a new one and dropping the old):

```
{"v": 1, "uid": 1001, "name": "ana", "home": "/home/ana", "home_id": "<32 hex>",
 "key_id": "<32 hex, the kernel's v2 key identifier>", "must_change": false,
 "protectors": [
   {"kind": "password", "kdf": {"alg": "argon2id", "t": 3, "m": 786432, "p": 1, "salt": "<32 hex>"},
    "nonce": "<24 hex>", "sealed": "<160 hex: 64-byte key + 16-byte tag>"},
   {"kind": "recovery", "kdf": {...}, "nonce": "...", "sealed": "..."}]}
```

AEAD: ChaCha20-Poly1305, key = argon2id(secret, salt, t, m, p, 32 bytes); `aad()` =
`"osyr-homekey|1|<uid>|<name>|<home_id>|<key_id>|<kind>|<t>|<m>|<p>|<salt>"`. After opening: key identifier computed
and compared with `key_id` and with `GET_ENCRYPTION_POLICY_EX` of `home`.

**Recovery phrase** (D8): 14 groups of 4, Crockford base32, 32 random bytes + 3 bytes of checksum in its own domain
(`osyr-homekey phrase`: a backup phrase typed here is refused, and the other way round) — `phrase_of()`,
`secret_of()` (case, spaces, dashes, O/I/L forgiven). The recovery protector's argon2id input is the 32 bytes, not
the typed text. Confirmation: `confirm_picks()` chooses 2 distinct groups at random, `confirm_ok()` checks the two
typed back; creation is not finished until it passes (M1 for `people add`, the installer for the first person).

**PAM module** `pam_osyr_home.so` arguments: `stash` (auth), `check` (account), `open` (session; `close_session`
runs `close`). It runs the helper with a clean environment (`PATH=/usr/bin:/bin`, `PAM_USER`, `PAM_TYPE`), the
password on a pipe, and never logs it. On a refused `open` it sets the PAM environment `OSYR_HOME_LOCKED=1` and the
session opens: greetd/getty then start `osyr-session --locked-home` from `/usr` (M2). The contract is written at the
top of `package/osyr-pam-home/src/pam_osyr_home.c` (skeleton: every entry point returns `PAM_IGNORE`).

**Guard** (M4; client-visible rules in `lib/multiuser.py`): clients connect to `GUARD_SOCKET` =
`/run/osyr-llama-guard/llama.sock` (0666; vision and embeddings: `vision.sock`, `embed.sock` beside it);
llama-server's own sockets (the guard only) are `/run/osyr-llama/llama.sock`, `/run/osyr-llama-vision/vision.sock` and `/run/osyr-embed/embed.sock` (each server its own runtime folder); `127.0.0.1:8083` is a guard listener for
v0.60 only. Paths passed: `GUARD_PATHS` (with `/apply-template`, which the chat's warm prefix uses, and `GET /v1/models`, the loaded model's name for `osyr ai status`: added 15 Dec 2026). The client sends `X-OSYR-Slot: chat|side` (no header: side); the guard
sets `id_slot` itself (`slot_for()`: chat 0, side 1) and drops the client's. `GET /slots` →
`[{"id": n, "is_processing": b}]` (`slots_answer()`). `POST /slots/<n>?action=save|restore` only when
`one_person()`, with `{"filename": ...}` matching `SLOT_FILE_RE` = `prefix-u<uid>-<16 hex>.bin` for the caller's
uid (`slot_file_ok()`; the name `warmup.slot_name` already makes). The slot cache folder stays the model service's
(DynamicUser, `/var/cache/private/osyr-llama`; no `privstate` place was added); `osyr-llama` empties it at start when
the machine has more than one person.

### 6.1 Who owns which file

Each file has exactly one owner package; only the owner edits it. Another package that needs a line in it sends the
line to the owner (in its report, or as a patch file `docs/multiuser-lines/<package>-<file>.txt` that the owner
applies). Every agent works in its own worktree from the same base and `git add`s its own files by name.

| Package | Owns |
|---|---|
| M0 | `lib/multiuser.py`, `tests/multiuser_cases.py`, `tests/doubles/homekey_fake.py`, section 6 of this file, the line in the top `Config.in` |
| E | `package/osyr-pam-home/**`, `usr/lib/osyr/osyr-homekey`, `lib/homekey.py`, `usr/bin/passwd` (wrapper over shadow's), `etc/pam.d/osyr-recover`, `etc/systemd/system/osyr-homekey-sweep.{service,timer}`, `etc/systemd/logind.conf.d/osyr-greeter.conf`, `lib/diskcrypt.py` (only the measured argon2id), `board/osyr/kernel/osyr.fragment`, `configs/osyr_x86_64_defconfig` (only `BR2_PACKAGE_FSCRYPTCTL=y`, `BR2_PACKAGE_OSYR_PAM_HOME=y`), `tests/homekey_cases.py`, `tests/pamhome_cases.py`, `tests/doubles/fscrypt_fake.py` |
| M1 | `board/osyr/users.txt`, `etc/subuid`, `etc/subgid`, `etc/skel/**`, `etc/login.defs`, `board/osyr/post-build.sh`, `board/osyr/permissions.txt`, `usr/lib/osyr/osyr-people-root`, `lib/people.py`, `etc/tmpfiles.d/osyr-greeter.conf`, `etc/systemd/system/osyr-linger-clear.service`, `usr/bin/osyr-install` (section 5 items 3-4: the first person by name, no autologin, `ADMINS=`), `tests/people_cases.py`, `tests/install_cases.py` |
| M2 | `usr/lib/osyr/osyr-getty`, `usr/lib/osyr/osyr-greeter`, `lib/login.py`, `etc/greetd/osyr.toml`, `etc/pam.d/greetd`, `etc/pam.d/login`, `etc/pam.d/sudo`, `etc/systemd/system/getty@tty1.service.d/**`, `usr/bin/osyr-session`, `tests/login_cases.py` |
| M3 | `etc/sudoers.d/zz-osyr-*` (with the new `zz-osyr-homekey`), `usr/lib/osyr/osyr-settings-root`, `usr/lib/osyr/osyr-automount`, `etc/systemd/system/osyr-automount@.service`, `lib/disk.py`, `lib/notify.py`, `usr/lib/osyr/osyr-printer-notice`, `usr/lib/osyr/osyr-diskwatch`, `etc/security/limits.d/osyr-audio.conf`, `etc/systemd/system/user@.service.d/osyr-audio-rt.conf`, `tests/settings_cases.py`, `tests/disk*_cases.py`, `tests/notify_cases.py` |
| M4 | `usr/bin/osyr-llama`, `etc/systemd/system/osyr-llama*`, `etc/systemd/system/osyr-embed*`, `usr/lib/osyr/osyr-llama-guard` and its units, `lib/warmup.py`, `lib/privstate.py` (only if the cache place changes), in `usr/bin/osyr-chat` only `warm_prefix`/`local_post`/`BASE`, the model URL constants of `lib/docsearch.py`, `lib/ai.py`, `lib/sys.py`, `lib/power.py`, `lib/look.py`, `lib/advise.py`, `lib/brief.py`, `lib/meeting.py`, `usr/bin/osyr-status`, `usr/bin/osyr-diag`, `usr/bin/osyr-hwtest`, `tests/llamaguard_cases.py`, `tests/warmup_cases.py` |
| M5 | `lib/image.py`, `lib/update.py` (the apply checks; `update.py`'s notices are M3's call sites, sent to M5 as lines), `tests/image_cases.py`, `tests/update_cases.py` |
| M6 | `usr/bin/osyr-firstboot`, `lib/factorypw.py`, `usr/lib/osyr/osyr-factory-check`, `tests/factory_cases.py` |
| M7 | `lib/secchecks.py`, `lib/secstatus.py`, `tests/secstatus_cases.py`, `tests/hardening_cases.py` |
| M8 | `lib/cli.py`, the chat's refused list (`lib/agent/**` lines only for it), `usr/share/osyr/help.md`, `docs/ARCHITECTURE.md`, `docs/SECURITY.md`, `docs/MILESTONE-0.md`, `README.md`, `web/**` (with `web/changelog.html`), `bench/` families |
| M9 | `tests/vm-checks.sh`, `tests/run.py`, `tests/doubles/*` except E's and M0's, `sandbox/session`, `scripts/login-preview/**`, the QEMU setup |

Shared files, split:
- `tests/vm-checks.sh` (M9): each package sends its QEMU checks as one block between `# --- <package> begin ---` and
  `# --- <package> end ---`; M9 places the blocks.
- `tests/run.py`, `tests/cases.py`: nothing to add; every `tests/*_cases.py` is found by its name.
- `lib/cli.py` (M8): `osyr people` lives in `lib/people.py` (M1) with a `register(subparsers)`; M8 adds the one line.
- `configs/osyr_x86_64_defconfig`: only E's two lines in v0.60; another package that needs one sends it to E.
- `board/osyr/users.txt`, `permissions.txt` (M1): E sends the modes of `osyr-homekey` (0755) and `passwd` (0755, no
  setuid); M4 none (DynamicUser).
- `web/changelog.html`, `docs/SECURITY.md`, `help.md` (M8): each package ends its report with a `Changelog:` and a
  `Help:` paragraph; M8 writes them in.
- `docs/MULTIUSER-PLAN.md`: section 6 is M0's; the rest is the coordinator's. Packages report, they do not edit it.
