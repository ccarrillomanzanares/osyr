---
id: when-power-fails-during-update
title: What happens when the power goes during an update
summary: Why a cut at any moment of an update leaves a computer that starts: what was written where, and what the next start does.
order: 350
kind: journey
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-rearm.service
pieces: [updates, boot-and-slots, people-and-homes]
commit: acf38471
---

A laptop's battery can run out, or someone can pull the plug, at any second of an image update. This journey walks
through the update of [[when-an-update-arrives]] in the same order, and at each stage says what is on the disk and
what the next start does. The names in bold are the programs that act. The pieces are explained in [[updates]].

## Three rules that make it safe {#rules}

- **The running system is never written.** An update only writes the *other* slot (A or B, [[boot-and-slots]]).
- **One small file decides the next start.** [[glossary#grub|GRUB]] reads `/osyr/grub/grubenv` on the boot partition
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grubenv}}): `slot` (the good system) and `try` (boot this
  other one once). The update changes it **last**, and the new system changes `slot` only after it has proved it works.
  Until then the default is the old system.
- **Things that have to survive are written ahead and replaced whole.** Notes, records and account files are written
  to a temporary file and renamed (`os.replace`), or appended and synced (`fsync`), so a cut leaves the old one or the
  new one, not half. The one exception is `grubenv`, written in place on purpose: GRUB itself writes over the file's own blocks.

## Stage by stage {#stages}

1. **The question.** `image_check` and the question change nothing in the system: they write a signature file in
   `/run` (empty after a restart) and fetch the code repository into its clone, `/var/lib/osyr/src`, to compare
   versions. *Cut here:* nothing happened.
2. **Merging account changes into the running system.** If this system is marked stale, or the other system wrote down
   changes never carried here, **image_accounts** merges the other slot's accounts into this system (`merge_accounts`
   in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#merge_accounts}}). It writes `/etc/subuid` and
   `/etc/subgid`, then `/etc/shadow`, `/etc/gshadow`, `/etc/group` and `/etc/passwd` **last** (`ACCOUNT_FILES`), each
   to a new temporary file that is flushed to the disk (`fsync`), renamed over the old one, and its folder flushed
   (`_write_table`). The [[glossary#stale-mark|stale mark]] (`/var/lib/osyr/accounts-stale`) and the notes are removed only after the merge.
   *Cut here:* each file is the old one or the new one, whole. Until `passwd` is replaced, nobody new can log in and
   nobody is missing, so the system is as it was for the login; the files written before the cut hold at most lines
   nobody can use yet (a password, a group or a range for a name `passwd` does not have). The mark and notes are still
   there, so at the next start **osyr-accounts-merge.service** runs the merge again before any login
   ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}); it still sees the old `passwd`,
   so it decides the same and finishes the job. A merge cut by an older version, which wrote `passwd` first, can have
   left a person in `passwd` without a `shadow` line; the repeated merge finds such a person (same uid and group on
   both sides, no `shadow` line here) and gives them their password, own group and memberships, as for a person just
   added ([[updates#accounts-merge]]). This repair is tested in `tests/image_cases.py`, not on a real power cut.
3. **Clearing the trial record.** `clear_trial` removes `/home/.osyr-image-trial` under the lock. It happens *before* the
   other slot is touched, so `keep` can never arm a half-written slot. *Cut here:* no effect on how the computer starts.
4. **Writing the other slot.** `mkfs.ext4`, then the files copied and downloaded (`fill_tree`), or the whole image
   written (`write_root`), then `migrate`, `sync_code` and `enable_units`. File by file, the new file system is synced (`sync`) and read back (`verify_tree`) before the
   next stage; the whole image is hashed as it is written and `fsync`ed. This takes minutes and is the most likely time for a cut. (The local model's saved prompt is copied into the new system under a temporary name and renamed, so a cut leaves at most a stray temporary file in the slot that is rewritten anyway.) The file `/run/osyr/no-idle` keeps the computer from suspending meanwhile.
   *Cut here:* the other slot is a half-written file system, but `grubenv` has not been touched: `slot` is the running
   system and `try` is empty, so the next start is the same system as before. Two things are lost: the previous version
   in that slot (until the update is run again, `rollback` cannot go back to it) and the minutes spent. Downloads
   are not lost: the whole image resumes where it stopped (`download`, with `curl -C -`), and the changed files already
   downloaded to `/home/.osyr-update-objects` are kept if their size is right (`fetch_objects`). Running the update again
   rewrites the slot from the start.
5. **Writing GRUB's files.** `set_boot` writes `grub.cfg` to a temporary name and renames it, then writes `grubenv`
   in place (the same 1,024 bytes, `write_grubenv`, with `fsync`) and runs `sync`. *Cut before the `grubenv` write:* as in
   stage 4. *Cut after it:* `slot` is the old system and `try` is the new one, which is exactly the finished state; the
   trial record is missing, but the new system's confirm makes its own (stage 9). *Cut in the middle of that one
   write:* the `slot=` and `try=` lines are in the file's first 40 bytes, inside its first disk sector; what a disk keeps
   of a sector cut while being written is up to the disk, and OSYR's code does not check it. `grub.cfg` sets `slot=a`
   and an empty `try` before `load_env`, so if GRUB cannot read the file at all those values stay (GRUB's behaviour,
   not tested on OSYR): system A starts, which may be the old system or the new one.
6. **The trial record.** `write_trial` writes `/home/.osyr-image-trial` (temporary file, rename) with state `pending`.
   *Cut here:* the same as stage 5.
7. **Waiting for the restart.** Nothing changes on the disk. *Cut here:* the next start is the trial start, which is
   what the restart would have been.
8. **The new system's first start.** **GRUB** clears `try` and saves it (`save_env`) *before* it loads the kernel. So
   whatever goes wrong from this point, the next start is `slot`, the old system. The kernel line has `panic=10`, so a
   kernel panic restarts after 10 seconds. If GRUB cannot load the new kernel, `fallback="1"` in `grub.cfg` makes it
   try entry 1, the previous system. If the new system reaches emergency mode, `osyr update image fallback` reboots
   after 10 seconds. *Power cut here:* the old system starts. Its **osyr-boot-ok.service** (`image_confirm`) sees the
   trial record, marks it `unkept` with the reason "the new version did not start", and logs it. At the desktop start
   **osyr update image notice** shows it once. The notice cannot tell a power cut from a bad version; the person can
   try again with `osyr update image keep`.
9. **The trial: waiting for the login and the desktop.** `image_confirm` writes the record `waiting`.
   *Power cut before the login, or before the desktop has been up for 45 seconds:* the next start is the old system
   (`grubenv` still says `slot=<old>`), and its confirm marks the record `unkept` with "the computer was restarted before
   the new version could be checked" (`LATE`; after several starts, "restarted N times"). *An orderly shutdown here* is different:
   **osyr-boot-rearm.service** runs `osyr update image rearm` while the system stops and arms `try` again (at most 3 starts in all),
   unless the check was already failing, so the next start is the new version again ([[updates#trial]]). A power cut never runs it.
10. **Keeping it.** When the new system is healthy, confirm writes `slot=<new>` into `grubenv` (in place, with `fsync`),
    then `SLOT=` in `/etc/osyr/install.conf`, then removes the record. *Cut after the `grubenv` write:* the new system
    is the good one. If the record is left behind, `settled_trial` sees that `grubenv` already starts this system and
    arms nothing, removes the record, and logs `trial-record-cleared`; without that rule a leftover record would refuse
    every later update (`UPDATE_IMAGE_TRIAL`). `migrate` had already written the right `SLOT=` into the new system's
    `install.conf`, so a cut before that line loses nothing.

## When the cut is in an account change {#accounts}

`osyr people add`, `remove`, `admin` and a password change touch the account files of the running slot, and the other
slot must learn it ([[people-and-homes#both-slots]]). The code makes that safe by writing ahead:

1. **accounts_changing** (`people.py`) writes a note to `/home/.osyr-accounts/pending` (`pending_add`: appended, `fsync`),
   *before* it runs `useradd`, `userdel`, `gpasswd` or `chpasswd`. The note names the slot that made the change and, for
   a removal, the person's name and uid.
2. After the change it carries it: it mounts the other slot, drops a removed person from its account files and writes
   the stale mark there (`accounts_carry`, `mark_stale`). The note moves to `pending.taking` first and is deleted only
   when the carry is finished (`pending_take`, `pending_done`).
3. *Cut anywhere in between:* the note is still on `/home`, which both slots see. At the next start
   **osyr-accounts-merge.service** (it runs only if the stale mark or a note exists) runs `image_accounts` before any
   login. Notes written by the **other** system mean this one is the older: the other slot's accounts are merged into
   it and the people removed there are taken out. Notes written by this system are carried to the other slot.
4. A note for a change that then did not happen is harmless: the other slot merges this one's accounts, unchanged. A
   removal whose `userdel` failed is turned into a plain "stale" note (`pending_withdraw`) so nobody who is still here is
   dropped.
5. If the note cannot be written (`/home` not mounted, read-only, full), a change that takes something away
   (`people remove`, administrator off) is refused before anything changes; other changes go on and are carried from
   memory.

A *code* update (`osyr update code apply`) is simpler: it saves the old files, writes each new file to a temporary name
and renames it, and writes the new commit last (`write_current`: a temporary file flushed to the disk and renamed, so
the commit file is never empty). After a cut the same command, run again, finishes the files that are
still old.

:::why
A cut can only leave one of three disks: one where nothing changed, one where only the *unused* slot is damaged, or
one where the new system is armed for a single try. In each, `grubenv` still names the old system as the one to come
back to. The price is honest: a cut during stage 4 costs the old slot's copy of the previous version, not the computer.
:::
