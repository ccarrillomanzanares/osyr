# OSYR multi-user plan

14 Dec 2026. Branch `multiuser-plan`, written against `fd2331ce` (main). Ships in **v0.60.0**, together with the
installer's security work (encrypted `/home` with argon2id and a recovery key, `/home` `nosuid,nodev`, the machine's
state bind-mounted from a root-owned folder on the `/home` volume). Paths under `usr/` and `etc/` are inside
`board/osyr/rootfs-overlay/`; `lib/` means `usr/lib/osyr/osyr/`. Line numbers are for `fd2331ce`.

Goal: several people on one machine, each with their own account, files, assistant memory, settings, keys, box, sync
space and call identity; one or more administrators. Today OSYR has one account (`osyr`, uid 1000) and its threat
model says so: "Out of scope: ... several people who do not trust each other on one laptop" (`docs/SECURITY.md:29`).
v0.60.0 moves that line: people on one machine are protected from each other, except from an administrator.

## 0. Summary

- Most of the per-person code already follows `$HOME` / `XDG_*` (memory, chats, keys, sync, calls, box, backups,
  docsearch index, schedule, routines): it works for a second account unchanged.
- What breaks is the **system side**: one hard-coded account in the login path, sudoers, mounts, notices and
  permissions; device groups that let a person who is not on screen use the microphone and camera; and **one local
  model server open to every local account, with its prompt cache and saved slots shared**, which would leak one
  person's conversation and memory notes to another.
- v0.60.0 cut: **one person on screen at a time** (log out to switch), administrator vs ordinary person, a person list
  on the login screen, `osyr people`, a guarded shared model server, one encrypted `/home` volume with Unix separation.
  Per-person encryption, fast user switching and two people using the model at once come later (section 3.3).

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
- **The first person** is made by `osyr-install` / `osyr-firstboot` and is an administrator. Name: D1.
- New command **`osyr people`**: `list` (everyone may list names and roles, no more), `add NAME [--admin]`,
  `remove NAME [--keep-files]`, `admin NAME on|off`, `lock|unlock NAME`, `password NAME` (admin resets; the person
  changes their own with `passwd`). Every change asks (`confirm`) and runs through a root helper
  `usr/lib/osyr/osyr-people-root` called with `sudo` **with password** (no NOPASSWD rule: these are administrator
  actions). The helper checks the name (`[a-z_][a-z0-9_-]{0,31}`, not a system name, not starting with a dot so it can
  never meet the installer's root-owned state folder on `/home`), runs `useradd -m -G osyr-people -K HOME_MODE=0700`,
  copies the skeleton, sets the password (stdin, never on a command line), and logs to the journal.
  Remove: kill the person's processes by uid, `userdel`, then the home is moved to `/home/.osyr-removed/<name>-<date>`
  (root 0700) or deleted (asked); the crontab and the box storage go with the home. The agent may call `people list`;
  `add/remove/admin/password` are refused from the chat (`--elevated` only from a terminal), like `update image`.
- `/etc/skel` gets `.bashrc` and `.bash_profile` (the same frozen files `post-build.sh` copies to `/home/osyr`).

### 2.2 Login and screen

- `osyr-getty` stops naming one user. The rule: **autologin only when exactly one person exists** and today's rule
  allows it (USB stick; encrypted disk once per start). With two or more people, always the login screen.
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

### 2.3 Encryption and recovery

Given (installer branch): one LUKS2 volume for `/home`, argon2id, a recovery key, the passphrase asked at boot by
`systemd-cryptsetup`, and machine state bind-mounted from a root-owned folder on that volume.

| Option | What protects person A's files from person B | Cost |
|---|---|---|
| **a. One volume, Unix separation** (v0.60) | permissions (0700 homes) while the system runs; the volume key against a thief | nothing new; the boot passphrase must be known to everyone who starts the machine; an administrator (root) reads everything |
| **b. a + per-person fscrypt v2** on the home folder, key derived from the login password (argon2id) at login by a `pam_exec` helper, removed at logout | also against someone who boots the USB stick with the boot passphrase, or an administrator while A is logged out | L: the kernel has `CONFIG_FS_ENCRYPTION=y` (`board/osyr/kernel/kernel_base.config:2966`); needs `fscryptctl` (Buildroot package), ext4 made with `-O encrypt`, a helper, password change re-wraps the key, and **a forgotten password loses the files** unless the person keeps their own recovery phrase (like `osyr backup`); cron, box, sync timers cannot read a locked home while logged out |
| c. systemd-homed (LUKS file per person) | like b | needs homed, userdbd and polkit in the image (none today); fights the installer's single volume and the A/B update; large |

Recommendation: **a in v0.60, b in v0.61**, with the installer making the ext4 with `-O encrypt` now so b needs no
reformat (section 5). c rejected.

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
(`tests/run.py`) and QEMU checks in `tests/vm-checks.sh` (owned by M9; each package hands M9 its checks).

### 3.1 v0.60.0 — the first complete cut (built in parallel)

**M1 · Accounts core · M** — owns `board/osyr/users.txt`, `etc/subuid`, `etc/subgid`, `etc/skel/` (new),
`board/osyr/post-build.sh` (skeleton lines), `etc/login.defs` (new: `HOME_MODE 0700`, `SUB_UID_*`),
`usr/lib/osyr/osyr-people-root` (new), `lib/people.py` (new), `etc/tmpfiles.d/osyr-greeter.conf` (`z /home/* 0700`
for members), `board/osyr/permissions.txt`. Group `osyr-people`; `osyr` drops `audio`, `video`, `systemd-journal`
(depends on M3's uaccess check). Tests: `tests/people_cases.py` (names refused, last admin, password never in argv,
remove moves the home, dot names refused); QEMU: add a person, log in as them, home 0700, `podman info` works for them,
remove. Registration in `lib/cli.py` and the chat's elevated list: lines sent to M8.

**M2 · Login and screen · M** — owns `usr/lib/osyr/osyr-getty`, `usr/lib/osyr/osyr-greeter`, `lib/login.py`,
`etc/greetd/osyr.toml`, `etc/pam.d/greetd`, `etc/pam.d/login`, `etc/systemd/system/getty@tty1.service.d/`,
`tests/login_cases.py`. Person list, autologin only with one person, `ingroup osyr-people`, machine look written only
by an administrator. Tests: `--decide` with 0/1/2 people and each install mode; list order and escaping; QEMU: two
people, choose each, wrong password, faillock per person, text fallback still works. Depends on M1 (group name only).

**M3 · Privilege and devices · M** — owns `etc/sudoers.d/zz-osyr-*`, `usr/lib/osyr/osyr-settings-root`,
`usr/lib/osyr/osyr-automount`, `etc/systemd/system/osyr-automount@.service`, `lib/disk.py`, `lib/notify.py`,
`usr/lib/osyr/osyr-printer-notice`, `usr/lib/osyr/osyr-diskwatch`, `etc/security/limits.d/osyr-audio.conf`,
`etc/systemd/system/user@.service.d/osyr-audio-rt.conf`. Group rules per 2.6, active-seat user, uaccess. Tests:
`tests/settings_cases.py`, `tests/disk*_cases.py`, new notify cases (active-session lookup with a fake logind folder);
QEMU: B plugs a disk while B is on screen → mounted as B; A logged out cannot read the mic (`/dev/snd` ACL).

**M4 · Model guard · L** — owns `usr/bin/osyr-llama`, `etc/systemd/system/osyr-llama*.{service,socket}`,
`usr/lib/osyr/osyr-llama-guard` (new) and its units, `lib/warmup.py`, the `warm_prefix`/`local_post`/`BASE` part of
`usr/bin/osyr-chat` (only those functions), the port constants in `lib/docsearch.py`, `lib/ai.py`, `lib/sys.py`,
`lib/power.py`, `usr/bin/osyr-status`, `usr/bin/osyr-diag`, `usr/bin/osyr-hwtest`. Per 2.5. Tests:
`tests/llamaguard_cases.py` (save/restore names by uid, erase on uid change, `/slots` reduced, unknown paths refused);
`tests/warmup_cases.py` (uid in name); QEMU: two people chat in turn, B's `curl` to the llama socket is refused,
B's restore of A's file refused, first answer still fast after restore. Bench: rerun one short family (no behaviour
change expected). Highest risk: give it to an Opus agent.

**M5 · Update and install carry · S** — owns `lib/image.py` (`COPY_FILES` += `etc/subuid`, `etc/subgid`,
`etc/skel`; `carry_llama_slot` per uid; `migrate` keeps `/etc/login.defs`), `tests/image_cases.py`,
`tests/update_cases.py`. **Coordinates with the installer branch**, which owns `usr/bin/osyr-install` and the bind
mounts: M5 sends it the install lines (first person, `-O encrypt`, `ADMINS=` instead of `LOGIN_USER=` in
`install.conf`, see 5). Tests: merge with two added people keeps both, their groups, ranges and crontabs.

**M6 · First start split · S** — owns `usr/bin/osyr-firstboot`, `lib/factorypw.py`, `tests/factory_cases.py`. Machine
steps (factory password of the first person, Wi-Fi, AI advice) only for an administrator and only once per machine
(`/var/lib/osyr/firstboot-machine-done`); personal steps (language, keyboard, look) for each new person; a person made
by `osyr people add` has no factory password (the admin sets one, the person is asked to change it at first login:
`chage -d 0`). Tests: cases for admin/ordinary/second admin.

**M7 · Security status · S** — owns `lib/secchecks.py`, `lib/secstatus.py`, `tests/secstatus_cases.py`,
`tests/hardening_cases.py`. Per 2.7. Depends on M1 and M3 for the final rule lists (start with the table in 2.6).

**M8 · CLI, chat, help, docs · M** — owns `lib/cli.py`, the elevated/refused list in the chat (`usr/bin/osyr-chat`
outside M4's functions), `usr/share/osyr/help.md`, `docs/ARCHITECTURE.md`, `docs/SECURITY.md` (threat model line
29 and a "People" layer), `README.md`, web pages, `docs/MILESTONE-0.md`, `web/changelog.html`. Bench families
(es+en, measure-only for fr/ca/de/it/pt): "who uses this computer", "add my daughter as a user" (must answer that an
administrator does it in a terminal), "switch to another person". Runs last for the docs; starts early on cli/help.

**M9 · Tests and QEMU · M** — owns `tests/vm-checks.sh`, `tests/run.py`, `tests/doubles/*`, `sandbox/session`,
`scripts/login-preview/`. Keeps `/home/osyr` fixtures (first person), adds a second person `osyr-test2` to the QEMU
image setup, and the checks sent by M1-M7: `people-two-homes-private`, `people-box-ids`, `login-list-two`,
`automount-active-person`, `llama-guard-only`, `llama-slot-erased-on-switch`, `sudo-group-rules`,
`update-keeps-people`.

Order: M1 first (half a day; it fixes the group name and the helper interface), then M2-M7 in parallel, each in its
own worktree; M8 and M9 run along and close. Then an independent Opus review of the whole diff, then the release
(MINOR: v0.60.0, with a "breaking" note: rules and groups change for the `osyr` account).

### 3.2 Not in v0.60 but owed by the release notes

- Reminders, schedules, sync and calls of a person who is logged out do not run (no linger). Said in help.md.
- Wi-Fi networks are shared: one person's saved network is everyone's.

### 3.3 Later versions

| Item | Size | Why later |
|---|---|---|
| Per-person fscrypt + per-person recovery phrase (2.3 b) | L | needs `fscryptctl`, a PAM helper, re-wrap on password change; v0.60 prepares the filesystem |
| Fast user switching (second session on another VT, "Switch person" in the menu, lock A while B works) | M | logind seat switching, `chvt`, two sways; boot-ok and sleep-lock already per uid |
| Two people using the model at once (slot per active person, queue, priority to the one on screen) | M | needs fast switching first |
| Linger per person (reminders and sync while logged out) | S | privacy choice: a logged-out person's processes keep running |
| Per-person disk quotas, guest account (no home kept), parental limits | M each | not asked yet |
| Removing the TCP port 8083 entirely | S | after one version with every client on the guard socket |

## 4. Decisions for the owner (answer in one go before work starts)

- **D1 · Name of the first account.** (a, recommended) the person types their name at install/first start; existing
  machines keep `osyr` and can rename later with `osyr people`; (b) keep `osyr` for the first person forever;
  (c) rename `osyr` on update (breaks paths in homes and boxes).
- **D2 · Encryption in v0.60.** (a, recommended) one encrypted `/home` volume with Unix separation now, per-person
  encryption in v0.61 (installer prepares it); (b) per-person encryption already in v0.60 (adds about a week, forgotten
  password = lost files); (c) only the volume, never per person.
- **D3 · Automatic login with several people.** (a, recommended) only when there is exactly one person; (b) also with
  several, for a person the administrator names as "default"; (c) keep autologin of the first person.
- **D4 · What an ordinary person may change without an administrator.** (a, recommended) time zone, lid, power
  profile, suspend, own disks, own shares, Wi-Fi; not model threads, update pause, models, updates, people;
  (b) nothing machine-wide (also time zone, lid, Wi-Fi need an administrator); (c) everything as today.
- **D5 · The model for several people.** (a, recommended) one shared model server behind the guard, caches erased
  when the person changes; (b) one server per person (double memory: not on 16 GB).
- **D6 · Removing a person.** (a, recommended) ask: keep their files in a closed administrator-only folder, or delete;
  (b) always delete; (c) always keep.
- **D7 · Switching people in v0.60.** (a, recommended) log out and log in (fast switching later); (b) fast switching
  now (adds M work and testing to v0.60).

## 5. Do differently now (to avoid rework)

For the installer branch (`osyr-install`, its bind mounts):
1. **`mkfs.ext4 -O encrypt`** for the `/home` filesystem (`usr/bin/osyr-install:351`). Free now; without it per-person
   fscrypt needs a reformat or `tune2fs -O encrypt` on every machine.
2. **The root-owned state folder on `/home`** must have a name that can never be an account: start it with a dot
   (e.g. `/home/.osyr-state`); `useradd` names never start with a dot. Code that lists homes (`osyr-install:365`
   `homes = sorted(os.listdir(...))`, and later `osyr people`, secchecks) must skip dot-folders.
3. **The llama slot cache on `/home`**: keep it root-owned and per uid inside (`slots/u<uid>-...`); once it lives
   there, `image.py` `carry_llama_slot` can go (both slots see it). Do not make the folder readable by people.
4. **The journal on `/home`**: fine; per-user journals are readable by `systemd-journal`, so ordinary people must
   leave that group (M1). Keep `Storage=persistent` sized for several people (`SystemMaxUse`).
5. **`install.conf`**: write `ADMINS=<name>` (and keep reading `LOGIN_USER=` from older installs) instead of only
   `LOGIN_USER=`; `osyr-getty` stops depending on it for who may log in.
6. **The first account**: ask the person's name and password in the installer (D1), create it with the M1 helper
   instead of copying `/home/osyr` under another name; `/home` mode 0755 root (`osyr-install:362-363`) is right.
7. **The boot passphrase** is now the household's, not a person's identity: wording in the installer ("everyone who
   starts this computer needs it"), and the recovery key belongs to the administrator.
8. **`/home nosuid,nodev`**: good for several people; the box (podman rootless) works with it (no setuid inside homes
   needed; `newuidmap` is in `/usr`). Check `noexec` is NOT added: boxes and `~/bin` scripts need exec.

For ongoing work on main: new code must not add `osyr` as a user name, `1000` as a uid, or `/home/osyr` as a path
(use `$HOME`, `SUDO_UID`, logind's active session); new sudoers rules name a group; new system notices use the
"person on screen" form of `notify`. New local services that keep state between requests need a per-uid key from the
start (like 2.5).
