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
- **OSYR Browser** (`package/osyr-browser`, our build of Mozilla's Firefox ESR): against Mozilla's current ESR
  (see "The browser" below);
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

The Sunday build applies only **safe** updates by itself. There are three kinds (the third, OSYR Browser, has its
own section below):

1. **A Buildroot point release of the same stable series** (2026.08.1 -> 2026.08.3). All of these must hold:
   - Its git tag is signed by a key listed for `buildroot` in `scripts/weekly/trusted-signers.txt`. The signature
     is checked with `gpgv` against the keyring a person made (see "Setting it up"), and the signed text must say
     `type commit` and `tag <that version>`: a signed tag of another release cannot pass under this name. Nothing
     of the new tree is unpacked or run (its `make show-info`) before that check passes.
   - The new tree takes our defconfig without losing any option we set, and its full `.config` for our defconfig
     is the same as the old one's: no option lost or changed (options the new Buildroot adds are reported).
   - No package enters or leaves the image, and no package version goes down.
   - No licence of a package in the image changes.
   - No hash of any type changes, or disappears, for a file whose name did not change (that would mean a file was
     published again under the same version).

   The Sunday build fetches the tag again into `build/buildroot`, checks its signature again, requires the very tag
   object the review checked, and after the checkout requires Buildroot's own `BR2_VERSION` to be that version.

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

1. **Takes the lock** (`~/.local/state/osyr-weekly/lock`) and writes `build/WEEKLY-BUILD-RUNNING` and
   `~/.local/state/osyr-weekly/running.json`, so people and programs can see it runs
   (`scripts/weekly-build.py --status`). `scripts/publish.sh` (img, vbox, hyperv) and `tests/run.py` (vm, install)
   refuse to run while the lock is held or the mark is there (`scripts/weekly-guard.py`). It refuses to start,
   changes nothing and mails why, if any of these holds:
   - the previous weekly run died without its report (a reboot, a kill, a full disk): its `running.json` or the
     mark is still there while nobody holds the lock. The mail says "the previous run died; the folder may be
     broken", and the folder counts as broken (below);
   - another build of this tree, a QEMU, `tests/run.py`, `bench/run.py` or a publishing script runs;
   - the night test (`osyr-lambda-bench`) runs;
   - the build account does not linger (its timers would stop at logout; `--ignore-linger` for a run by hand);
   - a publish of the folder's image is half way, waiting for the owner's signature (its
     `build/osyr-<commit>.img.xz.manifest` is there and that commit is not the published one). After 7 days
     without a signature it is only noted;
   - the published image has not had its night test yet and the folder holds it. Building would make the 02:00
     test skip. `--skip-night-test-guard` builds anyway;
   - the tree is not on `main` or is not clean;
   - `build/buildroot` is not at the Makefile's version, or has local changes;
   - the folder does not hold a finished build of a clean commit, or the Buildroot versions disagree: the image's
     `/etc/os-release` `BUILDROOT_VERSION`, the tag `build/buildroot` is at, and `BR_VERSION` in the `Makefile` of
     the folder's commit must be the same;
   - the folder was left broken (`~/.local/state/osyr-weekly/broken.json`). The mark goes by itself when a
     finished build newer than it is in the folder, or with `scripts/weekly-build.py --clear-broken`;
   - less than 30 GB are free.
2. **Chooses the last good state**: a commit whose boot check passed. That is the one this job recorded in
   `~/.local/state/osyr-weekly/last-good.json` after a passed boot check, or the published image. The folder's own
   build is used when it is one of them; otherwise the report notes that building back goes to the other one.
3. **Reviews** (without the CVE scan, which the daily review does) and keeps the safe updates. If OSYR Browser is
   one of them, it is **built first**, while the tree is still on `main` ("The browser" below).
4. **Branches** `weekly-YYYYMMDD` from `main` (so the week's fixes are in) and commits each safe update there; a
   browser that was built is committed there too.
5. **Looks again** for another build, QEMU or publish that started meanwhile; if one did, it puts the tree back and
   stops, the folder untouched. Then it **builds**, with all output in `build.log` and the real exit code kept:
   - *With a base update* (Buildroot or the kernel; a new browser alone is not one), the whole `build/output` is deleted and built from scratch. The downloads in
     `build/buildroot/dl` and ccache are kept. A new Buildroot point release changes the toolchain (2026.08.3
     moves glibc), and a new kernel changes the kernel headers every package is built against. Buildroot does not
     rebuild the packages that depend on a changed package, and the per-package folders keep their old copies
     (`scripts/per-package-stale.py` explains this). Its `--fix` is right for a changed option, not for a new
     version. So only a build from scratch is correct. It costs about **3 h 40 min** on the 16 vCPU: the build
     from scratch of 14 Dec 2026 (`build/build-hardening.log`) ran from 08:17 to 11:57, with ccache and the
     downloads already there.
   - *Without one*, the normal build: the defconfig applied again, then a `dirclean` of every package Buildroot
     would not notice changed since the folder's commit, then `per-package-stale.py --fix` and `make`. Those
     packages are every package of `package/` whose folder changed (`host-<name>` for a host-only one) and the
     packages of the hook patches in `board/osyr/patches/<package>/`. When `falken-browser-ext` is dircleaned, the old
     `build/output/target/usr/share/osyr/firefox/falken-browser.xpi` is removed too. A changed `external.mk` or
     defconfig is only noted: which package needs a dirclean for a changed option is a person's call. A package
     taken out of the defconfig leaves its files in the folder: **the first build of v0.77.0 (cog and WPE WebKit left
     the configuration) has to be from a clean target**, made by a person (`make clean`, then `make`; README.md, build
     notes). `post-build.sh` stops the scheduled build on a folder that still holds the old engine.
6. **Boot check**: `ONLY=firstboot,system,falken,other-browser python3 tests/run.py vm` (the last section opens
   OSYR Browser with the network off; it is left out for a tree without the browser. About 15 minutes without that
   section, whose first window takes about two minutes more without KVM; one QEMU at a time:
   it waits up to 30 minutes for another to end). Only after it passes is the build recorded as the last good
   one. If another QEMU kept running, the build is kept but not recorded, and the report says `boot NOT CHECKED`.
   If less than 15 minutes are left before building back must start, the check is not tried and the folder is
   built back.
7. **On failure** (build, boot check, or the time limit below), it builds back. It checks out the last good
   commit and Buildroot's old version, builds (from scratch if the failed build was from scratch; otherwise the
   normal build first, then from scratch if that fails) and boot-checks again. Whatever happens, the tree then goes
   back to `main` and `build/buildroot` to `main`'s version; the report says where the tree, Buildroot and the
   folder are. The weekly branch stays for a person to look at.
8. **Writes** `result.json` and `report.txt` and **mails** the report. It mails through `~/lambda-run/mail.py`,
   which holds mail between 21:00 and 08:30, so the report arrives at 08:30 on Monday.

**The time limit.** The deadline is Monday 08:00. Building back takes up to `OSYR_WEEKLY_ROLLBACK_HOURS` (4 h, or
1.15 times the last measured build from scratch if that is longer), plus 30 minutes for the update's own boot check
and 30 minutes for the boot check after building back. So the updated build is stopped at about **03:00**, and
its boot check gets only the time left before 03:30. Only its own process group is stopped. The folder is then
built back. Building back is never stopped. If it runs past 08:00, a mail says so at once (it arrives at 08:30),
and the final report says it too. With the numbers of 14 Dec, the worst night is an update whose boot check fails
at its limit and a rollback from scratch: the update 23:00 to 02:40, its boot check to 03:30, building back to
about 07:10, its boot check to about 07:25. Only a boot check that hangs to its own limit (90 minutes) after
building back runs past 08:00.

**On success.** With a base update, the tree is left on the weekly branch, and the mail's subject and first line
say so ("tree LEFT ON weekly-YYYYMMDD"). The folder and `build/buildroot` were
built from that branch, and `main` still names the old Buildroot and kernel. A normal build from `main` would mix
the two. A person reviews the branch and fast-forwards `main` to it. Or they run `scripts/weekly-build.py
--restore` (the tree back to `main`, Buildroot back to `main`'s version; then the folder needs a build from
scratch). The same happens when only the browser was updated: the folder holds the branch's image, so publishing it
needs the branch. Without any update, the tree goes back to `main` and no branch is kept.

It **never** publishes, signs, pushes, merges into `main`, installs anything or uses sudo. Its image is a candidate
for the next version, like any other build. Publishing it still needs the owner's yes and signature
(`docs/VERSIONING.md` decides the number).

`--dry-run` does every check and the review and prints the plan. It does not touch the tree, `build/buildroot` or
the folder, builds and boots nothing, and sends no mail. Its log goes to the state folder.

## The browser

The image carries OSYR Browser from a tarball built apart (`browser-build/`, `package/osyr-browser/`,
`docs/FIREFOX-MAIN-PLAN.md` stage 1.3).

**When it is due.** The review's kind `browser` is safe when Mozilla's current ESR is newer and of the same series
(the same major number), or when it is the same version but `browser-build/` differs from the recipe commit that the
pinned `.json` names (`.md` files and `build.sh`, which only starts the container, do not count; a release built
from uncommitted changes, "+changes", is never the same recipe). Mozilla's signature is checked later, by `build.sh`. A new ESR series
"needs a person". The day a new ESR was first seen is kept in `browser-seen.json` in the state folder, and the daily
review's mail names it once.

**On Sunday.** The job writes a request (the version and the packaged number) to the state folder and runs
`systemctl --user start --wait osyr-weekly-browser.service` ("The browser's own unit" below). That unit runs
`browser-build/build.sh <version> <work folder>` against `browser-build/toolchains.lock`; its output ends up in the
run's `browser.log`. The work folder is `browser/` in the state folder (`OSYR_BROWSER_WORK`). After the build the job
looks at the tree again: if the branch or `main` moved, or anything is uncommitted (a person worked there meanwhile),
it stops, touches nothing and says where the built browser is kept (`<work folder>/out`).

Only a clean release is pinned: its `.json` must name `main`'s commit as the recipe (no "+changes"), with
`incremental` and `pgo_lto` false, and the expected version and file. Then the tarball and `.json` go to Buildroot's
download folder (`dl/osyr-browser/`; the earlier files stay), and the new version, number and both sha256 are
committed (that folder only) to `package/osyr-browser/` on the week's branch. The files are then checked as before
any build. The image build stays incremental: `osyr-browser` is dircleaned like any changed package. Building back
never builds a browser: the good commit pins the earlier files. After a successful build the work folder keeps the
two newest releases, with their downloads and sources.

Changes a person makes to tracked files while the image builds are no longer lost when the job goes back to `main`:
they are put in the stash list first, and the report names the entry.

**Not available.** While `podman` is not installed, the unit is not installed, or Podman cannot run without root, the
report has one line, `Browser step not available: no rootless container tool`, with the reason, and the image has the
previous browser.

**It is skipped**, with the reason in the report, when:

- `toolchains.lock` has no entry for the new version. **Every new ESR, point releases too, needs a person first**:
  `UPDATE_LOCK=1 browser-build/build.sh <version> <folder>`, review the difference, commit it
  (`browser-build/README.md`). The Sunday build never writes the lock;
- there is not time to build it and then the image before the cut ("Time" below), or less than 55 GB are free
  (25 for the browser's work folder and 30 for the image).

When it is skipped or fails (not merely "not available"), the image is built with the previous browser and the report's **first line** says
`THE BROWSER WAS NOT BUILT`. The report also says which browser is in the candidate, which one is published, and for
how many days Mozilla's newer release has been waiting (from the day first seen, or Mozilla's signature date if that
is earlier).

**Not done by this job:** publishing a browser. The new tarball, `.sha512` and `.json` must also reach the release
server (`ccmai.org/osyr/releases/browser/`), and the recipe commit the `.json` names must be on GitHub
(`SOURCE.txt` points there). `scripts/publish.sh img` uploads the tarball and `.json` the image's commit pins to
`releases/browser/` (not the `.sha512`, which nothing downloads); that the recipe commit is on GitHub it does not check.

### The browser's own unit

`osyr-weekly-build.service` keeps `NoNewPrivileges=yes`: the build account has sudo without a password, and that line
is what keeps the job from ever using it. It also stops `newuidmap`, which rootless Podman needs. So the browser is
built by `scripts/weekly/osyr-weekly-browser.service`, a unit without that line, with a fixed command: the job can
only ask for an ESR version and a number (both checked), and the container tool comes from the unit's own
environment. `Nice=10`, idle I/O; `PartOf` the build service; a `podman rm -f osyr-browser-build` when it ends
(`ExecStopPost`). No other restriction is relaxed, but be clear about what this means: **inside this unit sudo is not
blocked**. It runs `scripts/weekly-build.py` and `browser-build/` from the live tree, as the build job does, and
nothing but those scripts stops them from calling sudo. They never do.

### Installing it (a person; nothing of this has run)

1. Packages: `sudo apt install podman uidmap catatonit passt` (`catatonit` is for `--init`, `passt` for the
   container's network).
2. Subordinate ids: already there (`ccmai:165536:65536` in `/etc/subuid` and `/etc/subgid`, seen 28 Dec 2026).
3. Cgroups and lingering: already there (`user@.service` delegates `pids memory cpu`, which `--cpus` and `--memory`
   need; the account lingers).
4. Storage: Podman's default, `~/.local/share/containers` (the build image, a few GB); nothing to configure.
5. The unit (it is not enabled and has no timer):

   ```sh
   cp ~/osyr/scripts/weekly/osyr-weekly-browser.service ~/.config/systemd/user/
   systemctl --user daemon-reload
   ```

6. Check: `podman info --format '{{.Host.Security.Rootless}}'` says `true`, `podman unshare cat /proc/self/uid_map`
   shows two lines, then one build by hand with `OSYR_BROWSER_CONTAINER=podman`, then one through the unit. Ubuntu
   restricts unprivileged user namespaces with AppArmor; whether its Podman package's profile is enough here is not
   tried.

`build.sh` reads `OSYR_BROWSER_CONTAINER`, and `DOCKER` still comes first (`DOCKER="sudo docker"` by hand works as
before). The recipe needs no other change for rootless Podman: root in the container is the build account.

### Time (open point)

The timer still starts at 23:00. The image's cut is 03:00 with 4 h kept for building back; once a build from scratch
has been measured at 3 h 40 min, building back is kept 4 h 13 min and the cut is about 02:47. The browser adds
46 min (the job allows 53: 15 % more).

| Sunday | Start 23:00 | Start 22:00 |
|---|---|---|
| Browser + normal build (about 1 h kept) | done by about 01:00: fits | fits |
| Browser + build from scratch | would end about 03:26: **does not fit**; the job skips the browser | ends about 02:30: fits, about 15 min to spare |

So at 23:00, on a Sunday with a new Buildroot or kernel, the browser is not built and waits a week. The plan proposes
starting at 22:00 (`OnCalendar` in `osyr-weekly-build.timer`); that needs the owner's yes. The 46 min were measured
on an idle server; the units run with `Nice=10` and idle I/O, so it may take longer.

## Reading the report

The first line is the outcome:

- `built and booted`: the folder holds the new image (branch named, or `main` when nothing was updated);
- `FAILED`: the build or the boot check failed, and the folder was built back (the line `Built back to the last
  good commit ...` says how that went). If the line `THE BUILD FOLDER IS NOT IN A WORKING STATE` appears, building
  back failed too. Nobody should build, boot or publish from the folder until a person rebuilds it. The next
  Sunday run refuses to start until then;
- `built, but the boot was NOT CHECKED`: another QEMU kept running; the build is kept, not recorded as good;
- `STOPPED`: the job was stopped. If the folder had started to change, the report says in capitals that it is
  half built;
- `NOT STARTED`: the reasons follow. Nothing was changed.

Then: what was updated, the build (how, exit code, minutes), the boot check (`N/M passed`), the "needs a person"
list, notes (for example, docs that still name the old versions), the CVE count of the latest daily review, and
where the logs are: `~/.local/state/osyr-weekly/runs/<date-time-pid>/` (one folder per run), with `job.log` (every step and command),
`browser.log`, `build.log`, `boot.log`, `rollback-build.log`, `rollback-boot.log`, `review.json` and `result.json`.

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

Stopping a running build sends it SIGTERM. It stops its own build, mails the report and writes it. It does not
build back, so the report says the folder is half built and the folder counts as broken. Build the folder again
before using it, then `scripts/weekly-build.py --clear-broken` (or let the next run see the newer finished build).
If it was stopped before the folder changed, the tree and Buildroot go back to `main` and nothing is marked.

The units run with `Nice=10`, `IOSchedulingClass=idle` and `NoNewPrivileges=yes`: the server also serves the
owner's 35B model, and the build gives way to it.

## Settings

Environment variables, for a run by hand or with `Environment=` in a unit:

| Variable | Default | Meaning |
|---|---|---|
| `OSYR_WEEKLY_STATE` | `~/.local/state/osyr-weekly` | lock, logs, review, NVD copy |
| `OSYR_WEEKLY_KEYRING` | `~/.config/osyr-weekly/trusted.gpg` | the keys for the signatures (an absolute path) |
| `OSYR_WEEKLY_MAIL` | `~/lambda-run/mail.py` | the mail sender (`mail.py SUBJECT < body`) |
| `OSYR_WEEKLY_ROLLBACK_HOURS` | 4 | the time kept for building back |
| `OSYR_WEEKLY_BOOT_HOURS` | 0.5 | the time kept for each boot check |
| `OSYR_WEEKLY_BOOT_TIMEOUT` | 5400 | the longest a boot check may run, in seconds |
| `OSYR_WEEKLY_MIN_FREE_GB` | 30 | the free disk the build needs to start |
| `OSYR_BROWSER_CONTAINER` | `podman` | the container tool for the browser's build (never through sudo; set it in both units) |
| `OSYR_BROWSER_WORK` | `browser/` in the state folder | the browser build's work folder |
| `OSYR_WEEKLY_BROWSER_HOURS` | 0.77 | the browser build's time, until one has been measured |
| `OSYR_WEEKLY_BROWSER_MIN_FREE_GB` | 25 | free disk for the browser, on top of the image's |
| `OSYR_WEEKLY_NVD_MIN_FREE_GB` | 50 | the free disk to make the NVD copy |

And `--deadline ISO-TIME` moves the deadline for one run.

## What is not tested

The decision logic has fake-data tests (`tests/weekly_cases.py`). The review and the dry run were run on this
server on 22 Dec 2026. The real build path has not run yet: branching, building in the folder, booting, and
building back. The first real Sunday is its first test, so read its report and `job.log`. Nothing of the browser's
step has run for real either: no container, no browser build, not the browser's unit (nor `start --wait` from a job
with `NoNewPrivileges`, nor stopping it), and the boot check's browser section has not been run by this job.

Exit codes: 0 built and booted, 1 failed and built back, 2 failed and the folder is not working, 3 refused, 4 built
but the boot not checked.
