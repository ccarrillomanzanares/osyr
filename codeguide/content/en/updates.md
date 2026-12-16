---
id: updates
title: Updates: signed code and new system images
short: Updates
summary: How a new version reaches a laptop: signed git tags for the code, a signed manifest for the image, the file-by-file copy into the other slot, the trial start and the way back.
order: 170
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/live.py
  - scripts/publish.sh
  - scripts/release.sh
  - scripts/sign-release.sh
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
commands: [update]
commit: 1bdfbf54
---

## Why this piece exists {#why}

OSYR has no package manager ([[the-box]]). A laptop gets a new version in one of two ways, and both are run by
`osyr update`:

- **Code**: the scripts, settings and Python files that live in the image's overlay folder
  (`board/osyr/rootfs-overlay`). They are fetched from the project's git repository and copied over the running
  system. A restart is usually not needed. This is `osyr update code`.
- **Image**: a whole new system, written into the *other* system slot (A or B, see [[boot-and-slots]]) while the
  current one keeps running. The computer starts the new one once, on trial, and keeps it only if it works. This is
  `osyr update image`. It exists only on an OSYR installed on a disk; the USB stick has one slot.

Three problems shape the code.

1. **Trust.** A laptop must never install something the project did not make. Every version is signed with a key
   that is not on the build server, and the laptop checks the signature against keys it already has.
2. **A bad version must not leave the computer dead.** The old system stays untouched until the new one has proved
   it works, and the way back is automatic.
3. **People and passwords.** Since v0.60 several people share a computer, and each slot keeps its own copy of the
   account files. An update must not lose a person who was added, or a password that was changed, after the
   other slot was last used.

The two journeys follow one update in time: [[when-an-update-arrives]] and [[when-power-fails-during-update]]. This
chapter explains the pieces.

## The commands {#commands}

All of them are registered by `register` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#register}}
(the image ones by `register` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#register}}). Almost
all need root. In the assistant's chat the person types `/update`, and the hints of the commands say so.

| Command | What it does |
| --- | --- |
| `osyr update apply` | the one to remember: on an installed disk, a whole new version if there is one (`image_apply`), otherwise the code (`code_apply`); see `update_apply` |
| `osyr update undo` | undoes the last update: a code update of this system if there is a backup, otherwise the image one (`update_undo`) |
| `osyr update code check\|apply\|rollback\|notify` | the code update, by steps |
| `osyr update image check\|apply\|rollback\|status` | the image update, by steps |
| `osyr update image keep` | keep a new version that was not kept at its first start |
| `osyr update image confirm\|notice\|fallback\|accounts` | not for people: run by systemd units and the desktop (below) |

`apply` and `rollback` ask first. In a terminal they ask "y/N". Called with `--json` (as the assistant does) they
answer `CONFIRM_REQUIRED` with a short token, and the question is repeated with `--confirm TOKEN`. The token is a hash
of what will happen, so a confirmation cannot be reused for something else (`token_for` in both files).

Every `update` command is wrapped by `logged` in `update.py`: its failures, and the refusals that only mean "not
now", go as one JSON line per event to `/home/.osyr-update.log` and to the journal (`log_event`). `/home` is the one
place both slots share, so the log survives going back. `osyr-diag` sends its last lines ([[diagnostics]]).

## Who is trusted: keys and signatures {#trust}

Three small files in `/etc/osyr/` decide who may sign and where versions come from.

- {{file:board/osyr/rootfs-overlay/etc/osyr/update-signers}}: the public keys that may sign, in the format of
  `ssh-keygen` ("allowed signers"). Each has a list of `namespaces`: `git` for signed tags, `osyr-image` for image
  manifests.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update-revoked}}: keys withdrawn. Nothing they signed is accepted, even if
  `update-signers` still names them. The key that signed up to v0.40.0 is listed here.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update.conf}}: where versions come from (`REPO`, `BRANCH`,
  `IMAGE_URL`), the channel (`release`, the default, or `main`, unsigned and for development only), `AUTO_CHECK`
  and, for the image, `FILE_UPDATE`.

An address in `update.conf` must start with `https://` unless the system is a test system (`https_only`; a test
system is one with the file `/etc/osyr/testing`, which no release ships).

:::note
These three files are **never carried over from the old system** when an image update is made: `NOT_KEPT` in
`image.py`. Otherwise a person's changed copy would keep a withdrawn key trusted for ever. Only two yes/no choices of
`update.conf` stay, `AUTO_CHECK` and `FILE_UPDATE` (`CONF_KEPT`, `update_conf`). A code update treats the first two
files the same way (`TRUST` in `update.py`).
:::

### Signed tags: the code {#code-trust}

`osyr update code` downloads the repository into `/var/lib/osyr/src` with git (`fetch`) and then calls
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#verified_tag}}. It takes the highest `v*` tag that:

1. has a valid signature from a key in `update-signers` (`git verify-tag`, with the revoked list);
2. carries its own name *inside* the signed text (`tag_inside`): a signed tag served under another name is skipped;
3. is not older than the release applied last, and not dated more than one day (`CLOCK_MARGIN`) ahead of the
   computer's clock.

The date of the last applied release is kept in `/var/lib/osyr/release` (`record_release`). It is a floor: a server
that offers an old signed version again is refused (`NoRelease`). A floor later than the clock means the clock is
wrong or that release was false, and the message says what to do (`floor_problem`).

### The signed manifest: the image {#image-trust}

An image is described by a small text file, `osyr.img.xz.manifest`, with a signature next to it
(`.manifest.sig`). `latest` downloads both and {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#verify}} checks
the signature with `ssh-keygen -Y verify` in the namespace `osyr-image`. The manifest holds the version, the commit,
and the sha256 of the compressed image, of the root partition inside it and (for the file-by-file update) of the list of
files. A root is never written unless what was written matches the signed hash.

The manifest also has an `EXPIRES` date, 90 days after it was made (`--days` in `image-manifest.py`). A laptop
refuses an expired manifest (`expired`): without a date, a server could show the same old signed version for ever and
the laptop would never learn about a newer one. The clock itself is not trusted: `today` takes the latest of the
clock, the build date of the running image and the release applied last.

The version never goes back: `is_newer` asks git whether the new commit descends from the installed one. Images built
before the repository's history was restarted on 12 Nov 2026 are compared by date instead.

## Code updates: three-way merge {#code}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_apply}} copies the files of the overlay that
changed. The person may have edited some of them, so for each file `plan` compares three versions: **base** (the
installed commit), **new** (the release) and **current** (the file on disk).

| Situation | Result |
| --- | --- |
| only the release changed it | the new file is installed |
| only the person changed it | it is kept |
| both changed it | the person's file is kept, the new one is left beside it as `<file>.osyr-new` |
| it is `update-signers` or `update-revoked` | the new one wins (with backup) |
| the release removed it | removed if untouched, kept if the person changed it |

Before touching anything, the old files are copied to `/var/lib/osyr/updates/<date>/` with a `manifest.json`;
`code_rollback` puts them back as they were (owner, mode, links). Files are written to a temporary name and moved
into place (`write_file`), so a script is never half written. Nothing under `home/` is read or written: root never
works in a person's folder (`USER_AREA`). Changes that need a new image (kernel, `package/`, the defconfig) are only
listed (`IMAGE_PATHS`).

When the files are in place, `go_live` uses {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/live.py#plan}} to
decide what must happen so that no restart is needed:

- most commands, libraries and settings are read at each use: nothing to do;
- some services are restarted (`SERVICE_FILES`: the model, the firewall, the power service...);
- parts of the session (sway, the bar, the idle lock, the chat) are written to `/run/osyr/session-reload`, and the
  chat relaunches them when it returns from `/update` (`SESSION_FILES`);
- anything read at boot (`REBOOT_PREFIXES`) **and any file it does not know** asks for a restart, the safe default.

## Image updates: the other slot {#image}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_apply}} is long because each step is a place where
the power can go. The order matters and is the subject of [[when-power-fails-during-update]]. In short:

1. `image_check`: download and verify the manifest, compare versions, say how much would be downloaded.
2. Refuse when the new version cannot open people's encrypted homes (`homekey_gap`: below 0.60, or without
   `osyr-homekey`, the PAM module or the kernel's fscrypt options), on a machine that has key files.
3. Refuse when a trial is not finished (`boot_pending`, below).
4. Ask the person. Then take the slot lock and, in `_apply_to_slot`, merge the other slot's accounts into this one if
   they are newer ([[updates#accounts-merge]]), and **clear the trial record**.
5. Build the new system in the other slot, by one of two ways ([[updates#file-by-file]], [[updates#whole-image]]).
6. Move the system's state into it (`migrate`), bring its code up to the latest signed release (`sync_code`), enable
   the A/B services (`enable_units`).
7. Last, `set_boot` writes GRUB's files and `write_trial` records that the new system is on trial.

While it runs, the file `/run/osyr/no-idle` exists, so the computer does not suspend.

### Building the new system, file by file {#file-by-file}

If the manifest names a list of files (`has_files`; the person can turn it off with `FILE_UPDATE=no`), the new
system is built from the running one. The list is made at publish time by {{file:scripts/image-files.py#build}}: one
line per entry of the image's root (type, mode, owner, time, size, sha256, links, extended attributes, path), and one
compressed *object* per different file content. The list's sha256 is in the signed manifest, so every byte and every
attribute is covered by the release signature.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#files_update}} then:

1. checks that the new system fits the slot;
2. makes a fresh ext4 file system in the other slot (`mkfs.ext4`);
3. `fill_tree` walks the list. For every file whose sha256 matches the one on the running system, it copies it
   (`copy_verified`). For the others it downloads the objects (`fetch_objects`, with `curl`, to
   `/home/.osyr-update-objects`) and unpacks them (`unpack_object`), each checked against its sha256;
4. mounts the slot again, **read-only**, and `verify_tree` checks every entry against the list: type, mode, owner,
   time, links, attributes and content, and that nothing else is there.

Only a few megabytes are downloaded when little changed. If more than half of the whole download would be needed
(`files_limit`), or more than 2,000 different files (`MAX_OBJECTS`), the whole image is used instead, since it is one
resumable request checked as one hash. The same happens on any error: `_apply_to_slot` logs a `fallback` event and
goes on with the whole image, as for a version that has no list.

### Building the new system, the whole image {#whole-image}

`download` fetches `osyr.img.xz` into `/home/.osyr-update`, resumes if cut off, and checks the size and the sha256.
When this computer already has the same models as the new version, it fetches the smaller `osyr-update.img.xz` (the
root without the models) and copies its own models in (`plan`, `copy_models`). `write_root` streams the root
partition out of the file into the other slot, hashing as it goes, and compares with `ROOT_SHA256`. Then `e2fsck`, a
new random UUID (`tune2fs -U random`, because GRUB looks the root up by UUID and the stick has the same one) and
`resize2fs`.

### Moving the state {#migrate}

The new root is a clean image. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#migrate}} copies into it
what makes this computer *this* computer: the language, hostname, machine id, time zone, SSH host keys, wifi and
Bluetooth data, crontabs and a few more (`COPY_FILES`, `COPY_DIRS`), the clone of the code repository, the person's
changed files in `/etc/osyr` (`merge_osyr_conf`, a three-way merge as above) and the `/home` line of `fstab`, with
`nosuid,nodev` added (`home_line`). The model's saved prompt is carried only when there is at most one person
(`carry_llama_slot`). Places that live on the encrypted home disk are not copied (`private_other_slot`; see
[[people-and-homes]]). The accounts are merged too, see below.

## Trial, keep and rollback {#trial}

The point of two slots is that the old system is a place to go back to. GRUB reads two settings from
`/osyr/grub/grubenv` on the boot partition ([[boot-and-slots]]; the GRUB script is written by
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}):

- `slot` is the good system, the one that always boots;
- `try` is "boot this other one once". GRUB clears it as it boots it.

After a successful `apply`, `slot` is still the old system and `try` is the new one. So the new one starts **once**.
If anything goes wrong, the next start is the old one, without anyone doing anything.

**Confirm.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}} runs
`osyr update image confirm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_confirm}}) in every
installed system. Its job is to turn "tried once" into "good": it writes `slot=<this one>` into grubenv. It does that
only after `healthy` says so: someone has logged in on tty1, **and** sway answers on its socket, **and** the model
service has not failed, and both stay true for 45 seconds (`STABLE`), starting within 300 seconds (`HEALTH_WAIT`) of
the login. Until the login it waits as long as it takes, because a disk without encryption asks for the password at
tty1. Reaching the multi-user target is not enough: with a broken graphics stack it is reached anyway, at a text
console.

If the new system is not healthy, confirm records `unkept` with the reason, notifies the administrator on screen and
leaves grubenv as it is: the next restart goes back. The person can keep it anyway with `osyr update image keep`.

**The record.** `/home/.osyr-image-trial` (`TRIAL`; see `read_trial`, `write_trial`, `clear_trial`) is a small JSON
file in the one place both slots see. It names the slot on trial, its image commit and a state: `pending` (apply armed
it), `waiting` (the trial start is waiting for the login) or `unkept` (with the reason). Each record has its own random
id. Whoever changes the start-up settings does it under a lock (`locked`), and confirm writes only while the record is
still its own (`still`).

**What the old system says.** When the old system comes back after a failed trial, its own confirm marks the record
`unkept` with a plain reason (`NO_START`, or `LATE`: "the computer was restarted before the new version could be
checked"). At the desktop start, sway runs `osyr update image notice` (`image_notice`), which shows a notice that stays
until closed, once for each time it happened (`trial_text`).

**Emergency mode.** If the trial system drops to emergency mode, a drop-in of `emergency.service` runs
`osyr update image fallback` (`image_fallback`), which waits 10 seconds and reboots into the previous system.

**Keep and rollback.** `image_keep` handles a new version that was not kept. On the new system itself it writes `slot`
at once. From the old system it merges accounts, copies the state again into the new slot and arms it for another
trial. `image_rollback` makes the other slot the good one again, with the current state moved into it (`migrate` with
`fresh=False`). If the other slot is not an older version but a new one on trial, rollback does what keep does,
because making it the good one would skip its check. `apply` and `rollback` refuse to go to a system that cannot open
people's homes (`UPDATE_IMAGE_NO_HOMES`).

### The refusals {#refusals}

`apply` never changes what the person or the system set for the next start, and never writes the slot that GRUB will
start next. `boot_pending` and the locks answer with:

| Code | When | What to do |
| --- | --- | --- |
| `UPDATE_IMAGE_TRIAL` | the running system is a new version not kept yet (still being checked, or `unkept`) | wait, or keep it, or go back |
| `UPDATE_IMAGE_RESTART_FIRST` | a keep or a rollback is armed in grubenv and the computer has not restarted | restart, then update |
| `UPDATE_IMAGE_BUSY` | another `apply`, `keep` or `rollback` holds the other slot, or that slot is mounted | wait and run again |

The first two are logged as "later", not as failures (`LATER` in `update.py`). A trial record of the running system
that is left behind after grubenv already starts this system (the power went right after confirm) is not a trial:
`settled_trial` removes it, so it cannot refuse every update for good.

### The locks {#locks}

Two lock files in `/run` keep the commands from stepping on each other: `/run/osyr-update.lock` (`LOCK`, for the
short steps: the trial record and grubenv) and `/run/osyr-update-slot.lock` (`SLOT_LOCK`, held by `apply` for the
minutes it reads or writes the other slot, and by `keep` and `rollback` while they merge into it). `keep` and
`rollback` do not wait for `apply`: they refuse at once (`slot_busy`). Whoever changes accounts (`osyr people`, a
password change) tries both locks without waiting for long (`other_slot_free`, 5 seconds at most). If it cannot get
them, the change stays as a note, and the update carries it when it lets go (`accounts_later`).

## Accounts: the merge between slots {#accounts-merge}

Each slot has its own `/etc/passwd`, `/etc/shadow` and `/etc/group`. The people's homes and their key files are on
`/home`, shared. So when the computer starts the other slot, that slot must know the same people
([[people-and-homes#both-slots]]). The rules are in `merge_accounts` in `image.py`; the writing side is
`accounts_note` and `accounts_carry` in `people.py`. In plain terms:

- **A person only on one side is added** to the other. A person on both takes the line of the side taken as newer.
- **Removed people stay removed.** A merge only adds, so a removal is carried as its own step (`drop_account`, with
  the person's uid, so a new person with the same name is not touched).
- **Administrators.** In the groups `wheel` and `osyr-people`, the source's membership replaces the target's for every
  person the source has (`MANAGED_GROUPS`), so turning someone off as administrator holds on both slots. If both slots
  changed since they last agreed (both carry the stale mark), neither is the newer: a person stays in those groups only
  if both sides say so. If that would leave nobody as administrator, every person either side had as administrator is one
  again (`_admins_left`), and the update log says so.
- **Passwords.** In that both-changed case the newer shadow line wins by its last-change day; on the same day, the side
  that ran most recently (`_newer_password`). The hash is never written in the log.
- **The factory account.** The image ships the stick's person `osyr`, with the factory password. If the system being
  merged from has people but no such account, the new slot's copy is dropped (`drop_stick_user`), so an update never
  brings back a known password.
- **Subordinate id ranges** (`/etc/subuid`, `/etc/subgid`, used by rootless containers) are merged unless they overlap
  another person's (`merge_subids`).

**Write ahead.** Every account change is first written to `/home/.osyr-accounts/pending` (`pending_add`; root's
folder, mode 0700, and only while `/home` is mounted), then made, then carried to the other slot: that slot gets the
mark `/var/lib/osyr/accounts-stale` (`mark_stale`) and removed people are dropped from it. The note is deleted only
when the carry is done (`pending_take`, `pending_done`). At each start, if the mark or a note exists,
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}} runs `osyr update image accounts`
(`image_accounts`) before any login. `apply`, `keep` and `rollback` do the same merge first, before they write the
other slot.

## Publishing: how a version is made {#publishing}

This part runs on the build server and on the owner's computer, not on laptops.

1. **Build.** `make` builds `osyr.img`, which must come from a clean commit. The version needs an entry in
   `web/changelog.html`.
2. **First run: `scripts/publish.sh img vX.Y.Z`.** It pushes `main` (the signing script fetches the commit from
   GitHub), compresses the image, and {{file:scripts/image-manifest.py}} writes the manifest (the sha256 of everything,
   `EXPIRES`), the small update image without models and, with `OSYR_FILE_UPDATE=1`, the list of files and the objects
   (`files_build` calls `scripts/image-files.py`). The key is **not** on the server: the manifest is written
   *unsigned*, and the script prints a command and stops.
3. **Signing, on the owner's computer.** {{file:scripts/sign-release.sh}} fetches the commit from GitHub, shows it and
   asks. It signs the tag `vX.Y.Z` (with "OSYR vX.Y.Z" inside, and the image's sha256) and the manifest, verifies both
   against the `update-signers` of that very commit, and only then sends them to the server.
4. **Second run, the same command.** It verifies the signature again, pushes the tag, then publishes the update
   image, the image and the objects, and the manifest **last** (so whoever reads the manifest already finds what it
   names), checks from outside that the website serves the same bytes, and renders the website.
   `scripts/publish.sh vbox` makes the VirtualBox `.ova` afterwards.
5. **No new version in 90 days?** {{file:scripts/renew-manifest.sh}} makes the same manifest with a later `EXPIRES`,
   signed the same way (`sign-release.sh renew`).

{{file:scripts/render-web.py}} fills the website's templates with what is published, and {{file:scripts/make-og.py}}
makes the preview picture that social networks show. {{file:scripts/release.sh}} signed tags with a key on the server
up to v0.40.0 and is not used since v0.41.0.

:::why
The release key never touches the build server, so someone who broke into it could build an image but not sign one.
The laptop checks twice more: the manifest must name the hash of what it downloads, and the signed list must match
every file it writes.
:::

## The daily check {#check}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} starts
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.service}} 15 minutes after boot and then daily
(`Persistent=true`, so a laptop that was off catches up; up to 30 minutes of random delay). The service runs
`osyr update code notify` (`code_notify`) as root, with systemd limits on what it may touch, and **installs nothing**.
If `AUTO_CHECK=yes`, it checks for a new image (installed disk) and for new code, and tells the administrator once per
version (`notify_once`, remembered in `/var/lib/osyr/update-notified`): to the administrator on screen, otherwise it is
kept for the next one who logs in (`send_to_admin` in `notify.py`). No network is normal on a laptop and is skipped
quietly. An administrator can pause the check for up to a day with `osyr sys fix` (`osyr-settings-root background`,
see [[security-hardening]]).

## What this does not do {#limits}

- Nothing installs by itself: a person always says yes.
- A code update cannot change the kernel or the boot loader of a running system: those arrive with an image.
- On the `main` channel there is no signature check, and the question says so each time.
- The code in `/usr/lib/osyr/osyr/update.py` runs as root and trusts the signed tag; it cannot protect against a
  signing key that is stolen and not yet withdrawn.
