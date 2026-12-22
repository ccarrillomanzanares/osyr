# The weekly build

Decided by the owner on 22 Dec 2026: a scheduled task reviews every package of the OS base, and on Sunday nights
from 23:00 builds the updated OSYR completely. This page says what it does, what it never does, how to turn it off
and how to read its report.

Two programs and four systemd user units do it:

| What | When | Touches |
|---|---|---|
| `scripts/weekly-review.py`: the package review | every day at 06:00 (`osyr-weekly-review.timer`) | only its own folder, `~/.local/state/osyr-weekly`; it reads the tree and Buildroot |
| `scripts/weekly-build.py`: the Sunday build | Sundays at 23:00, Madrid time (`osyr-weekly-build.timer`) | the tree `~/osyr`, `build/buildroot` and `build/output` |

The units are in `scripts/weekly/`. Nothing installs them: see "Turning it on".

## The review

For every package in the image (and the build tools), the review lists:

- its version, from Buildroot's own `make show-info` with our defconfig. It runs in a scratch output folder of its
  own, so the build folder is only read, never written;
- the newest version upstream, and the newest of the same stable line (`2.4.69` -> `2.4.71`, not `2.5.0`). For
  Buildroot's packages it asks release-monitoring.org the way Buildroot's `pkg-stats` does (that script cannot run
  here: it needs `aiohttp`, which the server does not have). For OSYR's own packages in `package/` it lists the
  tags of their git repository;
- the known CVEs. It uses Buildroot's own matcher (`support/scripts/cve.py`) on the copy of the NVD that Buildroot
  uses (github.com/fkie-cad/nvd-json-data-feeds). The copy is a shallow clone in the state folder, a few GB. It is
  made only when at least `OSYR_WEEKLY_NVD_MIN_FREE_GB` (50) GB are free. On 22 Dec 2026 the disk had 42 GB free,
  so the CVE check says "not checked" until someone frees space or lowers that number.

It also covers what OSYR pins outside Buildroot's packages:

- **Buildroot itself**: `BR_VERSION` in `Makefile` (2026.08.1), against the tags of its stable branch;
- **the kernel**: `BR2_LINUX_KERNEL_CUSTOM_VERSION_VALUE` in the defconfig (6.18.10), against kernel.org's
  `releases.json`. Until the first kernel update, **the kernel download is not checked at all**: Buildroot has no
  hash for a custom version (the build logs say "WARNING: no hash file for linux-6.18.10.tar.xz");
- **Firefox ESR**: the image does not carry Firefox. It carries a floor (`usr/share/osyr/firefox/min-version`),
  and the computer downloads Firefox itself. The review shows the floor next to Mozilla's current ESR;
- **the models**: the files `scripts/download-model.sh` fetches, with their pinned sha256. Their versions are not
  checked: a model changes only when a person decides it;
- **Python wheels**: the tree pins none today. The review would list any it finds.

Output: `~/.local/state/osyr-weekly/review.json` (everything) and `review.txt` (a short text). With
`--mail-on-change`, as the daily unit runs it, it mails only when there is a new safe update or a new CVE since the
previous review. Run it by hand any day:

```sh
scripts/weekly-review.py              # full
scripts/weekly-review.py --no-cve     # quicker, about a minute
scripts/weekly-review.py --offline    # no network: says what it could not check
```

## Safe updates and "needs a person"

The Sunday build applies only **safe** updates by itself. There are two kinds:

1. **A Buildroot point release of the same stable series** (2026.08.1 -> 2026.08.3). All of these must hold:
   - Its git tag is signed by a key listed for `buildroot` in `scripts/weekly/trusted-signers.txt`. The signature
     is checked with `gpgv` against the keyring a person made (see "Setting it up").
   - The new tree takes our defconfig without losing any option we set.
   - No package enters or leaves the image.
   - No licence of a package in the image changes.
   - No hash changes for a file whose name did not change (that would mean a file was published again under the
     same version).

   After that, Buildroot itself checks every download against the `.hash` files of that signed tree, as it always
   does.
2. **A kernel patch level of the same series** (6.18.10 -> 6.18.70), when the series is not end of life. The
   tarball's sha256 comes from kernel.org's `sha256sums.asc`, whose signature must be by the key listed for
   `kernel`. The build writes that sha256 to `board/osyr/hashes/linux/linux.hash` (and to
   `board/osyr/hashes/linux-headers/linux-headers.hash`), and the defconfig gets
   `BR2_GLOBAL_PATCH_DIR="$(BR2_EXTERNAL_OSYR_PATH)/board/osyr/hashes"`. From then on Buildroot refuses any other
   kernel file. That folder holds only `.hash` files, no patches.

Everything else is **needs a person**. The build only reports it:

- a new series: Buildroot 2026.11, kernel 7.x;
- a newer version of a package in OSYR's own `package/` folder (its `.mk`, `.hash` and licence are ours to check);
- a safe-looking update whose check failed or could not be made. The report says which check: no keyring yet,
  a signature by a key that is not pinned, a package that would leave the image, a changed licence...

Example, 22 Dec 2026: Buildroot 2026.08.3 drops Mesa's OpenCL (clang, libclc and the SPIR-V packages would leave
the image), so it is "needs a person", even with a good signature.

"Needs a person" means: someone reads the item, decides, and if the answer is yes makes the change by hand on a
branch, as with any other change. Nothing reported this way is ever applied by the scheduled job.

## The Sunday build

At 23:00 on Sunday `scripts/weekly-build.py`:

1. **Takes the lock** (`~/.local/state/osyr-weekly/lock`) and writes `build/WEEKLY-BUILD-RUNNING`, so people and
   programs can see it runs (`scripts/weekly-build.py --status`). It refuses to start, changes nothing and mails
   why, if any of these holds:
   - another build of this tree, a QEMU, `tests/run.py`, `bench/run.py` or a publishing script runs;
   - the night test (`osyr-lambda-bench`) runs;
   - a publish of the folder's image is half way, waiting for the owner's signature (its
     `build/osyr-<commit>.img.xz.manifest` is there and that commit is not the published one);
   - the published image has not had its night test yet and the folder holds it. Building would make the 02:00
     test skip. `--skip-night-test-guard` builds anyway;
   - the tree is not on `main` or is not clean;
   - `build/buildroot` is not at the Makefile's version, or has local changes;
   - the folder does not hold a finished build of a clean commit. Without one there is no good state to go back to;
   - the previous weekly run left the folder broken;
   - less than 30 GB are free.
2. **Records the last good state**: the commit in `build/output/target/etc/osyr/build-info` and Buildroot's
   version.
3. **Reviews** (without the CVE scan, which the daily review does) and keeps the safe updates.
4. **Branches** `weekly-YYYYMMDD` from `main` (so the week's fixes are in) and commits each safe update there.
5. **Builds**, with all output in `build.log` and the real exit code kept:
   - *With a base update*, the whole `build/output` is deleted and built from scratch. The downloads in
     `build/buildroot/dl` and ccache are kept. A new Buildroot point release changes the toolchain (2026.08.3
     moves glibc), and a new kernel changes the kernel headers every package is built against. Buildroot does not
     rebuild the packages that depend on a changed package, and the per-package folders keep their old copies
     (`scripts/per-package-stale.py` explains this). Its `--fix` is right for a changed option, not for a new
     version. So only a build from scratch is correct. It costs about **3 h 40 min** on the 16 vCPU: the build
     from scratch of 14 Dec 2026 (`build/build-hardening.log`) ran from 08:17 to 11:57, with ccache and the
     downloads already there.
   - *Without one*, the normal build: the defconfig applied again, then a `dirclean` of every package Buildroot
     would not notice changed since the folder's commit, then `per-package-stale.py --fix` and `make`. Those
     packages are local packages, the cog patches in `package/falken-browser-ext/cog/`, and the hook patches in
     `board/osyr/patches/<package>/`. When `falken-browser-ext` is dircleaned, the old
     `build/output/target/usr/share/osyr/firefox/falken-browser.xpi` is removed too. A changed `external.mk` or
     defconfig is only noted: which package needs a dirclean for a changed option is a person's call.
6. **Boot check**: `ONLY=firstboot,system,falken python3 tests/run.py vm` (about 15 minutes; one QEMU at a time:
   it waits up to 30 minutes for another to end).
7. **On failure** (build, boot check, or the time limit below), it builds back. It checks out the last good
   commit and Buildroot's old version, builds (from scratch if the failed build was from scratch; otherwise the
   normal build first, then from scratch if that fails) and boot-checks again. Then the tree goes back to `main`.
   The weekly branch stays for a person to look at.
8. **Writes** `result.json` and `report.txt` and **mails** the report. It mails through `~/lambda-run/mail.py`,
   which holds mail between 21:00 and 08:30, so the report arrives at 08:30 on Monday.

**The time limit.** The deadline is Monday 08:00. Building back takes up to `OSYR_WEEKLY_ROLLBACK_HOURS` (4 h, or
1.15 times the last measured build from scratch if that is longer), plus 30 minutes to boot. So the updated build
is stopped at about **03:30**. Only its own process group is stopped. The folder is then built back. Building back
is never stopped. If it runs past 08:00, a mail says so at once (it arrives at 08:30), and the final report says it
too. With the numbers of 14 Dec, the worst night is an update, a failed boot and a rollback from scratch: about
23:15 to 07:45.

**On success.** With a base update, the tree is left on the weekly branch. The folder and `build/buildroot` were
built from that branch, and `main` still names the old Buildroot and kernel. A normal build from `main` would mix
the two. A person reviews the branch and fast-forwards `main` to it. Or they run `scripts/weekly-build.py
--restore` (the tree back to `main`, Buildroot back to `main`'s version; then the folder needs a build from
scratch). Without a base update, the tree goes back to `main` and no branch is kept.

It **never** publishes, signs, pushes, merges into `main`, installs anything or uses sudo. Its image is a candidate
for the next version, like any other build. Publishing it still needs the owner's yes and signature
(`docs/VERSIONING.md` decides the number).

`--dry-run` does every check and the review and prints the plan. It does not touch the tree, `build/buildroot` or
the folder, builds and boots nothing, and sends no mail. Its log goes to the state folder.

## Reading the report

The first line is the outcome:

- `built and booted`: the folder holds the new image (branch named, or `main` when nothing was updated);
- `FAILED`: the build or the boot check failed, and the folder was built back (the line `Built back to the last
  good commit ...` says how that went). If the line `THE BUILD FOLDER IS NOT IN A WORKING STATE` appears, building
  back failed too. Nobody should build, boot or publish from the folder until a person rebuilds it. The next
  Sunday run refuses to start until then;
- `NOT STARTED`: the reasons follow. Nothing was changed.

Then: what was updated, the build (how, exit code, minutes), the boot check (`N/M passed`), the "needs a person"
list, notes (for example, docs that still name the old versions), the CVE count of the latest daily review, and
where the logs are: `~/.local/state/osyr-weekly/runs/<date>/`, with `job.log` (every step and command),
`build.log`, `boot.log`, `rollback-build.log`, `rollback-boot.log`, `review.json` and `result.json`.

## Setting it up (once, by a person)

1. **The keyring.** Without it, every update is "needs a person". Get the two keys of
   `scripts/weekly/trusted-signers.txt`, compare their fingerprints with a second source (kernel.org's own pages
   for the autosigner, the Buildroot mailing list for its release signer), and export them:

   ```sh
   export GNUPGHOME=$(mktemp -d)
   gpg --auto-key-locate clear,wkd --locate-keys autosigner@kernel.org
   gpg --keyserver hkps://keyserver.ubuntu.com --recv-keys 18C7DF2819C1733D822D599EA500D6EE9CB0E540
   gpg --fingerprint            # must match trusted-signers.txt
   mkdir -p -m 700 ~/.config/osyr-weekly
   gpg --export B8868C80BA62A1FFFAF5FDA9632D3A06589DA6B1 18C7DF2819C1733D822D599EA500D6EE9CB0E540 \
       > ~/.config/osyr-weekly/trusted.gpg
   rm -rf "$GNUPGHOME"; unset GNUPGHOME
   ```

   A later Buildroot point release signed by another maintainer is "needs a person" until that key is added to
   both the file and the keyring.
2. **Lingering.** Today the build account has none (`loginctl show-user ccmai -p Linger` says `no`), so its user
   timers run only while it is logged in. Turn it on: `sudo loginctl enable-linger ccmai`.

## Turning it on

```sh
mkdir -p ~/.config/systemd/user
cp ~/osyr/scripts/weekly/osyr-weekly-*.service ~/osyr/scripts/weekly/osyr-weekly-*.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now osyr-weekly-review.timer osyr-weekly-build.timer
systemctl --user list-timers 'osyr-weekly-*'
```

Try it first: `scripts/weekly-build.py --dry-run`.

## Turning it off

```sh
systemctl --user disable --now osyr-weekly-build.timer      # no more Sunday builds
systemctl --user disable --now osyr-weekly-review.timer     # no more daily review
systemctl --user stop osyr-weekly-build.service             # stop a build that runs now
```

Stopping a running build sends it SIGTERM. It stops its own build, writes the report and mails it. It does not
build back, so the report says the folder may be half built. Build the folder again before using it.

## Settings

Environment variables, for a run by hand or with `Environment=` in a unit:

| Variable | Default | Meaning |
|---|---|---|
| `OSYR_WEEKLY_STATE` | `~/.local/state/osyr-weekly` | lock, logs, review, NVD copy |
| `OSYR_WEEKLY_KEYRING` | `~/.config/osyr-weekly/trusted.gpg` | the keys for the signatures |
| `OSYR_WEEKLY_MAIL` | `~/lambda-run/mail.py` | the mail sender (`mail.py SUBJECT < body`) |
| `OSYR_WEEKLY_ROLLBACK_HOURS` | 4 | the time kept for building back |
| `OSYR_WEEKLY_BOOT_HOURS` | 0.5 | the time kept for a boot check |
| `OSYR_WEEKLY_MIN_FREE_GB` | 30 | the free disk the build needs to start |
| `OSYR_WEEKLY_NVD_MIN_FREE_GB` | 50 | the free disk to make the NVD copy |

And `--deadline ISO-TIME` moves the deadline for one run.

## What is not tested

The decision logic has fake-data tests (`tests/weekly_cases.py`). The review and the dry run were run on this
server on 22 Dec 2026. The real build path has not run yet: branching, building in the folder, booting, and
building back. The first real Sunday is its first test, so read its report and `job.log`.
