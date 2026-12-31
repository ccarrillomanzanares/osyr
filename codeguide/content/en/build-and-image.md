---
id: build-and-image
title: The build: from this repository to an image
short: Build & image
summary: How Buildroot, the defconfig, our packages and the post-build scripts turn this repository into osyr.img, and which checks stop a bad build.
order: 10
kind: piece
files:
  - Makefile
  - Config.in
  - external.desc
  - external.mk
  - configs/osyr_x86_64_defconfig
  - board/osyr/post-build.sh
  - board/osyr/post-image.sh
  - board/osyr/genimage.cfg
  - board/osyr/busybox.fragment
  - board/osyr/kernel/
  - board/osyr/users.txt
  - board/osyr/permissions.txt
  - package/
  - models/
  - scripts/download-model.sh
  - scripts/per-package-stale.py
  - scripts/disk-guard.sh
  - scripts/weekly-review.py
  - scripts/weekly-build.py
  - scripts/weekly-guard.py
  - scripts/weekly/
  - browser-build/
  - scripts/check-osyr-browser.py
commit: 5207964c
---

## Why this piece exists {#why}

OSYR is not a program that you install on another Linux. It is a whole operating system: a kernel, a few hundred
programs, the files in `/etc`, and the model that answers you. All of that has to end up in one disk image, `osyr.img`,
that you can copy to a USB stick or write to a disk. And it has to end up the same every time, on any machine that
builds it, so that "the image of version 0.60.0" means one exact thing.

OSYR does not do this from scratch. It uses **Buildroot**, an existing tool that builds a small Linux system from
source code: it downloads each program, compiles it with one shared compiler, and puts the results in a folder that
becomes the root of the new system. This repository is [[glossary#buildroot|Buildroot]]'s **external tree** (`BR2_EXTERNAL`): a folder of
our own additions that sits beside Buildroot and does not change it. Buildroot itself is not stored here. The
Makefile downloads one fixed version of it (`BR_VERSION`, 2026.08.1) into `build/buildroot` the first time.

Everything the build produces goes to `build/output`, which is not part of git. What the repository holds is the
recipe, in these pieces:

| Piece | What it says | Where |
| --- | --- | --- |
| The chosen options | which architecture, kernel, packages and image layout | {{file:configs/osyr_x86_64_defconfig}} |
| Our own packages | programs Buildroot does not have, or has in another form | {{dir:package/}}, {{file:Config.in}}, {{file:external.mk}} |
| Our files | everything that lands in the system as it is: configs, scripts, units | `board/osyr/rootfs-overlay/` (the overlay) |
| Our checks and fixes | what runs on the finished root, before it is packed | {{file:board/osyr/post-build.sh}} |
| The disk layout | how the root and the boot partition become one image | {{file:board/osyr/genimage.cfg}}, {{file:board/osyr/post-image.sh}} |

## Starting a build: the Makefile {#makefile}

The {{file:Makefile}} is a thin layer of shortcuts over Buildroot. The ones that matter here:

| Command | What it does |
| --- | --- |
| `make` | Runs `scripts/disk-guard.sh`, then Buildroot with `-j` set to the number of cores (`JOBS`). The first time, it also configures. |
| `make model` | Runs {{file:scripts/download-model.sh}}: downloads the models into `models/` (see the section "Models" below). |
| `make menuconfig`, `savedefconfig`, `linux-menuconfig` | Buildroot's own menus, to change the configuration. |
| `make qemu`, `make qemu-uefi` | Boots `osyr.img` in QEMU (a virtual computer), BIOS or UEFI. |
| `make test`, `test-native`, `test-vm`, `test-install` | Run `tests/run.py`: see [[tests-and-bench]]. |
| `make prune` | Only frees disk (see "Free disk space" below). |
| `make clean` | Deletes `build/output`, not the downloaded Buildroot. |

The build reads the file `build/output/.config`. That file is made from the [[glossary#defconfig|defconfig]], and the Makefile makes it
again whenever {{file:configs/osyr_x86_64_defconfig}} is newer. A comment in the Makefile says why: a package enabled
in the defconfig once did not reach the image because the old `.config` was kept.

## The defconfig: the choices {#defconfig}

A **defconfig** is the short form of a Buildroot configuration: only the options that differ from the defaults.
{{file:configs/osyr_x86_64_defconfig}} is read top to bottom as the list of decisions. The main ones:

- **Baseline x86-64.** The system is compiled for the plainest 64-bit PC, so it starts on any 64-bit computer. The
  speed of the AI comes from another place: see llama.cpp in [[build-and-image#externalmk|external.mk]].
- **systemd** as the init system (`BR2_INIT_SYSTEMD`), the program that starts every service.
- **Hardening of the build:** position-independent programs, full RELRO, strong stack [[glossary#protector|protector]] and fortify level 2
  (`BR2_PIC_PIE`, `BR2_RELRO_FULL`, `BR2_SSP_STRONG`, `BR2_FORTIFY_SOURCE_2`). Buildroot's defaults already gave most
  of them; they are written down so that a new default cannot remove one without a visible change.
- **One folder per package** (`BR2_PER_PACKAGE_DIRECTORIES`): Buildroot builds several packages at the same time,
  each in its own copy of its dependencies. This is fast and it causes the one problem that the build has to guard
  against: see [[build-and-image#stale|Stale copies]].
- **Kernel 6.18.10**, with our configuration (next section), **GRUB** for BIOS and UEFI, and the **ext4 root** of
  7168 MB (`BR2_TARGET_ROOTFS_EXT2_SIZE`) labelled `osyr-root`.
- **Where our own files come in:** `BR2_ROOTFS_OVERLAY` (the overlay), `BR2_ROOTFS_USERS_TABLES` ({{file:board/osyr/users.txt}}),
  `BR2_ROOTFS_DEVICE_TABLE` (Buildroot's table and {{file:board/osyr/permissions.txt}}), and the two scripts
  `BR2_ROOTFS_POST_BUILD_SCRIPT` and `BR2_ROOTFS_POST_IMAGE_SCRIPT`.
- **Bracketed paste** in [[glossary#readline|readline]] (`BR2_PACKAGE_READLINE_BRACKETED_PASTE`), so that a pasted
  line break does not run a command ([[desktop#editkeys]]).
- **Locales:** seven languages are generated (`BR2_GENERATE_LOCALE`), the same seven as the rest of OSYR.
- **The browser** ([[build-and-image#browser|OSYR Browser]]): `BR2_PACKAGE_OSYR_BROWSER` and
  `BR2_PACKAGE_OSYR_BROWSER_EXT`, the libraries it needs that the image lacked (GTK 3 with Wayland and X11, three small
  X libraries, GTK's Adwaita icons), the vault's PKCS#11 module for personal certificates
  (`BR2_PACKAGE_OSYR_VAULT_PKCS11`), and `BR2_STRIP_EXCLUDE_DIRS`, so that Buildroot's strip leaves the browser's
  folder as it was pinned.
- **Libraries the old browser engine used to bring** (v0.77.0): `cog` and WPE WebKit, the engine of the browser OSYR
  had before, left the configuration. Some of their libraries were also used by other programs, so four are now named:
  `BR2_PACKAGE_NGHTTP2` (HTTP/2) and `BR2_PACKAGE_LIBPSL` (the public suffix list, which says which cookies a site may
  set) for `curl` and `git`, `BR2_PACKAGE_BROTLI` (compression: `curl`, `git`, the WOFF2 fonts of FreeType, GnuTLS,
  libass) and `BR2_PACKAGE_DAV1D` (AV1 video in `ffmpeg` and `mpv`).
- **A tool for the tests** (`BR2_PACKAGE_HOST_OSYR_QJS`): {{dir:package/osyr-qjs/}} builds a small JavaScript shell
  for the build machine only (QuickJS behind `osyr-qjs.c`, installed as `build/output/host/bin/osyr-qjs`; nothing goes
  into the image). The JavaScript of the browser's extension is tested in it ([[tests-and-bench]]).

## The kernel configuration {#kernel}

The Linux kernel has thousands of options. {{dir:board/osyr/kernel/}} holds two files:

- `kernel_base.config`: a complete configuration (about 10,000 lines), Ubuntu's own configuration for 64-bit PCs
  (kernel 6.11), generated from Ubuntu's files and not edited by hand. Its drivers are **modules**, driver files that
  the kernel loads when it sees the hardware.
- {{file:board/osyr/kernel/osyr.fragment}}: only what OSYR changes on top, with the reason beside each line.
  Buildroot merges the fragment over the base (`BR2_LINUX_KERNEL_CONFIG_FRAGMENT_FILES`).

The fragment's rule is written at its top: drivers are not listed there, except what is needed to mount the root
**without an initramfs** (the small first system that other Linux versions use to find the disk). OSYR has none, so
whatever finds the disk must be part of the kernel itself: SATA, NVMe, USB storage, the USB controllers, ext4 and
VFAT. The comments record the failures that taught this ("a root on a USB stick never shows up" without `xhci-pci`).
The rest of the fragment is of three kinds: speed settings for the local AI (voluntary preemption, 1000 Hz,
huge pages on request), the pieces the security of the system relies on ([[glossary#fscrypt|fscrypt]] for the encrypted homes, dm-crypt,
[[glossary#seccomp|seccomp]]), and "hardening that costs nothing" (no FireWire, no `/proc/kcore`, strict DMA, no debugfs).

**Hyper-V (experimental).** Since v0.61.0 the fragment has a block for running OSYR as a guest of Microsoft Hyper-V; the project has not tested it on a real Hyper-V. The base configuration comes from Ubuntu, where `CONFIG_HYPERV` is a three-state option (off, module, built in); here it is a yes/no option, so the base's Hyper-V `=m` lines were silently dropped. The fragment sets `CONFIG_HYPERV=y` (this gives VMBus, the bus Hyper-V uses to show devices to the guest) and builds in the synthetic SCSI disk (`CONFIG_HYPERV_STORAGE=y`): with no initramfs, the disk driver must be part of the kernel. That needs `CONFIG_SCSI_FC_ATTRS=y` as well, because the kernel's rules forbid the one to be built in while the other is a module. Network, keyboard, mouse, video (`hyperv_drm`; the older framebuffer driver is off), shutdown and time sync, memory ballooning, PCI and vsock stay modules that udev loads. `scripts/publish.sh hyperv` makes the download from the published image ([[updates#publishing]]).

## Our own packages {#packages}

Buildroot knows hundreds of programs. The ones it does not have, or has in another shape, are in {{dir:package/}}:
one folder per program, about thirty of them ([[glossary#greetd|greetd]], llama-cpp-asr, sherpa-onnx, [[glossary#swaylock|swaylock]], [[glossary#baresip|baresip]] and more). This
chapter explains how a package is made; what each one is for is explained by the chapter that lists it.

A package is a small folder, for example {{dir:package/greetd/}}:

- `Config.in`: the menu entry (`BR2_PACKAGE_GREETD`), its help text and what it needs (`depends on`, `select`).
- `greetd.mk`: the recipe. It names the version, where to get the source (`GREETD_SITE`), the licence, the
  dependencies, and ends with a line that says what kind of package it is (`generic-package`, `cargo-package`...).
  The recipe may add steps, as `osyr-pam-home.mk` does with `OSYR_PAM_HOME_BUILD_CMDS`.
- `greetd.hash`: the checksum of the downloaded source. Buildroot refuses a download that does not match.
- Sometimes patches (`0001-...patch` files in the package folder). `llama-cpp-asr` has none: it builds only the server, in its own prefix `/opt/asr`.

A package whose source is in this repository uses `SITE_METHOD = local`: {{dir:package/osyr-pam-home/}} builds the C
file in its own `src/` folder.

Two files make Buildroot see the folders. {{file:Config.in}} lists every package's `Config.in` in one `source` line each,
and it must be edited by hand when a package is added (its first comment says so). {{file:external.desc}} gives the
tree its name, `OSYR`, which is what the variable `BR2_EXTERNAL_OSYR_PATH` is made from. A package is then turned on by
one `BR2_PACKAGE_..=y` line in the defconfig.

## external.mk: changing Buildroot's own packages {#externalmk}

{{file:external.mk}} is read by Buildroot after all package recipes. It first includes every `package/*/*.mk` of ours,
and then adds options to packages that Buildroot already has, without copying them. Its changes:

- **llama.cpp** (the program that runs the model) is built with `GGML_CPU_ALL_VARIANTS` and `GGML_BACKEND_DL`: instead
  of one program, it ships a family of small libraries, one for each CPU generation (AVX1 on an old AMD, AVX-512 on a
  new Intel). At start, the program picks the fastest that the CPU can run. This is how a baseline build is still fast.
  The Vulkan (graphics card) backend needs the shader compiler `host-shaderc`, which `external.mk` also orders.
  [[model-server]] explains how the model then runs.
- **llama-server's checkpoints** (v0.72.0): `LLAMA_CPP_OSYR_CHECKPOINTS`, a post-patch hook, applies the
  patches in {{dir:board/osyr/patches/llama-cpp}} (one today: a slot's context checkpoints are dropped together with its prompt) with Buildroot's `APPLY_PATCHES`, the same
  way the other patch folders under `board/osyr/patches/` are applied. A llama.cpp built before the patch existed needs `make llama-cpp-dirclean`. What the patch fixes is in
  [[model-server#saved-prompts]].
- **foot** (the terminal): `FOOT_OSYR_URL_LABELS`, a post-patch hook of the same kind, applies the four patches in
  {{dir:board/osyr/patches/foot}}: two for the jump labels of URL mode ([[desktop#small]]) and two for copying and for
  selecting with the mouse ([[desktop#editkeys]]). A foot built before them needs `make foot-dirclean`.
- **wmenu** (the prompts at the top of the screen): `WMENU_OSYR_KEYMAP` applies the two patches in
  {{dir:board/osyr/patches/wmenu}}: one so that it does not crash when the keyboard that started it is gone, one for
  the editing keys ([[desktop#editkeys]]). An older build needs `make wmenu-dirclean`.
- **bash**: `BASH_OSYR_SYSTEM_BASHRC` applies {{dir:board/osyr/patches/bash}}, which makes every interactive shell
  read `/etc/bash.bashrc`. It goes with the defconfig's `BR2_PACKAGE_READLINE_BRACKETED_PASTE`; an older build needs
  `make bash-dirclean` and `make readline-dirclean`.
- **SQLite** with full-text search (`-DSQLITE_ENABLE_FTS5`), which document search needs and Buildroot does not offer.
- **CUPS and SANE** (printing and scanning) are cut down after install: web pages, backends and the network scanner
  daemon are deleted, leaving only driverless printing and scanning.
- **Firmware** for one wifi chip is added to Buildroot's list.

## OSYR Browser: built apart, pinned by hash {#browser}

OSYR's browser is **OSYR Browser**, our own build of the source of Mozilla's Firefox ESR (its long-term releases), under
OSYR's name and artwork. It is not associated with or endorsed by Mozilla. Buildroot does not compile it: it has its own
recipe, {{dir:browser-build/}}, and the image build only installs the result.

- **The recipe.** {{file:browser-build/build.sh}} builds inside a container. It checks Mozilla's OpenPGP signature of
  the source against a pinned key, then the SHA-512; the compilers it downloads are pinned in
  `browser-build/toolchains.lock`. The patches in {{dir:browser-build/patches}} and the files in
  `browser-build/branding/osyr/` change the name, the artwork and some defaults. The result is a tarball,
  `osyr-browser-<version>-<number>.tar.xz`, and a `.json` that says what it was built from. `browser-build/README.md`
  has the details, and lists where Mozilla's marks remain.
- **The package.** {{file:package/osyr-browser/osyr-browser.mk}} names Mozilla's version
  (`OSYR_BROWSER_MOZILLA_VERSION`, 153.9.0esr) and our number (`OSYR_BROWSER_RELEASE`, 4). Buildroot looks for the two
  files in its download folder and then on `https://ccmai.org/osyr/releases/browser`, and refuses them unless their
  SHA-256 match `osyr-browser.hash`. The browser goes to `/usr/lib/osyr-browser`, with no link in `/usr/bin` (OSYR's
  launcher starts it); `release.json`, the licence (MPL-2.0) and a note saying where the source is go to
  `/usr/share/osyr/browser/`.
- **Falken's extension.** {{file:package/osyr-browser-ext/osyr-browser-ext.mk}} packs
  `package/falken-browser-ext/firefox/src` and `reader.js` into one XPI with
  {{file:package/falken-browser-ext/firefox/pack.py}}, the same bytes on any machine, and puts it in the browser's
  `browser/extensions/` folder. It does not depend on the browser's package: with one folder per package, a dependency
  would bring an old copy of the whole browser along. `falken-browser-ext` itself is no longer a package, only these
  sources ([[falken-apps#firefox]]).
- **The check.** {{file:board/osyr/post-build.sh}} then runs {{file:scripts/check-osyr-browser.py}} (step 8 of
  [[build-and-image#postbuild|the checks]]).

## The overlay and the two tables {#overlay}

The **overlay** is a folder, `board/osyr/rootfs-overlay/`, copied over the root of the new system after all packages
are installed. A file at `rootfs-overlay/etc/foo` becomes `/etc/foo`. Almost every OSYR program, unit, setting and
page is in the overlay. For this reason the other chapters of this guide show those files as they are on a running
system.

Two tables handle what a file copy cannot say:

- {{file:board/osyr/users.txt}} lists the accounts and groups of the image, one line each: name, uid, group, gid,
  password, home, shell, extra groups. It makes the USB stick's one person, `osyr`, with fixed number 1000 (a number
  below 1000 would make logind treat it as a system account); the group `osyr-people`, number 990, which every
  person of the computer joins ([[people-and-homes]]); the screen's account `osyr-greeter`, with no password, no
  home and no shell ([[login-and-session]]); and the wifi finder's account `osyr-wififind`, a system account in no group (a D-Bus policy file lets it call only what it uses), also with no password, home or shell ([[everyday-tools#wififind]]); and `osyr-firefox`, number 971, the account of the browser installer of v0.69.0 to v0.76.0 (the browser is in the image now): it still owns `/home/.osyr/firefox`, which the previous system slot needs if the computer goes back to it. Nobody is in the `audio`, `video` or `render` groups: the person on
  screen gets the sound card, camera and GPU from logind.
- {{file:board/osyr/permissions.txt}} sets owners and modes. The build runs without root, so it cannot `chown`; the
  table is applied when the image is packed. It makes `unix_chkpwd` setuid (the screen lock needs it), keeps the
  diagnostic token readable by the people only (group 990), makes the USB person's home 0700, and **removes setuid** from
  programs that do not need it (`chfn`, `chage`, `newgrp`, BusyBox itself, `passwd`...). Each line carries its reason.
  `tests/hardening_cases.py` reads the list.

{{file:board/osyr/busybox.fragment}} is the same idea for BusyBox, the small set of basic commands: it turns on
`chpasswd` (the first-start program sets a password without putting it on a command line) and `tar` with
`-z`, `-j` and `-J`, because people and models type `tar -czf` first.

## post-build.sh: the checks on the finished root {#postbuild}

Buildroot runs {{file:board/osyr/post-build.sh}} once the root folder is complete and before it is packed. It does two
jobs: it finishes the system, and it **stops the build when something is wrong**. The checks exist because each one
caught a real image that was built wrong. Roughly in the order of the script:

1. **Line ends and modes.** Scripts edited on Windows can arrive with CRLF line ends, and their first line then fails.
   The script removes `\r` from the `osyr` programs, the Python files of the `osyr` package and the shell profile, and
   only then sets the executable bit. Compiled programs are skipped in this pass: removing 0x0d bytes broke one in
   versions 0.54 and 0.55. Stale `__pycache__` folders are deleted. It also installs `scripts/sign-release.sh` as
   `/usr/lib/osyr/sign-release.sh` ([[updates#publishing]]). It also deletes the files of the old browser updater (gone in v0.77.0) that a build folder kept from an earlier version would still hold, because the overlay is copied over the target without deleting. It then **stops the build if the old browser engine
   is still in the target** (`cog`, `cogctl`, `WPEWebDriver`, `libcog*`, `libwpe*`, `libWPE*` or `wpe-webkit-*` under
   `/usr/bin` or `/usr/lib`). Buildroot does not delete the files of a package taken out of the configuration, so a
   build folder made before v0.77.0 cannot be reused: the first build is from a clean target (`make clean`, then
   `make`).
2. **The shell files of every person.** It copies `usr/share/osyr/skel/` to `/home/osyr` (the USB person) and to
   `/etc/skel` (what each new person's home starts with). It stops if `/etc/skel/.bash_profile` is missing. See
   [[install-and-first-start]].
3. **llama.cpp's CPU variants** are moved into `/usr/lib/ggml`, where the program looks for them. If none is found it
   warns that `external.mk` should be checked.
4. **The models** (see [[build-and-image#models|Models]]). The speech model is checked: the script reads the file names and SHA-256 sums pinned in `scripts/download-model.sh` and copies both files to `/usr/share/osyr/models/stt`. If one is missing or has the wrong sum, the build stops, because an image without them cannot listen at all. `OSYR_NO_STT=1` builds a development image without them, with a warning.
5. **SQLite has FTS5.** If the library has no `fts5vocab`, the build stops.
6. **systemd was built with ACL.** The check looks for ` +ACL ` in systemd's library and for the `uaccess` rule in
   `73-seat-late.rules`. Without them nobody has sound, camera or GPU. The build stops otherwise.
7. **No stale copies** of any rebuilt package: it runs `scripts/per-package-stale.py` and stops if it fails.
8. **OSYR Browser is complete.** If the browser is enabled, the script makes `/usr/lib/osyr-browser` the unpacked package again (Buildroot's RPATH step had rewritten one library), keeping Falken's XPI, and runs {{file:scripts/check-osyr-browser.py}}. The build stops if the folder is not exactly that; if a library or a symbol version the browser needs is missing (also those it loads only while running, for picture, sound and video); if the extension, `release.json`, the policy file or the native messaging manifest is missing or does not agree with the rest; or if the vault's PKCS#11 module is not set up.
9. **/home holds only `osyr`.** The target's `/home` may contain only the USB person's folder. Anything else is a
   leftover (a test program once wrote a stray folder there and it went into an image), and the build stops naming it. The
   check only looks; it deletes nothing (`tests/buildchecks_cases.py`). The same check stops the build for an unexpected entry at the top of the target (a stray folder such as an empty `/h`, or a hidden one; only what Buildroot and this tree put there is allowed) and for any `/run/user` folder, since nobody's session folder is shipped.
10. **Font folders are dated now**, so that the font cache of each person is read again after an update.
11. **The version.** It reads the newest entry of `web/changelog.html` (for example `v0.60.0`). If the commit carries a
   `v*` tag that is a different number, the build stops: there is one source of truth. It writes the version,
   the commit, the date and whether the tree was clean (`DIRTY=`) into `/etc/osyr/build-info`, and puts
   OSYR's name and version into `os-release`. The code updater starts from that commit ([[updates]]).
12. **The diagnostic token.** If `local/diag.token` exists (it is not in git) it is installed; if not, an empty file is
    made and the script warns that reports cannot be uploaded.
13. **Sound.** Links that start PipeWire (the sound server) with each person's session, and the old PulseAudio daemon
    switched off.
14. **Services and safety.** It enables the model service, the cleaning of linger files, `cron`, the network and
    Bluetooth services; masks the printing socket (found open in a test); makes `/etc/resolv.conf` point at
    systemd-resolved; writes a firewall rule so that only Avahi may send mDNS; makes SSH keys-only and without root
   login, should it ever be turned on (it is off); and makes sure `sudo` reads `/etc/sudoers.d`.
15. **GRUB.** It deletes Buildroot's generic `grub.cfg`, which confused the search for ours.
16. **The kernel's options.** It copies the `CONFIG_` lines of the built kernel to `/usr/share/osyr/kernel.config`, so
    an update or rollback can refuse a system whose kernel cannot open the encrypted homes ([[updates]]).
17. **GRUB for the internal disk.** With `grub-mkimage` it builds a second GRUB, for BIOS and for UEFI, that looks for
    `/osyr/grub/grub.cfg` instead of the USB stick's `/boot/grub/grub.cfg`. They end up in `/usr/lib/osyr/boot`, and
    `osyr-install` copies them to the disk. With both a stick and an installed disk plugged in, each boots its own
    system. See [[boot-and-slots]] and [[install-and-first-start]].

## Models downloaded at build {#models}

A computer with no network must still have an assistant, so the models are **inside the image**. They are too large
for git (`.gitignore` leaves them out), so they live in the folder {{dir:models/}}, where only a `.gitkeep` is tracked.

{{file:scripts/download-model.sh}} (`make model`) fills it:

- the language model, Qwen3.5-4B in Q4_K_M, and its vision file, saved as `Qwen3.5-4B-mmproj-F16.gguf`, from
  Hugging Face;
- the speech recognition model, Cohere Transcribe 2.0 Nano: the decoder (Q4_K_M, 54 MB) and the audio encoder (`mmproj-...Q8_0.gguf`, 383 MB) in `stt/`, pinned to one commit of the ggml-org repository and checked by SHA-256;
- the embedding model for document search (`embed/granite-embedding-107m-multilingual-Q8_0.gguf`);
- one Piper voice for each of the seven languages, in `piper/<language>/`, chosen with licences that allow any use.

Its function `get` skips a file that is already there, resumes with `curl -C -`, and when it has a checksum
(`sha256`) deletes the download if it does not match. The Piper voices carry their checksums in the list `PIPER_VOICES`.

The image ships **one** agent model: the one `etc/osyr/llama.conf` names in `MODEL=` and `MMPROJ=`. At this commit it is
the fine-tuned `Qwen3.5-4B-osyr-p5-Q4_K_M.gguf`, which `make model` does not download (it comes from the training
runs). If the named model is not in `models/`, `post-build.sh` copies whatever `.gguf` files it finds and prints a
warning, and the model service picks one by itself. The agent model is the largest part of the image. See
[[model-server]].

## Stale copies in per-package folders {#stale}

With one folder per package, each package builds in a copy of its dependencies. When Buildroot rebuilds a library, it
renews the library's own folder, but every package that depends on it keeps the **old** copy. At the end Buildroot
merges all folders into the final root, in alphabetical order, so the last package's old copy can win. This happened:
SQLite without FTS5 shipped in two versions; and systemd was rebuilt with ACL support, but the image took the old
copy that 59 other packages still held, so the test image had no microphone and no camera.

{{file:scripts/per-package-stale.py}} finds this. It reads each package's list of installed files, and for every
file that exactly one package installed, compares it with the copy in each other package's folder. A different file,
or a different kind of thing, is old. It prints each one and exits with 1. With `--fix` it replaces the old file with
the owner's file (as a new file: the folders share files by hard links, and writing through one would change the
others). It never writes through a link that leads out of the folder. It checks only the target, because only the
target reaches the image. After `--fix`, run `make` again.

## Free disk space {#guard}

A full build uses about 80 GB, and the disk once filled in the middle of a build. {{file:scripts/disk-guard.sh}} runs
before every `make`:

1. It deletes what can be made again and is no longer used: build folders of packages that are gone or changed
   version (found with Buildroot's `show-info`), older images in `build/` that are neither the published one nor the
   current one, copies of previous releases except the last, old web copies except the last three, and the work
   folders of an interrupted VirtualBox conversion.
2. It requires free space: `OSYR_MIN_FREE_GB`, 30 GB when `build/output/build` exists, 100 GB for a build from scratch.
   If there is less, the build does not start and the script lists the largest items.

`make prune` runs only step 1.

## The weekly build {#weekly}

*New in v0.72.0: scripts of the project; nothing in the image depends on them.* Two
programs run on the build server, as user units of the build account (units in {{dir:scripts/weekly/}}; nothing
installs them, `docs/WEEKLY-BUILD.md` says how to turn them on and off). They are not part of the image. The
design is in that document; this is the map of the code.

- {{file:scripts/weekly-review.py}} runs every day at 06:00 (`osyr-weekly-review.timer`). For each package of the image
  and for what OSYR pins outside Buildroot (Buildroot itself, the kernel, OSYR Browser, the models) it gets the
  version from Buildroot's own `make show-info` in a scratch folder, the newest upstream version and the known CVEs,
  and writes `review.json` and `review.txt` in `~/.local/state/osyr-weekly`. It only reads the tree. With
  `--mail-on-change` it mails only when something new needs attention.
- {{file:scripts/weekly-build.py}} runs on Sundays at 23:00 (`osyr-weekly-build.timer`). It applies only **safe**
  updates by itself: a Buildroot point release of the same series whose signed git tag verifies against the keys listed in
  {{file:scripts/weekly/trusted-signers.txt}} and whose new tree changes no option, package, licence or hash we rely
  on, and a kernel patch level whose sha256 comes from kernel.org's signed list. Everything else is only reported as
  "needs a person". It works on a branch `weekly-YYYYMMDD`, builds, boots the image in QEMU, and mails the report.
  If anything fails it builds the folder back to the last good commit. It never publishes, signs, pushes or merges.
- **OSYR Browser** is the third kind of safe update: a newer ESR release with the same major number, or a change in
  `browser-build/`. The Sunday job builds it first, in a container without root
  ({{file:scripts/weekly/osyr-weekly-browser.service}}), then commits the new version and SHA-256 sums in
  `package/osyr-browser/`. A new major series, or a version missing from `toolchains.lock`, waits for a person. When the
  browser cannot be built, the image keeps the previous one and the report says so.
- {{file:scripts/weekly-guard.py}} is the small piece the rest of the repository calls: it says whether the weekly
  build holds the build folder (a lock in the state folder, and the file `build/WEEKLY-BUILD-RUNNING`, which stays when a
  run dies). `scripts/publish.sh` calls it for `img`, `vbox` and `hyperv` ([[updates#publishing]]) and `tests/run.py`
  for `vm`, `install` and `all` ([[tests-and-bench#qemu]]); both stop with the reason when it exits 1. The weekly
  build's own boot check passes the run's token (`OSYR_WEEKLY_TOKEN`), which the mark carries.

:::why
A build from scratch takes hours and rewrites `build/output`, the folder the publishing script and the image tests also
use. One lock and one visible mark make "nobody else uses the folder meanwhile" a rule of the code, not a habit, and a
run that died leaves the mark, so the folder is not trusted until a person has looked.
:::

## post-image.sh and genimage: the image {#image}

At the end, Buildroot has the ext4 root file (`rootfs.ext4`) and runs {{file:board/osyr/post-image.sh}}. It prepares the
boot partition, then calls Buildroot's `genimage` tool with {{file:board/osyr/genimage.cfg}}:

- The boot partition holds Buildroot's GRUB for UEFI, the kernel `bzImage`, and OSYR's `grub.cfg` with `@ROOT@`
  replaced by `PARTUUID=a105a105-02` (the disk signature plus partition 2). The `grub.cfg` is written to **two
  places**, `/boot/grub/` for BIOS and `/EFI/BOOT/` for UEFI: with only Buildroot's, UEFI gave a black screen.
- `genimage.cfg` makes one disk image that starts on both BIOS and UEFI (hybrid): GRUB's first sector (its first 440
  bytes only, so the disk signature and the partition table are not touched), then GRUB's core in the gap before the first partition, a 64 MB FAT partition `OSYR_EFI`
  (type 0xEF) at 1 MB, and the ext4 root as partition 2.

The result is `build/output/images/osyr.img`. What `grub.cfg` does at start is in [[boot-and-slots]]. Publishing the
image and signing it is another job ([[updates]]); so is the VirtualBox appliance, which `scripts/publish.sh` makes.

:::why
Everything that can be checked while building is checked there, and the build stops. An image that is wrong in a
quiet way (no full-text search, no sound, an old copy of a library) is far more expensive to find on a computer than to
reject here. Most checks in `post-build.sh` carry a comment with the failure that caused them.
:::
