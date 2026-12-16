---
id: when-you-press-power
title: What happens when you press the power button
summary: From the firmware to the login screen, step by step: GRUB, the kernel, systemd, the encrypted /home, the machine's state and the login on tty1.
order: 300
kind: journey
files:
  - board/osyr/grub.cfg
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty
pieces: [boot-and-slots, install-and-first-start, login-and-session, model-server]
commit: 1bdfbf54
---

This journey follows one start of the computer, from the power button to the login screen. There are two cases, and the
steps say which one they are about: **the USB stick**, and **an installed disk** (which may have an encrypted `/home`).
Each step names the program in bold. The pieces are explained in [[boot-and-slots]] and
[[install-and-first-start]]; the last step hands over to [[when-you-log-in]].

## Firmware and GRUB {#grub}

1. The **firmware** (BIOS or UEFI) looks for something to start. On a BIOS computer it reads the first sector of the disk,
   which holds the start of [[glossary#grub|GRUB]] (`boot.img`), and that loads GRUB's core from the gap just before partition 1. On a UEFI
   computer it starts `EFI/BOOT/BOOTX64.EFI` from the FAT partition. The image has both, so the same stick works on either
   ([[build-and-image#image]]).
2. **GRUB**, the boot loader, finds its own files with the text built into it. The stick's GRUB searches for
   `/boot/grub/grub.cfg` ({{file:board/osyr/grub-embed.cfg}}); the installed disk's GRUB searches for `/osyr/grub/grub.cfg`
   ({{file:board/osyr/grub-embed-disk.cfg}}), so the two never mix when both are plugged in.
3. On the **stick**, GRUB reads {{file:board/osyr/grub.cfg}}. The menu is hidden and the timeout is 0, so it starts the entry "OSYR"
   at once: the kernel `/boot/bzImage` of the first partition, with `root=PARTUUID=a105a105-02`.
4. On an **installed disk**, GRUB reads the `grub.cfg` that {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}
   wrote. It reads `slot` and `try` from `grubenv`. If `try` is set, it uses that slot **and clears `try` right away**, so a new
   system version is tried only once. It then loads `/boot/bzImage` from the chosen root (A or B) with
   `root=PARTUUID=<signature>-02` or `-03`, and `panic=10`. If that entry cannot load, GRUB goes on to the other root.

## The kernel {#kernel}

5. The **Linux kernel** starts. OSYR has no [[glossary#initramfs|initramfs]], so the drivers needed to find the disk (SATA, NVMe, USB, ext4) are
   built into the kernel itself ([[build-and-image#kernel]]). It waits for the device named by `root=` (`rootwait`), mounts it
   read-write, and starts **systemd** as the first program.

## systemd brings up the machine {#systemd}

6. **systemd** reads the unit files and the preset {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}}.
   Most of what follows starts in parallel; only the ordering written in the units is fixed.
7. **On an encrypted installed disk**, systemd's `cryptsetup` reads `/etc/crypttab`. It **asks for the start-up passphrase** on the
   console (or the [[glossary#recovery-key|recovery key]]), asks again if it is mistyped, and opens the [[glossary#luks|LUKS]] volume as `/dev/mapper/home`. Then `/home`
   is mounted (`nosuid,nodev`). Nothing else waits for a person here: this is the household's passphrase, not a login.
8. **osyr-zram** makes compressed swap in RAM, half of the memory up to 8 GiB, before the model service starts.
9. **osyr-growroot**, on the **stick** only: if the device is larger than the image, the second partition and its ext4 grow to
   fill it. It does nothing on an installed disk or when the stick is already full. Its safety checks are in
   [[boot-and-slots#growroot]].
10. **osyr-private-state**, on an **encrypted installed disk** only, runs as part of `sysinit.target`: after `/home` is open and
    before the journal, wifi, Bluetooth, cron and the model start. It binds the folders of `/home/.osyr-state` onto
    `/var/lib/iwd`, `/var/lib/bluetooth`, `/var/spool/cron`, `/var/log/journal` and the model's cache, first moving any copy left
    in clear. The unit's condition is `osyr-private-state --check`, which looks for `ENCRYPTED=yes` in `/etc/osyr/install.conf`
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}).
11. The ordinary services start: the firewall (before any network exists), the network and Bluetooth services, `osyr-version-sync`
    (the version label), the factory-password check (it leaves `/run/osyr/factory-password` if an account still has
    the password `osyr`), the sweep that locks the homes of people who are not logged in, and `cron`.
12. **osyr-llama** starts the local model server ([[model-server]]) with no network, listening only on a private socket. Other
    programs reach it through the guard, whose socket systemd also listens on from this point. The model loads in the background:
    the login does not wait for it.
13. On an installed disk, **osyr-boot-ok** starts (`osyr update image confirm`). On an ordinary start it sees that the
    running slot is already the good one and ends at once. On the trial start of a new version it **waits** for a person
    to log in, and marks the new slot as good only if the desktop and the model then work ([[updates]]). If this start is a trial of a new version and the system drops into emergency mode, that mode first runs
    `osyr update image fallback`, which restarts into the previous version ([[when-power-fails-during-update]]).

## The login on tty1 {#login}

14. `getty@tty1` starts **osyr-getty** instead of the usual `agetty` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}). It
    first decides how to log in. If there is **no `install.conf` and no `/home` in fstab** (the stick), it starts `agetty` with an
    automatic login of the person `osyr`, and the desktop follows at once ([[login-and-session]]). On an **installed disk**
    it never logs in by itself: it sweeps the homes, writes the list of people and starts **greetd** with the graphical login
    screen. If that fails in any way, it falls back to a text login on [[glossary#tty1|tty1]].
15. On a first start, the person's first login runs `osyr-firstboot` in the first window ([[install-and-first-start]]). The
    rest of the story, from your password to your desktop, is [[when-you-log-in]].

:::note
If the previous start was a **trial** of a new version and it did not work, the way back starts at step 4:
`try` was already cleared, so GRUB boots `slot`, the old good version. This is what protects the computer from a bad
update, and [[when-power-fails-during-update]] follows it step by step.
:::
