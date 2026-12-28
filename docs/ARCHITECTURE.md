# OSYR — Architecture of the new system

28 Oct 2026 · ccmai


## Summary

The new OSYR is an operating system built from scratch with Buildroot and designed around a small AI agent that runs on the CPU of old 8 GB laptops. The agent is a computing expert (from low level to architecture and SRE), speaks the European languages, sees the screen and uses tools; if the user has a server, it can lean on a large model.

The difference from the previous system is not the base but the design order: there the agent was adapted to a system that grew patch by patch; here the OS, the agent interface and the model training are designed together from day one.

| Piece | Previous system | New OSYR |
| --- | --- | --- |
| Base | LFS 13 + sven (Arch packages) | Buildroot, immutable image with A/B update |
| Extra software | sven over the root, which gets modified | A Debian container per user (`osyr box`) |
| Agent interface | 29 tools, free-text output | 3 fixed tools (`osyr`, `clipboard`, `look`): almost everything goes through the `osyr` CLI with JSON |
| Fixed prompt | ~7,000 tokens with 8K of context | ≤ 2,100 tokens until the model is fine-tuned (2,200 on machines with a second model, for `ask_server`); ≤ 1,500 after |
| Local model | Qwen3.5-9B Q4 (6.2 GB) | Qwen3.5-4B; since v0.58.0 the one fine-tuned on OSYR's own tasks (pilot 5), as a trial ([TRAINING-LOG.md](TRAINING-LOG.md), last section) |
| Server model | Qwen3.6-35B-A3B untrained | Qwen4-35B-A3B untrained on the VPS since 5 Dec 2026 (Qwen3.6-35B-A3B before); fine-tuning and the choice of teacher of the 4B are planned |
| Kept | — | Local + server, voice and vision, WarGames look |

## Design principles

Every technical decision is checked against six principles; if a feature breaks them, it is redesigned before it is built.

1. **The small model rules.** Everything is designed so that a 4B on CPU does it well. Whatever only works with the large model is an extra, not the base.
2. **The OS speaks structured data.** The agent works with the `osyr` CLI, which returns short JSON and errors with a code. The free shell exists, but it is the last resort.
3. **Knowledge goes in the weights and in the documentation, not in the prompt.** Fixed prompt of 1,500 tokens at most with the fine-tuned model (2,100 until then: an untrained model needs the long descriptions; decided 13 Nov 2026, widened from 2,000 on 30 Nov); the rest is looked up with a tool.
4. **Security lives in the OS.** Read-only root, A/B, confirmations and blocks enforced by the system, not politely requested from the model.
5. **Everything is verifiable.** Every feature is born with its test cases and a verifier of the final state. That is at once the benchmark and the training data factory.
6. **One image, everywhere.** The same image boots on the laptop, in QEMU and in the training containers on Lambda. The model is trained on the exact system the user receives.

## The base and the box

OSYR has no classic package manager: Buildroot does not produce binary packages by design. Software is organised in two layers, and the agent manages both through the `osyr` CLI: the base, which is the image, and the box, a container where everything else is installed.

Names: `osyr box install NAME` uses Debian's package name. When NAME is not a package but is in the reviewed table `osyr/box_names.json` (data, 25 well-known names such as `firefox` for `firefox-esr`; every target checked against the archive's package list of the box's Debian), the table's package is installed and the answer says so; when the target is not in this Debian release the answer says that (`telegram` is called `telegram-desktop`, which Debian 13 does not carry). When nothing matches, the refusal lists close names from `apt-cache search --names-only` (at most 5). Only Debian's own signed archive is used; every name is validated as a package name and reaches apt as one argument, never through a shell.

```mermaid
flowchart TB
    agent["<b>OSYR agent</b><br/>Tool loop over llama-server<br/>Small model locally · a second model on a provider"]
    cli["<b>osyr --json CLI</b><br/>Single interface, stable JSON; enforces security: block, confirm or pass"]
    subgraph boxg["The box: container osyr-box, one per user (podman without root, crun, pasta)"]
        box["<b>Debian stable</b><br/>apt and the programs installed on request<br/>Same user inside as outside<br/>Starts empty; created at the first install"]
    end
    home["<b>The user's home folder</b><br/>documents, settings<br/>the box's own storage lives here"]
    session["<b>Session</b><br/>Wayland, PipeWire, /dev/dri"]
    hidden["<b>Hidden from the box</b><br/>.ssh · .gnupg · keyrings · password store<br/>the assistant's settings, conversations and logs"]
    base["<b>Immutable base (Buildroot), read only</b><br/>Kernel, systemd, Wayland, Python, llama.cpp, local voice, browser<br/>Two A/B slots: full update (GRUB + grubenv, no RAUC) and rollback if it fails<br/>The same image on the laptop, in QEMU and in training on Lambda"]
    agent --> cli
    cli -- "osyr box: install, remove, run" --> boxg
    cli -- "osyr app: open and close windows" --> boxg
    boxg -- "sees" --> home
    boxg -- "window and sound" --> session
    boxg -. "covered by empty folders" .-> hidden
    boxg -- "runs on top of, cannot change" --> base
```

The base only changes as a whole, through the A/B update; whatever is not in it is installed in the box. It is the same model Home Assistant OS uses (Buildroot + A/B + containers).

**The box** (decided 13 Nov 2026, in v0.32.0; the reasons are in the decisions table of [TRAINING-PLAN.md](TRAINING-PLAN.md)):

- **One default box per user, with Debian stable.** It is created by itself the first time something is installed (`osyr box install <program>`), and starts empty. The user never has to know what a container is; more boxes or other distributions are left as an advanced option.
- **Engine:** `podman` without root, with `crun` and `pasta` for the network, all in the base. The container runs with `--userns=keep-id`: inside, the user is the same user, so the files a program writes belong to them.
- **What it sees:** the user's home folder and `/dev/dri`, and, from layout 4 (v0.71.0), a session folder of its own holding only a sound server of its own (`osyr-box-pulse.service`) and a Wayland socket that sway treats as sandboxed (`osyr/wlsec.py`: its own windows, no typing into others, no screen capture, the clipboard only with the focus). No session bus, no sway control socket, no user manager. Up to v0.70.0 it saw the whole session folder (Wayland unfiltered, PipeWire, the session bus): [SECURITY.md](SECURITY.md) section 4 says what that allowed. A program in the box opens its window on the same desktop as the rest. The files the session runs from the home (the shell's, `~/.config/sway`, the user manager's, the sound's...) are read-only in the box, and podman reads only the image's settings.
- **What it does not see:** `.ssh`, `.gnupg`, the keyrings, the password store, the assistant's settings, conversations and logs, and podman's own storage. Each is covered by an empty tmpfs (mounted with `notmpcopyup`, so that what is hidden is not copied into it). Each folder is made (private) before the box, so one that appears later is covered too, and each folder above one (`~/.config`, `~/.local`, `~/.local/share`, `~/.local/state`) is mounted onto itself, because a mount point cannot be renamed: a program cannot swap in its own folder for a hidden one. What a program writes there still lands in the user's folder (a rename or hard link between two of those folders needs a copy instead). The box carries a layout number (a label): one made with an older layout is made again by the next command that uses it, keeping its programs (`osyr box remove` alone works on it as it is: it frees the room the remake needs). The home, each folder above a hidden one and each hidden folder must be real folders of the user's, and this is looked at before the box is made and before every start: where one is a link the box refuses (`BOX_BAD_FOLDER`, with the path), because the engine would put the cover on the folder the link points to and leave the name itself free to be replaced.
- **Making the box again** (`osyr box upgrade`, or by itself for an older layout; 5 Dec 2026): everything that can refuse is looked at first (the folders, the free room), so nothing is stopped or saved for a remake that cannot end well. The old box is saved as an image, and the new one is made from it under another name (`osyr-box-new`) and started; only then do the names change (the old one steps aside as `osyr-box-old`, the new one takes the name) and the old one is deleted. If the work is stopped (an error, Ctrl+C, the chat's time limit, which asks the command to stop before it ends it), the old box is left under its name. A command that died without that chance is tidied up after by the next one, also one that only looks, so nobody is told there is no box while their programs sit in one. One remake at a time (a lock: a second command gets `BOX_BUSY`); a delete of the old box that drags on is not a failure, and the next command finishes it. From the chat, a command that will remake the box gets the box's own time limit and shows its progress.
- **Names from outside are arguments, never a shell line.** A program's name and a search word are whole words (`fullmatch`: nothing after them, a line break included, and no leading dash for a search word), handed one by one to the package manager in the box. The only shell line left is a fixed loop with no outside word in it.
- **Where it lives:** in the user's home folder (`~/.local/share/containers`), so it survives the A/B updates of the base. `osyr box reset` empties it, asking first.
- **Its room on the USB stick** (8 Dec 2026): booted from the stick (or the OVA or the VHDX), the home folder is inside the root, partition 2 of `osyr.img` (7 GiB, of which the system takes most). `osyr-growroot.service` (`osyr/growroot.py`) grows that partition to the end of the device at boot, before the login, and then its ext4 while mounted (`sfdisk -N 2`, `BLKPG_RESIZE_PARTITION`, `resize2fs`): on a 32 GB stick the home has about 25 GB. Only on the image's own layout (MBR id `0xa105a105`, ESP then root, root last) and never with `/etc/osyr/install.conf`; it never shrinks and each start looks again, so a cut start is finished by the next. The OVA's and the VHDX's disk is 32 GiB (dynamic). On an installed disk the home is its own partition, sized by `osyr-install`.
- **Hyper-V guest** (v0.61.0, experimental, not tested on Hyper-V by the project): the kernel fragment turns `CONFIG_HYPERV` on (the base config came from Ubuntu, where it was a tristate, so its Hyper-V `=m` lines were silently dropped). VMBus and the synthetic SCSI disk (`hv_storvsc`) are built in, because OSYR has no initramfs; `SCSI_FC_ATTRS` goes built in with it (Kconfig: `HYPERV_STORAGE` cannot be `y` while it is `m`). The network, keyboard, mouse, video (`hyperv_drm`; the deprecated `FB_HYPERV` is off), utils, balloon, PCI and vsock drivers are modules loaded by udev. Generation 2 (UEFI) needs Secure Boot off; the image's MBR disk with an EFI system partition is not known to boot there (open). `scripts/publish.sh hyperv` makes `osyr.vhdx.zip` from the published image.
- **It is not a full security boundary.** The box keeps the base clean, keeps keys out of sight of ordinary programs and, since v0.71.0, keeps them out of the rest of the session; a program in it still runs as the user, can read and change their documents and record what the outputs play; since v0.71.0 it cannot record from the microphone, and no command opens it for a program yet ([SECURITY.md](SECURITY.md), "Limits by design").
- **The person's own terminal in the box** (v0.71.0): `osyr box shell [folder]` and `osyr box term <program>`, refused to the assistant (`USER_ONLY`); `osyr box term --camera <program>` gives the camera to one program the person allowed with `osyr box camera allow`, in a container of its own without network ([SECURITY.md](SECURITY.md) 11b).
- **Applications** from the base and from the box are opened and closed the same way, with `osyr app`: each opens on a free workspace from the third on, and the agent's console stays the main screen.
- **X11 programs** (4 Dec 2026): the base has Xwayland, which sway starts only when the first X11 program asks (Debian's Blender has no Wayland backend). The box gets the folder of its sockets (`/tmp/.X11-unix`) mounted and `DISPLAY` passed. A mount cannot be added to a box that exists, so a box made before that has no X11: `osyr box upgrade` saves it as an image and makes it again from it, keeping its programs (and puts the old one back if it fails). Xwayland is started with no authority file, so any client of the user's session may connect: the box is the same user anyway.
- **Limits today:** USB disks mounted after the box started are not seen in it; it needs the Internet and at least 500 MB free.

**OSYR Browser** (the "other browser"; v0.77.0 in preparation, no image with it built yet). A second browser beside cog, and the one the person's own opens go to: our own build of Mozilla's Firefox ESR source (`browser-build/`, a recipe run apart from Buildroot, in a container), not associated with Mozilla. `package/osyr-browser` installs the recipe's tarball, pinned by SHA-256, in `/usr/lib/osyr-browser/` in the read-only system (`release.json` in `/usr/share/osyr/browser/`), and `package/osyr-browser-ext` adds Falken's extension in the browser's own `browser/extensions/`, the one place an unsigned extension is taken. `post-build.sh` puts the folder back byte for byte after Buildroot's own steps and `scripts/check-osyr-browser.py` checks it. Nothing is downloaded on the device and it is updated only with an OSYR image; `osyr update browser status|notice` says its version and, more than 35 days after Mozilla signed it, that it is old. Its policies are `/etc/osyr-browser/policies/policies.json`. `osyr/other_browser.py` starts it (`osyr-other-browser`, Super+Shift+B, `osyr app run "OSYR Browser"`) with the same hidden profile and cache per person as the downloaded copy of v0.69.0 to v0.76.0 (`~/.local/share/falken/other-browser`), on Wayland, on workspace 2 (a free one from 3 while a Falken browser window is there). The assistant does not drive it unless the person turns on `osyr browser engine firefox on` (off by default, the person's alone): then the extension talks through a native host (`falken-browser-host`) to the browser link's `engine.sock`, and the browser tools work on the browser the person looked at last, with the same masking, tickets and send question as for cog and never falling back to cog on a failure ([OTHER-BROWSER-PHASE-B.md](OTHER-BROWSER-PHASE-B.md)). "Firefox" said to the assistant means this browser. Where the image has it, it is "the browser" (`other_browser.the_browser()`, the one decision): "open the browser", the person's addresses and other programs' links (`osyr-link.desktop`) go to it, and the running copy takes an address as a new tab in both states of the setting ("person-open"). cog is the browser without it, keeps the assistant's opens while the setting is off, and what is typed in its own windows; its removal is planned for the same release ([FIREFOX-MAIN-PLAN.md](FIREFOX-MAIN-PLAN.md)). Security: [SECURITY.md](SECURITY.md), layer 17.

**Official extensions (`osyr ext`, `systemd-sysext`) are set aside** (13 Nov 2026). The first design had a third layer of signed extensions overlaid on `/usr`; what they were for is now either in the base (voice, browser) or installed in the box (development, multimedia, office).

In OSYR the A/B is our own and is done (v0.27): two roots, GRUB chooses with `grubenv`, the new one boots once on trial and, if it does not get to work, the previous one comes in next time; RAUC was evaluated and was not needed. In addition, the overlay code is updated through git with signed tags (`osyr update code`), almost always without rebooting.

### File-by-file image update (designed 30 Nov 2026, for v0.35.0)

**Today** (`osyr/image.py`, `scripts/publish.sh img`, `scripts/image-manifest.py`). `releases/` holds `osyr.img.xz` (the USB image), `osyr-update.img.xz` (the root partition alone, with the data of the large models zeroed, 0.4 GB) and `osyr.img.xz.manifest` + `.sig`: lines of `KEY=value` signed with the release key (`ssh-keygen -Y`, namespace `osyr-image`, checked against `/etc/osyr/update-signers`) with the version, the commit and the sha256 of both downloads, of the root as written and of each model. The laptop verifies the signature, refuses a version that is not later (git ancestry), downloads the small file if its own models have the listed sha256 (the whole image otherwise), checks the sha256 of the download, writes the root raw to the free partition while hashing it again, runs `e2fsck`, gives it a new UUID, grows it, copies its own models in, moves the machine's state (`migrate`; on an encrypted installation the wifi and Bluetooth keys, crontabs, journal and model cache are not copied: they live in `/home/.osyr-state` and every root binds them at start, `osyr/privstate.py`, from v0.60.0; the `/home` line of `fstab` gains `nosuid,nodev`), brings the slot up to the latest signed code and sets `try=` in `grubenv`. GRUB boots the new slot once (it clears `try=` as it boots it); `osyr-boot-ok` makes it the good one if, once the person logs in at tty1, the desktop answers (`swaymsg -t get_version` as its user) and the model works (not failed, not restarting) within 5 minutes and both keep doing so for 45 s, and otherwise the next boot is the old slot. The 5 minutes start at the login (logind's record of a session at tty1), never at the boot: until then it waits without limit, because an installed disk without encryption asks the password at tty1 (9 Dec 2026, v0.47: a login at 362 s lost a version that worked). Writing `slot=` stays possible during the whole trial boot, so a late login is not a lost trial; only a restart before the check goes back. That is, an unplanned one: an orderly shutdown or restart while the check runs and nothing has failed is not a failure. `osyr-boot-rearm.service` (its `ExecStop`, ordered to stop before `osyr-boot-ok` and the model) runs `osyr update image rearm`: under the lock, if the record is still this system's `waiting` with no problem, no failing mark (`/run/osyr-image-failing`, written by confirm while the desktop or the model fails) and fewer than 3 starts (confirm counts `starts` in the record), it writes `try=` again (grubenv first, then the record as `pending`), so the new version is tried at the next start. A hang, a crash or a power cut never runs it, so the previous version starts as before; a trial costs at most 3 starts; a rollback, keep or a failed check (confirm takes `try=` away again) wins over it. The person gets a notice while it is checked and when it is kept. The trial is recorded in `/home/.osyr-image-trial` (shared by both slots, like the update log), each with its own id: `pending` (written by apply or keep with `try=`; apply first deletes any record of the slot it is about to overwrite), `waiting` (its start reached confirm), then deleted when kept, or `unkept` with the reason. On the previous version with no `try=` left, a `pending` record means the new one never got to confirm (a kernel that does not load, a panic, emergency mode) and `waiting` means a restart before the check: confirm turns either into `unkept`, logs `fallback` once, and the desktop shows a notice once (`osyr update image notice`, from the sway config). apply, keep, rollback and confirm's final decision take one lock (`/run/osyr-update.lock`), and confirm writes grubenv or `unkept` only while the record is still its own, so a rollback or keep made while it waits is never undone. `apply` never changes what was chosen for the next start: it refuses with `UPDATE_IMAGE_TRIAL` while the running system is a new version not kept yet, and with `UPDATE_IMAGE_RESTART_FIRST` while a keep or rollback waits for the restart; `keep` and `rollback` refuse with `UPDATE_IMAGE_BUSY` while `apply` writes the other slot (`/run/osyr-update-slot.lock`, taken before the other lock). `osyr update image keep` keeps the trial version at once, or, from the previous one, carries the current state to the new slot and starts it on trial again (`try=`); `rollback` (and `/update undo`) towards a slot that holds a trial goes the same way instead of making it the good one unchecked. Every step goes to the update log (`trial`, `login`, `ok`, `fail`, `skip`, `fallback`, `retry`). **Nothing outside the root changes:** on an installed disk the kernel is `/boot/bzImage` inside each root; the ESP holds only GRUB (written by `osyr-install`, never updated), `grub.cfg` and `grubenv`, which `set_boot` rewrites.

**What changes.** A rebuilt ext4 puts the same files in other blocks, so the saving is in files: between v0.33.0 and v0.34.0, 11 files have new content. The update builds the free slot from the running system's own files and downloads only those that differ.

- **Published, next to what is published today** (only with `OSYR_FILE_UPDATE=1 scripts/publish.sh img`):
  - `osyr-<commit12>.files.xz`: the list (`scripts/image-files.py build`, read from the root of `osyr.img` mounted read-only). One line per entry of the root: type (directory, file, symlink, hard link, device, fifo, socket), mode, owner, group, modification time, size, sha256, size of its object, link target or device numbers, extended attributes, path. 19,878 entries, 0.7 MB. The root folder itself must be `0:0` and writable by root only: `build` refuses another, and the laptop refuses a list that says otherwise (and takes the whole image). A `/` of another owner makes systemd-tmpfiles refuse every path under it at boot ("unsafe path transition"), so nothing in `/run` is made, the login screen's folder included (15 Dec 2026: the test release, built from an overlay whose upper folder was the user's, did that).
  - `objects/ab/<sha256>.xz`: one per different content, the xz of the file. Empty files need none. The large models (the same files `MODELS` names) get none either: a machine copies its own.
  - Four more lines in the signed manifest: `FILES`, `FILES_SHA256`, `FILES_SIZE`, `OBJECTS`. Installed versions that do not know them ignore them and update as they always did; `osyr.img.xz` and `osyr-update.img.xz` are still published and still described by the same lines.
- **Trust.** The manifest signs the sha256 of the list; the list carries the sha256 and every attribute of every file. A file enters the new slot only if its content has the listed sha256, wherever it came from (this disk or the network), so an object needs no signature of its own. The list is parsed strictly even though it is signed: no absolute paths, no `..`, nothing under a path that is not a listed directory.
- **On the laptop** (`files_update` in `image.py`): download the list and check it against the manifest; `mkfs.ext4` on the free partition (the same command `osyr-install` uses for both slots; new UUID and label); for each entry, in order: make the directory, symlink or node, or copy the file from the running root (a bind mount of `/`, so `/home` and `/tmp` do not get in the way; never following a symlink) while hashing it. A file that is missing, of another size or with another sha256 is taken from its object: downloaded to `/home/.osyr-update-objects` (`curl`, four at a time, each exactly the listed size), unpacked with `xz` up to the listed size and hashed. Then hard links, then owner, mode, extended attributes and time of everything. Files not in the list are never copied, so there is nothing to remove.
- **Checked before it can boot.** The slot is unmounted and mounted again read-only (what is read is the disk, not memory) and walked: every entry found must be in the list and every listed entry present, with its type, mode, owner, time, link target, device numbers, extended attributes, hard-link identity, size and sha256 read again. One difference and the slot is discarded. Only after that do `migrate`, the code sync and `set_boot` run, exactly as today.
- **The way back is the same**: the running slot is only read; `try=` is written last; GRUB and `osyr-boot-ok` do not change.
- **Fallback to the whole image**, inside the same `apply` and saying why: the manifest has no `FILES`; `FILE_UPDATE=no` in `/etc/osyr/update.conf`; a model on this computer is not the listed one; more than 2,000 files or more than half of `UPDATE_SIZE` would be downloaded; an object is missing or damaged; no space; any error or failed check. The old path then runs unchanged and writes over whatever the attempt left.
- **Kernel and boot files**: `/boot/bzImage` and `/boot/grub` are ordinary files of the list. The boot loader on the ESP is not touched, as today.
- **On the server**: the first version published this way adds 518 MB of objects (14,607 files) and the list; each later version adds only its new contents (v0.33.0 → v0.34.0: 11 objects, 24 kB) plus 0.7 MB of list. `image-files.py publish` copies the new objects and the list before the manifest is replaced, and then deletes the lists older than the previous version and the objects no remaining list names. So releases/ carries about 0.5 GB more, steady.
- **`check`** downloads the list and compares sizes only: "about 0.7 MB to download" is an estimate; `apply` compares contents.

**What can go wrong, and how it shows.**

| Risk | Detected or covered by |
|---|---|
| A file of the running system was edited, updated by `osyr update code` or damaged | its sha256 differs: its object is downloaded |
| A file changes while it is copied | the read-only check after remounting; then the whole image |
| The filesystem is made by the laptop's `mkfs.ext4`, not by the build: other features, inode numbers and directory order | nothing in the image depends on inode numbers (hard links are rebuilt from the list); it is how slot A is made at install. If GRUB or the new kernel could not read it, the trial boot fails and GRUB goes back |
| Times: only whole seconds are kept, and only the modification time | the image has no fractions; Python's `.pyc` files need the second and get it |
| Extended attributes and capabilities | the image has none today; they are listed, set and checked, and an attribute not in the list fails the check |
| The slot is too small, or `/home` is full | checked before `mkfs` (sizes plus 5 % and 256 MB) and before downloading (256 MB spare); running out half way is an error like any other |
| Thousands of small requests | not attempted: above 2,000 files or half the whole download, the whole image |
| The server pruned an object while a laptop still had the older manifest | the download fails: the whole image |
| An object that unpacks to gigabytes | read only up to the listed size, then refused |
| `/home/.osyr-update` | not used for objects: versions before this one delete it file by file and would stop at a directory |

**Rejected**: casync/desync (a chunk store and a new tool in the image for what 300 lines of Python do, and chunks are not what the signature would cover); rsync (needs a daemon on the server and trusts it for the result); zsync (block-based over one file: the 26 % of blocks that differ); squashfs with deltas (changes the root to read-only squashfs: another project); bsdiff/xdelta of the image (one patch per pair of versions, and gigabytes of memory); one pack per pair of versions (the laptop's files are not always those of a published version: `update code` and the user change them).

## Graphical environment: Wayland

sway + foot terminal with a WarGames look; the main interaction is the keyboard and the agent's terminal. Local model, own server and API-key provider speak the same OpenAI-compatible API, so for the agent they are interchangeable.

Wayland, for three reasons:

- i3 is not in Buildroot and sway is; sway reads i3 configuration, so your shortcuts and your theme carry over almost unchanged.
- `swaymsg -t get_tree` returns the windows as JSON: the agent knows what is on screen without using vision.
- X11 is in maintenance mode (programs that still need it run through Xwayland, started on demand: see the box).

The cost: xdotool does not work on Wayland. Screenshots and keyboard input are done with grim and wtype, which have to be packaged (they are small).

### Login (graphical screen, 10 Dec 2026)

Who logs in without a password is decided by `/usr/lib/osyr/osyr-getty` on tty1: the USB stick always (one person,
`osyr`, a plain home); an installed disk never, with one person or several (v0.60.0: before, an encrypted disk logged
in once per start, which cannot work when the person's home opens only with their password). The automatic login is
`agetty --autologin` as before. `osyr-getty` writes `/run/osyr/login-users`, the names of the members of
`osyr-people` read from `/etc/passwd` and `/etc/group` (never from a home), and the screen shows the list. When a password is needed, `osyr-getty` waits for a graphics card udev has finished with
(up to 45 s: the AMD A8 laptop's card comes after the login starts, see "Could not take device" in MILESTONE-0.md),
then runs **greetd** as its child. greetd (root, PAM service `greetd`, the console's stack) runs the screen,
`/usr/lib/osyr/osyr-greeter`, as the account `osyr-greeter`: a launcher that starts **cage** (a kiosk compositor on
the same wlroots as sway; pixman if the GPU probe or the first start fails) with **foot** full screen, in which the
same program draws the screen with terminal text and one sixel picture (the ccmai logo and "CCMAI", drawn with
Pillow in the accent colour). The screen talks to greetd over its socket (4-byte length + JSON: `create_session`,
`post_auth_message_response`, `start_session`), and asks it to start `bash -l` on tty1, so `.bash_profile` runs
`osyr-session` exactly as after the console's login. The look, accent, language and keyboard come from
`/var/lib/osyr/login-look.conf`, which the person's session writes through `osyr-settings-root login-look` at each
login and after each change (`osyr-login-sync`, `osyr/login.py`); the screen never reads the home. The screen marks
itself shown (`/run/osyr-greeter/ready`); `osyr-getty` gives the text login when it is not shown within 3 minutes, when
its heartbeat (that file, touched every 5 s) is older than 60 s with no login accepted, or greetd ends, and keeps the text login for the rest of that start. Why this shape: greetd keeps PAM and the session
out of the screen's process (the screen has no privilege), cage and foot are small and already share the image's
libraries, and the screen is about 1,200 lines of Python (`osyr-greeter` and `osyr/login.py`) with tests, where a GTK greeter would bring a toolkit the image
does not have. Image: greetd 1.2 MB, cage 86 KB (about 1.35 MB with the code and settings).

**Using it by voice has consequences for the model:** short spoken answers (no tables or code), tolerance to recognition errors and spoken confirmations. They go into the benchmark and the training data as a mode of their own.

### People, homes and the model (multi-user, v0.60.0)

Plan, decisions and interface: [MULTIUSER-PLAN.md](MULTIUSER-PLAN.md); what it protects, and what it does not:
[SECURITY.md](SECURITY.md), layer 16. One computer, several people, one person on the screen at a time.

- **Accounts.** A person is an account in the group `osyr-people` with a home of mode 0700 and their own subuid and
  subgid ranges; an administrator is a person who is also in `wheel`. `osyr people` (`lib/people.py`) adds, removes,
  lists them, makes them administrators and resets a forgotten password through a root helper, `osyr-people-root`, called with `sudo` and the administrator's password.
  `osyr-install` copies the running system without what belongs to this start only: `/tmp`, `/var/tmp` (the
  services' private temporary folders), the journal and the model's saved prompts arrive as empty folders. The state
  that services rewrite while they run (iwd, Bluetooth, crontabs, the model's cache, `/var/lib/osyr`) is copied
  folder by folder after the rest (to the encrypted part those that belong there), and a folder in which a file
  vanished is copied again, three tries in all. Meanwhile an empty tmpfs hides all these from the big copy, on a
  private bind of `/`. Any other copy error stops the installation. With encryption, a folder that belongs to the
  encrypted part and does not exist yet on the USB system is made (empty, there too) before it is hidden, so that
  what a service writes there during the copy never reaches the clear root. Still in the big copy: CUPS's state, the
  vision model's shader cache, `/etc`; and `/var/lib/osyr/src` (a git clone) can change for longer than the tries.
  The first person is made by `osyr-install` from a user name and a password (the USB stick's account and home are
  not copied to the disk: the first person starts with an empty home). The agent may list people and nothing else (the chat's
  refused list and the shell classifier: `USER_ONLY`).
- **Homes.** `/home` is the LUKS2 volume (the start-up passphrase: the machine's shared state: wifi, Bluetooth, the
  journal, the model's saved prompts, and the people's wrapped keys). Inside it, each `/home/<name>` is an fscrypt v2
  folder with its own key, wrapped by the login password and by a recovery phrase. `pam_osyr_home.so` stashes the
  password at `auth`, and at `open_session` hands it to `osyr-homekey` (root, Python, keys to the kernel by ioctl
  in-process); `close_session` removes the key, and a sweep removes the key of anyone with no session. A password
  change goes through the same helper so the key file and the account never disagree.
- **Login.** greetd and the console `login` share one PAM stack with the module and a rule that only `osyr-people`
  members get a desktop; "forgot password" is a text console with its own PAM service (`osyr-recover`) that asks the
  phrase. `osyr-session` runs from `/usr`, not from the person's home, so a home that did not open still ends in a
  message and a way to log out. Logging out (`osyr-logout`, Super+Shift+E) asks, closes OSYR Browser in order,
  marks it in `$XDG_RUNTIME_DIR` and ends sway; `osyr-session` then ends the session (the home locks, the screen comes back). On an installed computer a
  desktop that ran and then crashed ends the session too (the log's path is said, the log stays in the home); only a
  desktop that never came up (ended within 10 s) leaves a shell on tty1 with the log's path, the way to repair. On the
  USB stick, whose automatic login would start a crashing desktop again and again, every failure leaves that shell.
- **Shared and private.** Private: everything under `$HOME` (memory, chats, keys, box, sync, calls, schedule,
  docsearch index, browser, mail). Shared: the image, the models, the firewall, wifi, Bluetooth, printers, time zone,
  lid and power, the login look, the journal. The everyday settings go through `osyr-settings-root`, which lets an
  ordinary person change the ones listed and keeps updates, models, model settings and people for administrators.
- **The model.** One `llama-server` for everyone (a 16 GB laptop cannot hold two), listening on a socket that only
  the guard (`osyr-llama-guard`) reaches; the person's session talks to the guard, which forwards the call without
  the slot and cache controls. The saved prompt cache is off when there is more than one person.
  The agent's `llama-server` is not started at boot: `osyr-llama-wake` (socket-activated) keeps it loaded while the
  guard serves a request that needs it, or while the chat or the status bar hold a connection to it with the local
  model chosen, and exits 10 minutes after the last one (`osyr-llama.service` is `StopWhenUnneeded`). Looks that
  must not load it (`GET /slots`, `GET /health` with `X-OSYR-Poll`) never connect to it. With an outside provider
  chosen the model is not loaded at all, until a task that must stay on this computer calls it.

  *Checklist for a test on a real laptop* (after boot, nothing loaded; `ps` is `pgrep -a llama-server`):
  1. With an outside provider chosen (`osyr ai use <name>`): `systemctl is-active osyr-llama osyr-llama-wake` shows
     `inactive inactive` and `pgrep llama-server` shows nothing, also after 30 min of browsing; `free -m` has the
     2 GB back. `osyr sys status` and the diag report (`osyr-diag --save`) do not change that.
  2. `osyr ai use local`: within a few seconds the bar shows `AI LOADING`, then `AI ONLINE`; `pgrep llama-server`
     shows it; `systemctl is-active osyr-llama-wake` is `active`.
  3. `osyr ai use <outside>` again: the bar shows `AI REMOTE ...`; a minute later `pgrep llama-server` shows nothing
     (the bar released it; the model stays 60 s at least). With a chat open on the outside provider, the same.
  4. Outside provider chosen, ask the assistant for something that must stay local (`osyr ai advise --measure`, or
     "read my screen" with `osyr ai look`): it loads (a wait), answers, and 10 min later it is gone
     (`journalctl -u osyr-llama-wake -n 3` says "no connection for 600 s: exiting").
  5. Local chosen, chat open and quiet for 15 min: the model is still loaded (the chat and the bar hold it); close
     the chat and the bar (or switch provider) and it goes.
  6. `osyr ai status` with local chosen and the model not loaded prints "The model is still loading." and loads it.
- **Updates.** The key files live in the `/home` volume's state folder, shared by both slots; `apply` refuses an
  image without the home-key pieces on a machine that has key files, and `rollback` and `keep` copy the account files
  to the target slot. Every account change is written down on `/home` before it is made and carried to the other
  slot, also at the next start after a power cut (MULTIUSER-PLAN.md 2.3.5).

### When memory runs out (20 Dec 2026)

On the owner's 7 GB laptop with 7 browser tabs the kernel's OOM killer ended, in this order, PipeWire, its Pulse
server, WirePlumber, the session's message bus and the diagnostic tunnel (each 0.1-3 MB, all at `oom_score_adj` 200,
what systemd's user manager gives its services by default) and only then a 659 MB web process at 0, which is what
freed the memory. Since then each kind of program has its place, and a pressure killer acts before the kernel has to.
The kernel ends the program with the highest score: its size plus `oom_score_adj` thousandths of the memory, so a
value of 900 puts a program far ahead of one of the same size at -100. A program may raise its own value at any time
and lower it again down to the lowest value root gave one of its parents (the floor); the floors are set from the
system side, below. `osyr/memorder.py` holds the values and the problem report's `oom.txt`.

| Who (first ended at the top) | Value | Where it is set | Why |
| --- | --- | --- | --- |
| Browser tabs not on show: `cog`, `WPEWebProcess`, `WPENetworkProcess` | 900 | the tab bar's sync (`browser_strip.order_for_memory`), when the tab on show changes | a page loads again from its address; one not looked at goes first. A tab not on show that cog's file says to keep awake (sound, something typed and not sent, a page's window, a certificate yes: the same `keep` words that keep it from being put to sleep) stays at 800 |
| The browser's tab on show; OSYR Browser | 800 | at the engine's start (`browser_app.oom_child`, inherited by WebKit's processes through its sandbox launcher); for Firefox, its launcher (`other_browser.memory_place`, before it starts: Super+Shift+B's exec from sway would leave it at the session's -100) | the page being read, still before anything else |
| The diagrams editor's engine (OSYR Browser; `cog` without it) | 800 | at its start (`diagrams_editor`) | an embedded web page; the editor keeps a recovery file |
| The embedding model (`osyr-embed.service`) | 800 | its unit (already) | started again on demand |
| The Debian box's programs (podman) | 700 | `podman create --oom-score-adj` (and the document converter's `podman run`); `podman exec` takes it from the box | the person's own choice of programs, above the essentials; a box made before this has 0. The same release raised the box's `LAYOUT` to 3 (the other browser's folders hidden), so an older box is made again by itself at its next use (its programs kept) and gets 700 with it; a box that has layout 3 and still 0 (only from a build between the two) is not remade silently: `osyr box status` says so and `osyr box upgrade` makes it again |
| The vision model (`osyr-llama-vision`) | 600 | its unit (already) | loads again when asked |
| The language model (`osyr-llama`), the speech recogniser | 500 | its unit; `talk.py` (already) | large (2-5 GB) and loads again when asked: ended after the web and the box, before anything of the session. The model is loaded on demand (`osyr-llama-wake`, `StopWhenUnneeded`): ended for memory, it is started again (`Restart=on-failure`, at most 8 starts in 2 min) only while the wake program runs, that is while something uses it; the wake program itself (a small system service) keeps 0 |
| Ordinary user services: the call service, sync, the document index, reminders and routines | 100 | `DefaultOOMScoreAdjust=100` in `/etc/systemd/user.conf.d/osyr-memorder.conf` | started again by their manager or the next timer |
| What the person or the assistant runs: terminals (`osyr-term`) and their programs, the launcher's programs (`osyr-menu`), `osyr` commands, the assistant's command lines, the Falken applications | 100 | raised from the session's -100 at their start: `memorder.at_least(PROGRAMS)` in `osyr-term`, `osyr-menu`, `osyr` and the chat's command runner (`shell._child`); `falken.app.App.run` for an application's own process | one runaway program must not be outlived by the session alone: it is ended before the models and the session |
| System services | 0 | systemd's default | |
| The person's user manager (`systemd --user`) and its floor | -100 | `/etc/systemd/system/user@.service.d/osyr-memorder.conf` (systemd's own unit says 100) | if it goes, every user service goes |
| The session's message bus, PipeWire, its Pulse server, WirePlumber | -100 | drop-ins `/etc/systemd/user/{dbus,pipewire,pipewire-pulse,wireplumber}.service.d/osyr-memorder.conf` | without them there is no sound and the session's programs cannot talk |
| sway, the chat and its terminal, the bars, the notices, the idle watcher | -100 | `osyr-session` writes it before starting sway; the chat (`osyr-chat`) also sets it itself; `osyr-term` keeps it only when it runs the chat (`osyr-chat`, `osyr-console`) | the session; what is started from it takes 100 at its start (the row above) |
| The vault (`osyr-vault`) | -100 | itself, at its start | it holds the unlocked vault; if it is ended the vault only locks (nothing is lost, the person unlocks it again) |
| The diagnostic tunnel (`scripts/bench-setup.sh`'s two user units, on the test laptop only) | -100 | `OOMScoreAdjust=-100` in its units (an older image keeps its default: systemd ignores the refusal) | the way to repair the laptop from afar |
| The screen locker (`swaylock`) | -200 | `osyr-idle`, before it starts swaylock; the floor comes from `/etc/systemd/system/getty@tty1.service.d/osyr-memorder.conf` (the login on tty1 and everything it starts) | last of all. If it is ended anyway, sway keeps the screen locked (the protocol's abandoned lock, a red screen, never an open session) and `osyr-idle` starts a new locker, which takes the lock over (up to 3 times, a `LOCKER_ENDED` trace each) |

**Before the kernel: systemd-oomd** (`BR2_PACKAGE_SYSTEMD_OOMD=y`, enabled by the image's preset). It needs cgroup v2
and PSI, both in the kernel. Each browser tab's engine runs in a transient scope of its own of the person's user
manager (`systemd-run --user --scope --expand-environment=no --slice=osyr-web.slice --property=OOMPolicy=kill`, about
a tenth of a second per tab; systemd-run moves its own process into the scope and becomes `cog`, so the tab keeps its
pid and its process group, and WebKit's sandbox, which makes namespaces but not cgroups, stays inside).
`--expand-environment=no` matters: by default systemd-run replaces `${NAME}` in every word of the command, the page's
address included, with the person's environment. Between the two, a shell writes one byte on a pipe once the scope
is made, so a `cog` that ends at once is never taken for a refusal. The bar's sync reads a tab's processes from its
scope's `cgroup.procs` (a helper whose parent ended is there too), and counts in its log the ones it could not move
because `/proc` shows them as another user's (a non-dumpable process). Only `osyr-web.slice` asks oomd
for anything (`ManagedOOMMemoryPressure=kill`, `ManagedOOMSwap=kill`): when the tabs have stalled waiting for memory
40 % of the time for 15 s, or the zram swap is 90 % full (`/etc/systemd/oomd.conf.d/osyr-memorder.conf`), oomd ends the
one tab with the most memory pressure (or swap), whole; nothing else of the person's is ever its choice. If the kernel
gets there first, `OOMPolicy=kill` (the scope's `memory.oom.group`) ends the whole tab too, never a web process alone
under a living `cog`. Without the person's user manager (no private socket) the engine starts as before, without a
scope, and if systemd-run refuses (it ends before the byte) or does not answer in 20 s, the tab is started again
without one (a line in `browser-engine.err`). The
browser's own sleeping of idle tabs (docs/BROWSER-PLAN.md 14.12: the tab bar, when its own figures say memory is
short, ends the engine of the tab longest out of sight that nothing keeps awake) acts earlier still; this is the
safety net. A tab put to sleep has no processes left and is out of the list of open tabs, so the sync neither places
it nor takes it for one ended by memory (no notice).

**A tab ended this way is not lost.** `cog` ended by a signal never takes its file for the bar away, so the strip keeps
the tab, not loaded, with its last address (`browser_strip.crashed`), as after any crash; the person selects it to load
it again. When memory was short (the kernel's `oom_kill` count went up since the last sync, or memory pressure is
still at 10 % or more), the person gets one notice: "A page was closed to free memory", with the site when the tab
had an address, and the bar's log has a line with the tab's number, the new kernel kills and the pressure. (Without
a scope, a web process ended alone leaves `cog` showing its error page: the tab is still there, and reloading it
works.)

**The trace.** The problem report has `oom.txt` (`memorder.diag_text`): every kill of this start and the one before
from the journal (time, who ended it, the program's kernel name, its size and its value; for oomd, a browser tab by
its number or the unit's name, and the pressure), then the values of a fixed list of the session's programs as they
run now, and the kernel's count. Names, sizes and numbers only: never a command line or a path.

## The osyr CLI and its JSON contract

`osyr` is the single interface of the system, for the user and for the agent: every command accepts `--json` and always returns the same shape. That way the model never has to interpret the free-form output of Linux tools, which is where a 4B fails the most.

```json
{"ok": false,
 "code": "NET_NO_LINK",
 "data": {"iface": "wlan0", "state": "down"},
 "hint": "Run: osyr net wifi connect <ssid>",
 "confirm": null}
```

- `ok` and `code`: result and stable error code, documented and in English.
- `data`: only what is needed, compact; long lists paginated.
- `hint`: the suggested next step, in one line.
- `confirm`: if the action is destructive, the command does not run it and returns a token; it is repeated with `--confirm <token>` after the user's yes. In the chat, only the chat adds that option, after the person's yes: a command written by the model that carries `--confirm` or `--elevated` itself (whole, shortened or as `--name=value`) is refused with `USAGE` and nothing is run (5 Dec 2026), so the token never has to be kept from the model to be safe.

| Namespace | Examples | Purpose |
| --- | --- | --- |
| `osyr sys` | `status`, `selftest`, `thermal`, `power` (and `power limit`, v0.73.0), `keyboard` (v0.73.0), `sudo`, `time`, `diagnose`, `fix` | Warnings, hardware test, temperature, battery, the processor's sustained power limit, one keyboard's Alt/Windows swap, the administrator password's memory, date and time zone; why the laptop is slow and the fixes, each asked first and undone with `fix undo` (v0.51.0, [SLOWPC-PLAN.md](SLOWPC-PLAN.md)) |
| `osyr net` | `status`, `wifi scan`, `wifi connect` | Wired network and wifi |
| `osyr security` | `status [category] [--all]`, `list` | Which of OSYR's 62 safe settings hold on this computer (42 in v0.59.0), in 7 categories, with a score; read-only, nothing personal in the output; runs without asking in the chat (v0.59.0, [HARDENING-SPEC.md](HARDENING-SPEC.md), [SECURITY.md](SECURITY.md) layer 15) |
| `osyr app` | `list`, `run <name> [file]`, `stop`, `type <name> <text>`, `key <name> <combos>` | Open and close applications, the base's and the box's; type and press keys in an open one (always asks first: see MILESTONE-0, 4 Dec) |
| `osyr svc` | `list`, `start`, `stop`, `enable` | systemd services |
| `osyr box` | `install`, `remove`, `search`, `list`, `run`, `update`, `reset`, `status`; the person's own `shell`, `term` (also `--camera`, `--microphone`, or both, v0.73.0), `camera`, `repair-home` (v0.71.0) | Programs in the user's Debian container (the "package manager") |
| `osyr update` | `code check/apply/rollback`, `image check/apply/rollback` | Signed code from git; new system in the other A/B slot (GRUB), file by file or the whole image |
| `osyr ai` | `status`, `list`, `add`, `use`, `rename <old> <new>`, `models`, `model`, `server`, `temperature [0-2\|default]` | Local model, remote providers; `temperature` shows or sets how varied the chat's answers are (0 to 2, default 0, saved as one key of `ai.json`, read when the chat starts; `OSYR_TEMPERATURE` wins over it; never sent to Anthropic) (a name is letters, digits, `-` and `_`, at most 24; renaming keeps the key and the active and second roles; `/pair` names a server it does not know from its address), voice |
| `osyr ui` | `brightness`, `lock`, `screen-off`, `suspend` (also `suspend now`), `lid`, `keyboard`, `clock`, `display`, `screenshot`, `theme`, `accent` | Brightness, when the screen locks, turns off and the laptop sleeps, the lid, the desktop's keyboard layout, the bar's clock, displays, screenshot, the look and its accent colour |
| `osyr a11y` | `read [--selection]`, `stop`, `zoom`, `contrast`, `font` | Accessibility: the screen read aloud (its text never reaches the model), zoom, high contrast, font size ([ACCESSIBILITY-PLAN.md](ACCESSIBILITY-PLAN.md)) |
| `osyr screen` | `record start\|stop\|status`, `layout [show\|forget]`, `list`, `off\|on <laptop\|monitor>`, `move <desktop> <screen>` (v0.71.0) | Screen recording; the layout of the screens OSYR remembers (below); the screens by name, never all off, and a second try for a monitor that stays dark (`osyr/screencmd.py`) |
| `osyr doc` | `osyr doc wifi` | OSYR documentation as short text, the RAG source |
| `osyr print`, `osyr scan` | `print list`, `print file`, `print queue`; `scan page`, `scan add`, `scan read` | Driverless printers and scanners, network and USB (8 Dec 2026; printing always asks first) |
| `osyr files` | `find`, `list`, `read`, `search`, `index`, `archive` | The person's files; `search` finds a document by its words and meaning through a local index (v0.51.0, [DOCSEARCH-PLAN.md](DOCSEARCH-PLAN.md)) |
| `osyr pdf form` | `fields`, `fill` | Fill in a PDF form into a new copy, after a question that shows every value; never signed or sent (v0.51.0, [PDFFORMS-PLAN.md](PDFFORMS-PLAN.md)) |
| `osyr routine` | `add`, `list`, `last`, `run-now`, `remove`, `drafts`, `approve`, `discard` | Requests the assistant runs by itself at set times, read-only; changes wait as drafts (v0.51.0, [ROUTINES-PLAN.md](ROUTINES-PLAN.md)) |
| `osyr backup` | `now`, `list`, `files`, `status`, `verify`, `restore`, `forget`, `schedule`, `key show\|enter` | Encrypted backups of the whole home to a USB or external disk: AES-256-GCM under a 256-bit secret written as a recovery phrase, deduplicated packs, read back after writing; restore and forget ask their own question; the phrase only in a terminal (v0.57.0, [BACKUP-PLAN.md](BACKUP-PLAN.md)) |
| `osyr brief` | (none: the brief now), `daily`, `off`, `status` | The morning brief: today's agenda, important new mail, weather and headlines, put together by code for the model to phrase; daily as a routine of its own kind ([BRIEF-PLAN.md](BRIEF-PLAN.md)) |
| `osyr schedule` | `add`, `list`, `remove`, `run-now`, `logs` | Runs a command or script at set times (systemd user timers in `~/.config/systemd/user`, enabled, `Persistent=true`; output kept in `~/.local/share/osyr/schedule/NAME.log`); asks before adding, replacing and removing; no editor or crontab needed |
| `osyr call` | `<contact\|number\|sip:address>`, `answer`, `hangup`, `mute`, `hold`, `dtmf`, `status`, `history`, `account`, `private`, `link`, `mylink`, `card`, `listen`, `window`, `verify`, `unverify`, `say-code`, `group`, `camera`, `share`, `video` | SIP calls with baresip (v0.47.0); private calls with no account or phone number by a link or a ring, voice end to end with post-quantum keys (v0.54.0, [CALLS-PLAN.md](CALLS-PLAN.md) and "Private calls" below); group calls (v0.55.0); video and screen sharing in 1:1 private calls (v0.57.0, [VIDEO-CALLS-PLAN.md](VIDEO-CALLS-PLAN.md)) |
| `osyr people` | `list`, `add`, `remove`, `admin`, `password`, `recovery` | Who uses this computer and who administers it (v0.60.0, [MULTIUSER-PLAN.md](MULTIUSER-PLAN.md)); the agent may only run `list`, the rest are the people's own, in a terminal, with the administrator's password through `sudo` |
| `osyr meeting` | `start`, `stop`, `status`, `list`, `show`, `process`, `pause`, `agenda`, `delete` | Record a meeting or a call, transcribe it locally and summarise it into Notes (v0.51.0, [MEETINGS-PLAN.md](MEETINGS-PLAN.md)) |

**The layout of the screens (21 Dec 2026, `osyr/screenlayout.py`, `tests/screenlayout_cases.py`).** OSYR remembers, for each *set* of connected screens, what the person made: each screen on or off, mode, scale, transform and position, and which workspaces live on which screen. A screen is known by make, model and serial from `swaymsg -t get_outputs` (the connector name when those are empty or "Unknown"; two identical screens without a serial are told apart by connector), the set by the sorted list. `osyr screen layout watch`, started by `etc/sway/config`, applies the remembered layout of the present set at the start and then follows sway's `output` and `workspace` events (`swaymsg -t subscribe`): after 1.5 s of quiet it looks once; if the set of screens changed (a plug or an unplug), or sway reloaded its configuration (a `swaymsg reload`, which OSYR itself does for the theme, the zoom and the live mode, throws away every output setting made at run time), it applies the layout of the set and saves nothing; otherwise it saves what the person changed. A watcher was chosen over saving at set points because a workspace moved by hand with a plain sway command, or a session that ends badly, would otherwise be lost; `osyr ui display` also saves at once. It subscribes before it applies, and looks at the set of screens again after every new subscription. It never leaves no screen on: a remembered layout that does is ignored in that part, and after every apply (also for a set not seen before, an unplug, or a stale `disable` from the older config file) the internal screen, else the first, is turned on if none is; never asks for a mode the screen does not offer, and keeps the accessibility zoom out of the saved scale. State: `~/.config/osyr/screen-layouts.json` (0600, atomic, at most 16 sets, the one used longest ago dropped (applied or saved counts as use), a desktop that does not exist at the moment of a save keeps its remembered screen, every field checked on reading; a file that is damaged or not ours is set aside as `.bad`); swaymsg gets argument lists built from numbers and fixed words, and a connector name that is not a plain word is never used. Steps and errors go to `tools.log` as `screen layout` (counts and each screen's make and model, never its serial number). The older per-monitor file `~/.config/sway/config.d/50-osyr-displays.conf` (`osyr ui display`) stays; the layout is applied on top of it. Known limit: a lid binding the person wrote themselves (`bindswitch lid:on/off output ... disable`) is not coordinated with the remembered layout.

**The windows of the last session (25 Dec 2026, `osyr/restore.py`, `tests/restore_cases.py`).** `osyr ui restore watch`, started by `etc/sway/config`, opens again at login what was open (foot terminals with the person's shell, Falken's views and, last, the other browser), then follows sway's `window`, `workspace` and `shutdown` events and writes `~/.local/state/osyr/session.json` (0600, the version before beside it as `.prev`): kind, desktop, output, order, floating, fullscreen, focus, and the terminal's folder or the view's request. It saves 2 s after the last event and every 30 s; fewer windows only after 10 s of quiet, and nothing once `logout.py`'s marker, sway's `shutdown` event or a queued shutdown job is seen, because the windows that close as the computer goes off are not the person's choice. The restore waits for `screenlayout.py` (a mark in the session's folder that names this sway), for an unlocked screen, and, while a new image is on trial, for `osyr update image confirm`: nothing opens during its check. A window is known by the process started (or a descendant) and moved by its container id. `output` is only noted: the screen a desktop is on belongs to `screenlayout.py`. A marker around the restore, and for 30 s after it, keeps a desktop that crashes from doing it at every login; only a log-out or a queued shutdown takes it away earlier (SIGTERM alone does not: logind sends it after a crash too). A window that could not be opened goes to `session.missing.json`, which recording never writes: `now` and each login try it again until it opens or the person drops it. Of the other browser only that it was open is kept, with each window's desktop, order, floating, full screen and focus (kind `browser`, its windows known by the process the launcher looks for): its launcher is started once, with no address, in the quiet mode, the first window's desktop in `OSYR_OTHER_BROWSER_DESKTOP`; Firefox reopens its own windows, and once the launcher has ended they are moved to the kept desktops in the order they came. Not while it runs; not installed: dropped, no notice. The terminals and views are finished first, the browser phase is bounded (`BROWSER_WAIT`, 40 s), and the browser is never a window that could not be opened: no notice, nothing in `session.missing.json`; a late window is adopted. The built-in browser is not restored. The commands (`osyr ui restore on|off|status|pause|resume|forget|now`) are the person's: `ui.PERSON_COMMANDS` takes them out of the assistant's parser, so it is told nothing of them and gets the usual answer for a word that is no command.

**Sway's yes is not the truth (v0.72.0, `osyr/outputset.py`).** On the owner's 2014 laptop (AMD, `radeon`: no atomic modesetting, wlroots' legacy DRM path; sway 1.12) `swaymsg output HDMI-A-1 position 1366 0` answered `success: true`, sway's log said `drmModePageFlip failed: Device or resource busy` / `Backend commit failed`, and `get_outputs` kept the old rect; the remembered layout was put back without effect and the watcher then saved the wrong arrangement, so after a restart the two screens were the wrong way round. Every output setting OSYR sends now goes through `outputset.change()`: the layout put back (`apply_now`, also its never-all-off rule), every `osyr ui display` writer, `osyr screen on|off` (v0.71.0's `bring_on` is folded into it), the accessibility zoom's scales. It sends the commands, looks at `get_outputs` again (up to 1.5 s) and compares what was asked (on/off, mode as sway resolves it from the screen's own list: the closest refresh of that size; scale within 1/120, transform, position) with what is there (a mode the screen does not offer is refused before, `UI_BAD_MODE`: sway would answer success and fall back to the preferred mode); what did not take is sent again once inside the power sequence that worked by hand (every other lit screen's `power off`, 1 s, the commands, 2 s, their `power on` in a `finally`, never to an output a `disable` of the sequence turned off; then the power is read back and a screen still dark gets one more `power on`, `POWER_STILL_OFF` if it stays dark; SIGTERM during the sequence is turned into an exception so the `finally` runs; the screen left lit is the first external one among those that did not take); with no other lit screen, a screen that is on has its own power cycled instead (untested on hardware); then it looks again: DIRECT, RECOVERED or FAILED. Never a loop, one sequence per call. FAILED is told (`osyr ui display`: `SCREEN_NOT_CHANGED`; `osyr screen on`: `SCREEN_NOT_ON`; `off`: `SCREEN_NOT_OFF`) and nothing of it is written to the per-monitor file; RECOVERED is only logged. One flock (`$XDG_RUNTIME_DIR/osyr/screen-change.lock`) is held around every change, so two processes of OSYR's never run sequences at once (a change that cannot have it in 15 s sends nothing: `SCREENS_BUSY`), and while another process holds it the watcher puts its look off (`WAIT_OWN_CHANGE`): the sequence's transient `power off` and a half-applied change are never saved (a powered-off screen is still `active` in sway, so it is never remembered as off either). The screens a sequence darkens are listed in `screen-dark.json` until their power is back; a list left by a killed process, or by a power that would not come back, is powered on at the watcher's next start and by the never-all-off rule (`DARK_RECOVERED`), which counts screens that are on and lit; screens dark with no list are the idle program's blanking (`output * power off`) and are left alone. After a FAILED change (the watcher's own apply, or another process's `screen-failed.json`, CLOCK_MONOTONIC deadline 30 s, removed only by its own process or taken by the watcher) the watcher keeps what sway shows out of the memory as long as the screens stay exactly so (`KEPT_AFTER_FAILED`); a desktop moved meanwhile is saved with the screens as remembered, and the person's next change of a screen is saved as usual. Tests: `tests/screenlayout_cases.py` and `tests/screen_cmd_cases.py` (a fake sway that answers success and changes nothing while two screens are lit, and one that never changes anything), `tests/display_cases.py`.

**Root helpers and quiet timers (v0.73.0).** Three small root paths were added, none taking input from the person beyond fixed words or digits (`docs/SECURITY.md`): `osyr-settings-root power-limit WATTS|default` (administrators only) saves `/etc/osyr/power-limit.conf` through `osyr sys power limit-apply`, which `osyr-power-limit.service` also runs at start, on resume and on a power-source change (udev guard `osyr-power-limit-event`), writing only the long-term constraint of the package domains in `/sys/class/powercap` and only while plugged in (`osyr/powerlimit.py`); `osyr-settings-root bt-reset` (everyone, no password) runs `/usr/lib/osyr/osyr-bt-recover reset`, the program the sleep hook `osyr-bt-sleep` and `osyr-bt-recover.service` also run to bring back a Bluetooth adapter that vanished after resume (`osyr/bt.py`: `BT_ADAPTER_LOST`); `osyr sys keyboard` writes only the person's own sway configuration (`osyr/keyswap.py`). Two things stopped running every minute: the agenda's reminders (`osyr/remind.py`: a user timer armed for the next due reminder, re-armed by a path unit) and sway's log (`osyr-logcap`, `osyr/logcap.py`: repeats counted, 1 MiB limit). The chat's own additions: the local model's read-ahead in stages planned from the replies' speed (`osyr/warmup.py`), the guard against hopping between applications and against repeating an unchanged read (`Agent.hop_refusal`, `Agent.same_as_before`), and a short first-byte limit for a remote provider right after a resume. Details: `docs/MILESTONE-0.md`.

The CLI is written in Python and is also the basis of the verifiers: each test case checks the final state with `osyr ... --json`.

## The agent

The agent is a function-calling loop over `llama-server` (OpenAI-compatible API) with a few fixed tools and packs loaded on demand. The same agent works with the local model and with the server one.

**The tools today** (in `osyr-chat`): `osyr(cmd)`, `shell(cmd, timeout)`, `clipboard()`, `remember(text)`, `look(question)`, `front()` (the window in front, only when the person means it; v0.71.0, [VOICE-ANYWHERE.md](VOICE-ANYWHERE.md)), `ask_server(task)`, the files tools (`files_find`, `files_list`, `files_read`, `files_undo`), `write` and `edit` (off by default), and one tool per capability of each Falken application (`<app>_<capability>`). Reading files, memory, reminders and the rest are also `osyr` subcommands (`osyr files`, `osyr memory`...), so the fixed prompt does not grow with every feature; the browser is the Falken application (its `browser_...` tools, and `osyr browser` in a terminal). The shell is described in [SHELL-DESIGN.md](SHELL-DESIGN.md), the applications below, and the frozen interface in [TRAINING-READINESS.md](TRAINING-READINESS.md). The table that follows is the initial design (milestone 0), kept as a reference.

**Fixed tools (initial design):**

| Tool | What it does |
| --- | --- |
| `osyr(cmd)` | Runs an `osyr` CLI command and returns its JSON |
| `shell(cmd, timeout)` | Free shell, trimmed output; last resort |
| `read_file(path, range)` | Reads a file in chunks |
| `write_file(path, content)` | Writes a file; system paths blocked |
| `docs(topic)` | Looks up the OSYR documentation (RAG) |
| `look(question)` | Takes a screenshot and describes it with the vision model |
| `load_tools(pack)` | Loads a pack: `desktop`, `browser`, `media`, `dev` |
| `ask_server(task)` | Escalates the task to the server model, if configured |

**Context budget on an 8 GB machine:** fixed prompt + tools ≤ 2,100 tokens until the fine-tuned model (≤ 1,500 after), total context 16K. Tool outputs are trimmed to ~1,000 tokens and the history is summarised at 75 %. The prefix (system + tools) never changes, so that the `llama-server` cache avoids reprocessing it every turn.

**Memory:** stable notes about the user and the machine in `~/.osyr/memory.md`, served by `docs("memory")` instead of being injected into the prompt.

**Memory as built (milestone 0):** three things, all files in `~/.local/share/osyr`, none made by a model. (1) The notes the user asks to keep (`memory.json`, `osyr memory list|add|forget`), added to the system prompt with the local model only. (2) A digest of the last saved conversation (`memory.digest()`: its date, the last three questions and the last answer, cut short, at most about 250 tokens). It is outside the fixed prefix (system + tools), which stays the same in every chat, so the local model's saved prefix and a provider's cache work as before: `outgoing()` in `osyr-chat` puts it in front of the first question of every request, in the same user message, and it is never in the conversation that is kept and saved. The same for the whole session; not after `/resume`, with `--continue`, in the sandbox, or when that conversation is more than 30 days old. (3) The saved conversations themselves (`chats/*.json`), which the model reads on request with `osyr memory chats [words]` and `osyr memory chat <n>` (read only, the numbers of `/history`, the chat in progress left out through `OSYR_CHAT_SESSION`). A conversation held on this computer goes to a remote provider, as (2) or as (3), only after the user's yes at that moment (`memory.open_to()` is the rule: each saved answer says who gave it, `"provider"`; one whose every answer came from a remote provider has already left the computer and needs no question; one that does not say counts as held here).

**The core as a library (7 Dec 2026).** The agent's rules live in `osyr/agent/` (the OSYR Python package), not
in the chat program: `apps.py` turns the Falken applications into tools and writes the system prompt's paragraph
about them; `rules.py` holds what needs nobody to ask (outside content, a capability's declarations, `sealed()`);
`core.py` has `Agent` (a turn, the provider requests, an application's call with who is asked, the remote
provider's consent, the digest), `Session` and `Context`; `ui.py` is the one interface through which the core
says a line or asks a question (`say`, `text`, `ask`, `ask_yes`, `event`): it never prints nor reads a key, and
it imports without a terminal. Every string it hands the UI may carry model or outside text, so a UI
`clean()`s it (the same function `osyr-chat` uses). One process serves one conversation at a time (the
applications get its name and the person's words through the environment); `prompt_text(phone=True)` is the
applications' paragraph without the laptop's files tools, shell, look and help. `osyr-chat` uses it with its terminal as the UI (the same texts and prompts as
before) and adds what only the laptop has as the agent's handlers and hooks: the osyr command, the shell, write
and edit, the files tools, the clipboard, look, `ask_server`, sudo, its log, voice and saved conversations.
Conversation mode is the UI's too: the core calls the UI's voice methods (`turn_starts`, `request_starts`,
`text`, which may raise `BargeIn`, `text_ends`, `interrupted`, `working`) and `osyr-chat`'s terminal speaks and
listens through `osyr/talk.py`; a heard utterance comes in as `turn(heard=True)`, whose rules (tainted from its
start, not the person's words, no saved "always": `saved_rules()`) are the core's, the same on the phone. The
phone's app (osyr-mobile, decision D1) uses the same core with its own UI, the applications' tools, `remember`
and reminders; there the applications are called in its own process (`Agent.exec_app`), on the laptop through
the osyr command. `tests/agent_cases.py` drives the core with no terminal; with `AGENT_BASELINE=0e6ff7a` it
also compares what the model is given and scripted turns with `osyr-chat` before the move.

**Security:** the previous agent's command classification (block / confirm / pass) moves to the OS: the CLI and the `shell` wrapper enforce it. The previous agent's test suite is kept as a contract.

**Tiers:**

- **Local:** Qwen3.5-4B, on the machine itself, without a network. Since v0.58.0 the image ships the 4B fine-tuned in pilot 5 (`Qwen3.5-4B-osyr-p5-Q4_K_M.gguf`, named in `etc/osyr/llama.conf`), as a trial: it did not pass the gate by half a point and is worse than the base at some kinds of task ([TRAINING-LOG.md](TRAINING-LOG.md), 13 Dec 2026). The chat asks it at temperature 0 (`osyr ai temperature` changes it since v0.59.0; `OSYR_TEMPERATURE` overrides). Training is paused, see [TRAINING-PLAN.md](TRAINING-PLAN.md).
- **Server:** a 35B model (Qwen4-35B-A3B on the VPS since 5 Dec 2026, untrained; fine-tuning planned) on a VPS or a desktop with ≥ 32 GB. A machine can use it as its main model or only through `ask_server`, which asks the user for permission the first time because it takes data off the machine.

Both models share tokenizer, chat template and tool format: the user sees a single agent.

## Falken applications (decided, 4 Dec 2026)

OSYR will not be 100 % Falken applications ([the profile](https://github.com/AI-CCMAI/falken)): programs such as
Blender or LibreOffice are not going to be rewritten and live in the box. The rule is Falken first, with the box as
the way for everything else. For every Falken application:

- **An extension of the agent.** The agent deals with the application through its capabilities, as if they were its
  own; with local models where possible, and in any case with the more capable remote ones.
- **The agent as a secretary.** The user dictates and the agent does the work; no screen by default. A view is shown
  when the user asks to see the work ("show me what you wrote").
- **The user does not manipulate the work.** Changes are asked of the agent ("correct the title, bold there, delete
  the sentence…, pages 10 to 20 in landscape, a table of contents at the start"). In a view the user can look,
  confirm and choose among options, with the keyboard, the mouse or the voice; not edit. This is stricter than the
  manifesto's "confirm, choose or adjust" and removes the editing layer from every application.
- **The way out when the agent cannot do it is the box:** the data are open files, so the user opens them with an
  ordinary program installed there (`osyr box`). A Falken application carries no manual mode.
- **One exception, Diagrams (12 Dec 2026, v0.57.0).** A detailed architecture diagram is not reached by words, so
  "open it so I can edit it" (`osyr diagrams edit <diagram>`, capability `diagrams.edit`) opens the diagram in draw.io
  for the person to change with the mouse. It is offline (`package/drawio`: the editor's static files, no remote
  service) and runs in cog through a helper (`apps/diagrams/diagrams_editor.py`) that listens on 127.0.0.1 only and
  writes only the one file, through the application's own save (the version before is kept; unsaved work is kept apart
  as a recovery copy). While it is open the assistant's changes answer `EDITOR_OPEN`; afterwards `diagrams.read` says
  whether the person saved. What protects it: [SECURITY.md](SECURITY.md) layer 1b.
- **Standard formats, so that way out exists:** each application keeps its work in a standard format that ordinary
  programs already open (text or Markdown for notes, OpenDocument for documents and spreadsheets, PNG/JPEG, iCalendar,
  vCard), not one of our own. When an application is designed, the first question is which format the box can open;
  where there is no common one, it is decided case by case.
- The Falken repository is kept up to date with these decisions as they are made (`~/falken` on the VPS, deploy key
  `github-falken`).
- Consequences accepted: views need visible references (paragraph, page, line) so the user can point with words;
  everything must be undoable ("undo that"); capabilities must be fine enough for such orders. Notes is the first
  application built to them (below).
- **No fixed phrases** (4 Dec: "the problem is fixed rules"). The user may ask in any way ("show me the
  note", "I want to see the note", "can I see it?"): nothing in OSYR matches words. The model reads what each
  application can do and chooses the command; how often it gets it right is measured, not assumed
  (`bench/wordings`, numbers in [MILESTONE-0.md](MILESTONE-0.md)).

### How an application is wired into OSYR (Notes, 4 Dec 2026)

- **Where it lives.** `/usr/lib/falken`: the reference host of the Falken repository (`falken/`: MCP client, host,
  view) and the applications (`apps/<name>.json` and their code), copied from a clean checkout by
  `scripts/falken-sync.sh` (`VERSION` says which commit). Python's standard library only; no service runs: an
  application is started for a command and ends with it.
- **Its commands.** `osyr <application> <capability> ...` (`osyr/falkencli.py`): a capability's required arguments in
  their order (or by name, `--note=...`), the optional ones as `--name value`, and its free text (the parameter the
  schema marks with `contentMediaType`) apart, in `--text`, so that quotes and line ends arrive as written. When a
  capability requires nothing, its first argument that takes words goes without its name (`osyr notes show
  dentist`). Two commands are the host's, the same for every application: `undo` and `hide`. What is written
  loosely is understood: a title without its quotes, "2, 4" with a space, a quoted text among the words. An osyr
  space always wins over an application of the same name. This is what a person types in a terminal, and what
  every tool call below is run as.
- **What the model is given: a tool per capability.** Nothing in the chat knows any application. When the chat
  starts, every capability an application lists becomes a tool of its own, named `<application>_<capability>`
  (`notes_show`, `notes_find`), with the description and the arguments the application declares, and so do the
  host's `undo` and `hide` (`notes_undo`, `notes_hide`). One paragraph of the system prompt says what applications
  are for (the user dictates, the agent does the work; a file the user names is still a file) and names, from what
  is installed, the tools that search and that show; each application's instructions follow. Capabilities marked
  `falken/listed: false` (plumbing: what undo and the checks call) are left out. A tool call is run as the command
  it stands for, so who is asked, what a remote provider may read and the checks are the same in both ways. An
  argument that is missing or unknown is answered in the tool's own words ("notes_add: it needs text").
- **Or one tool per application (6 Dec 2026, not the default).** With `OSYR_APP_TOOLS=one` each application is one
  tool named after it (`notes`) whose `action` is the capability: its description says, a line each, what every
  action does and what it takes (`- add note text [after]: ...`), and its parameters are all of theirs together
  (a name with two kinds becomes text: `part`). Notes goes from 4,988 to 2,301 characters. A call runs as the
  capability's own tool would (another action's values are left out), hints and the system prompt spell a
  capability as `notes action=show`, and a call by the capability's own name still runs. Meant for the trained
  model with several applications ([APPS-PLAN.md](APPS-PLAN.md)); measured untrained before anything is decided.
- **Only the applications the chat needs (the local model's default since 7 Dec 2026).** Under `OSYR_APP_TOOLS=named` (the
  local model's default; `each` gives every application's tools from the start) each application is first one small tool,
  `use_<app>`; its own tools (the same as above) are given once the user names the application, the model calls
  `use_<app>`, or the conversation has already used it. `choose` adds one short request before the first answer
  that asks the model which application the message needs. Measured on Lambda (run ab1): the untrained 4B lost
  fewest conversations this way and the fixed prompt is the smallest ([APPS-PLAN.md](APPS-PLAN.md)).
- **A list of tools that never changes (the default with a remote provider since v0.50.0).** Under `OSYR_APP_TOOLS=fixed`
  the tools are the use_ tools and `app_call` (`tool`, `args`) in every request: `use_<app>` answers with the
  application's tools written in its result, and `app_call` runs them, with every rule of the tool itself. Both
  models are hybrid, and llama.cpp keeps a conversation only while it grows at its end: under `named` an opened
  application changed the tools, written first, and the whole conversation was read again (minutes; up to 25 on the
  VPS). Measured and explained in [APPS-PLAN.md](APPS-PLAN.md). On Lambda (9 Dec) the 35B did as well under it
  (70.7 % against 69.5 % under `named`) and the untrained 4B worse (55.5 % against 63.0 %), so without
  `OSYR_APP_TOOLS` the form follows the provider the chat really uses (again after `/ai`): `fixed` for a remote one, `named` for the
  local model.
- **Why not commands inside the osyr tool** (measured on 4 Dec 2026, `bench/wordings`, the 88 conversations used
  for tuning): listed as lines of the osyr tool's description, as OSYR's own commands are, the 4B chose the right
  one in 61 to 63 of 88 after four rounds of rewording, and each rewording moved the failures instead of removing
  them (asked to show a note it read it out, with other words the reverse; asked for a fact kept in a note it
  looked at the screen). As tools of their own, 82 of 88 at the first try, with the same descriptions; on the 176 wordings never read
  for tuning, 114 (65 %) as lines and 164 (93 %) as tools. A small model
  chooses among tool names far better than among lines of a description. The price is context: Notes adds about
  1,700 tokens to the prompt (2,250 without applications, 3,000 as lines of the osyr tool, 3,950 as tools). With
  several applications the tools of all of them will not fit a small model: which are offered in each turn is an
  open decision (below, "Risks and open decisions").
- **Hints.** An application writes a capability in its hints and instructions as its host knows it (`notes.show`,
  with the arguments in words); the chat gives the model the tool's name (`notes_show`), the command line prints
  `osyr notes show`. What a small model does next depends on the last answer it read more than on the prompt: the
  answer that lists notes says how to show one and how to read it, a note emptied part by part says it is still
  there, and looking at the screen answers that written things are found with the applications.
- **Who is asked.** The host decides by the risk each capability declares, not the chat: reading, creating and
  changing run at once (every change can be undone); deleting, sending and spending come back as
  `CONFIRM_REQUIRED` with the application's own preview as the question ("Move the note 'X' to the trash."). The
  generic "Run 'osyr ...'?" question is not asked for an application's commands.
- **A remote provider** reads or changes what an application keeps only after the user's yes: asked once per
  conversation and per application, or never again with "always" (a saved permission, listed by `/permissions`).
- **Views.** A capability marked `falken/view` answers with what to show; the host opens one window per application
  (`foot --app-id=falken-view` running `falken.view`), which asks the capability again several times a second, so
  what the agent changes appears as it is done. The window opens beside what is there and does not take the
  keyboard (`no_focus` in sway). In it the user looks and chooses (the arrows, Enter on a list, `n` for the numbers,
  Esc); `osyr <application> hide` closes it. Without a screen the answer is `NO_VIEW` and the agent says it in words.
- **Undo.** Every change answers with how to take it back; the host keeps that in its log
  (`~/.local/share/falken/audit.jsonl`, with what the user asked) and `osyr <application> undo` runs the last one
  not yet undone.
- **Notes.** One Markdown file per note in `~/Notes`. A note is named by its id, its title or a few words of it
  (capitals and accents do not count); its text is in numbered parts (a paragraph, a heading, each list item), the
  numbers the window shows, so "delete the third one" is `notes remove <note> 3`. The version before every change
  goes to `~/Notes/.versions` and a deleted note to `~/Notes/.trash`.
- **Proposed, not yet confirmed by the owner:** the part numbers are shown by default in a window (`n` hides them);
  the question before a remote provider reads an application's data.
- **Tests.** `tests/falken_cases.py` (the command line, what the model is told, who is asked, the window with no
  screen), the `[falken]` section of `tests/vm-checks.sh` (a real window in sway) and, in the Falken repository, the
  host, the view and Notes themselves.

## Voice, vision and the WarGames interface

The three pieces are kept from the previous project, but local by default, with the cloud as an option.

**Voice.** Local recognition with Cohere Transcribe 2.0 Nano (Apache-2.0; a 54 MB decoder plus a 383 MB audio encoder, both GGUF) run by llama.cpp's server (package `llama-cpp-asr`, v1.2.0, installed as `/opt/asr/bin/asr-server` with its own ggml, all CPU variants loaded at runtime; the image's own llama.cpp, Buildroot's b8117, cannot run the audio model). It listens in Spanish, English, French, German, Italian and Portuguese; Catalan is not offered for now (76 % of the words wrong on the 2014 laptop, against 34 % with whisper) and OSYR says so plainly instead of writing it as Spanish. Until v0.63.0 it was whisper.cpp (multilingual quantised `small` model). It takes 34 MB in the image against whisper's 17 MB, and the model 437 MB against 190 MB and local synthesis with Piper voices through sherpa-onnx (one voice per first-boot language; espeak-ng if there is no voice for the language). Both go in the base, not in an extension: decided in milestone 0 because voice is part of the interface. If the user configures them, cloud engines (such as gemini-live's natural conversation mode). Since v0.57.0 `osyr audio voice detect on` (off by default) recognises each sentence in the language it is spoken in and answers in it, falling back to the set language when unsure; the server does not say which language it heard, so OSYR guesses it from the words (`voice.guess_language`: common words and telling letters, no wrong guess on 210 test sentences; short commands keep the expected language). Until v0.63.0 detecting cost about twice the time; now it is the same reading.

**Vision.** Qwen3.5-4B is already multimodal, so `look()` works without a network: it takes a screenshot, scales the image down to a low token budget and asks the model itself. For documents or dense screens, `look()` uses the server model if available. Agent priority: first `osyr ... --json` or the browser DOM, vision only when there is no other source.

**WarGames interface.** The identity is kept: silent boot with a banner, phosphor terminal (green, amber, white, cyan), typewriter effect with a tick and movie quotes (since 17 Dec 2026 the chat's typed banner and film quote are the classic look's; the other looks open the chat with a start screen the person chooses, `osyr ui welcome`: [LOOK-PLAN.md](LOOK-PLAN.md) section 6). Minimal desktop with sway (reads the i3 configuration) and the foot terminal; the theme is applied with `osyr ui theme` (since 10 Dec 2026: dark by default, light, high contrast, and classic, the green phosphor; an accent colour with `osyr ui accent`; [LOOK-PLAN.md](LOOK-PLAN.md)). The agent console is the main screen, and graphical applications open in other workspaces.

### Private calls (v0.54.0)

Plan, protocol and review: [CALLS-PLAN.md](CALLS-PLAN.md). A call to anyone, with no phone number or account:
`osyr call private <contact>` (or "call Ana" when she has no SIP address) makes a room on the call server, mails her a
one-person link itself (after the person's yes) and starts a detached session process that holds the link's secret.
She opens the link in a browser (the page `usr/share/osyr/call/`, the same one served at https://call.ccmai.org,
seven languages, its files pinned by hash); people with OSYR can be rung instead through a call card and a mailbox
on the server (`osyr call card`, the listener `osyr-call-ring.service`, off by default).

- **Keys and check code** in Python (`osyr/call/callcrypto.py`, `rtc.py`, `private.py`; the page has the same code in
  `callcrypto.js`): X-Wing (X25519 + ML-KEM-768), commit-then-reveal, a 4-emoji check code, sealed signalling.
- **Media** in a small C++ helper, `osyr-call-rtc` (packages `package/libdatachannel`, v0.23.2 with its bundled
  libjuice, usrsctp, libsrtp and plog, and `package/osyr-call-rtc`, source in the tree): WebRTC voice, Opus, every
  frame sealed with AES-256-GCM inside DTLS-SRTP, a playout buffer, sound through pipewire-pulse with the echo
  canceller. WPE WebKit cannot seal frames (no working Encoded Transform), hence the helper. It gets only the two
  media keys, on its standard input. About 3.1 MB in the image.
- **Server** (`scripts/call-server.py`, at call.ccmai.org behind Cloudflare): it only passes sealed messages between
  the two sides and holds rooms in memory, never on disk; it never gets keys, voice or names.
- **Relay**: coturn on the same server (`turn.ccmai.org`, UDP and TCP 3478 and a relay port range, short-lived
  credentials from the call server for room members only) for sides that cannot reach each other directly (mobile
  data, strict networks); it carries only sealed frames. The page and the helper take its address from `turn.cred`.
- **Identity and links**: `osyr call verify|unverify` (card keys proven inside the sealed signalling, kept in
  `verified.json`), the check code read aloud (`say-code`), and `osyr call mylink` (a personal link, `#r2.` form,
  that rings the person's OSYR from any browser; the caller is unknown, hours and rotation, limits on the server).
  The RTP audio-level header extension is removed from every SDP.
- **Group calls** (v0.55.0, [GROUP-CALLS-PLAN.md](GROUP-CALLS-PLAN.md)): `osyr call group` (ring contacts, or a group
  link; the host admits, refuses, removes, locks), sender keys over pairwise X-Wing with one group check code, always
  through ccmai.org's servers. Since v0.56.0 every group goes through the forwarder `osyr-sfu` (`sfu/`, Go and
  pion; live on ccmai.org since 11 Dec 2026, up to 8) from the start, when the call server has one that answers; a
  mesh through the relay (up to 4) only on a call server without it. No voice within 30 s ends the call (`NO_MEDIA`).
- **Video and screen sharing** (v0.57.0, [VIDEO-CALLS-PLAN.md](VIDEO-CALLS-PLAN.md)): `osyr call camera on|off`,
  `share [window|screen]|stop`, `video`. Frames are sealed like the voice's, with a key and counter per track (camera,
  screen) and padding to size buckets; VP8 (libvpx) encoded by `osyr-call-rtc` (0.4.0); the camera and the screen read
  by `osyr-call-capture` (V4L2 only after the bar shows `● CAM call`; sway capture, private windows black or refused);
  the other side's video decoded and shown by `osyr-call-view` (its own window, seccomp and Landlock, no keys, no network), so the
  helper that holds the keys never decodes a picture. Turning a camera or a share on is only the person's act (call
  window keys `c`/`w`, the page's buttons, a terminal yes); the assistant sees on/off and counts only, and look,
  screen pictures and screen recording refuse while a call shows video (`LOOK_CALL_VIDEO`, `UI_CALL_VIDEO`,
  `SCREEN_CALL_VIDEO`). In groups, browser members send video through the forwarder; an OSYR member is voice-only.
  The helper's "about 3.1 MB" above is the voice-only build of v0.54.0; libvpx adds to it.
- **Network changes** (v0.57.0, CALLS-PLAN 5.8): a broken or silent path is remade within 45 s with the same keys
  (1:1 legs, the forwarder with a fresh ticket, mesh pairs), else the call ends as lost (`CONNECTION_LOST`).
- **Not yet**: OSYR's own group video, the Android app's side ([CALLS-ANDROID.md](CALLS-ANDROID.md)).

## Model and training

> **Updated on 12 Nov 2026 by [TRAINING-PLAN.md](TRAINING-PLAN.md)**, which takes precedence over this section and over "Target hardware": the goal is an agent at the level of a Linux user and administrator, the official minimum becomes 16 GB with AVX2 for a fine-tuned small model (the 4B or a somewhat larger one), the fine-tuned 35B covers hard administration on a server or with 32 GB or more, the missing capabilities (shell, writing files, installing software, services) are built before training, and training is split into two rounds.

Nothing is trained from scratch: two open models of the Qwen family (Apache 2.0) are fine-tuned with the Lambda credits set aside for training (the training budget). Pretraining our own model with that budget would give a ~1B without vision, worse than current bases.

- **Local:** Qwen3.5-4B (dense, vision, tool calling, 201 languages, linear attention that uses little memory on long context). The image has shipped the pilot-5 fine-tune of it since v0.58.0.
- **Server and teacher:** a 35B-A3B model (MoE, ~3B active, vision, tool calling). Qwen3.6-35B-A3B was the plan and the first measurements (it is still the one offered for download to 32 GB machines, `lib/models.py`); the VPS serves Qwen4-35B-A3B since 5 Dec 2026, and which one becomes the teacher is open.

Fine-tuning teaches **behaviour**: using the `osyr` CLI, the tool protocol, asking for confirmation, verifying, not getting into loops, answering in the user's language. The concrete OSYR **data** goes in `docs()`, not in the weights.

| Phase | What | Share of the training budget |
| --- | --- | --- |
| Pilot | The whole plan in miniature on 30–50 tasks, to learn the real cost of each step | 7 % |
| 0. Benchmark | 300–500 tasks on the OSYR image, with a verifier; measure both models untrained | 2 % |
| 1. Fine-tune the teacher | SFT of the 35B-A3B with OSYR trajectories: better teacher, verifier and server tier | 13 % |
| 2. Verified data | The teacher solves tasks in hundreds of instances of the image; only those the verifier approves are kept | 17 % |
| 3. SFT + distillation | From the teacher to the 4B, with on-policy distillation (same tokenizer) | 12 % |
| 4. RL in a sandbox | GRPO on the 4B with a verifier reward and a safety penalty | 8 % |
| Second round | After a period of real use with the fine-tuned model: whatever was missing or weak | 33 % |
| Reserve | Iterations | 8 % |

Rule: no phase is passed without improving on the benchmark. Test cases come from every new OS feature and from the previous agent's catalogue of real failures (loops, sudo, apps in the foreground, polling, claiming things that did not happen).

## Target hardware

The floor is an 8 GB x86_64 laptop with a single memory module, like the HP 15s-fq1xxx (i5-1035G1, DDR4-3200 on one channel). The speeds are estimates based on memory bandwidth; they will be measured in phase 0.

| Profile | Example | Model | Estimated generation |
| --- | --- | --- | --- |
| Minimum | 8 GB, one channel | Qwen3.5-4B Q4 | ~5–7 tok/s |
| Recommended | 16 GB, dual channel (add a SODIMM) | Qwen3.5-4B Q4–Q6 | ~10–14 tok/s |
| Server | ≥ 32 GB, or a 16 vCPU / 64 GB VPS | 35B-A3B Q4–Q8 (Qwen4 on the VPS) | 8.5 to 10 tok/s on the VPS with 4 threads (5 Dec 2026, Qwen4) |

Measured on real hardware (milestone 0, Qwen3.5-4B Q4_K_M, 4 threads):

| Machine | CPU | Prompt reading | Generation | Local model? |
| --- | --- | --- | --- | --- |
| HP 15s-fq1xxx (2019) | i5-1035G1, AVX-512, 7.5 GiB when measured (16 GB since: 15.3 GiB seen on 17 Dec 2026) | 14–24 tok/s | 3.5–4.1 tok/s | Yes (floor) |
| HP 15-ba (old) | AMD A8-7410, AVX without AVX2, 6.7 GiB | ~3 tok/s | ~1.1 tok/s | No: the fixed prompt takes 5 min and a short answer, one minute |

**Hardware limit**: without AVX2 the local model is not usable. OSYR boots and works the same (graphical session, sound, network, voice), but the agent must use a remote provider: the VPS server or a third-party one (`/pair`). Decided with the user (30 Oct): no smaller model is added for these machines.

- The real bottleneck on CPU is processing the prompt, not generating: that is why the fixed prefix is short and stable.
- `llama.cpp` is built with runtime CPU variant selection, so that a single image works from AVX1 to AVX-512 without the SIGILL that happened with the AMD A8.
- The base without the model must take < 1 GB of RAM at idle, to leave ~6 GB for the model and the context in the minimum profile.

## Roadmap

Six milestones, each with a gate that must be met before moving on; the credits are spent in milestone 3, when there is already a system, a CLI and a benchmark to train on.

```mermaid
flowchart TB
    h0["<b>Milestone 0 · The base boots</b><br/>Buildroot x86_64 with a distro kernel, systemd, Wayland + sway<br/>llama-server + Qwen3.5-4B, WarGames theme<br/><i>Gate: boots in QEMU and on the HP 15s</i>"]
    h1["<b>Milestone 1 · osyr CLI and agent v0</b><br/>osyr sys, net, svc, app and ui with the JSON contract<br/>Agent with 8 tools and a prompt of 1,500 tokens at most<br/><i>Gate: basic tasks end to end in QEMU</i>"]
    h2["<b>Milestone 2 · Benchmark and sandbox</b><br/>300–500 tasks with a final-state verifier<br/>Disposable image in containers, hundreds in parallel<br/><i>Gate: measured baseline of the 4B and the 35B</i>"]
    h3["<b>Milestone 3 · Training on Lambda</b><br/>35B teacher, verified data, SFT<br/>Distillation and RL in a sandbox on the 4B<br/><i>Gate: the 4B beats its baseline</i>"]
    h4["<b>Milestone 4 · Software and updates</b><br/>Programs in the box (first version in v0.32.0)<br/>A/B (done in milestone 0, with GRUB) and disk installer (done)<br/><i>Gate: updates and rolls back without losing data</i>"]
    h5["<b>Milestone 5 · Real hardware and version 1.0</b><br/>Tests on both laptops and in VirtualBox<br/>USB image and .ova published with the fine-tuned model<br/><i>Gate: the benchmark passes on the minimum 8 GB profile</i>"]
    h0 --> h1 --> h2
    h2 --> h3
    h2 -- "in parallel" --> h4
    h3 --> h5
    h4 --> h5
```

**First deliverable (milestone 0):** a new repository with a `BR2_EXTERNAL` tree (Buildroot configuration, x86_64 kernel with a distro config, systemd, Wayland + sway, llama.cpp with CPU variants and the WarGames theme) that produces an image and boots in QEMU with `llama-server` serving Qwen3.5-4B. It is built on your Contabo VPS; Lambda is not needed.

## Risks and open decisions

The biggest risk is that Buildroot is meant for embedded systems, not for laptops: drivers, firmware and desktop have to be put together by hand.

**Risks**

| Risk | Mitigation |
| --- | --- |
| PC hardware support (wifi, GPU, audio, suspend) | Start from a distro's kernel config, as you did with kernel #7; full `linux-firmware`; test early on both laptops |
| Browser: Firefox and Chromium are not in official Buildroot | Done another way: WPE WebKit + cog in the base; another browser can be installed in the box. Phase A of [BROWSER-ENGINE-STUDY.md](BROWSER-ENGINE-STUDY.md), v0.69.0 (the assistant uses it since v0.70.0, when the person turns it on): Mozilla's own Firefox ESR, unchanged, as "Other browser", downloaded at first use and kept current outside the image by `osyr-firefox-update` Since v0.77.0 (in preparation) Firefox ESR's source is built outside Buildroot and shipped in the base as OSYR Browser (`package/osyr-browser`). |
| A/B on PCs with BIOS and UEFI | Done without RAUC: GRUB + `grubenv`, trial boot and rollback; tested in QEMU (BIOS and UEFI) and on the HP 15-ba (UEFI; first taken for BIOS, corrected on 4 Dec in MILESTONE-0, "Old laptop") |
| The 4B does not reach the expected level | The benchmark will tell early; plan B: recommended 16 GB profile with a larger model |
| Lambda credits with an expiry date | ~12 months left: milestones 0–2 in the first 4–5 months and training from then on |

**Open decisions**

- [x] Lambda credits: about 12 months left.
- [x] Language of the agent and of the `osyr` CLI: Python.
- [x] Graphical environment: Wayland (sway).
- [x] Distribution: USB image (`osyr.img.xz`, BIOS and UEFI) with a disk installer, `osyr.ova` for VirtualBox and, experimental and not tested on Hyper-V yet, `osyr.vhdx.zip` (a dynamic VHDX, 32 GiB, for Hyper-V Generation 1 and 2; v0.61.0). There is no ISO.
- [ ] Falken applications, which tools are offered in a turn: every capability is a tool of its own, and Notes alone adds about 1,700 tokens to the prompt (measured 4 Dec 2026). With several applications a small model cannot be given all of them at once. To decide when the second application is written: all the tools of the applications named or used in the conversation and one line for each of the others, or a first step that chooses the application. Planned in [APPS-PLAN.md](APPS-PLAN.md) (6 Dec 2026): measured first, before Agenda.
- [ ] The user's files next to the applications' tools: with Notes on offer the 4B reads a named file with the shell and the Qwen3.6 35B looks for it in the notes first (4 Dec 2026, seven older families of 10: 44 of 70 with Notes against 56 without for the 4B, 54 against 64 for the 35B; the Qwen4-35B does not lose, 65 against 64). Rewording the system prompt did not mend it. To try next: the files commands as tools of their own (`files_find`, `files_read`, `files_list`) when applications are offered, and a hint when `files find` finds nothing. Numbers in [TRAINING-LOG.md](TRAINING-LOG.md), 4 Dec.

## Sources

- [Buildroot user manual](https://buildroot.org/manual.html)
- [Buildroot FAQ: why there are no binary packages](https://lists.buildroot.org/pipermail/buildroot/2014-January/388701.html)
- [Buildroot: llama-cpp updated to b8117 (March 2026)](https://lists.buildroot.org/pipermail/buildroot/2026-March/799169.html)
- [systemd-sysext (manual)](https://www.freedesktop.org/software/systemd/man/260/systemd-sysext.html)
- [RAUC: examples and integration](https://rauc.readthedocs.io/en/stable/examples.html) (evaluated; OSYR's A/B does not use it)
- [A/B boot on x86 with QEMU (Mind)](https://mind.be/blog/2025/06/25/qemu-a-b-boot-x86-part-3.html)
- [Qwen3.5-4B](https://modal.com/library/qwen/qwen3-5-4b)
- [Qwen3.6-35B-A3B](https://docs.sglang.io/cookbook/autoregressive/Qwen/Qwen3.6)
- [Lambda pricing](https://www.lambda.ai/pricing)
