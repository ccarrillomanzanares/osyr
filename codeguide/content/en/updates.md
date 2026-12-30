---
id: updates
title: Updates: signed code and new system images
short: Updates
summary: How a new version reaches a computer: signed git tags for the code, a signed manifest for the image, the file-by-file copy into the other slot, the trial start and the way back.
order: 170
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/live.py
  - scripts/publish.sh
  - scripts/publish-prune.sh
  - scripts/release.sh
  - scripts/sign-release.sh
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/release.py
  - scripts/image-manifest.py
  - scripts/image-files.py
  - scripts/renew-manifest.sh
  - scripts/render-web.py
  - scripts/make-og.py
  - board/osyr/rootfs-overlay/etc/osyr/update.conf
  - board/osyr/rootfs-overlay/etc/osyr/update-signers
  - board/osyr/rootfs-overlay/etc/osyr/update-revoked
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-rearm.service
commands: [update, release]
commit: 981e7eb9
---

## Why this piece exists {#why}

OSYR has no package manager ([[the-box]]). A computer gets a new version in one of two ways, both run by `osyr update`:

- **Code**: the scripts, settings and Python files of the image's overlay folder (`board/osyr/rootfs-overlay`). They
  are fetched from the project's git repository and copied over the running system, usually without a restart. This
  is `osyr update code`.
- **Image**: a whole new system, written into the *other* system slot (A or B, see [[boot-and-slots]]) while the
  current one keeps running. The computer starts it once, on trial, and keeps it only if it works. This is
  `osyr update image`. It exists only on an OSYR installed on a disk; the USB stick has one slot.

Three problems shape the code:

1. **Trust.** A computer must never install something the project did not make. Every version is signed with a key that
   is not on the build server, and the computer checks the signature against keys it already has.
2. **A bad version must not leave the computer dead.** The old system stays untouched until the new one has proved
   it works, and the way back is automatic.
3. **People and passwords.** Since v0.60 several people share a computer, and each slot keeps its own copy of the
   account files. An update must not lose a person added, or a password changed, on the other slot.

The two journeys follow one update in time: [[when-an-update-arrives]] and [[when-power-fails-during-update]].

## The commands {#commands}

They are registered by `register` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#register}} (the
image ones by `register` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#register}}). Almost all need
root; in the assistant's chat the person types `/update`.

| Command | What it does |
| --- | --- |
| `osyr update apply` | the one to remember: on an installed disk, a whole new version if there is one (`image_apply`), otherwise the code (`code_apply`); see `update_apply` |
| `osyr update undo` | undoes the last update: a code update if there is a backup of one, otherwise the image one (`update_undo`) |
| `osyr update code check\|apply\|rollback\|notify` | the code update, by steps |
| `osyr update image check\|apply\|rollback\|status\|keep` | the image update, by steps; `keep` keeps a new version that was not kept at its first start |
| `osyr update image confirm\|rearm\|notice\|fallback\|accounts` | not for people: run by systemd units and the desktop (below) |
| `osyr update browser status\|notice` | the browser's version and whether it is old; the browser itself comes with the image: [[the-box#other-browser]] |

`apply` and `rollback` ask first: "y/N" in a terminal. Called with `--json` (as the assistant does) they answer
`CONFIRM_REQUIRED` with a short token, and the command is run again with `--confirm TOKEN`. The token is a hash of what
will happen, so it cannot confirm something else (`token_for` in both files).

Every `update` command is wrapped by `logged` in `update.py`: failures, crashes, refusals that only mean "not now" and
each successful `apply` go as one JSON line to `/home/.osyr-update.log` and to the journal (`log_event`). `/home` is
shared by both slots, so the log survives going back; `osyr-diag` sends its last lines ([[diagnostics]]).

## Who is trusted: keys and signatures {#trust}

Three small files in `/etc/osyr/` decide who may sign and where versions come from:

- {{file:board/osyr/rootfs-overlay/etc/osyr/update-signers}}: the public keys that may sign, in the "allowed signers"
  format of `ssh-keygen`, each with its `namespaces`: `git` for signed tags, `osyr-image` for image manifests.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update-revoked}}: keys withdrawn; nothing they signed is accepted. The key
  that signed up to v0.40.0 is listed here.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update.conf}}: where versions come from (`REPO`, `BRANCH`, `IMAGE_URL`),
  the channel (`release`, the default, or `main`, unsigned and for development only) and `AUTO_CHECK`. `FILE_UPDATE=no`
  may be added to turn off the file-by-file update.

An address in `update.conf` must start with `https://` unless the system is a test system (`https_only`; a test system
has the file `/etc/osyr/testing`, which no release ships).

:::note
These three files are **never carried over from the old system** in an image update (`NOT_KEPT` in `image.py`):
otherwise a person's changed copy would keep a withdrawn key trusted for ever. Only the yes/no choices `AUTO_CHECK` and
`FILE_UPDATE` of `update.conf` stay (`CONF_KEPT`, `update_conf`). A code update treats the first two files the same way
(`TRUST` in `update.py`).
:::

### Signed tags: the code {#code-trust}

`osyr update code` fetches the repository into `/var/lib/osyr/src` with git and calls
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#verified_tag}}. It takes the highest `v*` tag that has a
valid signature from a key in `update-signers` (`git verify-tag`, with the revoked list) and carries its own name
*inside* the signed text (`tag_inside`; a signed tag served under another name is skipped). That tag must not be
signed before the release applied last, nor dated more than one day (`CLOCK_MARGIN`) ahead of the computer's clock;
otherwise the update is refused.

The name and date of the release applied last are kept in `/var/lib/osyr/release` (`record_release`). It is a floor:
an old signed version offered again is refused (`NoRelease`); a floor later than the clock is explained by
`floor_problem`.

### The signed manifest: the image {#image-trust}

An image is described by a small text file, `osyr.img.xz.manifest`, with its signature (`.manifest.sig`). `latest`
downloads both and {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#verify}} checks the signature with
`ssh-keygen -Y verify` in the namespace `osyr-image`. The manifest holds the version, the commit and the sha256 of the
compressed image, of the root partition inside it and (for the file-by-file update) of the list of files. A root is
never kept unless what was written matches the signed hash.

The manifest also has an `EXPIRES` date, 90 days after it was made (`--days` in `image-manifest.py`). A computer refuses
an expired manifest (`expired`): without a date, a server could show the same old signed version for ever. The clock
is not trusted alone: `today` takes the latest of the clock, the build date of the running image and the date of the
release applied last.

The version never goes back: `is_newer` asks git whether the new commit descends from the installed one. Images built
before the repository's history was restarted on 12 Nov 2026 are compared by date instead.

## Code updates: three-way merge {#code}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_apply}} copies the overlay files that changed. The
person may have edited some, so for each file `plan` compares **base** (the installed commit), **new** (the release)
and **current** (the file on disk):

| Situation | Result |
| --- | --- |
| only the release changed it | the new file is installed |
| only the person changed it | it is kept |
| both changed it | the person's file is kept, the new one is left beside it as `<file>.osyr-new`; but for `update-signers` and `update-revoked` the new one wins |
| the release removed it | removed if untouched, kept if the person changed it |

Before touching anything, the old files are copied to `/var/lib/osyr/updates/<date>/` with a `manifest.json`;
`code_rollback` puts them back as they were (owner, mode, links). Files are written to a temporary name and moved into
place (`write_file`), so a script is never half written. The commit the code is at, `/var/lib/osyr/code-commit`
(`CURRENT`), is replaced the same way by `write_current`, flushed to the disk with its folder, so a power cut leaves
the old commit or the new one, never an empty file. Nothing under `home/` is read or written: root never works in
a person's folder (`USER_AREA`). Changes that need a new image (kernel, `package/`, the [[glossary#defconfig|defconfig]]) are only listed
(`IMAGE_PATHS`; the release's signing script is one of them).

Then `go_live` asks {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/live.py#plan}} what must happen so that no
restart is needed:

- most commands, libraries and settings are read at each use: nothing to do;
- some services are restarted (`SERVICE_FILES`: the model, the firewall, the power services...);
- parts of the session ([[glossary#sway|sway]], the bar, the idle lock, notifications, the chat) are written to `/run/osyr/session-reload`,
  and the chat relaunches them when it returns from `/update` (`SESSION_FILES`);
- anything read at boot (`REBOOT_PREFIXES`) **and any file it does not know** asks for a restart, the safe default.

## Image updates: the other slot {#image}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_apply}} is long because each step is a place where
the power can go ([[when-power-fails-during-update]]). In short:

1. `image_check`: download and verify the manifest, compare versions, say how much would be downloaded.
2. On a machine with encrypted homes, refuse a version below 0.60, which cannot open them (`homekey_gap`). After the
   slot is written, the same check looks inside it for `osyr-homekey`, the [[glossary#pam|PAM]] module and the kernel's [[glossary#fscrypt|fscrypt]] options.
3. Refuse when a trial is not finished (`boot_pending`, see [[updates#refusals]]).
4. Ask the person. Then take the slot lock and, in `_apply_to_slot`, merge the other slot's account changes into this
   system ([[updates#accounts-merge]]) and **clear the trial record**.
5. Build the new system in the other slot, file by file or from the whole image (below).
6. Move the system's state into it (`migrate`), bring its code up to the latest signed release (`sync_code`), enable
   the A/B services (`enable_units`).
7. Last, `set_boot` writes [[glossary#grub|GRUB]]'s files and `write_trial` records that the new system is on trial.

While it runs, the file `/run/osyr/no-idle` exists, so the computer does not suspend.

### File by file {#file-by-file}

If the manifest names a list of files (`has_files`; off with `FILE_UPDATE=no`), the new system is built from the
running one. The list is made at publish time by {{file:scripts/image-files.py#build}}: one line per entry of the
image's root with all its attributes and sha256, and one compressed *object* per different file content (large models
have none: they are copied from the running system). The list's sha256 is in the signed manifest, so every byte and
attribute is covered by the release signature.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#files_update}} checks that the new system fits the slot,
makes a fresh ext4 file system there (`mkfs.ext4`), and `fill_tree` walks the list: a file whose sha256 matches the
running system's is copied (`copy_verified`); the others are downloaded as objects (`fetch_objects`, with `curl -q`, which reads no `.curlrc` of the home, to
`/home/.osyr-update-objects`) and unpacked (`unpack_object`), each checked against its sha256. Then the slot is mounted
again **read-only** and `verify_tree` checks every entry against the list (type, mode, owner, time, links, attributes,
content) and that nothing else is there.

When little changed, only a few megabytes are downloaded. If the objects needed would be more than half of the whole
download (`files_limit`), or more than 2,000 of them (`MAX_OBJECTS`), the whole image is used instead: one resumable
request checked as one hash. The same happens on any error: `_apply_to_slot` logs a `fallback` event and goes on with
the whole image.

### The whole image {#whole-image}

`download` fetches the image into `/home/.osyr-update`, resumes if cut off, and checks the size and the sha256. When
this computer already has the new version's models, it fetches the smaller `osyr-update.img.xz` (the root without the
models) and copies its own models in (`plan`, `copy_models`). `write_root` streams the root partition into the other
slot, hashing as it goes, and compares with `ROOT_SHA256`. Then `e2fsck`, a new random UUID (`tune2fs -U random`:
GRUB finds the root by UUID, and the stick has the same one) and `resize2fs`.

### Moving the state {#migrate}

The new root is a clean image. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#migrate}} copies into it
what makes this computer *this* computer: language, hostname, machine id, time zone, SSH host keys, wifi and Bluetooth
data, crontabs and a few more (`COPY_FILES`, `COPY_DIRS`; not `/etc/subuid` and `/etc/subgid`, which the account
merge carries, and not `/etc/login.defs`, where the new image's own copy is the right one), the clone of the code repository, the person's changed files
in `/etc/osyr` (`merge_osyr_conf`, a [[glossary#three-way-merge|three-way merge]] as above), the floor of `/var/lib/osyr/release`, and the `/home`
line of `fstab`, with `nosuid,nodev` added (`home_line`). The model's saved prompt is carried only when there is at
most one person ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#carry_llama_slot}}): the newest whole prompt (`prefix-...`) and the newest head
(`head-...`, the prompt's start before the first application tool). The head goes also alone: since v0.73.0 the read-ahead saves the head first, and a slow computer may have only the head. Each goes through `carry_one`: only a file of the
single person's number, opened without following links (`open_newest_slot`, because the model's account could put links in that folder), copied under a temporary
name and renamed, and only with room to spare. A failure is said and the update goes on: it is only a cache ([[model-server#saved-prompts]]). Places that live on the encrypted home disk are not copied in clear
(`privstate`, see [[people-and-homes]]). The accounts are merged too (below).

## Trial, keep and rollback {#trial}

GRUB reads two settings from `/osyr/grub/grubenv` on the boot partition ([[boot-and-slots]]; the GRUB script is
written by {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}):

- `slot` is the good system, the one that always boots;
- `try` is "boot this other one once". GRUB clears it as it boots it.

After a successful `apply`, `slot` is still the old system and `try` is the new one. So the new one starts **once**. If
anything goes wrong, the next start is the old one, without anyone doing anything.

**Confirm.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}} runs
`osyr update image confirm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_confirm}}) on every
start of an installed system. On a trial start it writes `slot=<this one>` into [[glossary#grubenv|grubenv]], but only after `healthy` says
so: someone has logged in on [[glossary#tty1|tty1]], sway answers on its socket and the model service has not failed, both for 45 seconds
in a row (`STABLE`), within 300 seconds (`HEALTH_WAIT`) of the login. Until the login it waits as long as it takes,
because a disk without encryption asks for the password at tty1; a logout during the check makes it wait for a login again. Reaching the multi-user target is not enough: with a
broken graphics stack it is reached anyway, at a text console. If the new system is not healthy, confirm records
`unkept` with the reason, tells an administrator on screen and leaves grubenv as it is: the next restart goes back. When the check is over, the unit starts `osyr-old-firefox.service`. If this version is the kept one, that service removes the
browser copy that versions v0.69.0 to v0.76.0 downloaded ([[the-box#other-browser]]).

**An orderly stop during the check.** A person may shut the computer down while the new version is still being checked,
and that is not a failed check. {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-rearm.service}} does nothing when it starts, but its `ExecStop`
runs `osyr update image rearm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_rearm}}) as the shutdown stops it. The unit is ordered to stop before
`osyr-boot-ok` and the model service. Under the lock, `rearm` writes `try` again (grubenv first, then the record as `pending`)
only if all of this holds: the record is this system's, still `waiting` and without a problem; a shutdown job is queued
(`shutting_down`: a restart through `kexec` never reads `try`, so it is not one); confirm has left no failing mark
(`FAILING`, `/run/osyr-image-failing`, written while the desktop or the model fails after `FAIL_GRACE` seconds) and the model works; and the record counts
fewer than `MAX_STARTS` (3) starts (confirm adds one to `starts` at each start). So a new version costs at most three
starts. A hang, a crash or a power cut never runs the unit: `try` was cleared by GRUB, and the previous version starts as before.
A failed check, a keep and a rollback win over a re-arm: confirm takes `try` away again (`_disarm`) when the check fails, and
a confirm of a trial that already failed never starts a new one. While the check runs the person gets a notice
(`CHECKING`, once for each start), and another when the version is kept (`KEPT`).

**The record.** `/home/.osyr-image-trial` (`TRIAL`) is a small JSON file both slots see. It names the slot on trial,
its image commit, the number of `starts` and a state: `pending` (armed), `waiting` (the trial start waits for the login) or `unkept` (with the
reason). Each record has a random id, and confirm writes only while the record is still its own (`still`). When the old
system comes back after a failed trial, its confirm marks the record `unkept` (`NO_START` or `LATE`), and at the desktop
start `osyr update image notice` shows a notice until it is closed (`image_notice`).

**Emergency mode.** If the trial system drops to emergency mode, a drop-in of `emergency.service` runs
`osyr update image fallback`, which waits 10 seconds and reboots into the previous system.

**Keep and rollback.** `image_keep` on the new system writes `slot` at once; from the old system it merges accounts,
moves the state again into the new slot and arms another trial. `image_rollback` makes the other slot the good one
again, with the current state moved into it; if that slot holds a new version on trial, it does what keep does instead,
so the check is not skipped. `apply` and `rollback` refuse a system that cannot open people's homes
(`UPDATE_IMAGE_NO_HOMES`).

### Refusals and locks {#refusals}

`apply` never changes what the person or the system set for the next start, and never writes the slot GRUB will start
next:

| Code | When | What to do |
| --- | --- | --- |
| `UPDATE_IMAGE_TRIAL` | the running system is a new version not kept yet (still being checked, or `unkept`) | wait, keep it, or go back |
| `UPDATE_IMAGE_RESTART_FIRST` | a keep or a rollback is armed in grubenv and the computer has not restarted | restart, then update |
| `UPDATE_IMAGE_BUSY` | `keep` or `rollback`: another apply, keep or rollback holds the other slot. `apply`: that slot is mounted | wait and run again |

The first two are logged as "later", not as failures (`LATER`). A leftover trial record of a system grubenv already
starts (the power went right after confirm) is removed by `settled_trial`, so it cannot refuse every update for good.

Two lock files keep the commands apart: `/run/osyr-update.lock` (`LOCK`, short steps on the trial record and grubenv)
and `/run/osyr-update-slot.lock` (`SLOT_LOCK`, held while the other slot is read, written or merged into). A second
`apply` waits for it; `keep` and `rollback` refuse at once. Whoever changes accounts tries both locks for at most 5
seconds (`other_slot_free`); if they are busy, the change stays as a note and the update carries it when it lets go
(`accounts_later`).

## Accounts: the merge between slots {#accounts-merge}

Each slot has its own `/etc/passwd`, `/etc/shadow`, `/etc/group`, `/etc/gshadow`, `/etc/subuid` and `/etc/subgid`. The
people's homes and their key files are on `/home`, shared. So when the computer starts the other slot, that slot must
know the same people ([[people-and-homes#both-slots]]). The rules are in `merge_accounts` in `image.py`; the writing
side is `accounts_note` and `accounts_carry` in `people.py`:

- **A person only on one side is added** to the other. A person on both takes the line of the side taken as newer.
- **Removed people stay removed.** A merge only adds, so a removal is carried as its own step (`drop_account`, with the
  person's uid, so a new person with the same name is not touched).
- **Administrators.** In `wheel` and `osyr-people` (`MANAGED_GROUPS`), the newer side's membership replaces the other's
  for every person it has, so taking someone off as administrator holds on both slots. If both slots changed since they
  last agreed (both carry the stale mark), a person stays in those groups only if both sides say so, unless that leaves
  no administrator at all (`_admins_left`).
- **Passwords.** In that both-changed case the shadow line changed last wins; on the same day, the side that ran most
  recently (`_newer_password`).
- **The factory account.** The image ships the stick's person `osyr`, with the factory password. If the system merged
  from has people but no such account, the new slot's copy is dropped (`drop_stick_user`), so an update never brings
  back a known password.
- **Subordinate id ranges** (used by rootless containers) are merged unless they overlap another person's
  (`merge_subids`). A person may have several ranges (`usermod --add-subuids` gives a second): all are carried (`_subid_lines` reads the files as lists of lines, and `_write_table` takes a plain list for them), a range that overlaps another person's is left and the name reported while the person's other ranges still go, and other names' lines in the destination stay as they are.

**Write ahead.** Every account change is first written down in `/home/.osyr-accounts/pending` (`pending_add`; root's
folder, mode 0700, appended and synced, and only while `/home` is mounted), then made, then carried to the other slot:
that slot gets the mark `/var/lib/osyr/accounts-stale` (`mark_stale`) and removed people are dropped from it. The note
is deleted only when the carry is done (`pending_take`, `pending_done`). At each start, if the mark or a note exists,
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}} runs `osyr update image accounts`
(`image_accounts`) before any login. `apply`, `keep` and `rollback` do the same merge first, before they write the other
slot.

**Writing the files.** Each account file is replaced whole by `_write_table`: a new file (never through a link),
written and flushed to the disk (`fsync`), renamed over the old one, then the folder flushed. The files are written
in a fixed order, `ACCOUNT_FILES`: the subordinate ranges first (`merge_subids`), then `shadow`, `gshadow`, `group`,
and `passwd` **last**. A name exists for the login only through its `passwd` line, so a cut anywhere before the last
rename leaves the system as it was for logging in, plus at most lines nobody can use; and a repeated merge still sees
the destination's `passwd` as it was and decides the same. `drop_account` uses the same order. The stale mark and the
notes are removed only after the merge, so a merge cut short by the power runs again at the next start.

:::note
Before v0.60.0's fix the order was `passwd` first, without `fsync`, and a cut could leave a person just added in
`passwd` but not in `shadow`. `merge_accounts` repairs that too: a person that both sides have with the same uid and
group, missing from the destination's `shadow` but in the source's (`half`), is treated as added (the source's
password, own group and memberships), and a person's own group found without its `gshadow` line gets it back.
:::

## Publishing: how a version is made {#publishing}

This part runs on the build server and on the owner's computer, not on computers.

1. **Build.** `make` builds `osyr.img`, from a clean commit. The version needs an entry in `web/changelog.html`.
2. **First run: `scripts/publish.sh img vX.Y.Z`.** It pushes `main` (the signing script fetches the commit from
   GitHub), compresses the image, and {{file:scripts/image-manifest.py}} writes the manifest (the sha256 of everything,
   `EXPIRES`) and the small update image without models; with `OSYR_FILE_UPDATE=1` it also makes the list of files and
   the objects (`files_build`, which calls `scripts/image-files.py`). The key is **not** on the server: the manifest is
   written *unsigned*; the script notes the version that waits (version, commit and the manifest's sha256) in
   `build/pending-release`, prints what to run and stops.
3. **Signing, on the owner's computer.** On an OSYR computer the owner runs `osyr release sign`: the image carries
   the script ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/release.py}} runs it, only for a person at a
   terminal; the assistant cannot). Elsewhere it is `sh sign-release.sh`. With no arguments the script reads that note from the server (three
   lines, each checked for its exact shape); the values can also be written out. The key is looked for in `~/.ssh` (`OSYR_KEY` chooses another path). {{file:scripts/sign-release.sh}} then fetches the commit from GitHub, shows it and
   asks. It signs the tag `vX.Y.Z` (with "OSYR vX.Y.Z" and the image's sha256 inside) and the manifest, verifies both
   against the `update-signers` of that very commit, and only then sends them to the server.
4. **Second run, the same command.** (Both runs of `img`, `vbox` and `hyperv` first ask `scripts/weekly-guard.py`
   whether the weekly build holds the build folder, and stop if it does: [[build-and-image#weekly]]; a script of the project, not in the image.) It pushes `main` and the tag, checks the manifest's signature and that the tag
   names this image's sha256, then publishes the update image, the image, the list and objects, and the manifest
   **last** (whoever reads it already finds what it names), checking from outside that the website serves the same
   bytes. Once the signature is good it removes `build/pending-release`. `scripts/publish.sh vbox` makes the VirtualBox `.ova` afterwards. `scripts/publish.sh hyperv` makes `osyr.vhdx.zip` the same way (experimental, not tested on Hyper-V): a dynamic 32 GiB VHDX, checked with `qemu-img` and booted in QEMU in BIOS and in UEFI, then put in a zip. Before the images it publishes the browser's package (`browser_publish`, to `releases/browser/`), so that
   the published source can be built; both runs first check that the package is there and is the one the image's commit
   pins (`browser_check`).
5. **No new version in 90 days?** {{file:scripts/renew-manifest.sh}} makes the same manifest with a later `EXPIRES`,
   signed the same way (`sign-release.sh renew`).

{{file:scripts/render-web.py}} fills the website's templates with what is published, and {{file:scripts/make-og.py}}
makes the preview picture that social networks show.
{{file:scripts/publish-prune.sh}} removes from `build/` what a publication leaves behind, and only files the website
already serves byte for byte (or older ones). {{file:scripts/release.sh}} signed tags with a key on the server
up to v0.40.0 and is not used since v0.41.0.

The pages it fills are six: the main page, about, results (the measured comparison of the model with a larger one), help, the changelog and the downloads; `publish.sh` copies the same six.

:::why
The release key never touches the build server, so someone who broke into it could build an image but not sign one.
The computer checks twice more: the manifest must name the hash of what it downloads, and the signed list must match
every file it writes.
:::

## The daily check {#check}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} starts
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.service}} 15 minutes after boot and then daily
(`Persistent=true`, so a computer that was off catches up; up to 30 minutes of random delay). The service runs
`osyr update code notify` (`code_notify`) as root, with systemd limits, and **installs nothing**. If `AUTO_CHECK=yes`,
it checks for a new image (installed disk), then for new code, and tells an administrator once per version
(`notify_once`, remembered in `/var/lib/osyr/update-notified`; `send_to_admin` in `notify.py` keeps the notice for the
next administrator who logs in if none is on screen). No network is skipped quietly. `osyr sys fix` can pause the check
for up to 24 hours ([[diagnostics]]).

## What this does not do {#limits}

- Nothing installs by itself: a person always says yes.
- A code update cannot change the kernel or the boot loader of a running system: those arrive with an image.
- On the `main` channel no signature is checked, and the question says so each time.
- The update code runs as root and trusts the signed tag; it cannot protect against a signing key that is stolen and
  not yet withdrawn.
