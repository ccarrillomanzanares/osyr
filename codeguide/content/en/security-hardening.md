---
id: security-hardening
title: Hardening and osyr security status
short: Hardening & status
summary: The system's own protections (firewall, kernel settings, sudo rules, setuid programs, private folders) and the read-only check that says which of them hold.
order: 180
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secchecks.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secstatus.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ownfolders.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/seat.py
  - board/osyr/rootfs-overlay/etc/nftables.conf
  - board/osyr/rootfs-overlay/etc/nftables.d/README
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-firewall.service
  - board/osyr/rootfs-overlay/etc/sysctl.d/80-osyr-hardening.conf
  - board/osyr/rootfs-overlay/etc/sudoers.d/
  - board/osyr/rootfs-overlay/etc/osyr/security.conf
  - board/osyr/rootfs-overlay/usr/share/osyr/privileged-programs.txt
  - board/osyr/rootfs-overlay/etc/udev/rules.d/71-osyr-uaccess.rules
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-settings-root
  - board/osyr/rootfs-overlay/etc/pam.d/sudo
  - board/osyr/rootfs-overlay/etc/pam.d/sshd
  - board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-avahi.conf
commands: [security]
commit: ca048e4e
---

## Why this piece exists {#why}

A computer with a local assistant that runs commands, several people sharing it, and a network in a cafe: each of these
is a way for something to go wrong. This chapter is about the protections of the **system itself**, the ones that are
there whoever uses the computer, and about the command that checks them.

Two jobs, kept apart on purpose:

1. **Set the protections.** Plain configuration files in the image: a firewall, kernel settings, rules for `sudo`, a
   closed list of programs that may run with extra rights, access rules for the microphone and camera.
2. **Say which of them hold.** `osyr security status` reads the running computer and reports a score and what fails. It
   changes nothing, asks for nothing, and never sends anything away.

What protects the assistant (what it may run, when it asks you) is a different chapter: [[guards]]. What protects a
person's files is [[people-and-homes]]. This chapter is the floor under both.

## The firewall {#firewall}

{{file:board/osyr/rootfs-overlay/etc/nftables.conf}} is the rule set of **nftables**, Linux's packet filter. It is
loaded by {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firewall.service}}, which starts before the network
(`Before=network-pre.target`, no default dependencies), so there is never a moment with everything open. The unit is
enabled in the image's preset list.

The rules, in plain words:

- Everything may go **out** (`chain output`, policy accept).
- Coming **in**, the policy is **drop** (`chain input`). Let in: the computer's own loopback, replies to connections
  opened from here (`ct state established,related`), a few kinds of ICMP (the error types, and ping slowly:
  5 per second), IPv6's neighbour discovery, router adverts and multicast listener queries (IPv6 does not work
  without them), the DHCP server's replies, and the answers of printers and scanners to mDNS. Packets with an invalid
  connection state are dropped.
- **Forwarding** between networks is dropped (`chain forward`).
- One more door, **`share4`**: a set of (home subnet, port) pairs with a timeout. `osyr share` opens one port to the
  home network while it runs, through a small root program, and the kernel closes it by itself when the time is up
  ([[sync-and-sharing]]).

The table is called `inet osyr`; the file begins with `destroy table inet osyr` and makes it again, so reloading never
touches the rules of other programs (containers, a VPN). To open something locally, a person puts a `*.nft` file in
`/etc/nftables.d/` (see {{file:board/osyr/rootfs-overlay/etc/nftables.d/README}}) and runs
`sudo systemctl reload osyr-firewall`. The unit uses only a few sandbox options (`NoNewPrivileges` and the like) and
says why: a mistake in this unit is a computer with no firewall.

:::note
Calls need nothing opened here: the phone provider sends incoming calls down the connection OSYR opened first, and
that is a reply, which the firewall lets in ([[calls]]).
:::

## Kernel and network settings {#sysctl}

{{file:board/osyr/rootfs-overlay/etc/sysctl.d/80-osyr-hardening.conf}} is read at boot by `systemd-sysctl`. Each line
has a comment saying what it costs and what it stops. The groups:

| Group | Examples | What it stops |
| --- | --- | --- |
| what the kernel tells programs | `kernel.kptr_restrict`, `dmesg_restrict`, `perf_event_paranoid` | a program of the person learning kernel addresses or logs |
| program against program | `kernel.yama.ptrace_scope = 1`, `fs.suid_dumpable = 0`, `fs.protected_*` | reading another program's memory, memory dumps of privileged programs, tricks with links and files in `/tmp` |
| loading code into the kernel | `unprivileged_bpf_disabled`, `kexec_load_disabled`, `sysrq = 0` | a program loading its own code into the kernel, another kernel, the SysRq key |
| network | `accept_redirects = 0`, `send_redirects = 0`, `use_tempaddr = 2`, `ping_group_range` | a router steering this computer's packets; a stable IPv6 address that follows the person; and it keeps `ping` working without a setuid program |

Every key exists in the image's kernel (a test reads the kernel's `.config`), so none has a `-` in front: a missing key
must show at boot, not be ignored. User namespaces are **not** turned off on purpose: the box ([[the-box]]) needs them.

## Administrator rights: sudo {#sudo}

On OSYR a person who is an administrator is a member of the group `wheel`. The files in
{{dir:board/osyr/rootfs-overlay/etc/sudoers.d/}} decide what `sudo` lets them do:

- `00-osyr-defaults`: `sudo`'s own settings, written out so they do not depend on the package. A fixed `secure_path`,
  `env_reset`, `use_pty`, and a remembered password for one terminal only and 5 minutes at most (`timestamp_type=tty`,
  `timestamp_timeout=5`).
- `wheel`: `%wheel ALL=(ALL:ALL) ALL`. An administrator may do anything, **with their password**.
- `zz-osyr-*`: a few exact commands that need **no password**, by group and never by person name. They sort after
  `wheel` on purpose, because `sudo` applies the last rule that matches, and `wheel`'s would win over them.

| File | Who | The command, nothing else |
| --- | --- | --- |
| `zz-osyr-cron` | everyone (`%osyr-people`) | `osyr-crontab`, the person's own crontab |
| `zz-osyr-disk` | everyone | `osyr-automount eject *`, a disk mounted for them |
| `zz-osyr-firewall` | everyone | `nft list ruleset`, which only reads |
| `zz-osyr-power` | everyone | `systemctl suspend`, when the battery runs out |
| `zz-osyr-share` | everyone | `osyr-share-port open *` and `close *` |
| `zz-osyr-firefox` | everyone | `systemctl start --no-block osyr-firefox-update@person.service`: installs or updates the other browser, as its own account ([[the-box#other-browser]]) |
| `zz-osyr-homekey` | everyone | `osyr-homekey passwd`, `recovery`, `status`: the person's own password and phrase ([[people-and-homes]]) |
| `zz-osyr-settings` | everyone, and `wheel` | `osyr-settings-root` with a fixed first word (below) |

{{file:board/osyr/rootfs-overlay/etc/pam.d/sudo}} is OSYR's own copy of sudo's [[glossary#pam|PAM]] file, without the option that
accepts an empty password, and with no home-key line: typing a password to `sudo` must never open anybody's home. Its
`pam_wheel.so use_uid` line means only a member of `wheel` (or root) can pass `sudo`'s password check; the
passwordless rules above skip that check.

### The root helper for settings {#settings-root}

`osyr-settings-root` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-settings-root}}) is a small program that
people may run as root through `sudo` without a password, and only with these arguments:

| Word | Who | What |
| --- | --- | --- |
| `timezone AREA/CITY` | a person or an administrator | points `/etc/localtime` at a zone of the image's tzdata |
| `lid suspend\|lock\|ignore` | a person or an administrator | what closing the lid does when plugged in (on battery it always suspends) |
| `power battery\|auto` | a person or an administrator | the power profile now |
| `bt-reset` | a person or an administrator | brings back a Bluetooth adapter that vanished after sleep (`osyr bt reset`, [[everyday-tools#net-bt]]): it runs `osyr-bt-recover reset` and passes on its one line of JSON; no word of the caller reaches that program |
| `login-look THEME ACCENT LANG KEYBOARD` | an administrator's call only; otherwise it does nothing and says so | the login screen's copy of the look |
| `llama-threads N\|default` | an administrator | threads for the local model |
| `power-limit WATTS\|default` | an administrator | the processor's sustained power limit while plugged in: 1 to 3 ASCII digits or `default`; it runs `osyr sys power limit-apply --set`, which checks the bounds, saves and applies ([[diagnostics#power-limit]]) |
| `background pause\|resume` | an administrator | the daily update check paused for 24 hours at most |

The sudoers rule is **never the only lock**. The helper checks the caller again from `SUDO_UID` and the account files
(`caller`; a name given as an argument is never trusted), checks every word (a zone must be a real compiled file inside
the tzdata folder, never a link out of it), and prints one line of JSON. It is the reason a person can change the time
zone without being an administrator, and a person cannot change the model's threads or the processor's power limit.

The check `admin.passwordless_rules` ([[security-hardening#status]] below) holds the same rules, word for word, in
`PEOPLE_RULES` and `WHEEL_RULES` of `secchecks.py`: a rule added to `zz-osyr-settings` must be added there too, or the
check fails. v0.73.0 added `bt-reset` to the first list and `power-limit` to the second.

### How often the assistant asks {#sudo-password}

{{file:board/osyr/rootfs-overlay/etc/osyr/security.conf}} has one line, `SUDO_PASSWORD`: `always`, `task` or `minutes`
(the default: once, then not again for 5 minutes). It is how often the *assistant's* administrator commands ask for the
password. It is changed with `osyr sys sudo`, which asks for the password first, so the assistant cannot weaken its own
limit ([[guards]]).

The setting governs the assistant's tools that write or edit files. An administrator **shell** command always asks for the password again, whatever the value: when it ends, everything it left running is stopped and `sudo -k` makes sudo forget the password ([[guards#fence]]).

## Programs with extra rights {#setuid}

A program with a **setuid** or **setgid** bit runs with its owner's rights, whoever starts it. That is how `sudo` works,
and also how many attacks work. So the list is closed:
{{file:board/osyr/rootfs-overlay/usr/share/osyr/privileged-programs.txt}} names the few the image has:
`newuidmap` and `newgidmap` (for [[glossary#rootless|rootless]] containers), `sudo`, D-Bus's launch helper and PAM's `unix_chkpwd`. The file
says which ones lost the bit and when (`passwd`, for example, in v0.60.0: a person's password is also their home's key,
so only `osyr-homekey` changes it). A new line needs a written reason. Three things compare the list with reality: a
test of the built image, a test on the booted image, and the check `admin.privileged_programs` on the running
computer.

## Devices and small files {#devices}

- {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/71-osyr-uaccess.rules}} tags sound, camera and graphics devices
  `uaccess`: [[glossary#logind|logind]] gives access to the person whose session is active on the screen and takes it away when that
  session is not the active one. So people are **not** put in the `audio`, `video` or `render` groups, and a person who
  is logged out, or locked behind another's session, cannot open the microphone or the camera.
- {{file:board/osyr/rootfs-overlay/etc/pam.d/sshd}} is [[glossary#buildroot|Buildroot]]'s SSH file with one change: no `nullok`, so an account
  with an empty password cannot log in over SSH.
- {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-avahi.conf}} lets anyone *look for* printers and scanners
  through Avahi, but only root may *publish* a service: a program of the person cannot announce anything on the local
  network.

## Folders the programs close {#folders}

**Own folders.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ownfolders.py}} knows OSYR's and Falken's own
folders in a home (`FOLDERS`, such as `.config/osyr`). `makedirs` makes each folder it creates mode 0700 (Python's
`os.makedirs` gives the mode to the last one only). `close` runs as root from `osyr-getty` at each start and closes any
that an older version left open. It opens each folder by name from the open home, never following a link, and changes
the mode through the open folder: a link put in its place cannot send root somewhere else. The home itself is already
0700, so this is a second lock.

**Who is at the keyboard.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/seat.py}} answers "who is the person on
screen?" for services that run as root with nobody to ask. `active_person` asks logind for the active local session on
`seat0` and returns the person, or nothing if nobody is logged in or only the login screen is. `is_admin` and
`in_group` read the account files. It never looks inside a home. The update notice uses it ([[updates]]: an update is
the administrators' business) and so does the disk mounter.

## osyr security status {#status}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secstatus.py#status}} is the command. `secchecks.py` is the list.

```sh
osyr security status            # a score for each category, and what fails
osyr security status network    # one category
osyr security status --all      # what passes too
osyr security list              # every check and the value it expects; reads nothing
```

### One closed list of checks {#checks}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secchecks.py#check}} is a decorator. Each check has an id with its
category (`kernel.ptrace_scope`), a title, the value it expects, a fix sentence, and a **probe**: a small function that
reads one thing and answers `(state, found)`. There are 62 checks in seven categories (`CATEGORIES`):

| Category | Checks | Examples |
| --- | --- | --- |
| boot | 11 | home encrypted, disk encryption strong, no way around the login on the kernel command line, no swap on disk |
| kernel | 12 | most settings of the sysctl file above, memory layout randomised (ASLR), signed kernel modules |
| network | 8 | firewall running, input and forward policy drop, nothing listening, redirects off |
| login | 16 | no factory password, lock after wrong passwords, no empty passwords, SSH off or keys only, each person's home encrypted and closed |
| admin | 6 | sudo's settings fixed, only the shipped commands without a password, root locked, only the listed setuid programs |
| updates | 4 | signing keys protected, https only, not in test mode, system files root's and closed |
| assistant | 5 | the model listens on this computer only and is reached only through its guard |

A probe answers one of four states: `pass`, `fail`, `unknown` (it could not be read: "needs sudo", or an exception's
name) and `na` (does not apply: no UEFI, no install record on the USB stick, no SSH). **A probe never raises out of
`run`**: an exception becomes `unknown`, and the others still run. Four checks (Secure Boot, a read-only system, kernel
lockdown, signed modules) are `ships=False`: planned in `docs/SECURITY-PLAN.md` but not in the image. They still read
the real value, so on an OSYR they normally fail (or are `na`/`unknown`, such as Secure Boot without UEFI), and the
output names the section of the plan that covers them (`plan_label`).

### Reading without touching {#reading}

Every probe reads through one prefix, `OSYR_SEC_ROOT` (`P`), so tests and the benchmark can run on a made-up tree and
never on the real machine. Programs it must run (`systemctl`, the firewall read) go through one function, `command`: on
a real system it runs them, by full path, because the person's `PATH` is not trusted; with a prefix it answers only
from a file in the tree. The one passwordless rule the check uses is `nft list ruleset`.

Nothing personal is ever put in `found`: counts, numbers, fixed words and names of system files only. A finding about
people says how many, never which. An administrator is counted over every person; an ordinary person over their own
row only, so they learn nothing about anyone else.

### The score {#score}

`summarize` and `score` in `secstatus.py` compute, per category and for the whole computer, the **percent of the settings
read that hold**: passed of (passed + failed), rounded to the nearest whole number. `unknown` and `na` are not counted.
The text always says "this counts settings, it is not a guarantee". This wording was added because the assistant used to
read "89/100" as a grade of how safe the computer is.

The command succeeds whenever the checks ran. A low score is not an error. The one failure is `NO_SYSTEM`: neither
`/etc/passwd` nor `/proc/cmdline` exists, as when a wrong `OSYR_SEC_ROOT` would otherwise read as a computer where
everything is missing. When some checks are `unknown` and the caller is not root, the hint says that the person can run
`sudo osyr security status` in a terminal to include them, and that the assistant should not.

:::why
The check is built to be believed. It reads state, not intentions; it says "could not read" rather than guess; it
never changes what it measures; and its score is worded as a count. A security tool that reports 100 for nothing is
worse than none.
:::

## What this does not do {#limits}

- It does not repair anything. Each failing check has a `fix` sentence for a person to follow.
- It reads settings, not behaviour: it cannot tell that a program is compromised.
- It does not cover the assistant's own decisions ([[guards]]) or the encryption of a home beyond what the key helper
  reports ([[people-and-homes]]).
- Four planned protections are not in the image yet (above).
