---
id: boot-and-slots
title: Boot, GRUB and the two system slots
short: Boot & A/B slots
summary: What runs between the power button and the login: GRUB choosing slot A or B, the kernel, systemd, and the services that prepare the disk and the machine's state.
order: 20
kind: piece
files:
  - board/osyr/grub.cfg
  - board/osyr/grub-embed.cfg
  - board/osyr/grub-embed-disk.cfg
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/growroot.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-growroot
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-growroot.service
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-private-state.service
  - board/osyr/rootfs-overlay/usr/bin/osyr-zram
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-zram.service
  - board/osyr/rootfs-overlay/etc/sysctl.d/90-osyr-zram.conf
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-version-sync.service
  - board/osyr/rootfs-overlay/etc/systemd/system/sysinit.target.d/
  - board/osyr/rootfs-overlay/etc/systemd/system/multi-user.target.d/
  - board/osyr/rootfs-overlay/etc/systemd/system/emergency.service.d/
  - board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset
commit: 9229c25e
---

## Why this piece exists {#why}

Between the power button and the login screen, a computer goes through several programs, each one starting the next:
the firmware, a **boot loader** ([[glossary#grub|GRUB]]), the Linux kernel, and **systemd**, the program that starts every service. OSYR
changes three things in this chain, and each one has its own code:

- **Two copies of the system.** An update must never leave the computer unable to start. So an installed disk holds two
  complete systems, **slot A** and **slot B**. One is "good" and the other receives the update. GRUB chooses which one
  to start, and a new version is tried **once** before it is trusted.
- **No initramfs.** Many Linux systems start a small first system (an *[[glossary#initramfs|initramfs]]*) that finds the disk and unlocks it.
  OSYR has none: the kernel itself mounts the root. So the root cannot be encrypted, and whatever has to be private
  (wifi keys, the journal) is moved to the encrypted `/home` after boot.
- **One image for every stick and disk.** The same files are used on the USB stick and on an installed disk. The stick
  grows to fill the device, and the disk has its own layout.

This chapter explains the code for those three things. Who fills a slot (the update) is in [[updates]]; how the
disk is made in the first place is in [[install-and-first-start]]; the whole path in order, as steps, is in
[[when-you-press-power]].

## The two disks: stick and installed {#layouts}

| | USB stick (and the OVA) | Installed disk |
| --- | --- | --- |
| Partition 1 | FAT boot partition: GRUB for UEFI, `boot/bzImage` (the kernel), `boot/grub/grub.cfg` | ESP, FAT32, 256 MB: `EFI/BOOT/BOOTX64.EFI`, `osyr/grub/grub.cfg`, `osyr/grub/grubenv` |
| Partition 2 | the system (ext4) | root **A** (ext4) |
| Partition 3 | none | root **B** (ext4) |
| Partition 4 | none | `/home`, encrypted with LUKS2 unless the person chose not to |
| Where the kernel is | on partition 1 | inside each root, as `/boot/bzImage` |
| Login | automatic, as the person `osyr` | always a password ([[login-and-session]]) |

The stick is built by [[build-and-image]]; the installed disk is made by `osyr-install`
([[install-and-first-start]]). Code that has to know which one it runs on looks for `/etc/osyr/install.conf`, a file
that only `osyr-install` writes.

## GRUB: three small files {#grub}

GRUB is built twice, and the two builds differ only in which file they look for to find their own disk:

- {{file:board/osyr/grub-embed.cfg}} is built into the GRUB of the stick. It searches for the file
  `/boot/grub/grub.cfg` and sets `prefix` to that folder.
- {{file:board/osyr/grub-embed-disk.cfg}} is built into the GRUB of the installed disk. It searches for
  `/osyr/grub/grub.cfg` instead.

The different names are on purpose: with a stick and an installed disk plugged in at the same time, each one starts
its own system and does not mix them up. The disk's GRUB is made by `post-build.sh` (see [[build-and-image#postbuild]]).
"Built into" means that the text is part of the GRUB program itself, so GRUB knows where to look before it can read
any disk.

On the stick, the menu is {{file:board/osyr/grub.cfg}}. `post-image.sh` replaces `@ROOT@` with `PARTUUID=a105a105-02`
(the disk's signature and partition 2). It has `timeout=0` and a hidden menu: the computer starts straight away. Its
comment says to hold Shift to see the menu. There are two entries: "OSYR" (`quiet loglevel=3`, with the console on both the
serial port and the screen), and "OSYR (recovery)", which starts `systemd.unit=rescue.target`, a minimal text mode.

## The slots: slots.py {#slots}

On the installed disk the menu is not a fixed file. It is **written by code**: the function
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}} in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py}} returns the text, and both `osyr-install` (first time)
and `osyr update image` (later) put it in `osyr/grub/grub.cfg` on the [[glossary#esp|ESP]]. It is given the disk's signature and the
two roots' UUIDs.

The state that GRUB keeps between starts is in a small file next to it, `grubenv` (1024 bytes, the GRUB "environment
block"). It has two variables:

| Variable | Meaning |
| --- | --- |
| `slot=a` or `b` | the **good** root: the one that always boots |
| `try=a` or `b` | start this **other** root **once**: the freshly updated one. Empty most of the time. |

What the generated `grub.cfg` does at each start, in order:

1. It sets `default="0"` and `fallback="1"`, a hidden menu with `timeout="0"`.
2. `load_env` reads `slot` and `try` from `grubenv`. It starts with the good slot.
3. If `try` is not empty, it starts that slot instead **and clears `try` straight away** (`save_env`), before the kernel
   is even loaded. So the new version is tried exactly once.
4. It sets the variables for the chosen root: `PARTUUID=<signature>-02` for A or `-03` for B, and the other one as
   "previous".
5. Menu entry 0, "OSYR", finds the chosen root by its filesystem UUID, loads that root's `/boot/bzImage` and starts
   it with `root=PARTUUID=...`, `rootwait rw`, `panic=10`, `quiet loglevel=3`. If entry 0 cannot even load, GRUB goes to the
   `fallback` entry 1, "OSYR (previous version)", which is the other root. Entry 2 is "OSYR (recovery)".

`panic=10` makes the kernel restart ten seconds after a crash, so a new version that panics does not hang the
computer: the next start, with `try` already cleared, goes back to the good slot.

How a new version becomes good is the update's job. The comment at the top of `slots.py` says it in one place:
`osyr-boot-ok` turns `try` into `slot` once the person has logged in and the desktop has started; if anything fails
before (kernel does not load, panic, emergency mode, no desktop after the login, a restart), the next start goes back to
`slot`. That is explained in [[updates]] and [[when-power-fails-during-update]]. There is one last safety net in this
chapter's files: {{file:board/osyr/rootfs-overlay/etc/systemd/system/emergency.service.d/osyr-fallback.conf}} runs
`osyr update image fallback` in front of systemd's emergency mode. If this was a trial boot, it says so, waits ten
seconds and restarts into the previous version.

The other functions of `slots.py` are the small tools the update uses:

| Function | What it does |
| --- | --- |
| `grubenv(slot, try_)` and `read_grubenv` | make and read the 1024-byte block (a header line, the two variables, then `#` padding) |
| `write_grubenv` | writes **in place**, over the same blocks of the file, because GRUB's own `save_env` writes over the file's blocks (the docstring: "same blocks") |
| `running()` | tells which slot is running now: reads `root=PARTUUID=<signature>-02` or `-03` from `/proc/cmdline`. It raises `SlotError` on the stick, or if the disk is not the one that was installed (`DISK_ID` in `install.conf`) |
| `part(sig, n)` | the device of partition *n* of that disk, by PARTUUID. If udev's links are missing (emergency mode), it reads the disk signature, 4 bytes at offset 440 of each disk |
| `other(slot)` | the other letter |

:::why
`grubenv` is one small file of fixed size, 1024 bytes, that GRUB reads and that GRUB itself rewrites (`save_env`, to clear
`try`). A slot change is therefore just two variables, and a half-written update cannot make a half-written system
the good one: `slot=` is changed only after a real login (`osyr-boot-ok`) or by an explicit `keep` or rollback, never
by the copying of files.
:::

## growroot: the stick takes the whole device {#growroot}

`osyr.img` is small: a 64 MB boot partition and a root of 7 GB. A stick of 32 or 64 GB would waste the rest, and the
person's home folder and the box ([[the-box]]) live inside that root. So at every start
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-growroot.service}} runs
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-growroot}}, which calls `main()` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/growroot.py}}. The unit runs after the root is mounted read-write
and before user sessions start, and `multi-user.target.d/10-osyr-growroot.conf` makes the target want it.

The code is built to be safe, because it rewrites the partition table of the disk it runs from. Everything is in
`plan()`, a function that decides from what is there and does no input or output. It does **nothing** unless all
of this is true:

- the root is partition 2 of a disk with an MBR table whose id is the image's own, `0xa105a105` (`USB_DISK_ID`; the
  installer gives every disk a random one), with exactly two partitions: the ESP (type `ef`) first and the root (type
  `83`) last;
- there is no `/etc/osyr/install.conf`, so it is not an installed disk;
- the device has at least 64 MiB more than the partition (`MIN_GAIN`): it never shrinks anything;
- the device is honest about its size. Some fake USB sticks say 64 GB, hold 8 GB, and wrap what they cannot store back
  to the start. `repeats()` reads 4 KiB at 8, 16, 32 GiB... and compares each with the first 4 KiB of the disk. If one is the
  same, or a read fails, the stick is **not grown**, because growing into the wrapped space would write over its start.

When all is well the plan has up to three steps, in this order: `write_table` (the partition keeps its start, only its end
moves, with `sfdisk`), `tell_kernel` (the kernel is told the new size of a mounted partition with the `BLKPG` call) and
`resize2fs` (ext4 grows while mounted). Each step looks at what is really there, not at a flag, so a start that
was cut short is finished by the next one. One line goes to the journal saying what it found and did. On failure the
unit ends with an error.

## The private state: privstate.py {#privstate}

Only `/home` is encrypted on an installed disk; the root is a plain copy of the public image. But the system writes
some personal things under `/var`: the wifi passwords (`iwd`), Bluetooth pairing keys, crontabs, the journal, and the
local model's saved prompt, which holds the person's memory notes. Left in place they would sit in clear on the root.

The design: each of those folders lives in a **store**, `STORE = /home/.osyr-state`, a folder of root's (mode 0700) on the
encrypted volume. At every start the service **bind-mounts** each one onto its usual place (a *[[glossary#bind-mount|bind mount]]* makes the
same folder appear at a second path). The programs do not notice. `PLACES` lists them:

| Place | Name in the store |
| --- | --- |
| `/var/lib/iwd` | `iwd` |
| `/var/lib/bluetooth` | `bluetooth` |
| `/var/spool/cron` | `cron` |
| `/var/log/journal` | `journal` |
| `/var/cache/private/osyr-llama` | `llama-cache` |

The store also has a `homekeys` folder, root's 0700, for the per-person keys ([[people-and-homes]]).

The unit {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-private-state.service}} starts the program
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}, which calls `main()` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}. Its order matters, and it is written in the unit:
**after** `/home` is open, **before** the journal moves from `/run` to `/var/log/journal`, and before `iwd`,
`bluetooth`, `crond` and `osyr-llama`. At shutdown it stops after those and unbinds, so `/home` can be closed.
`RefuseManualStop=yes` is set because stopping it by hand would remove the wifi keys and the journal from under running
services. It is wanted by `sysinit.target` through a drop-in file (see the section "Drop-ins and the preset" below).

Nothing happens on the stick or on an unencrypted installation: the unit's `ExecCondition` runs
`osyr-private-state --check`, which succeeds only if `install.conf` says `ENCRYPTED=yes` (`encrypted()`).

What `setup()` does for each place:

1. If `/home` is not mounted, or the store is not a real folder of root with no access for others, it does nothing and
   says so. `store_problem()` also repairs the mode.
2. If the place is already a mount from the same device, it is left (already done). If something else is mounted there,
   it is left alone and counted as failed.
3. If the place on the root still holds files in clear (the first start of an installation made before this feature,
   or after going back to an older system), `place_one()` copies them **into** the store first: into a new folder,
   written to disk (`os.sync()`), renamed into place, and only then is the clear copy emptied. If it stops half way, the
   next start does the rest.
4. If the store already has the folder but the root also holds files, what the store lacks is added and nothing in
   the store is replaced. If any file differs, the whole clear copy is also kept beside the store's folder, as
   `<name>.from-clear-<date>-<time>`. Then the clear copy is removed from the root.
5. It bind-mounts, then remounts with `nosuid,nodev,noexec` (`BIND_OPTIONS`). If journald already writes to
   `/var/log/journal` (the service started late), it first asks journald to let go of that folder
   (`journalctl --relinquish-var`) and to flush again afterwards.

When something was moved, `mark_other_slot()` writes the letter of the other slot to
`/var/lib/osyr/private-state-other-slot`, so `osyr security status` can say that the other slot may still hold clear
copies ([[security-hardening]]). Failures are said in the journal, counted, and never stop the start.

The installer uses `fill()` to make the store from the USB's system before the first start, so nothing sensitive ever
touches the clear disk ([[install-and-first-start]]). Places that no service has made yet are created first, and the journal's folder and the model's saved prompts arrive empty ([[install-and-first-start#steps]]).

## zram: compressed memory {#zram}

The model takes most of the memory of an 8 GB computer, and there is no swap partition. Without help, when memory fills the
system freezes or the kernel kills something. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-zram}} (`start`/`stop`,
called by {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-zram.service}}) makes **zram**: swap space that lives
in RAM and is compressed (about 2 to 1), so little-used memory is squeezed instead of lost. The script loads the `zram` module,
sets the size to **half of the memory, at most 8 GiB**, runs `mkswap` and `swapon -p 100`. It does nothing if
`/etc/osyr/zram.disable` exists.
{{file:board/osyr/rootfs-overlay/etc/sysctl.d/90-osyr-zram.conf}} sets `vm.swappiness = 150` and `vm.page-cluster = 0`:
use it early, one page at a time, because compressing in RAM is cheaper than reading a disk. The unit is ordered before
`swap.target` and `osyr-llama.service`. A comment in it records a real mistake: giving it `After=local-fs.target`
once made a loop in the start order, and systemd dropped the `/tmp` mount.

## The version label {#version-sync}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-version-sync.service}} runs `osyr version --sync` at every start.
A system can be updated by code alone ([[updates]]), and then the version written in `/etc/osyr/build-info` and
`os-release` must follow the code that is really there. The `-` before the command means a failure is only a warning
in the journal and never fails the boot.

## Drop-ins and the preset {#dropins}

Two systemd mechanisms matter for how services start.

**Drop-ins.** A code update delivers *files*, but not the links that `systemctl enable` creates. So a service that has
to start on an already-installed system is wanted through a small file in a `*.target.d/` folder, which is a plain file:

| File | Effect |
| --- | --- |
| `sysinit.target.d/10-osyr-private-state.conf` | `Wants=osyr-private-state.service` |
| `multi-user.target.d/10-osyr-growroot.conf` | `Wants=osyr-growroot.service` |
| `multi-user.target.d/10-osyr-factory-check.conf` | `Wants` the factory-password check ([[install-and-first-start]]) |
| `multi-user.target.d/10-osyr-bt-note.conf` | `Wants=osyr-bt-note.service`, the record of the Bluetooth adapter at every boot ([[everyday-tools#net-bt]]) |
| `emergency.service.d/osyr-fallback.conf` | the fallback described under "The slots" |

**The preset.** {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}} tells systemd which services
are on by default. It disables `sshd` (the USB's person has a well-known password), [[glossary#pipewire|PipeWire]]'s system services (they
run per person instead), and CUPS' own service (it starts from its socket when a program asks). It enables the
firewall, the power profile and the processor's power limit ([[diagnostics#power-limit]]), the version sync, the daily update check, `osyr-boot-ok`, `osyr-boot-rearm` ([[updates#trial]]), the factory-password check,
[[glossary#zram|zram]], the watch for disk errors (`osyr-diskwatch`), the wifi finder (`osyr-wififind`, [[everyday-tools#wififind]]), the model guard and the two proxy sockets that start the vision and [[glossary#embedding|embedding]] servers when used
([[model-server]]), the homekey sweep timer and the accounts merge ([[people-and-homes]]), the other browser's daily check ([[the-box#other-browser]]), Avahi and the CUPS socket.

## What is not done {#limits}

- The root is **not encrypted**. It is a copy of a public image; it holds nothing personal, because the personal state is
  moved to `/home`. The way to encrypt it too needs an initramfs and is a plan, not code.
- The kernel and GRUB are not verified at start: nothing checks that they are the ones that were installed.
- `grubenv` is a plain file on the ESP, readable by root, and anyone with root can change which slot starts.
