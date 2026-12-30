---
id: when-an-update-arrives
title: What happens when an update arrives
summary: The daily check, the notice, the signature and the copy into the other slot, the trial start and keeping the new version or going back.
order: 340
kind: journey
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-rearm.service
pieces: [updates, boot-and-slots, people-and-homes]
commit: 981e7eb9
---

This journey follows a new **system image** (not just new code) on an OSYR installed on a disk, from the day the
project publishes it until the computer has kept it. The names in bold are the programs that act at each step. The
pieces are explained in [[updates]]; what happens if the power goes in the middle is in
[[when-power-fails-during-update]].

## The computer finds out {#finds-out}

1. **systemd** starts {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} 15 minutes after
   boot and then once a day. If the computer was off at that time, the check runs when it is switched on.
2. The timer starts `osyr-update-check.service`, which runs `osyr update code notify` as root: `code_notify` in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_notify}}. It stops at once if `AUTO_CHECK` in
   `/etc/osyr/update.conf` is not `yes`.
3. On an installed disk it calls `image_check` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_check}}).
   It downloads `osyr.img.xz.manifest` and its `.sig` from `IMAGE_URL`, checks the signature against the keys in
   `/etc/osyr/update-signers` (`verify`), refuses a manifest past its `EXPIRES` date, and asks git whether the commit
   it names is newer than the installed one (`is_newer`). Without a network it says so and tries again tomorrow.
4. If there is a newer version, **notify_once** tells an administrator once per version: a desktop notice
   "New OSYR version available ... type /update in the OSYR chat". If an administrator is on screen they see it now;
   otherwise it waits for the next administrator who logs in. Nothing has been installed.

## The person says yes {#apply}

5. In the chat, an administrator types `/update`. This runs `osyr update apply` (`update_apply`), which checks again
   and calls **image_apply**. The command first refuses a version that cannot open encrypted homes
   (`UPDATE_IMAGE_NO_HOMES`) and, from the trial record, a previous update still on trial (`UPDATE_IMAGE_TRIAL`). It
   says how much will be downloaded and asks "Update now?". Nothing has been changed yet.
6. After the yes, `image_apply` takes the slot lock and, in `_apply_to_slot`, reads `grubenv`: a keep or rollback
   still waiting for a restart is refused here (`UPDATE_IMAGE_RESTART_FIRST`). Then it merges into this system any
   account changes the other slot made that this one has not seen (`image_accounts`), and removes the old trial
   record. From here on, the other slot is being rewritten.
7. It builds the new system in the other slot. Normally **file by file** (`files_update`): a fresh file system, every
   file copied from the running system when its hash matches the signed list, only the changed files downloaded, and
   then everything read back and checked against the list. If that fails it downloads and writes the whole image
   instead.
8. It moves this computer's state into the new system (`migrate`): language, time zone, wifi and Bluetooth, the
   accounts (people, passwords, administrators), the person's changed settings in `/etc/osyr` and, on a computer with one person, the local model's newest saved prompt (`carry_llama_slot`: the whole prompt and its head, the head also when it is the only one), so the first answer after the update does not wait to read it. `sync_code` then brings the new system's code up to the
   latest signed release.
9. Last, `set_boot` writes [[glossary#grub|GRUB]]'s files: `slot=` stays the **old** system, `try=` names the **new** one. `write_trial`
   records "new system on trial" in `/home/.osyr-image-trial`. The command ends with "Restart the computer to start
   it."

## The trial start {#trial}

10. The person restarts. **GRUB** reads `grubenv` ([[boot-and-slots]]): `try` is set, so it boots the new system
    **once** and clears `try` before it does.
11. If this system's accounts are marked stale, or notes of account changes wait, **osyr-accounts-merge.service**
    merges them before anyone can log in ([[people-and-homes#both-slots]]).
12. **osyr-boot-ok.service** ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}}) runs
    `osyr update image confirm`, `image_confirm`. It sees that the running slot is not the one `grubenv` calls good, so
    this is a trial: it writes the record as `waiting` and starts watching.
13. The person logs in ([[when-you-log-in]]). Confirm notes the time of the login and checks every few seconds that
    [[glossary#sway|sway]] answers and the model has not failed.

## Kept, or back {#kept}

14. When both have held for 45 seconds (confirm gives up if they have not come up within 5 minutes of the login), it writes `slot=` as this system into
    `grubenv`, updates `SLOT=` in `/etc/osyr/install.conf` and removes the trial record. From now on this is the good
    system, and the old one in the other slot is the previous version `osyr update image rollback` goes back to.
    When the check is over, the unit also starts {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-old-firefox.service}}. Only if the running version is the kept one, it deletes the copy of
    Mozilla's Firefox that versions up to v0.76.0 downloaded into `/home/.osyr/firefox`, which the previous slot needed.
15. If the desktop or the model does not come up in time, confirm writes `unkept` with the reason, shows a critical
    notice to the administrator and does **not** change `grubenv`. The next restart goes back to the old system.
16. If the new system never reaches confirm at all (the kernel does not load, a panic, emergency mode, the computer
    restarted before the login), the next start is the old system anyway, because `grubenv` never changed. Emergency mode
    on a trial start reboots by itself after 10 seconds (`osyr update image fallback`). The old system's own confirm then marks the trial
    `unkept`, and at the desktop start `osyr update image notice` says "The new OSYR version was not kept", with how to
    try again (`osyr update image keep`).

:::note
A person who shuts the computer down in an orderly way while the new version is being checked does not lose the trial.
As the system stops, **osyr-boot-rearm.service** runs `osyr update image rearm`, which arms `try` again if nothing had
failed so far and fewer than three starts have been used; the next start is the new version again. A power cut or a
crash does not run it, so those still end as step 16 says. See [[updates#trial]]. While the check runs, a desktop notice says so,
and another says when the version is kept.
:::

:::why
Everything before step 9 can fail without hurting: the running system is never written to. Everything after it
is decided by one small file that GRUB reads, and the default of that file is the old system. A new version is
kept only when the person has really been able to use it.
:::
