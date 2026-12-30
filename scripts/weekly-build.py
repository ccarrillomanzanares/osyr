#!/usr/bin/env python3
"""OSYR — the Sunday night build of the updated base (docs/WEEKLY-BUILD.md).

Builds main (the week's fixes) plus the SAFE base updates of scripts/weekly-review.py in the one build folder
(build/output), boots the image in QEMU (the short check) and mails a short report. It NEVER publishes, pushes or
merges. If the build or the boot check fails, or no time would be left to build back before Monday 08:00, the folder is
built back from the last good commit that same night, so Monday morning it holds a working image.

Steps (each one written to the run's job.log):
  1. take the lock (STATE/lock), and refuse when the previous run died (its STATE/running.json or
     build/WEEKLY-BUILD-RUNNING is still there) or left the folder broken (STATE/broken.json); then write both marks
     (scripts/weekly-guard.py, publish.sh and tests/run.py read them);
  2. refuse if a build, QEMU, a publish (also one waiting for the owner's signature, for 7 days), the benchmark or the
     night test of the published image runs or is due, if the account has no lingering, if the tree is not a clean
     main, if build/buildroot is not the Makefile's version, or if the folder holds no finished, consistent build;
  3. choose the last good commit: one whose boot check passed (STATE/last-good.json, or the published image), and
     the folder's own build when it is that one;
  4. review the packages (no CVE scan: the daily review does that) and take the SAFE updates only;
     and when the review says OSYR Browser is due, build it first (browser-build/build.sh in a container without root:
     OSYR_BROWSER_CONTAINER, default podman), in a user unit of its own (osyr-weekly-browser.service: this job keeps
     NoNewPrivileges); skipped, and said, when that cannot be; nothing is committed if the tree changed meanwhile;
  5. branch weekly-YYYYMMDD from main and commit each update there (a built browser: its files into Buildroot's download folder,
     package/osyr-browser's version and sha256; Buildroot's point release: Makefile + its signed
     tag, the same tag object the review checked, checked out in build/buildroot; the kernel's patch level: defconfig
     + its sha256 in board/osyr/hashes/);
  6. look again for other work, then build: with a base update, the whole folder from scratch; without one, the normal
     build (every changed package of package/ and every hook-patched package dircleaned, the Firefox extension's XPI
     removed, per-package-stale --fix);
  7. the short boot check: ONLY=firstboot,system,falken,other-browser tests/run.py vm (the last one opens the browser
     with the network off), within the time left;
  8. on failure, build back: the last good commit and its Buildroot, build, boot-check; the tree back on main;
  9. result.json, report.txt, a mail (~/lambda-run/mail.py: at night it waits until 08:30).

  --dry-run      every check and the review, and the plan printed; nothing changed, built, booted or mailed.
  --status       whether a weekly build runs now (exit 0: none, 1: running).
  --restore      tree back to main and build/buildroot to main's version, after a kept weekly branch.
  --clear-broken forget the broken-folder mark (after a person rebuilt the folder).
  --browser-step, --browser-cleanup  what osyr-weekly-browser.service runs (not for a person).
Exit: 0 built and booted (also: a dry run with nothing that would refuse), 1 failed and the folder was built back,
2 failed and the folder is not in a working state, 3 refused (nothing changed), 4 built but the boot was not checked.
"""
import argparse
import datetime
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.environ.get("OSYR_WEEKLY_STATE", os.path.expanduser("~/.local/state/osyr-weekly"))
MAIL = os.environ.get("OSYR_WEEKLY_MAIL", os.path.expanduser("~/lambda-run/mail.py"))
RELEASES = os.environ.get("OSYR_RELEASES", "/var/www/ccmai.org/osyr/releases")
LAST_TESTED = os.environ.get("OSYR_LAST_TESTED", os.path.expanduser("~/lambda-run/last-tested-commit"))
MIN_FREE_GB = float(os.environ.get("OSYR_WEEKLY_MIN_FREE_GB", "30"))
ROLLBACK_HOURS = float(os.environ.get("OSYR_WEEKLY_ROLLBACK_HOURS", "4"))   # a full build: 3 h 40 min on 14 Dec 2026
BOOT_HOURS = float(os.environ.get("OSYR_WEEKLY_BOOT_HOURS", "0.5"))
BOOT_TIMEOUT = int(os.environ.get("OSYR_WEEKLY_BOOT_TIMEOUT", str(90 * 60)))
BOOT_MIN_SECONDS = 15 * 60          # less time than this left for the update's boot check: not tried, built back
QEMU_WAIT = 30 * 60
HALFWAY_DAYS = 7                    # a publish waiting for its signature longer than this no longer blocks
BOOT_ONLY = "firstboot,system,falken"
BROWSER_PART = "other-browser"      # the vm-checks section that opens OSYR Browser with the network off
BROWSER_HOURS = float(os.environ.get("OSYR_WEEKLY_BROWSER_HOURS", "0.77"))   # 45 min 40 s on 28 Dec 2026
BROWSER_MIN_FREE_GB = float(os.environ.get("OSYR_WEEKLY_BROWSER_MIN_FREE_GB", "25"))   # its work folder, when full
BROWSER_CONTAINER_NAME = "osyr-browser-build"   # (build.sh's --name)
BROWSER_UNIT = "osyr-weekly-browser.service"
BROWSER_REQUEST, BROWSER_RESULT, BROWSER_LOG = "browser-request.json", "browser-result.json", "browser-build.log"
FULL_HOURS = 3.67                   # a build from scratch, until durations.json has a measure
INCREMENTAL_HOURS = 1.0             # kept for a normal image build after the browser's
DEFCONFIG = "osyr_x86_64_defconfig"
MARKER = "WEEKLY-BUILD-RUNNING"
XPIS = ("usr/lib/osyr-browser/browser/extensions/falken-browser@osyr.org.xpi",)
HASH_DIR = "board/osyr/hashes"
GLOBAL_PATCH_DIR = 'BR2_GLOBAL_PATCH_DIR="$(BR2_EXTERNAL_OSYR_PATH)/board/osyr/hashes"'

_spec = importlib.util.spec_from_file_location("weekly_review", os.path.join(ROOT, "scripts", "weekly-review.py"))
review_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(review_mod)


def reachable(url):
    """Whether the server has the file (a HEAD; our own name, as Cloudflare refuses urllib's)."""
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "osyr-weekly/1"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


def browser_file_problems(tree, dl_dir, offline=False, reach=reachable):
    """OSYR Browser's two pinned files (package/osyr-browser) are not built by Buildroot: each must be in the download
    folder with its sha256, or on the server. A line for each that is neither, so that no build starts that would
    stop for it hours later."""
    pkg = os.path.join(tree, "package", "osyr-browser")
    try:
        with open(os.path.join(tree, "configs", DEFCONFIG)) as fh:
            if "\nBR2_PACKAGE_OSYR_BROWSER=y\n" not in "\n" + fh.read():
                return []
    except OSError:
        return []
    try:
        with open(os.path.join(pkg, "osyr-browser.mk")) as fh:
            mk = fh.read()
        with open(os.path.join(pkg, "osyr-browser.hash")) as fh:
            pins = {f[2]: f[1] for f in (line.split() for line in fh) if len(f) == 3 and f[0] == "sha256"}
        var = dict(re.findall(r"^OSYR_BROWSER_(MOZILLA_VERSION|RELEASE|SITE) = (\S+)$", mk, re.M))
        stem = f"osyr-browser-{var['MOZILLA_VERSION']}-{var['RELEASE']}"
        names = [(n, pins[n]) for n in (stem + ".tar.xz", stem + ".json")]
    except (OSError, KeyError) as e:
        return [f"OSYR Browser: package/osyr-browser cannot be read ({type(e).__name__}: {e})"]
    out = []
    for name, want in names:
        path = os.path.join(dl_dir, "osyr-browser", name)
        try:
            with open(path, "rb") as fh:
                if hashlib.file_digest(fh, "sha256").hexdigest() == want:
                    continue
            there = "has another sha256"
        except OSError:
            there = "is not there"
        url = f"{var.get('SITE')}/{name}"
        if offline or not reach(url):
            out.append(f"OSYR Browser: {path} {there} and {url} {'was not asked (offline)' if offline else 'cannot be reached'}"
                       f": put the recipe's file in that folder")
    return out


class Stopped(Exception):
    pass


# --- what else runs -------------------------------------------------------------------------------------------------

def read_procs():
    """[(pid, argv, cwd)] of the processes this account can see."""
    out = []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/cmdline", "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        try:
            cwd = os.readlink(f"/proc/{d}/cwd")
        except OSError:
            cwd = ""
        if argv:
            out.append((int(d), argv, cwd))
    return out


def own_family(pid=None):
    """This process, its parents (systemd's, a shell's) and its children: never 'something else that runs'."""
    pid = pid or os.getpid()
    fam = {pid}
    p = pid
    while p > 1:
        try:
            with open(f"/proc/{p}/stat") as f:
                p = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
        fam.add(p)
    return fam


def busy_reasons(procs, tree, skip=()):
    """What runs that must not run during the weekly build: builds of this tree, QEMU, publishing, the image tests, the
    benchmark (it uses the live tree). procs: [(pid, argv, cwd)]."""
    out = []
    build = os.path.join(tree, "build")
    for pid, argv, cwd in procs:
        if pid in skip or not argv:
            continue
        prog = os.path.basename(argv[0])
        args = " ".join(argv)
        what = None
        if prog.startswith("qemu-system"):
            what = "QEMU"
        elif prog in ("make", "gmake") and (build in args or cwd == tree or cwd.startswith(build + os.sep)):
            what = "a build (make)"
        elif any(os.path.basename(a) in ("publish.sh", "release.sh", "renew-manifest.sh", "publish-prune.sh",
                                         "sign-release.sh") for a in argv[:3]):
            what = "publishing"
        elif any(a.endswith("browser-build/build.sh") for a in argv[:3]):
            what = "a browser build"
        elif any(a.endswith("tests/run.py") for a in argv[:3]):
            what = "the image tests (tests/run.py)"
        elif any(a.endswith("bench/run.py") for a in argv[:3]):
            what = "the benchmark (bench/run.py)"
        elif any(a.endswith("per-package-stale.py") for a in argv[:3]):
            what = "per-package-stale.py"
        elif prog in ("weekly-build.py",) or any(a.endswith("weekly-build.py") for a in argv[:3]):
            what = "another weekly build"
        if what:
            out.append(f"{what} runs: pid {pid}: {args[:160]}")
    return out





def publish_halfway(build_dir, folder_commit, published_commit, now=None, max_days=HALFWAY_DAYS):
    """(blocking reason, note) about a publish waiting between its two runs (the owner's signature) for the image in
    the folder: its manifest is in build/ and that commit is not the published one. A manifest older than max_days
    with no signature no longer blocks: it is only noted."""
    if not folder_commit or folder_commit == published_commit:
        return None, None
    c7 = folder_commit[:7]
    man = os.path.join(build_dir, f"osyr-{c7}.img.xz.manifest")
    sig = man + ".sig"
    if not os.path.exists(man) and not os.path.exists(sig):
        return None, None
    what = (f"a publish of the folder's image ({c7}) is half-way (build/{os.path.basename(man)}; it is not the "
            f"published {(published_commit or '?')[:7]})")
    age = ((now or time.time()) - os.path.getmtime(man)) / 86400 if os.path.exists(man) else 0
    if not os.path.exists(sig) and age > max_days:
        return None, f"{what}, waiting {age:.0f} days for its signature: no longer kept"
    return f"{what}: the folder must keep that image", None


def night_test_pending(published_commit, last_tested, folder_commit):
    """The night test of the published image (02:00) takes the image from this folder: if it has not run yet and the
    folder holds that image, building would make it skip."""
    if published_commit and folder_commit == published_commit and last_tested != published_commit:
        return (f"the published image {published_commit[:7]} has not had its night test yet and the folder holds it "
                f"(--skip-night-test-guard builds anyway: the test then skips until the next publish)")
    return None


def read_kv(path):
    out = {}
    try:
        with open(path) as f:
            for line in f:
                k, sep, v = line.strip().partition("=")
                if sep:
                    out[k] = v.strip('"')
    except OSError:
        pass
    return out


def folder_state(out_dir):
    """(commit, why_not): the finished, clean build the folder holds, or why it does not count as finished."""
    info = os.path.join(out_dir, "target", "etc", "osyr", "build-info")
    img = os.path.join(out_dir, "images", "osyr.img")
    kv = read_kv(info)
    if not kv.get("COMMIT"):
        return None, "the folder has no build-info (no finished build)"
    if kv.get("DIRTY") != "no":
        return None, f"the folder's build ({kv['COMMIT'][:8]}) came from a tree with uncommitted changes"
    if not os.path.isfile(img):
        return None, "the folder has no image"
    if os.path.getmtime(img) < os.path.getmtime(info):
        return None, f"the image is older than the build-info of {kv['COMMIT'][:8]}: that build did not finish"
    return kv["COMMIT"], None


def folder_buildroot(out_dir):
    """The Buildroot version the folder's image records (os-release BUILDROOT_VERSION, written by post-build.sh)."""
    return read_kv(os.path.join(out_dir, "target", "etc", "os-release")).get("BUILDROOT_VERSION")


def makefile_br(text):
    m = re.search(r"^BR_VERSION\s*:=\s*(\S+)\s*$", text or "", re.M)
    return m.group(1) if m else None


def consistency(image_br, checkout_tag, commit_br):
    """Why the folder, build/buildroot and the folder's commit disagree on Buildroot's version, or None."""
    if not image_br:
        return "the image records no Buildroot version (os-release BUILDROOT_VERSION)"
    if image_br != checkout_tag or image_br != commit_br:
        return (f"Buildroot versions disagree: the image says {image_br}, build/buildroot is at {checkout_tag or '?'}, "
                f"the folder's commit names {commit_br or '?'}")
    return None


def choose_last_good(folder_commit, recorded, published):
    """(commit, note) of the build to go back to: a commit whose boot check passed. `recorded` is STATE/last-good.json
    (this job's own passed checks), `published` the published image's commit (boot-checked before publishing). The
    folder's own build is used when it is one of them; else the recorded one, else the published one (and the note
    says the folder's build was not boot-checked by this job). (None, why) when none is known."""
    rec = (recorded or {}).get("commit")
    if folder_commit and folder_commit in (rec, published):
        return folder_commit, None
    target = rec or published
    if not target:
        return None, "no build is known to have passed a boot check (no STATE/last-good.json, no published image)"
    return target, (f"the folder holds {(folder_commit or '?')[:8]}, which this job did not boot-check; building back "
                    f"goes to {target[:8]} ({'its last passed check' if rec else 'the published image'})")


def died_run(running, marker_text):
    """Why the previous run did not end properly (its marks are still there while nobody holds the lock), or None."""
    if running is None and marker_text is None:
        return None
    since = (running or {}).get("start") or "?"
    touched = (running or {}).get("touched")
    return (f"the previous weekly run (started {since}) died without its report (reboot, kill or full disk); "
            f"the folder {'was being rebuilt and may be broken' if touched or running is None else 'was not touched'}")


def broken_cleared(broken, folder_commit, image_mtime):
    """A broken-folder mark is cleared by a finished build made after it."""
    return bool(broken and folder_commit and image_mtime and image_mtime > broken.get("since", 0))


def package_targets(tree):
    """{package folder: [dirclean targets]}: 'p' for a target package, 'host-p' for a host one (shaderc is host-only)."""
    out = {}
    for d in os.listdir(os.path.join(tree, "package")):
        try:
            mk = open(os.path.join(tree, "package", d, d + ".mk")).read()
        except OSError:
            continue
        evals = re.findall(r"\$\(eval \$\((host-)?[a-z-]*package\)\)", mk)
        t = ([d] if any(h == "" for h in evals) else []) + ([f"host-{d}"] if any(h for h in evals) else [])
        out[d] = t or [d]
    return out


def dirclean_plan(changed, targets):
    """The dirclean targets for an incremental build, from the files changed since the folder's commit: every package
    of package/ whose folder changed (a local package's source, a patch, a .mk; Buildroot notices none of these by
    itself for a package already built), cog for its patches, a package patched by a hook in board/osyr/patches/.
    Returns (targets, notes); the notes are what it cannot handle."""
    pk, notes = set(), []
    for path in changed:
        parts = path.split("/")
        if parts[0] == "package" and len(parts) > 2:
            # (falken-browser-ext is no package: only the sources of osyr-browser-ext's XPI)
            if parts[1] != "falken-browser-ext":
                pk.update(targets.get(parts[1]) or [parts[1]])
            if parts[1] == "falken-browser-ext" and parts[2] == "cog":
                pk.add("cog")
            # osyr-browser-ext packs its XPI from this folder's firefox/ and src/reader.js
            if parts[1] == "falken-browser-ext" and (parts[2] == "firefox" or parts[2:] == ["src", "reader.js"]):
                pk.add("osyr-browser-ext")
            if parts[2] == parts[1] + ".mk" and parts[1] != "osyr-browser":   # (nothing is built against it)
                notes.append(f"{path} changed: the packages built against {parts[1]} are not rebuilt (a new version "
                             f"may need their dirclean too)")
        elif parts[:3] == ["board", "osyr", "patches"] and len(parts) > 4:
            pk.add(parts[3])
        elif path in ("external.mk", f"configs/{DEFCONFIG}"):
            notes.append(f"{path} changed: a changed option of an already built package needs its dirclean by a "
                         f"person (Buildroot does not rebuild for it)")
    return sorted(pk), sorted(set(notes))


# --- time -----------------------------------------------------------------------------------------------------------

def default_deadline(start):
    """The first Monday 08:00 after start (local time): the same Monday when started before 08:00 on a Monday."""
    days = (7 - start.weekday()) % 7
    d = (start + datetime.timedelta(days=days)).replace(hour=8, minute=0, second=0, microsecond=0)
    return d if d > start else d + datetime.timedelta(days=7)


def cut_time(deadline, rollback_hours, boot_hours):
    """The latest moment the updated build may still run: after it, its own boot check, building back and booting
    again would not end by the deadline."""
    return deadline - datetime.timedelta(hours=rollback_hours + 2 * boot_hours)


def boot_budget(now, deadline, rollback_hours, boot_hours):
    """Seconds the update's own boot check may take (the QEMU wait included): what is left before building back and
    its boot check must start."""
    return (deadline - datetime.timedelta(hours=rollback_hours + boot_hours) - now).total_seconds()


def decide(build_ok, boot, stopped):
    """'success', 'unchecked' (built; the boot check could not run because another QEMU kept running: the build is
    kept) or 'rollback'."""
    if not build_ok or stopped:
        return "rollback"
    if boot.get("ok"):
        return "success"
    if boot.get("not_run") == "qemu":
        return "unchecked"
    return "rollback"


def rollback_mode(update_mode, incremental_failed=False):
    """A folder built from scratch for the update is built from scratch back too; an incremental one is built back
    incrementally first, from scratch only if that fails."""
    return "full" if update_mode == "full" or incremental_failed else "incremental"


def exit_code(result):
    if result.get("refused"):
        return 3
    if result.get("dry_run"):
        return 3 if result.get("would_refuse") else 0
    if result.get("outcome") == "success":
        return 0
    if result.get("outcome") == "unchecked":
        return 4
    return 1 if result.get("folder_ok") else 2


# --- OSYR Browser ---------------------------------------------------------------------------------------------------

def container_problem(setting, run=subprocess.run, which=shutil.which, status="/proc/self/status"):
    """Why the container tool cannot build the browser without root, or None."""
    try:
        words = shlex.split(setting or "")
    except ValueError:
        words = []
    if not words:
        return "OSYR_BROWSER_CONTAINER is empty"
    if any(os.path.basename(w) in ("sudo", "doas", "pkexec", "su") for w in words):
        return f"OSYR_BROWSER_CONTAINER is '{setting}': the weekly build never uses sudo"
    if not which(words[0]):
        return f"{words[0]} is not installed (docs/WEEKLY-BUILD.md, the browser)"
    docker = "docker" in os.path.basename(words[0])

    def ask(*args):
        try:
            r = run([*words, *args], capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            return False, str(e)
        return r.returncode == 0, (r.stdout if r.returncode == 0 else r.stderr).strip()

    def cannot(why):
        try:
            with open(status) as fh:
                if re.search(r"^NoNewPrivs:\s*1$", fh.read(), re.M):
                    why += " (it runs with NoNewPrivileges, which stops newuidmap: docs/WEEKLY-BUILD.md)"
        except OSError:
            pass
        return f"{setting} cannot run without root: {why}"

    ok, out = ask("info", "--format", "{{.SecurityOptions}}" if docker else "{{.Host.Security.Rootless}}")
    if not ok:
        return cannot(out[-200:] or "'info' failed")
    if (("rootless" not in out) if docker else (out != "true")):
        return cannot("it is not rootless")
    if not docker:
        # apt inside the container needs other users than root: one line in the map means no /etc/subuid range
        ok, out = ask("unshare", "cat", "/proc/self/uid_map")
        if not ok or len(out.splitlines()) < 2:
            return cannot("no subordinate user ids" + ("" if ok else f": {out[-200:]}"))
    return None


def edit_browser_pins(mk, hashes, version, release, tar_sha, json_sha):
    """(osyr-browser.mk, osyr-browser.hash) naming the new release."""
    if not review_mod.RE_ESR.fullmatch(version) or not re.fullmatch(r"[1-9][0-9]{0,3}", str(release)) \
            or not all(re.match(r"^[0-9a-f]{64}$", x) for x in (tar_sha, json_sha)):
        raise ValueError("bad browser version, number or sha256")
    for var, value in (("MOZILLA_VERSION", version), ("RELEASE", str(release))):
        mk, n = re.subn(rf"^(OSYR_BROWSER_{var} = )\S+$", lambda m: m.group(1) + value, mk, count=1, flags=re.M)
        if n != 1:
            raise ValueError(f"osyr-browser.mk: no OSYR_BROWSER_{var} line")
    stem = f"osyr-browser-{version}-{release}"
    for suffix, sha in ((".tar.xz", tar_sha), (".json", json_sha)):
        hashes, n = re.subn(rf"^sha256  [0-9a-f]{{64}}  osyr-browser-\S+{re.escape(suffix)}$",
                            f"sha256  {sha}  {stem}{suffix}", hashes, count=1, flags=re.M)
        if n != 1:
            raise ValueError(f"osyr-browser.hash: no line for the {suffix}")
    return mk, hashes


def browser_output(work, version, after):
    """(number, tarball, .json) of the newest release of `version` above number `after` in work/out, or None."""
    best = None
    try:
        names = os.listdir(os.path.join(work, "out"))
    except OSError:
        return None
    for name in names:
        m = re.fullmatch(rf"osyr-browser-{re.escape(version)}-([0-9]+)\.tar\.xz", name)
        if m and int(m.group(1)) > after and (best is None or int(m.group(1)) > best[0]):
            tar = os.path.join(work, "out", name)
            manifest = tar[:-len(".tar.xz")] + ".json"
            if os.path.isfile(manifest):
                best = (int(m.group(1)), tar, manifest)
    return best


def manifest_problem(manifest, version, tarball, main):
    """Why a built release must not be pinned, or None: only a clean one, of main's recipe, without PGO."""
    m = manifest or {}
    for what, ok in (("version", m.get("version") == version),
                     ("file", m.get("file") == tarball),
                     ("recipe_commit", bool(main) and m.get("recipe_commit") == main),
                     ("incremental", m.get("incremental") is False),
                     ("pgo_lto", m.get("pgo_lto") is False)):
        if not ok:
            return f"its {what} is {m.get(what)!r}: not a clean release of main {str(main)[:8]}"
    return None


def browser_work(state):
    return os.path.abspath(os.environ.get("OSYR_BROWSER_WORK") or os.path.join(state, "browser"))


def prune_work(work, keep=2):
    """Old things of the browser's work folder: the releases below the newest `keep` in out/, the downloads and sources
    of other versions, left-over result and stage folders. Only names the recipe makes; links are never followed."""
    def names(sub):
        try:
            return os.listdir(os.path.join(work, sub))
        except OSError:
            return []

    def remove(*parts):
        path = os.path.join(work, *parts)
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            try:
                os.unlink(path)
            except OSError:
                pass

    release = re.compile(r"osyr-browser-([0-9.]+esr)-([0-9]+)(-pgo)?\.(tar\.xz|tar\.xz\.sha512|json|checks)")
    found = [(m, n) for n in names("out") if (m := release.fullmatch(n))]
    kept = sorted({int(m[2]) for m, _ in found})[-keep:]
    versions = {m[1] for m, _ in found if int(m[2]) in kept}
    for m, n in found:
        if int(m[2]) not in kept:
            remove("out", n)
    for sub_dir in ("dl", "src"):
        for n in names(sub_dir):
            if versions and review_mod.RE_ESR.fullmatch(n) and n not in versions:
                remove(sub_dir, n)
    for n in names("src"):
        if re.fullmatch(r"stage\.\w+", n):
            remove("src", n)
    for n in names("."):
        if re.fullmatch(r"result\.\w+", n):
            remove(n)


def browser_tool():
    return os.environ.get("OSYR_BROWSER_CONTAINER", "podman")


def remove_container(tool, run=subprocess.run):
    """Removes a container of the recipe's name, and only that name (none there: nothing happens)."""
    try:
        run([*shlex.split(tool), "rm", "-f", BROWSER_CONTAINER_NAME], capture_output=True, text=True, timeout=120)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        print(f"could not remove the container: {e}", flush=True)


def browser_step(tree, state, problem_of=None, run=subprocess.run):
    """What osyr-weekly-browser.service runs: the request (a version and the packaged number, both checked) from the
    state folder, build.sh, the result back. The container tool comes from this unit's environment only."""
    req = load_json(os.path.join(state, BROWSER_REQUEST)) or {}
    version, after = str(req.get("version") or ""), req.get("release_after")
    if not review_mod.RE_ESR.fullmatch(version) or not isinstance(after, int) or not 0 <= after < 10000:
        print(f"{BROWSER_REQUEST}: no valid request", flush=True)
        return 1
    tool, work = browser_tool(), browser_work(state)
    res = {"token": req.get("token")}
    problem = (problem_of or container_problem)(tool)
    if problem:
        res.update(status="unavailable", why=problem)
    else:
        remove_container(tool, run)          # (left over from a run that was cut)
        env = dict(os.environ, DOCKER=tool, OSYR_BROWSER_CONTAINER=tool, RELEASE_AFTER=str(after))
        for k in ("KEEP_OBJ", "UPDATE_LOCK", "PGO"):   # (a release: clean, against the lock)
            env.pop(k, None)
        with open(os.path.join(state, BROWSER_LOG), "w") as log:
            r = run([os.path.join(tree, "browser-build", "build.sh"), version, work], env=env, cwd=tree, stdout=log,
                    stderr=subprocess.STDOUT)
        res.update(status="ran", rc=r.returncode)
        if r.returncode == 0:
            prune_work(work)
    save_json(os.path.join(state, BROWSER_RESULT), res)
    return 0


def browser_unit_problem(run=subprocess.run, which=shutil.which):
    """Why the browser's step is not available on this server, or None (asked without running Podman: this job cannot)."""
    try:
        words = shlex.split(browser_tool())
        if not words or not which(words[0]):
            return f"no rootless container tool ({browser_tool() or 'none'} is not installed)"
        r = run(["systemctl", "--user", "cat", BROWSER_UNIT], capture_output=True, text=True, timeout=60)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return f"cannot ask for {BROWSER_UNIT}: {e}"
    return None if r.returncode == 0 else f"{BROWSER_UNIT} is not installed (docs/WEEKLY-BUILD.md, the browser)"


def file_sha256(path):
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def browser_latest_end(deadline, rollback_hours, boot_hours, image_hours):
    """The latest moment the browser's build may still run: after it the image could not be built before its own cut."""
    return cut_time(deadline, rollback_hours, boot_hours) - datetime.timedelta(hours=image_hours)


def waiting_days(seen, published_version, today, signed=None):
    """(Mozilla's version, days, since) of the longest-waiting release newer than the published one, or None. seen:
    browser-seen.json; signed: (version, date) of a signature known from a built .json."""
    newer = {}
    for v, e in (seen or {}).items():
        if published_version and review_mod.version_key(v) <= review_mod.version_key(published_version):
            continue
        dates = [e.get("first_seen") if isinstance(e, dict) else None]
        if signed and signed[0] == v:
            dates.append((signed[1] or "")[:10])
        for d in dates:
            try:
                day = datetime.date.fromisoformat(d)
            except (TypeError, ValueError):
                continue
            newer[v] = min(day, newer.get(v, day))
    if not newer:
        return None
    since = min(newer.values())
    latest = max(newer, key=review_mod.version_key)
    return latest, max(0, (today - since).days), since.isoformat()


def boot_parts(tree):
    """The boot check's parts: with the browser's section when this tree's image has OSYR Browser (a tree built back
    to from before it has neither)."""
    try:
        with open(os.path.join(tree, "configs", DEFCONFIG)) as fh:
            conf = "\n" + fh.read()
        with open(os.path.join(tree, "tests", "vm-checks.sh"), errors="replace") as fh:
            checks = "\n" + fh.read()
    except OSError:
        return BOOT_ONLY
    if "\nBR2_PACKAGE_OSYR_BROWSER=y\n" in conf and f"\n# --- [{BROWSER_PART}]" in checks:
        return f"{BOOT_ONLY},{BROWSER_PART}"
    return BOOT_ONLY


def browser_lines(r):
    """The report's lines about OSYR Browser."""
    b = r.get("browser") or {}
    L = []
    if b.get("status") == "unavailable":
        L.append(f"Browser step not available: no rootless container tool ({b.get('why')}). The image has the previous "
                 f"browser.")
    elif b.get("status"):
        said = {"built": "built", "failed": "FAILED", "skipped": "skipped", "due": "would be built"}[b["status"]]
        L.append(f"Browser build ({b.get('to')}): {said}" + (f", {b['minutes']} min" if b.get("minutes") is not None
                                                            else "") + (f": {b['why']}" if b.get("why") else ""))
    if b.get("candidate") or b.get("published") or b.get("waiting"):
        line = (f"Browser: in the candidate {b.get('candidate') or 'none of ours'}, published "
                f"{b.get('published') or 'none of ours'}")
        w = b.get("waiting")
        if w:
            line += f"; Mozilla's {w[0]} has been waiting {w[1]} day{'' if w[1] == 1 else 's'} (since {w[2]})"
        L.append(line + ".")
    return L


# --- the report -----------------------------------------------------------------------------------------------------

def subject_of(r):
    if r.get("dry_run"):
        return "[OSYR] Weekly build: dry run"
    if r.get("refused"):
        return "[OSYR] Weekly build: not started"
    left = f", tree LEFT ON {r['branch']}" if r.get("left_on_branch") else ""
    if r.get("outcome") == "success":
        return "[OSYR] Weekly build: built and booted" + left
    if r.get("outcome") == "unchecked":
        return "[OSYR] Weekly build: built, boot NOT CHECKED" + left
    return "[OSYR] Weekly build: FAILED" + ("" if r.get("folder_ok") else ", folder NOT working")


def render_report(r):
    """The mail's text: short, the outcome first."""
    L = []
    if r.get("would_refuse"):
        L.append("A real run would NOT start now:")
        L += [f"  - {x}" for x in r["would_refuse"]]
    if r.get("refused"):
        L.append(f"OSYR weekly build {r.get('date', '')}: NOT STARTED.")
        L += [f"  - {x}" for x in r["refused"]]
        b = r.get("browser") or {}
        if b.get("kept"):
            L.append(f"The browser {b.get('to')} was built in this run and is kept in {b['kept']} (not committed to any "
                     f"branch used).")
        L.append("Nothing was changed by this run (tree, Buildroot and build folder as they were).")
    else:
        head = {"success": "built and booted", "unchecked": "built, but the boot was NOT CHECKED",
                "rollback": "FAILED", "stopped": "STOPPED", "error": "FAILED (error)"}.get(r.get("outcome"),
                                                                                          r.get("outcome") or "?")
        if r.get("dry_run"):
            head = "dry run (nothing changed, built, booted or mailed)"
        if r.get("left_on_branch"):
            head += f"; the tree is LEFT ON {r['branch']}"
        if (r.get("browser") or {}).get("status") in ("failed", "skipped"):
            head += "; THE BROWSER WAS NOT BUILT (the image has the previous one)"
        L.append(f"OSYR weekly build {r.get('date', '')}: {head}.")
        if r.get("stopped_half_built"):
            L.append("THE RUN WAS STOPPED WHILE BUILDING: THE FOLDER IS HALF BUILT. Rebuild it before any other use.")
        if r.get("branch") and not r.get("dry_run"):
            L.append(f"Branch: {r['branch']} at {(r.get('commit') or '?')[:8]} (main {(r.get('main') or '?')[:8]} + "
                     f"{len(r.get('applied') or [])} update commits). Not merged, not pushed, not published.")
        L.append("Updated: " + (", ".join(f"{a['kind']} {a['from']} -> {a['to']}" for a in r.get("applied") or [])
                                or "nothing (main as it is: the week's fixes)"))
        L += browser_lines(r)
        if r.get("planned") is not None and r.get("dry_run"):
            L.append("Would update: " + (", ".join(f"{a['kind']} {a['from']} -> {a['to']}" for a in r["planned"])
                                         or "nothing"))
        b, k = r.get("build") or {}, r.get("boot") or {}
        if b:
            L.append(f"Build ({b.get('mode')}): " + ("ok" if b.get("ok") else "FAILED") +
                     f", exit {b.get('rc')}, {b.get('minutes', '?')} min" +
                     (" (stopped: no time left to build back before the deadline)" if b.get("stopped") else ""))
        if k:
            state = "ok" if k.get("ok") else ("NOT CHECKED" if k.get("not_run") else "FAILED")
            L.append(f"Boot check ({k.get('parts') or BOOT_ONLY}): {state}" + (f", exit {k.get('rc')}" if not k.get("not_run") else "")
                     + (f": {k['summary']}" if k.get("summary") else ""))
        rb = r.get("rollback")
        if rb:
            L.append(f"Built back to the last good commit {(rb.get('commit') or '?')[:8]} (Buildroot "
                     f"{rb.get('buildroot')}, {rb.get('mode')}): build " + ("ok" if rb.get("build_ok") else "FAILED") +
                     ", boot " + ({True: "ok", False: "FAILED", None: "not run"}[rb.get("boot_ok")]))
        if r.get("folder_ok") is False and not r.get("dry_run"):
            L.append("THE BUILD FOLDER IS NOT IN A WORKING STATE: a person must rebuild it before any other build "
                     "(then scripts/weekly-build.py --clear-broken).")
        if r.get("tree_state"):
            L.append(f"Now: {r['tree_state']}.")
        if r.get("past_deadline"):
            L.append(f"It ran past the deadline ({r['deadline']}).")
    if r.get("last_good_note"):
        L.append(f"Note: {r['last_good_note']}")
    if r.get("needs_person"):
        L.append(f"Needs a person ({len(r['needs_person'])}):")
        for p in r["needs_person"][:12]:
            L.append(f"  - {p['kind']}{' ' + p['name'] if p.get('name') else ''} {p.get('from')} -> {p.get('to')}: "
                     f"{p['why']}")
        if len(r["needs_person"]) > 12:
            L.append(f"  ... {len(r['needs_person']) - 12} more in the review")
    for n in r.get("notes") or []:
        L.append(f"Note: {n}")
    if r.get("cve_line"):
        L.append(r["cve_line"])
    L.append(f"Logs: {r.get('run_dir', '?')} (job.log, build.log, boot.log, result.json)")
    return "\n".join(L) + "\n"


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump(data, f, indent=1, sort_keys=True, default=str)
    os.replace(path + ".tmp", path)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def linger_problem(user=None):
    """Why the account's user timers would not run while it is logged out, or None."""
    user = user or os.environ.get("USER") or ""
    try:
        r = subprocess.run(["loginctl", "show-user", user, "-p", "Linger", "--value"], capture_output=True, text=True,
                           timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return "could not ask loginctl whether the account lingers"
    if r.stdout.strip() != "yes":
        return (f"the account {user} does not linger (loginctl: {r.stdout.strip() or r.stderr.strip()[:80]}): its "
                f"timers stop when it logs out; a person runs 'sudo loginctl enable-linger {user}'")
    return None


# --- the lock -------------------------------------------------------------------------------------------------------

class Lock:
    """flock on STATE/lock, held for the whole run; the file says who holds it."""

    def __init__(self, path):
        self.path, self.f = path, None

    def acquire(self, info):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        f = open(self.path, "a+")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            f.seek(0)
            self.holder = f.read().strip()
            f.close()
            return False
        f.seek(0)
        f.truncate()
        f.write(info + "\n")
        f.flush()
        self.f = f
        return True

    def release(self):
        if self.f:
            self.f.seek(0)
            self.f.truncate()
            fcntl.flock(self.f, fcntl.LOCK_UN)
            self.f.close()
            self.f = None


def lock_holder(path):
    """Who holds the lock now, or None."""
    try:
        f = open(path, "a+")
    except OSError:
        return None
    with f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            f.seek(0)
            return f.read().strip() or "(unknown)"
        fcntl.flock(f, fcntl.LOCK_UN)
    return None



# --- the updates as edits -------------------------------------------------------------------------------------------

def edit_makefile(text, new):
    t, n = re.subn(r"^(BR_VERSION\s*:=\s*)\S+\s*$", lambda m: m.group(1) + new, text, count=1, flags=re.M)
    if n != 1:
        raise ValueError("Makefile: no BR_VERSION line")
    return t


def edit_defconfig(text, kernel):
    """The kernel's version, and the hash folder (BR2_GLOBAL_PATCH_DIR) once."""
    t, n = re.subn(r'^BR2_LINUX_KERNEL_CUSTOM_VERSION_VALUE="[^"]*"$',
                   f'BR2_LINUX_KERNEL_CUSTOM_VERSION_VALUE="{kernel}"', text, count=1, flags=re.M)
    if n != 1:
        raise ValueError("defconfig: no BR2_LINUX_KERNEL_CUSTOM_VERSION_VALUE line")
    if not re.search(r"^BR2_GLOBAL_PATCH_DIR=", t, re.M):
        t = t.rstrip("\n") + ("\n\n# Hashes of downloads Buildroot has none for (the kernel's custom version), written by "
                              "scripts/weekly-build.py\n# from kernel.org's signed sha256sums.asc "
                              "(docs/WEEKLY-BUILD.md). Only .hash files live there, no patches.\n"
                              + GLOBAL_PATCH_DIR + "\n")
    elif GLOBAL_PATCH_DIR not in t:
        raise ValueError("defconfig: BR2_GLOBAL_PATCH_DIR is set to another folder")
    return t


def kernel_hash_text(version, sha256, fpr):
    if not re.match(r"^\d+\.\d+\.\d+$", version) or not re.match(r"^[0-9a-f]{64}$", sha256 or ""):
        raise ValueError("bad kernel version or sha256")
    major = version.split(".")[0]
    return (f"# From https://www.kernel.org/pub/linux/kernel/v{major}.x/sha256sums.asc, its signature checked by\n"
            f"# scripts/weekly-build.py (key {fpr}, scripts/weekly/trusted-signers.txt).\n"
            f"sha256  {sha256}  linux-{version}.tar.xz\n")



# --- the job --------------------------------------------------------------------------------------------------------

class Job:
    def __init__(self, args):
        self.a = args
        self.tree = os.path.abspath(args.tree)
        self.build = os.path.join(self.tree, "build")
        self.out = os.path.join(self.build, "output")
        self.br = os.path.join(self.build, "buildroot")
        self.state = args.state
        self.start = datetime.datetime.now().astimezone()
        # (one folder per run, never shared: seconds and the process id, and made exclusively)
        stamp = self.start.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}" + ("-dry" if args.dry_run else "")
        os.makedirs(os.path.join(self.state, "runs"), exist_ok=True)
        n = 1
        while True:
            self.run_dir = os.path.join(self.state, "runs", stamp + (f"-{n}" if n > 1 else ""))
            try:
                os.mkdir(self.run_dir)
                break
            except FileExistsError:
                n += 1
        try:
            self.logf = open(os.path.join(self.run_dir, "job.log"), "a")
        except OSError:
            self.logf = None
        self.r = {"date": self.start.strftime("%Y-%m-%d %H:%M"), "run_dir": self.run_dir, "dry_run": args.dry_run,
                  "notes": [], "needs_person": []}
        self.deadline = (datetime.datetime.fromisoformat(args.deadline).astimezone() if args.deadline
                         else default_deadline(self.start))
        self.r["deadline"] = self.deadline.strftime("%a %Y-%m-%d %H:%M")
        self.child = None
        self.unit_running = False    # (the browser's unit, while this job waits for it)
        self.browser_new = None      # (number, tarball, .json) of a browser built in this run
        self.mailed_late = False
        self.touched_folder = False   # (set before the first step that changes build/output)
        self.mode = None
        self.token = secrets.token_hex(16)
        self.marks_written = False
        self.running_path = os.path.join(self.state, "running.json")
        self.broken_path = os.path.join(self.state, "broken.json")
        self.marker = os.path.join(self.build, MARKER)

    def log(self, msg):
        line = f"{datetime.datetime.now().strftime('%F %T')} {msg}"
        try:
            print(line, flush=True)
        except OSError:
            pass
        if self.logf:
            try:
                self.logf.write(line + "\n")
                self.logf.flush()
            except OSError:
                pass   # (a full disk must not stop the job from building back and mailing)

    def git(self, *args, check=True, where=None):
        r = subprocess.run(["git", "-C", where or self.tree, *args], capture_output=True, text=True)
        self.log(f"$ git -C {where or self.tree} {' '.join(args)} -> {r.returncode}")
        if check and r.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()[-300:]}")
        return r.stdout.strip()

    def br_make(self, *targets):
        return ["make", "-C", self.br, f"O={self.out}", f"BR2_EXTERNAL={self.tree}", *targets]

    def br_tag(self):
        return subprocess.run(["git", "-C", self.br, "describe", "--tags", "--exact-match"], capture_output=True,
                              text=True).stdout.strip()

    def commit_br(self, commit):
        """BR_VERSION in the Makefile of a commit."""
        r = subprocess.run(["git", "-C", self.tree, "show", f"{commit}:Makefile"], capture_output=True, text=True)
        return makefile_br(r.stdout) if r.returncode == 0 else None

    def touch(self):
        """From here on the folder changes: said in running.json, so a run that dies leaves that known."""
        self.touched_folder = True
        if self.marks_written:
            try:
                save_json(self.running_path, dict(load_json(self.running_path) or {}, touched=True))
            except OSError as e:
                self.log(f"could not update {self.running_path}: {e}")

    def run_logged(self, cmd, logname, env=None, cut=None, timeout=None):
        """Runs cmd (a list, no shell) with all output appended to run_dir/logname; returns (rc, stopped). With `cut`
        (a datetime) or `timeout` (seconds) the command's own process group is stopped when it is reached."""
        path = os.path.join(self.run_dir, logname)
        self.log(f"$ {' '.join(cmd)}  (output: {path})")
        t0 = time.time()
        with open(path, "a") as f:
            f.write(f"\n### {datetime.datetime.now().strftime('%F %T')} $ {' '.join(cmd)}\n")
            f.flush()
            p = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=self.tree, env=env,
                                 start_new_session=True)
            self.child = p
            stopped = False
            while p.poll() is None:
                time.sleep(20)
                now = datetime.datetime.now().astimezone()
                if not self.mailed_late and now > self.deadline:
                    self.mailed_late = True
                    self.r["past_deadline"] = True
                    self.mail("[OSYR] Weekly build still running past its deadline",
                              f"The weekly build started {self.r['date']} is still running at "
                              f"{now.strftime('%a %H:%M')} (step: {' '.join(cmd)[:120]}).\n"
                              f"Do not build in the folder until its report arrives. Logs: {self.run_dir}\n")
                if (cut and now > cut) or (timeout and time.time() - t0 > timeout):
                    self.log(f"stopping pid {p.pid} (its own process group): " +
                             ("the cut time " + cut.strftime("%a %H:%M") if cut and now > cut else "timeout"))
                    self.kill_child()
                    stopped = True
            rc = p.returncode
            self.child = None
            try:
                f.write(f"### exit {rc} after {int(time.time() - t0)} s{' (stopped)' if stopped else ''}\n")
            except OSError:
                pass
        self.log(f"exit {rc} after {int((time.time() - t0) / 60)} min{' (stopped)' if stopped else ''}")
        return rc, stopped

    def kill_child(self):
        p = self.child
        if not p or p.poll() is not None:
            return
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        for _ in range(60):
            if p.poll() is not None:
                return
            time.sleep(1)
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait()

    def stop_browser_unit(self):
        """A stopped wait leaves the unit running: stop it (its ExecStopPost removes the container)."""
        if not self.unit_running:
            return
        try:
            r = subprocess.run(["systemctl", "--user", "stop", BROWSER_UNIT], capture_output=True, text=True,
                               timeout=420)
            self.log(f"stopped {BROWSER_UNIT}: exit {r.returncode}")
        except (OSError, subprocess.TimeoutExpired) as e:
            self.log(f"could not stop {BROWSER_UNIT}: {e}")
        self.unit_running = False

    def mail(self, subject, body):
        if self.a.dry_run or self.a.no_mail:
            self.log(f"(mail not sent{' in a dry run' if self.a.dry_run else ''}: {subject})")
            return
        if not os.path.isfile(MAIL):
            self.log(f"mail not sent: no {MAIL}")
            self.r["notes"].append(f"the mail could not be sent (no {MAIL})")
            return
        try:
            r = subprocess.run([sys.executable, MAIL, subject], input=body, capture_output=True, text=True,
                               timeout=120)
            self.log(f"mail '{subject}': exit {r.returncode} {r.stderr.strip()[-200:]}")
        except (OSError, subprocess.TimeoutExpired) as e:
            self.log(f"mail '{subject}' failed: {e}")

    # --- marks ---

    def write_marks(self):
        save_json(self.running_path, {"pid": os.getpid(), "start": self.start.isoformat(timespec="seconds"),
                                      "start_ts": self.start.timestamp(), "run_dir": self.run_dir, "touched": False})
        with open(self.marker, "w") as f:
            f.write(f"The weekly build (scripts/weekly-build.py) runs: pid {os.getpid()}, since "
                    f"{self.start.isoformat(timespec='seconds')}, deadline {self.r['deadline']}.\n"
                    f"Do not build, boot or publish from this folder until it ends. Log: {self.run_dir}\n"
                    f"token: {self.token}\n")
        self.marks_written = True

    def clear_marks(self):
        for p in (self.running_path, self.marker):
            try:
                os.unlink(p)
            except FileNotFoundError:
                pass
            except OSError as e:
                self.log(f"could not remove {p}: {e}")

    def previous_marks(self):
        """(reason, since) when a previous run died (its marks are here and we hold the lock), else (None, None)."""
        running = load_json(self.running_path) if os.path.exists(self.running_path) else None
        try:
            mark = open(self.marker, errors="replace").read()
        except OSError:
            mark = None
        if os.path.exists(self.running_path) and running is None:
            running = {}
        why = died_run(running, mark)
        if not why:
            return None, None
        since = (running or {}).get("start_ts") or (os.path.getmtime(self.marker) if mark is not None else 0)
        return why, since

    def broken_mark(self, folder_commit):
        """The broken-folder mark, cleared when a finished build was made after it. None when there is none."""
        b = load_json(self.broken_path)
        if not b:
            return None
        img = os.path.join(self.out, "images", "osyr.img")
        mtime = os.path.getmtime(img) if os.path.isfile(img) else None
        if broken_cleared(b, folder_commit, mtime):
            self.log(f"the broken-folder mark of {b.get('date')} is cleared: a finished build ({folder_commit[:8]}) "
                     f"was made after it")
            if not self.a.dry_run:
                os.unlink(self.broken_path)
            return None
        return b

    # --- checks ---

    def checks(self):
        """Every reason not to start (a list); also chooses the last good commit."""
        why = []
        why += busy_reasons(read_procs(), self.tree, skip=own_family())
        r = subprocess.run(["systemctl", "is-active", "-q", "osyr-lambda-bench"])
        if r.returncode == 0:
            why.append("the night test of the published image runs (osyr-lambda-bench)")
        if not self.a.ignore_linger:
            lp = linger_problem()
            if lp:
                why.append(lp)
        folder, bad = folder_state(self.out)
        b = self.broken_mark(folder)
        if b:
            why.append(f"the folder was left broken ({b.get('date')}: {b.get('why')}): a person rebuilds it, then "
                       f"scripts/weekly-build.py --clear-broken")
        published = read_kv(os.path.join(RELEASES, "osyr.img.xz.info")).get("COMMIT")
        try:
            last_tested = open(LAST_TESTED).read().strip()
        except OSError:
            last_tested = None
        h, note = publish_halfway(self.build, folder, published)
        if h:
            why.append(h)
        if note:
            self.r["notes"].append(note)
        if not self.a.skip_night_test_guard:
            n = night_test_pending(published, last_tested, folder)
            if n:
                why.append(n)
        br_v, _ = review_mod.current_pins(self.tree)
        tag = self.br_tag()
        if bad:
            why.append(f"the folder holds no finished build: {bad}")
        elif subprocess.run(["git", "-C", self.tree, "cat-file", "-e", folder + "^{commit}"]).returncode:
            why.append(f"the folder's commit {folder[:8]} is not in the repository")
        else:
            c = consistency(folder_buildroot(self.out), tag, self.commit_br(folder))
            if c:
                why.append(c)
        good, note = choose_last_good(folder if not bad else None, load_json(os.path.join(self.state, "last-good.json")),
                                      published)
        if not good:
            why.append(note)
        else:
            self.r["last_good"], self.r["last_good_note"] = good, note
            self.r["last_good_buildroot"] = self.commit_br(good)
            if not self.r["last_good_buildroot"]:
                why.append(f"cannot read Buildroot's version of the last good commit {good[:8]}")
        if self.tree != subprocess.run(["git", "-C", self.tree, "rev-parse", "--show-toplevel"], capture_output=True,
                                       text=True).stdout.strip():
            why.append(f"{self.tree} is not the top of a git tree")
        branch = subprocess.run(["git", "-C", self.tree, "branch", "--show-current"], capture_output=True,
                                text=True).stdout.strip()
        if branch != "main":
            why.append(f"the tree is on '{branch or 'a detached commit'}', not main")
        dirty = subprocess.run(["git", "-C", self.tree, "status", "--porcelain"], capture_output=True,
                               text=True).stdout.strip()
        if dirty:
            why.append(f"the tree has uncommitted or untracked files: {dirty.splitlines()[0]} ...")
        if tag != br_v:
            why.append(f"build/buildroot is at '{tag or '?'}', not the Makefile's {br_v}")
        if subprocess.run(["git", "-C", self.br, "status", "--porcelain"], capture_output=True,
                          text=True).stdout.strip():
            why.append("build/buildroot has local changes")
        why += browser_file_problems(self.tree, os.environ.get("BR2_DL_DIR") or os.path.join(self.br, "dl"),
                                     self.a.offline)
        free = review_mod.free_gb(self.build)
        if free < MIN_FREE_GB:
            why.append(f"only {free:.0f} GB free (at least {MIN_FREE_GB:.0f})")
        if cut_time(self.deadline, self.rollback_hours(), BOOT_HOURS) < self.start:
            why.append(f"too late: building back would not end by {self.r['deadline']}")
        return why

    def rollback_hours(self):
        d = load_json(os.path.join(self.state, "durations.json")) or {}
        return max(ROLLBACK_HOURS, d.get("full_hours", 0) * 1.15)

    # --- the browser ---

    def dl_dir(self):
        return os.environ.get("BR2_DL_DIR") or os.path.join(self.br, "dl")

    def durations(self):
        return load_json(os.path.join(self.state, "durations.json")) or {}

    def save_duration(self, **kw):
        try:
            save_json(os.path.join(self.state, "durations.json"), dict(self.durations(), **kw))
        except OSError as e:
            self.log(f"could not record the duration: {e}")

    def build_browser(self, item, base_updates):
        """browser-build/build.sh for the review's item, on main, in the browser's own unit. Sets r['browser']; on
        success keeps the files in self.browser_new for commit_browser(). Never stops the image build."""
        b = self.r["browser"]

        def end(status, why=None):
            b.update(status=status, why=why)
            self.log(f"browser build {status}" + (f": {why}" if why else ""))

        try:
            version = item["to"]
            if not review_mod.RE_ESR.fullmatch(version):
                return end("skipped", f"not an ESR version: {version!r}")
            problem = browser_unit_problem()
            if problem:
                return end("unavailable", problem)
            with open(os.path.join(self.tree, "package", "osyr-browser", "osyr-browser.mk")) as fh:
                _, number, _ = review_mod.browser_pin(fh.read())
            number = int(number)
            if item.get("note"):
                return end("skipped", item["note"])
            work = browser_work(self.state)
            free = review_mod.free_gb(work)
            if free < BROWSER_MIN_FREE_GB + MIN_FREE_GB:
                return end("skipped", f"only {free:.0f} GB free (the browser needs {BROWSER_MIN_FREE_GB:.0f} and the "
                                      f"image {MIN_FREE_GB:.0f})")
            d = self.durations()
            hours = d.get("browser_hours", BROWSER_HOURS) * 1.15
            image = d.get("full_hours", FULL_HOURS) if base_updates else INCREMENTAL_HOURS
            last = browser_latest_end(self.deadline, self.rollback_hours(), BOOT_HOURS, image)
            now = datetime.datetime.now().astimezone()
            if now + datetime.timedelta(hours=hours) > last:
                return end("skipped", f"no time: it takes about {int(hours * 60)} min and would have to end by "
                                      f"{last.strftime('%a %H:%M')} to leave the image build its "
                                      f"{image:.1f} h ({'from scratch' if base_updates else 'incremental'})")
            result_path = os.path.join(self.state, BROWSER_RESULT)
            for old in (result_path, os.path.join(self.state, BROWSER_LOG)):
                if os.path.exists(old):
                    os.unlink(old)
            save_json(os.path.join(self.state, BROWSER_REQUEST),
                      {"version": version, "release_after": number, "token": self.token})
            self.unit_running = True
            t0 = time.time()
            rc, stopped = self.run_logged(["systemctl", "--user", "start", "--wait", BROWSER_UNIT], "browser-unit.log",
                                          cut=last)
            b["minutes"] = int((time.time() - t0) / 60)
            if stopped:
                self.stop_browser_unit()
            self.unit_running = False
            try:
                shutil.copyfile(os.path.join(self.state, BROWSER_LOG), os.path.join(self.run_dir, "browser.log"))
            except OSError:
                pass
            if stopped:
                return end("failed", f"stopped at {last.strftime('%H:%M')} to leave time for the image (browser.log)")
            res = load_json(result_path) or {}
            if rc != 0 or res.get("token") != self.token:
                return end("failed", f"{BROWSER_UNIT} ended with {rc} and no result (journalctl --user -u "
                                     f"{BROWSER_UNIT})")
            if res.get("status") == "unavailable":
                return end("unavailable", res.get("why"))
            if res.get("rc") != 0:
                return end("failed", f"build.sh ended with {res.get('rc')} (browser.log)")
            out = browser_output(work, version, number)
            if not out:
                return end("failed", f"build.sh ended 0 but left no new release of {version} in {work}/out")
            manifest = load_json(out[2])
            wrong = manifest_problem(manifest, version, os.path.basename(out[1]), self.r.get("main"))
            if wrong:
                return end("failed", f"{out[2]}: {wrong}")
            b["signed"] = manifest.get("mozilla_signature_date")
            b["to"] = f"{version}-{out[0]}"
            b["kept"] = os.path.join(work, "out")
            self.browser_new = (version, *out)
            self.save_duration(browser_hours=round((time.time() - t0) / 3600, 2))
            end("built")
        except Stopped:
            raise
        except Exception as e:
            self.kill_child()
            self.stop_browser_unit()
            end("failed", f"{type(e).__name__}: {e}")

    def tree_changed(self):
        """Why the live tree is no longer what this run started from (a person worked in it), or None."""
        branch = self.git("branch", "--show-current")
        if branch != "main":
            return f"the tree is on '{branch or 'a detached commit'}', not main"
        head = self.git("rev-parse", "HEAD")
        if head != self.r["main"]:
            return f"main moved ({self.r['main'][:8]} -> {head[:8]})"
        dirty = self.git("status", "--porcelain")
        return f"the tree has uncommitted or untracked files: {dirty.splitlines()[0]} ..." if dirty else None

    def keep_work(self):
        """Before a forced checkout: changes of tracked files (a person's, made while this job built) go to the stash
        list, where they can be applied again."""
        if not self.git("status", "--porcelain", "--untracked-files=no", check=False):
            return
        sha = self.git("stash", "create", check=False)
        if sha:
            what = f"weekly-build {self.start.strftime('%Y-%m-%d %H:%M')}: uncommitted changes set aside"
            self.git("stash", "store", "-m", what, sha, check=False)
            self.r["notes"].append(f"uncommitted changes in the tree were set aside: git stash apply {sha[:12]}")

    def commit_browser(self):
        """The built browser into the download folder and package/osyr-browser, committed on the week's branch; then
        the files are asked for again as before any build. True when committed; else the previous browser stays."""
        version, number, tar, manifest = self.browser_new
        b = self.r["browser"]
        pkg = os.path.join(self.tree, "package", "osyr-browser")
        committed = None
        try:
            if self.git("status", "--porcelain", "--", "package/osyr-browser"):
                b.update(status="failed", why="package/osyr-browser has uncommitted changes: left as they are")
                return False
            dest = os.path.join(self.dl_dir(), "osyr-browser")
            os.makedirs(dest, exist_ok=True)
            shas = []
            for src in (tar, manifest):
                to = os.path.join(dest, os.path.basename(src))
                shutil.copyfile(src, to + ".tmp")
                os.replace(to + ".tmp", to)
                shas.append(file_sha256(to))
            mk_path, hash_path = os.path.join(pkg, "osyr-browser.mk"), os.path.join(pkg, "osyr-browser.hash")
            with open(mk_path) as f, open(hash_path) as g:
                mk, hashes = edit_browser_pins(f.read(), g.read(), version, number, *shas)
            write(mk_path, mk)
            write(hash_path, hashes)
            self.git("add", "package/osyr-browser")
            self.git("commit", "-q", "-m", f"weekly: OSYR Browser {version}-{number}\n\nBuilt by "
                     "scripts/weekly-build.py with browser-build/; not reviewed by a person yet.", "--",
                     "package/osyr-browser")
            committed = self.git("rev-parse", "HEAD")
            problems = browser_file_problems(self.tree, self.dl_dir(), offline=True)
            if problems:
                raise RuntimeError("; ".join(problems))
            return True
        except Stopped:
            raise
        except Exception as e:
            # (only our commit and only that folder are undone: whatever else is in the tree stays)
            if committed and self.git("rev-parse", "HEAD") == committed:
                self.git("reset", "-q", "--soft", "HEAD~1")
            self.git("reset", "-q", "HEAD", "--", "package/osyr-browser", check=False)
            self.git("checkout", "-q", "--", "package/osyr-browser", check=False)
            b.update(status="failed", why=f"it was built but could not be put in the package: {type(e).__name__}: {e}")
            self.log(f"browser: {b['why']}")
            return False

    def browser_report(self):
        """Which browser the candidate and the published image have, and how long Mozilla's release has waited."""
        if "browser" not in self.r:
            return
        b = self.r["browser"]
        try:
            rel = load_json(os.path.join(self.out, "target", "usr", "share", "osyr", "browser", "release.json"))
            b["candidate"] = f"{rel['version']}-{rel['release']}" if rel else None
            published = read_kv(os.path.join(RELEASES, "osyr.img.xz.info")).get("COMMIT")
            version = None
            if published:
                r = subprocess.run(["git", "-C", self.tree, "show", f"{published}:package/osyr-browser/osyr-browser.mk"],
                                   capture_output=True, text=True)
                if r.returncode == 0:
                    version, number, _ = review_mod.browser_pin(r.stdout)
                    b["published"] = f"{version}-{number}"
            signed = (b["to"].rsplit("-", 1)[0], b["signed"]) if b.get("signed") else None
            b["waiting"] = waiting_days(review_mod.seen_load(self.state), version, self.start.date(), signed)
        except (OSError, KeyError, TypeError, ValueError) as e:
            self.r["notes"].append(f"the browser's versions could not be read: {type(e).__name__}: {e}")

    # --- the update ---

    def apply_updates(self, safe, review):
        """Branch and commit each safe update; returns the list applied (Buildroot's checkout follows)."""
        applied = []
        day = self.start.strftime("%Y%m%d")
        branch = f"weekly-{day}"
        n = 2
        while subprocess.run(["git", "-C", self.tree, "rev-parse", "--verify", "-q", f"refs/heads/{branch}"],
                             capture_output=True).returncode == 0:
            branch = f"weekly-{day}-{n}"
            n += 1
        self.git("checkout", "-q", "-b", branch, "main")
        self.r["branch"] = branch
        signers = review_mod.read_signers(os.path.join(self.tree, "scripts", "weekly", "trusted-signers.txt"))
        for s in safe:
            if s["kind"] == "buildroot":
                new = s["to"]
                if not review_mod.RE_BR_TAG.match(new):
                    raise RuntimeError(f"not a Buildroot tag: {new!r}")
                want = (review.get("buildroot") or {}).get("tag_object")
                # the tag into Buildroot's own clone: the same tag object the review checked, its signature checked
                # again here, then checked out and Buildroot's own version compared
                self.git("fetch", "-q", "--depth", "1", "origin", f"refs/tags/{new}:refs/tags/{new}", where=self.br)
                ok, why = review_mod.verify_git_tag(os.path.join(self.br, ".git"), new, signers)
                got = review_mod.tag_object_id(os.path.join(self.br, ".git"), new)
                if ok and (not want or got != want):
                    ok, why = False, f"the tag object here ({got}) is not the one the review checked ({want})"
                self.log(f"Buildroot {new}: {why}")
                if not ok:
                    self.r["needs_person"].append({"kind": "buildroot", "from": s["from"], "to": new,
                                                   "why": f"tag in build/buildroot: {why}"})
                    continue
                self.git("checkout", "-q", "--detach", got, where=self.br)
                inside = re.search(r"^export BR2_VERSION\s*:=\s*(\S+)\s*$",
                                   open(os.path.join(self.br, "Makefile")).read(), re.M)
                if not inside or inside.group(1) != new:
                    self.git("checkout", "-q", "--detach", f"refs/tags/{s['from']}", where=self.br)
                    self.r["needs_person"].append({"kind": "buildroot", "from": s["from"], "to": new,
                                                   "why": f"the tagged tree says BR2_VERSION "
                                                          f"{inside.group(1) if inside else '?'}, not {new}"})
                    continue
                path = os.path.join(self.tree, "Makefile")
                write(path, edit_makefile(open(path).read(), new))
                self.git("add", "Makefile")
                self.git("commit", "-q", "-m", f"weekly: Buildroot {s['from']} -> {new} (same stable branch; its tag "
                         f"signature checked: {why})\n\nscripts/weekly-build.py; not reviewed by a person yet.", "--", "Makefile")
                applied.append(s)
            elif s["kind"] == "kernel":
                k = review["kernel"]
                m = re.search(r"[0-9A-F]{40}", k.get("sums_why") or "")
                d = os.path.join(self.tree, "configs", DEFCONFIG)
                write(d, edit_defconfig(open(d).read(), s["to"]))
                text = kernel_hash_text(s["to"], s["sha256"], m.group(0) if m else "?")
                for pkg in ("linux", "linux-headers"):
                    write(os.path.join(self.tree, HASH_DIR, pkg, pkg + ".hash"), text)
                self.git("add", f"configs/{DEFCONFIG}", HASH_DIR)
                self.git("commit", "-q", "-m", f"weekly: kernel {s['from']} -> {s['to']} (same series; sha256 from "
                         f"kernel.org's signed list: {k.get('sums_why')})\n\nscripts/weekly-build.py; not reviewed by a "
                         f"person yet.", "--", f"configs/{DEFCONFIG}", HASH_DIR)
                applied.append(s)
        return applied

    def build_folder(self, mode, base_commit, cut=None, logname="build.log"):
        """Builds the folder for the commit checked out now. mode 'full' (from scratch) or 'incremental'."""
        t0 = time.time()
        res = {"mode": mode}
        steps = []
        self.mode = mode
        if mode == "full":
            out = os.path.realpath(self.out)
            if out != os.path.join(os.path.realpath(self.build), "output"):
                raise RuntimeError(f"refusing to delete {out}: not this tree's build/output")
            self.touch()
            if os.path.isdir(out):
                self.log(f"deleting {out} (a build from scratch; downloads and ccache are kept)")
                shutil.rmtree(out)
        steps.append(self.br_make(DEFCONFIG))
        if mode == "incremental":
            changed = self.git("diff", "--name-only", base_commit, "HEAD").splitlines() if base_commit else []
            pkgs, notes = dirclean_plan(changed, package_targets(self.tree))
            self.r["notes"] += [n for n in notes if n not in self.r["notes"]]
            res["dirclean"] = pkgs
            for p in pkgs:
                steps.append(self.br_make(f"{p}-dirclean"))
        steps.append([sys.executable, os.path.join(self.tree, "scripts", "per-package-stale.py"), "--fix", "--quiet"])
        steps.append(self.br_make(f"-j{os.cpu_count() or 1}"))
        rc, stopped = 0, False
        self.touch()
        for cmd in steps:
            if cmd[0] == sys.executable and "osyr-browser-ext" in res.get("dirclean", []):
                for x in (os.path.join(self.out, "target", p) for p in XPIS):
                    if os.path.lexists(x):
                        self.log(f"removing the old {x}")
                        os.unlink(x)
            if cmd[0] == sys.executable and mode == "full":
                continue   # (nothing old in a folder built from scratch)
            rc, stopped = self.run_logged(cmd, logname, cut=cut)
            if cmd[0] == sys.executable:
                rc = 0 if rc in (0, 1) else rc   # per-package-stale: 1 = paths left as they are (the build says)
            if rc != 0 or stopped:
                break
        kv = read_kv(os.path.join(self.out, "target", "etc", "osyr", "build-info"))
        head = self.git("rev-parse", "HEAD")
        img = os.path.join(self.out, "images", "osyr.img")
        fresh = os.path.isfile(img) and os.path.getmtime(img) >= t0
        res.update(rc=rc, stopped=stopped, minutes=int((time.time() - t0) / 60),
                   ok=(rc == 0 and not stopped and kv.get("COMMIT") == head and kv.get("DIRTY") == "no" and fresh))
        if rc == 0 and not res["ok"]:
            res["why"] = (f"make ended 0 but build-info says {kv.get('COMMIT', '?')[:8]} DIRTY={kv.get('DIRTY')} "
                          f"(expected {head[:8]}), image {'new' if fresh else 'not rebuilt'}")
            self.log(res["why"])
        if mode == "full" and res["ok"]:
            self.save_duration(full_hours=round((time.time() - t0) / 3600, 2))
        return res

    def qemu_busy(self):
        return [x for x in busy_reasons(read_procs(), self.tree, skip=own_family()) if x.startswith("QEMU")]

    def boot_check(self, logname="boot.log", budget=None):
        """{ok, rc, summary[, not_run]}. budget: the seconds it may take, QEMU wait included (None: no limit but its
        own timeout). not_run: 'qemu' (another QEMU kept running) or 'time' (no time left)."""
        t0 = time.time()
        if budget is not None and budget < BOOT_MIN_SECONDS:
            return {"ok": False, "rc": None, "not_run": "time",
                    "summary": f"not run: only {int(budget / 60)} min left before building back must start"}
        wait = QEMU_WAIT if budget is None else min(QEMU_WAIT, budget - BOOT_MIN_SECONDS)
        if self.qemu_busy():
            self.log(f"another QEMU runs: the boot check waits up to {int(wait / 60)} min")
            while self.qemu_busy() and time.time() - t0 < wait:
                time.sleep(20)
            if self.qemu_busy():
                return {"ok": False, "rc": None, "not_run": "qemu", "summary": "not run: another QEMU kept running"}
        timeout = BOOT_TIMEOUT if budget is None else min(BOOT_TIMEOUT, budget - (time.time() - t0))
        parts = boot_parts(self.tree)
        env = dict(os.environ, ONLY=parts, OSYR_WEEKLY_TOKEN=self.token)
        rc, stopped = self.run_logged([sys.executable, os.path.join(self.tree, "tests", "run.py"), "vm"], logname,
                                      env=env, timeout=timeout)
        summary = None
        try:
            for line in open(os.path.join(self.run_dir, logname), errors="replace"):
                m = re.search(r"(\d+/\d+ passed.*)", line)
                if m:
                    summary = m.group(1)[:120]
        except OSError:
            pass
        return {"ok": rc == 0 and not stopped, "rc": rc, "parts": parts,
                "summary": summary or ("timed out" if stopped else None)}

    def record_good(self):
        """After a passed boot check: the folder's commit is the new last good state."""
        kv = read_kv(os.path.join(self.out, "target", "etc", "osyr", "build-info"))
        try:
            save_json(os.path.join(self.state, "last-good.json"),
                      {"commit": kv.get("COMMIT"), "buildroot": folder_buildroot(self.out),
                       "date": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                       "run_dir": self.run_dir})
        except OSError as e:
            self.log(f"could not record the last good build: {e}")

    def put_back(self):
        """The tree on main and build/buildroot at main's version; says how they are left."""
        try:
            if subprocess.run(["git", "-C", self.tree, "branch", "--show-current"], capture_output=True,
                              text=True).stdout.strip() != "main":
                self.keep_work()
                self.git("checkout", "-q", "-f", "main")
            want, _ = review_mod.current_pins(self.tree)
            if want and self.br_tag() != want:
                self.git("checkout", "-q", "--detach", f"refs/tags/{want}", where=self.br)
            ok = True
        except Exception as e:
            self.log(f"could not put the tree or Buildroot back: {e}")
            ok = False
        self.r["tree_state"] = self.describe_state()
        return ok

    def describe_state(self):
        branch = subprocess.run(["git", "-C", self.tree, "branch", "--show-current"], capture_output=True,
                                text=True).stdout.strip() or "a detached commit"
        head = subprocess.run(["git", "-C", self.tree, "rev-parse", "--short=8", "HEAD"], capture_output=True,
                              text=True).stdout.strip()
        folder = read_kv(os.path.join(self.out, "target", "etc", "osyr", "build-info")).get("COMMIT", "?")[:8]
        return (f"tree on {branch} ({head}), build/buildroot at {self.br_tag() or '?'}, the folder's build-info says "
                f"{folder} with Buildroot {folder_buildroot(self.out) or '?'}")

    def rollback(self, update_mode):
        good, br_old = self.r["last_good"], self.r["last_good_buildroot"]
        rb = {"commit": good, "buildroot": br_old}
        self.r["rollback"] = rb
        self.r["folder_ok"] = False   # (until the build back and its boot check pass)
        self.log(f"building back to the last good commit {good[:8]} (Buildroot {br_old})")
        try:
            weekly_head = self.git("rev-parse", "HEAD")
            self.keep_work()
            self.git("checkout", "-q", "-f", "--detach", good)
            if self.br_tag() != br_old:
                self.git("checkout", "-q", "--detach", f"refs/tags/{br_old}", where=self.br)
            mode = rollback_mode(update_mode)
            res = self.build_folder(mode, weekly_head, logname="rollback-build.log")
            if not res["ok"] and mode == "incremental":
                self.log("building back incrementally failed: from scratch now")
                mode = rollback_mode(update_mode, incremental_failed=True)
                res = self.build_folder(mode, None, logname="rollback-build.log")
            rb.update(mode=mode, build_ok=res["ok"], build=res)
            rb["boot_ok"] = None
            if res["ok"]:
                b = self.boot_check("rollback-boot.log")
                rb["boot_ok"], rb["boot"] = b["ok"], b
                if b["ok"]:
                    self.record_good()
            self.r["folder_ok"] = bool(res["ok"] and rb["boot_ok"])
        finally:
            self.put_back()

    # --- the run ---

    def run(self):
        a = self.a
        lock = Lock(os.path.join(self.state, "lock"))
        if not lock.acquire(f"pid {os.getpid()} since {self.start.isoformat(timespec='seconds')} run {self.run_dir}"):
            self.r["refused"] = [f"another weekly build holds the lock: {lock.holder}"]
            return self.finish()
        try:
            return self.body()
        finally:
            lock.release()

    def body(self):
        a = self.a
        try:
            died, since = self.previous_marks()
            if died:
                self.log(f"refused: {died}")
                if a.dry_run:
                    self.r.setdefault("would_refuse", []).append(died)
                else:
                    save_json(self.broken_path, {"date": datetime.datetime.fromtimestamp(since).isoformat(
                        timespec="seconds") if since else "?", "since": since or time.time(), "why": died})
                    self.clear_marks()
                    self.r["refused"] = [died + "; the folder counts as broken until a finished build is made "
                                         "(or scripts/weekly-build.py --clear-broken)"]
                    return self.finish()
            if not a.dry_run:
                self.write_marks()
            why = self.checks()
            for w in why:
                self.log(f"refused: {w}")
            if why and not a.dry_run:
                self.r["refused"] = why
                return self.finish()
            if why:
                self.r["would_refuse"] = self.r.get("would_refuse", []) + why
            main = self.git("rev-parse", "main")
            self.r["main"] = main
            self.log(f"main {main[:8]}; last good {(self.r.get('last_good') or '?')[:8]} with Buildroot "
                     f"{self.r.get('last_good_buildroot')}; deadline {self.r['deadline']}; cut for the updated build "
                     f"{cut_time(self.deadline, self.rollback_hours(), BOOT_HOURS).strftime('%a %H:%M')}")
            rv = review_mod.review(self.tree, self.br, self.state, review_mod.Net(a.offline), cve=False, log=self.log)
            save_json(os.path.join(self.run_dir, "review.json"), rv)
            if rv.get("error"):
                raise RuntimeError(rv["error"])
            safe, person = rv["safe"], rv["needs_person"]
            self.r["needs_person"] += person
            self.r["planned"] = safe
            prev = load_json(os.path.join(self.state, "review.json"))
            if isinstance(prev, dict) and isinstance(prev.get("cves"), dict):
                n = sum(len(v["affects"]) for v in prev["cves"].values())
                self.r["cve_line"] = f"CVEs (daily review of {prev.get('date', '?')[:16]}): {n} known in " \
                                     f"{len(prev['cves'])} packages; details in {os.path.join(self.state, 'review.txt')}"
            browser = next((s for s in safe if s["kind"] == "browser"), None)
            base = [s for s in safe if s["kind"] != "browser"]   # (only these make the image a build from scratch)
            if rv.get("browser"):
                self.r["browser"] = {"status": None, "to": browser["to"] if browser else None}
            for s in safe:
                self.log(f"safe update: {s['kind']} {s['from']} -> {s['to']}")
            for p in person:
                self.log(f"needs a person: {p['kind']}{' ' + p['name'] if p.get('name') else ''} {p.get('from')} -> "
                         f"{p.get('to')}: {p['why']}")
            if a.dry_run:
                if browser:
                    why = browser_unit_problem()
                    status = "unavailable" if why else "skipped" if browser.get("note") else "due"
                    self.r["browser"].update(status=status, why=why or browser.get("note"))
                self.browser_report()
                mode = "full" if base else "incremental"
                self.log(f"dry run: would branch weekly-{self.start.strftime('%Y%m%d')} from main, apply "
                         f"{len(base)} updates, build {mode} ({' '.join(self.br_make(DEFCONFIG))} ... -j"
                         f"{os.cpu_count()}), boot-check with ONLY={boot_parts(self.tree)}, and mail the report")
                folder = read_kv(os.path.join(self.out, "target", "etc", "osyr", "build-info")).get("COMMIT")
                if not base and folder:
                    pkgs, notes = dirclean_plan(self.git("diff", "--name-only", folder, "HEAD", check=False)
                                                .splitlines(), package_targets(self.tree))
                    self.log(f"dry run: would dirclean {', '.join(pkgs) or 'nothing'}" +
                             (f"; notes: {'; '.join(notes)}" if notes else ""))
                return self.finish()
            if browser:
                self.build_browser(browser, bool(base))   # (on main: the .json names main's commit as the recipe's)
                # (it takes about an hour: a person may have worked in the tree meanwhile)
                changed = self.tree_changed()
                if changed:
                    self.log(f"refused after the browser's step: {changed}")
                    self.r["refused"] = [f"the tree changed while the browser was built: {changed}; nothing in it was "
                                         f"touched"]
                    return self.finish()
            self.r["applied"] = self.apply_updates(base, rv)
            browser_in = bool(self.browser_new) and self.commit_browser()
            self.r["commit"] = self.git("rev-parse", "HEAD")
            if self.r["applied"]:
                old = [x["from"] for x in self.r["applied"]]
                docs = subprocess.run(["git", "-C", self.tree, "grep", "-l", "-F", *sum([["-e", o] for o in old], []),
                                       "--", "README.md", "docs"], capture_output=True, text=True).stdout.split()
                if docs:
                    self.r["notes"].append("the docs still name the old versions (a person updates them when "
                                           "merging): " + ", ".join(docs[:8]))
            # the last look before the folder changes: something may have started during the review
            late = busy_reasons(read_procs(), self.tree, skip=own_family())
            if late:
                for w in late:
                    self.log(f"refused before building: {w}")
                self.put_back()
                self.r["refused"] = ["started while the weekly build was preparing: " + w for w in late]
                return self.finish()
            mode = "full" if self.r["applied"] else "incremental"
            cut = cut_time(self.deadline, self.rollback_hours(), BOOT_HOURS)
            b = self.build_folder(mode, self.r["last_good"], cut=cut)
            self.r["build"] = b
            boot = {}
            if b["ok"]:
                budget = boot_budget(datetime.datetime.now().astimezone(), self.deadline, self.rollback_hours(),
                                     BOOT_HOURS)
                boot = self.boot_check(budget=budget)
            self.r["boot"] = boot
            self.r["outcome"] = decide(b["ok"], boot, b.get("stopped"))
            if self.r["outcome"] in ("success", "unchecked"):
                self.r["folder_ok"] = True
                if self.r["outcome"] == "success":
                    self.record_good()
                else:
                    self.r["notes"].append("the boot check did not run (another QEMU kept running): the build is "
                                           "kept but is not recorded as good; boot-check it by hand")
                if not self.r["applied"] and not browser_in:
                    self.git("checkout", "-q", "main")
                    self.git("branch", "-q", "-d", self.r["branch"])
                    self.r["notes"].append("no base update: the folder holds main's build; no branch was kept")
                    self.r["branch"] = None
                else:
                    self.r["left_on_branch"] = True
                    self.r["notes"].append(f"the tree is left on {self.r['branch']}, matching the folder and "
                                           f"build/buildroot: merge it (fast-forward main) or run "
                                           f"scripts/weekly-build.py --restore")
                self.r["tree_state"] = self.describe_state()
            else:
                self.rollback(mode)
            self.browser_report()
        except Stopped as e:
            self.log(f"stopped: {e}")
            self.kill_child()
            self.stop_browser_unit()
            self.r["outcome"] = "stopped"
            if self.touched_folder:
                self.r["folder_ok"] = False
                self.r["stopped_half_built"] = True
                self.r["notes"].append(f"the job was stopped ({e}) while the folder was being built: the tree and "
                                       f"build/buildroot are left as they were at that moment")
                self.r["tree_state"] = self.describe_state()
            else:
                self.r["notes"].append(f"the job was stopped ({e}) before the folder changed")
                self.r["folder_ok"] = self.put_back() if not a.dry_run else True
        except Exception as e:   # (anything unexpected is reported, never swallowed)
            self.log(f"error: {type(e).__name__}: {e}")
            self.kill_child()
            self.r["notes"].append(f"error: {type(e).__name__}: {e}")
            self.r["outcome"] = "error"
            if a.dry_run:
                pass
            elif self.r.get("rollback"):
                self.r["folder_ok"] = False   # (the error came while building back)
            elif self.touched_folder:
                try:
                    self.rollback(self.mode or "full")
                except Exception as e2:
                    self.log(f"building back failed too: {type(e2).__name__}: {e2}")
                    self.r["folder_ok"] = False
            else:
                # the folder was not touched: the tree and Buildroot go back, nothing to build
                self.r["folder_ok"] = self.put_back()
        return self.finish()

    def finish(self):
        """The report: mailed first (from memory), then written; each step survives a full disk. The marks go last."""
        text = render_report(self.r)
        self.mail(subject_of(self.r), text)
        for line in text.splitlines():
            self.log("report: " + line)
        try:
            save_json(os.path.join(self.run_dir, "result.json"), self.r)
            write(os.path.join(self.run_dir, "report.txt"), text)
        except OSError as e:
            self.log(f"could not write the report files: {e}")
        if not self.a.dry_run and not self.r.get("refused"):
            try:
                save_json(os.path.join(self.state, "last-result.json"), self.r)
                if self.r.get("folder_ok") is False:
                    save_json(self.broken_path, {"date": self.r["date"], "since": time.time(),
                                                 "why": f"the weekly run {self.run_dir} ended with the folder not "
                                                        f"working ({self.r.get('outcome')})"})
            except OSError as e:
                self.log(f"could not write the state files: {e}")
        if self.marks_written:
            self.clear_marks()
        return exit_code(self.r)


def restore(args):
    """After a successful weekly build left the tree on its branch: back to main, and Buildroot to main's version. The
    folder still holds the weekly image (build main from scratch to replace it)."""
    tree = os.path.abspath(args.tree)
    br = os.path.join(tree, "build", "buildroot")
    if lock_holder(os.path.join(args.state, "lock")):
        print("a weekly build runs now")
        return 3
    if subprocess.run(["git", "-C", tree, "status", "--porcelain"], capture_output=True, text=True).stdout.strip():
        print("the tree has uncommitted changes")
        return 3
    subprocess.run(["git", "-C", tree, "checkout", "-q", "main"], check=True)
    v, _ = review_mod.current_pins(tree)
    subprocess.run(["git", "-C", br, "checkout", "-q", "--detach", f"refs/tags/{v}"], check=True)
    print(f"tree on main, build/buildroot at {v}. The folder still holds the weekly build: a full build of main is "
          f"needed if Buildroot or the kernel changed (docs/WEEKLY-BUILD.md)")
    return 0


def clear_broken(args):
    """A person rebuilt the folder: the broken-folder mark and a dead run's marks go."""
    if lock_holder(os.path.join(args.state, "lock")):
        print("a weekly build runs now: nothing cleared")
        return 3
    gone = []
    for p in (os.path.join(args.state, "broken.json"), os.path.join(args.state, "running.json"),
              os.path.join(os.path.abspath(args.tree), "build", MARKER)):
        if os.path.exists(p):
            os.unlink(p)
            gone.append(p)
    print("cleared: " + (", ".join(gone) if gone else "nothing (no mark)"))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tree", default=ROOT)
    ap.add_argument("--state", default=STATE)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--restore", action="store_true", help="tree back to main after a kept weekly branch")
    ap.add_argument("--clear-broken", action="store_true", help="forget the broken-folder mark")
    ap.add_argument("--no-mail", action="store_true")
    ap.add_argument("--browser-step", action="store_true", help="osyr-weekly-browser.service's work")
    ap.add_argument("--browser-cleanup", action="store_true", help="remove the browser's container")
    ap.add_argument("--offline", action="store_true", help="no network (then nothing is safe to update)")
    ap.add_argument("--deadline", default=None, help="ISO time (default: the next Monday 08:00)")
    ap.add_argument("--skip-night-test-guard", action="store_true")
    ap.add_argument("--ignore-linger", action="store_true", help="for a run by hand while logged in")
    a = ap.parse_args(argv)
    a.state = os.path.abspath(a.state)
    if a.browser_step:
        return browser_step(os.path.abspath(a.tree), a.state)
    if a.browser_cleanup:
        if shutil.which((browser_tool().split() or [""])[0]):
            remove_container(browser_tool())
        return 0
    if a.status:
        h = lock_holder(os.path.join(a.state, "lock"))
        print(f"weekly build running: {h}" if h else "no weekly build running")
        return 1 if h else 0
    if a.restore:
        return restore(a)
    if a.clear_broken:
        return clear_broken(a)
    job = Job(a)

    def on_signal(sig, _frame):
        raise Stopped(signal.Signals(sig).name)
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    return job.run()


if __name__ == "__main__":
    sys.exit(main())
