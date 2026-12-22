#!/usr/bin/env python3
"""OSYR — the Sunday night build of the updated base (docs/WEEKLY-BUILD.md).

Builds main (the week's fixes) plus the SAFE base updates of scripts/weekly-review.py in the one build folder
(build/output), boots the image in QEMU (the short check) and mails a short report. It NEVER publishes, pushes or
merges. If the build or the boot check fails (or it would run into Monday), the folder is built back from the last
good commit that same night, so Monday morning it holds a working image.

Steps (each one written to the run's job.log):
  1. take the lock (STATE/lock; others see build/WEEKLY-BUILD-RUNNING) and refuse if a build, QEMU, a publish (also
     one waiting for the owner's signature), a benchmark or the night test of the published image is running or due;
  2. check the tree: main, clean; Buildroot's checkout is the Makefile's version; the folder holds a finished build of
     a clean commit (the last good state, recorded with Buildroot's version);
  3. review the packages (no CVE scan: the daily review does that) and take the SAFE updates only;
  4. branch weekly-YYYYMMDD from main and commit each update there (Buildroot's point release: Makefile + its signed
     tag checked out in build/buildroot; the kernel's patch level: defconfig + its sha256 in board/osyr/hashes/);
  5. build: with a base update, the whole folder from scratch (a new Buildroot or kernel changes the toolchain and
     what every package was built against; per-package folders cannot be patched for that); without one, the
     normal build (changed local packages dircleaned, the Firefox extension's XPI removed, per-package-stale --fix);
  6. the short boot check: ONLY=firstboot,system,falken tests/run.py vm;
  7. on failure, or when the build would leave no time to build back before the deadline (Monday 08:00): stop it,
     check out the last good commit (and Buildroot's old version), build and boot-check again, back to main;
  8. result.json, report.txt, a mail (~/lambda-run/mail.py: at night it waits until 08:30).

  --dry-run   every check and the review, and the plan printed; the tree, Buildroot, the folder are not touched,
              nothing is built or booted and no mail is sent.
  --status    whether a weekly build runs now (exit 0: none, 1: running).
Exit: 0 built and booted (or nothing to do in --dry-run), 1 failed (folder built back), 2 failed and the folder
could not be built back, 3 refused (nothing changed).
"""
import argparse
import datetime
import fcntl
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.environ.get("OSYR_WEEKLY_STATE", os.path.expanduser("~/.local/state/osyr-weekly"))
MAIL = os.environ.get("OSYR_WEEKLY_MAIL", os.path.expanduser("~/lambda-run/mail.py"))
RELEASES = os.environ.get("OSYR_RELEASES", "/var/www/ccmai.org/osyr/releases")
LAST_TESTED = os.environ.get("OSYR_LAST_TESTED", os.path.expanduser("~/lambda-run/last-tested-commit"))
MIN_FREE_GB = float(os.environ.get("OSYR_WEEKLY_MIN_FREE_GB", "30"))
ROLLBACK_HOURS = float(os.environ.get("OSYR_WEEKLY_ROLLBACK_HOURS", "4"))   # a full build: 3 h 40 min on 14 Dec 2026
BOOT_HOURS = float(os.environ.get("OSYR_WEEKLY_BOOT_HOURS", "0.5"))
BOOT_TIMEOUT = int(os.environ.get("OSYR_WEEKLY_BOOT_TIMEOUT", str(90 * 60)))
BOOT_ONLY = "firstboot,system,falken"
DEFCONFIG = "osyr_x86_64_defconfig"
MARKER = "WEEKLY-BUILD-RUNNING"
XPI = "usr/share/osyr/firefox/falken-browser.xpi"
HASH_DIR = "board/osyr/hashes"
GLOBAL_PATCH_DIR = 'BR2_GLOBAL_PATCH_DIR="$(BR2_EXTERNAL_OSYR_PATH)/board/osyr/hashes"'

_spec = importlib.util.spec_from_file_location("weekly_review", os.path.join(ROOT, "scripts", "weekly-review.py"))
review_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(review_mod)


class Refused(Exception):
    pass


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


def publish_halfway(build_dir, folder_commit, published_commit):
    """A publish waiting between its two runs (the owner's signature) for the image in the folder: its manifest is in
    build/ and that commit is not the published one."""
    if not folder_commit or folder_commit == published_commit:
        return None
    c7 = folder_commit[:7]
    for name in (f"osyr-{c7}.img.xz.manifest", f"osyr-{c7}.img.xz.manifest.sig"):
        if os.path.exists(os.path.join(build_dir, name)):
            return (f"a publish of the folder's image ({c7}) is half-way (build/{name}; it is not the published "
                    f"{(published_commit or '?')[:7]}): the folder must keep that image")
    return None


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
    """(commit, why_not): the finished, clean build the folder holds, or why it does not count as good."""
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


def dirclean_plan(changed, local_pkgs):
    """The packages to dirclean for an incremental build, from the files changed since the folder's commit:
    Buildroot never notices a change in a local package's source or in a patch applied by a hook. Returns
    (packages, notes) with notes for changes it cannot handle by itself."""
    pk, notes = set(), []
    for path in changed:
        parts = path.split("/")
        if parts[0] == "package" and len(parts) > 2:
            if parts[1] in local_pkgs:
                pk.add(parts[1])
            if parts[1] == "falken-browser-ext" and parts[2] == "cog":
                pk.add("cog")
        elif parts[:3] == ["board", "osyr", "patches"] and len(parts) > 4:
            pk.add(parts[3])
        elif path in ("external.mk", f"configs/{DEFCONFIG}"):
            notes.append(f"{path} changed: a changed option of an already built package needs its dirclean by a "
                         f"person (Buildroot does not rebuild for it)")
    return sorted(pk), notes


def local_packages(tree):
    out = set()
    for d in os.listdir(os.path.join(tree, "package")):
        mk = os.path.join(tree, "package", d, d + ".mk")
        try:
            if re.search(r"_SITE_METHOD\s*=\s*local\b", open(mk).read()):
                out.add(d)
        except OSError:
            pass
    return out


# --- time -----------------------------------------------------------------------------------------------------------

def default_deadline(start):
    """The first Monday 08:00 after start (local time): the same Monday when started before 08:00 on a Monday."""
    days = (7 - start.weekday()) % 7
    d = (start + datetime.timedelta(days=days)).replace(hour=8, minute=0, second=0, microsecond=0)
    return d if d > start else d + datetime.timedelta(days=7)


def cut_time(deadline, rollback_hours, boot_hours):
    """The latest moment the updated build may still run: after it, building back and booting would not end by the
    deadline."""
    return deadline - datetime.timedelta(hours=rollback_hours + boot_hours)


def decide(build_ok, boot_ok, stopped):
    """'success' or 'rollback'."""
    return "success" if build_ok and boot_ok and not stopped else "rollback"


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
    return 1 if result.get("folder_ok") else 2


# --- the report -----------------------------------------------------------------------------------------------------

def render_report(r):
    """The mail's text: short, the outcome first."""
    L = []
    if r.get("would_refuse"):
        L.append("A real run would NOT start now:")
        L += [f"  - {x}" for x in r["would_refuse"]]
    if r.get("refused"):
        L.append(f"OSYR weekly build {r.get('date', '')}: NOT STARTED.")
        L += [f"  - {x}" for x in r["refused"]]
        L.append("Nothing was changed (tree, Buildroot and build folder as they were).")
    else:
        head = {"success": "built and booted", "rollback": "FAILED"}.get(r.get("outcome"), r.get("outcome") or "?")
        if r.get("dry_run"):
            head = "dry run (nothing changed, built, booted or mailed)"
        L.append(f"OSYR weekly build {r.get('date', '')}: {head}.")
        if r.get("branch") and not r.get("dry_run"):
            L.append(f"Branch: {r['branch']} at {(r.get('commit') or '?')[:8]} (main {(r.get('main') or '?')[:8]} + "
                     f"{len(r.get('applied') or [])} update commits). Not merged, not pushed, not published.")
        L.append("Updated: " + (", ".join(f"{a['kind']} {a['from']} -> {a['to']}" for a in r.get("applied") or [])
                                or "nothing (main as it is: the week's fixes)"))
        if r.get("planned") and r.get("dry_run"):
            L.append("Would update: " + (", ".join(f"{a['kind']} {a['from']} -> {a['to']}" for a in r["planned"])
                                         or "nothing"))
        b, k = r.get("build") or {}, r.get("boot") or {}
        if b:
            L.append(f"Build ({b.get('mode')}): " + ("ok" if b.get("ok") else "FAILED") +
                     f", exit {b.get('rc')}, {b.get('minutes', '?')} min" +
                     (" (stopped: no time left to build back before the deadline)" if b.get("stopped") else ""))
        if k:
            L.append(f"Boot check ({BOOT_ONLY}): " + ("ok" if k.get("ok") else "FAILED") +
                     f", exit {k.get('rc')}" + (f": {k['summary']}" if k.get("summary") else ""))
        rb = r.get("rollback")
        if rb:
            L.append(f"Built back to the last good commit {(rb.get('commit') or '?')[:8]} (Buildroot "
                     f"{rb.get('buildroot')}, {rb.get('mode')}): build " + ("ok" if rb.get("build_ok") else "FAILED") +
                     ", boot " + ({True: "ok", False: "FAILED", None: "not run"}[rb.get("boot_ok")]))
            if not r.get("folder_ok"):
                L.append("THE BUILD FOLDER IS NOT IN A WORKING STATE: a person must rebuild it before any other build.")
        if r.get("past_deadline"):
            L.append(f"It ran past the deadline ({r['deadline']}).")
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


# --- running commands -----------------------------------------------------------------------------------------------

class Job:
    def __init__(self, args):
        self.a = args
        self.tree = os.path.abspath(args.tree)
        self.build = os.path.join(self.tree, "build")
        self.out = os.path.join(self.build, "output")
        self.br = os.path.join(self.build, "buildroot")
        self.state = args.state
        self.start = datetime.datetime.now().astimezone()
        stamp = self.start.strftime("%Y%m%d-%H%M") + ("-dry" if args.dry_run else "")
        self.run_dir = os.path.join(self.state, "runs", stamp)
        os.makedirs(self.run_dir, exist_ok=True)
        self.logf = open(os.path.join(self.run_dir, "job.log"), "a")
        self.r = {"date": self.start.strftime("%Y-%m-%d %H:%M"), "run_dir": self.run_dir, "dry_run": args.dry_run,
                  "notes": []}
        self.deadline = (datetime.datetime.fromisoformat(args.deadline).astimezone() if args.deadline
                         else default_deadline(self.start))
        self.r["deadline"] = self.deadline.strftime("%a %Y-%m-%d %H:%M")
        self.child = None
        self.mailed_late = False
        self.touched_folder = False   # (set before the first step that changes build/output)
        self.mode = None

    def log(self, msg):
        line = f"{datetime.datetime.now().strftime('%F %T')} {msg}"
        print(line, flush=True)
        self.logf.write(line + "\n")
        self.logf.flush()

    def git(self, *args, check=True, where=None):
        r = subprocess.run(["git", "-C", where or self.tree, *args], capture_output=True, text=True)
        self.log(f"$ git -C {where or self.tree} {' '.join(args)} -> {r.returncode}")
        if check and r.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()[-300:]}")
        return r.stdout.strip()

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
            f.write(f"### exit {rc} after {int(time.time() - t0)} s{' (stopped)' if stopped else ''}\n")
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

    def mail(self, subject, body):
        if self.a.dry_run or self.a.no_mail:
            self.log(f"(mail not sent{' in a dry run' if self.a.dry_run else ''}: {subject})")
            return
        if not os.path.isfile(MAIL):
            self.log(f"mail not sent: no {MAIL}")
            self.r["notes"].append(f"the mail could not be sent (no {MAIL})")
            return
        r = subprocess.run([sys.executable, MAIL, subject], input=body, capture_output=True, text=True, timeout=120)
        self.log(f"mail '{subject}': exit {r.returncode} {r.stderr.strip()[-200:]}")

    # --- steps ---

    def br_make(self, *targets):
        return ["make", "-C", self.br, f"O={self.out}", f"BR2_EXTERNAL={self.tree}", *targets]

    def checks(self):
        """Every reason not to start (a list); also fills the last good state."""
        why = []
        procs = read_procs()
        why += busy_reasons(procs, self.tree, skip=own_family())
        r = subprocess.run(["systemctl", "is-active", "-q", "osyr-lambda-bench"])
        if r.returncode == 0:
            why.append("the night test of the published image runs (osyr-lambda-bench)")
        folder, bad = folder_state(self.out)
        published = read_kv(os.path.join(RELEASES, "osyr.img.xz.info")).get("COMMIT")
        try:
            last_tested = open(LAST_TESTED).read().strip()
        except OSError:
            last_tested = None
        h = publish_halfway(self.build, folder, published)
        if h:
            why.append(h)
        if not self.a.skip_night_test_guard:
            n = night_test_pending(published, last_tested, folder)
            if n:
                why.append(n)
        prev = load_json(os.path.join(self.state, "last-result.json"))
        if prev and prev.get("folder_ok") is False:
            why.append(f"the last weekly run ({prev.get('date')}) left the folder broken: a person rebuilds it first")
        if bad:
            why.append(f"no last good state to go back to: {bad}")
        elif subprocess.run(["git", "-C", self.tree, "cat-file", "-e", folder + "^{commit}"]).returncode:
            why.append(f"the folder's commit {folder[:8]} is not in the repository")
        self.r["last_good"] = folder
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
        br_v, _ = review_mod.current_pins(self.tree)
        br_tag = subprocess.run(["git", "-C", self.br, "describe", "--tags", "--exact-match"], capture_output=True,
                                text=True).stdout.strip()
        self.r["last_good_buildroot"] = br_tag
        if br_tag != br_v:
            why.append(f"build/buildroot is at '{br_tag or '?'}', not the Makefile's {br_v}")
        if subprocess.run(["git", "-C", self.br, "status", "--porcelain"], capture_output=True,
                          text=True).stdout.strip():
            why.append("build/buildroot has local changes")
        free = review_mod.free_gb(self.build)
        if free < MIN_FREE_GB:
            why.append(f"only {free:.0f} GB free (at least {MIN_FREE_GB:.0f})")
        if cut_time(self.deadline, self.rollback_hours(), BOOT_HOURS) < self.start:
            why.append(f"too late: building back would not end by {self.r['deadline']}")
        return why

    def rollback_hours(self):
        d = load_json(os.path.join(self.state, "durations.json")) or {}
        return max(ROLLBACK_HOURS, d.get("full_hours", 0) * 1.15)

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
                # the tag into Buildroot's own clone, its signature checked there too, then checked out
                self.git("fetch", "-q", "--depth", "1", "origin", f"refs/tags/{new}:refs/tags/{new}", where=self.br)
                ok, why = review_mod.verify_git_tag(os.path.join(self.br, ".git"), new, signers)
                self.log(f"Buildroot {new}: {why}")
                if not ok:
                    self.r["needs_person"].append({"kind": "buildroot", "from": s["from"], "to": new,
                                                   "why": f"tag signature in build/buildroot: {why}"})
                    continue
                path = os.path.join(self.tree, "Makefile")
                write(path, edit_makefile(open(path).read(), new))
                self.git("checkout", "-q", "--detach", f"refs/tags/{new}", where=self.br)
                self.git("add", "Makefile")
                self.git("commit", "-q", "-m", f"weekly: Buildroot {s['from']} -> {new} (same stable branch; its tag "
                         f"signature checked: {why})\n\nscripts/weekly-build.py; not reviewed by a person yet.")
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
                         f"person yet.")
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
            if out != os.path.join(os.path.realpath(self.build), "output") or \
                    not os.path.isfile(os.path.join(out, ".config")):
                raise RuntimeError(f"refusing to delete {out}: not this tree's build/output")
            self.touched_folder = True
            self.log(f"deleting {out} (a build from scratch; downloads and ccache are kept)")
            shutil.rmtree(out)
        steps.append(self.br_make(DEFCONFIG))
        if mode == "incremental":
            changed = self.git("diff", "--name-only", base_commit, "HEAD").splitlines() if base_commit else []
            pkgs, notes = dirclean_plan(changed, local_packages(self.tree))
            self.r["notes"] += notes
            res["dirclean"] = pkgs
            for p in pkgs:
                steps.append(self.br_make(f"{p}-dirclean"))
        steps.append([sys.executable, os.path.join(self.tree, "scripts", "per-package-stale.py"), "--fix", "--quiet"])
        steps.append(self.br_make(f"-j{os.cpu_count() or 1}"))
        rc, stopped = 0, False
        self.touched_folder = True
        for cmd in steps:
            if cmd[0] == sys.executable and "falken-browser-ext" in res.get("dirclean", []):
                x = os.path.join(self.out, "target", XPI)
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
            save_json(os.path.join(self.state, "durations.json"),
                      dict(load_json(os.path.join(self.state, "durations.json")) or {},
                           full_hours=round((time.time() - t0) / 3600, 2)))
        return res

    def boot_check(self, logname="boot.log"):
        others = [x for x in busy_reasons(read_procs(), self.tree, skip=own_family()) if x.startswith("QEMU")]
        if others:
            self.log("another QEMU runs: the boot check waits up to 30 min")
            for _ in range(90):
                time.sleep(20)
                others = [x for x in busy_reasons(read_procs(), self.tree, skip=own_family()) if x.startswith("QEMU")]
                if not others:
                    break
            if others:
                return {"ok": False, "rc": None, "summary": "not run: another QEMU kept running"}
        env = dict(os.environ, ONLY=BOOT_ONLY)
        rc, stopped = self.run_logged([sys.executable, os.path.join(self.tree, "tests", "run.py"), "vm"], logname,
                                      env=env, timeout=BOOT_TIMEOUT)
        summary = None
        try:
            for line in open(os.path.join(self.run_dir, logname), errors="replace"):
                m = re.search(r"(\d+/\d+ passed.*)", line)
                if m:
                    summary = m.group(1)[:120]
        except OSError:
            pass
        return {"ok": rc == 0 and not stopped, "rc": rc, "summary": summary or ("timed out" if stopped else None)}

    def rollback(self, update_mode):
        good, br_old = self.r["last_good"], self.r["last_good_buildroot"]
        rb = {"commit": good, "buildroot": br_old}
        self.r["rollback"] = rb
        self.log(f"building back to the last good commit {good[:8]} (Buildroot {br_old})")
        weekly_head = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "--detach", good)
        if subprocess.run(["git", "-C", self.br, "describe", "--tags", "--exact-match"], capture_output=True,
                          text=True).stdout.strip() != br_old:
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
        self.r["folder_ok"] = bool(res["ok"] and rb["boot_ok"])
        self.git("checkout", "-q", "main")

    def untouched_restore(self):
        """After an error before the folder was touched: tree back on main, Buildroot back to its version."""
        try:
            if subprocess.run(["git", "-C", self.tree, "branch", "--show-current"], capture_output=True,
                              text=True).stdout.strip() != "main":
                self.git("checkout", "-q", "-f", "main")
            old = self.r.get("last_good_buildroot")
            if old and subprocess.run(["git", "-C", self.br, "describe", "--tags", "--exact-match"],
                                      capture_output=True, text=True).stdout.strip() != old:
                self.git("checkout", "-q", "--detach", f"refs/tags/{old}", where=self.br)
            return True
        except Exception as e:
            self.log(f"could not put the tree or Buildroot back: {e}")
            return False

    def run(self):
        a = self.a
        self.r["needs_person"] = []
        lock = Lock(os.path.join(self.state, "lock"))
        if not lock.acquire(f"pid {os.getpid()} since {self.start.isoformat(timespec='seconds')} run {self.run_dir}"):
            self.r["refused"] = [f"another weekly build holds the lock: {lock.holder}"]
            return self.finish()
        marker = os.path.join(self.build, MARKER)
        try:
            if not a.dry_run:
                with open(marker, "w") as f:
                    f.write(f"The weekly build (scripts/weekly-build.py) runs: pid {os.getpid()}, since "
                            f"{self.start.isoformat(timespec='seconds')}, deadline {self.r['deadline']}.\n"
                            f"Do not build, boot or publish from this folder until it ends. Log: {self.run_dir}\n")
            why = self.checks()
            for w in why:
                self.log(f"refused: {w}")
            if why and not a.dry_run:
                self.r["refused"] = why
                return self.finish()
            if why:
                self.r["would_refuse"] = why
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
            for s in safe:
                self.log(f"safe update: {s['kind']} {s['from']} -> {s['to']}")
            for p in person:
                self.log(f"needs a person: {p['kind']}{' ' + p['name'] if p.get('name') else ''} {p.get('from')} -> "
                         f"{p.get('to')}: {p['why']}")
            if a.dry_run:
                mode = "full" if safe else "incremental"
                self.log(f"dry run: would branch weekly-{self.start.strftime('%Y%m%d')} from main, apply "
                         f"{len(safe)} updates, build {mode} ({' '.join(self.br_make(DEFCONFIG))} ... -j"
                         f"{os.cpu_count()}), boot-check with ONLY={BOOT_ONLY}, and mail the report")
                if not safe:
                    pkgs, notes = dirclean_plan(self.git("diff", "--name-only", self.r.get("last_good") or "HEAD",
                                                         "HEAD", check=False).splitlines() if self.r.get("last_good")
                                                else [], local_packages(self.tree))
                    self.log(f"dry run: would dirclean {', '.join(pkgs) or 'nothing'}" +
                             (f"; notes: {'; '.join(notes)}" if notes else ""))
                return self.finish()
            self.r["applied"] = self.apply_updates(safe, rv)
            self.r["commit"] = self.git("rev-parse", "HEAD")
            if self.r["applied"]:
                old = [x["from"] for x in self.r["applied"]]
                docs = subprocess.run(["git", "-C", self.tree, "grep", "-l", "-F", *sum([["-e", o] for o in old], []),
                                       "--", "README.md", "docs"], capture_output=True, text=True).stdout.split()
                if docs:
                    self.r["notes"].append("the docs still name the old versions (a person updates them when "
                                           "merging): " + ", ".join(docs[:8]))
            mode = "full" if self.r["applied"] else "incremental"
            cut = cut_time(self.deadline, self.rollback_hours(), BOOT_HOURS)
            b = self.build_folder(mode, self.r["last_good"], cut=cut)
            self.r["build"] = b
            boot = self.boot_check() if b["ok"] else {}
            self.r["boot"] = boot
            self.r["outcome"] = decide(b["ok"], boot.get("ok", False), b.get("stopped"))
            if self.r["outcome"] == "success":
                self.r["folder_ok"] = True
                if not self.r["applied"]:
                    self.git("checkout", "-q", "main")
                    self.git("branch", "-q", "-d", self.r["branch"])
                    self.r["notes"].append("no base update: the folder holds main's build; no branch was kept")
                    self.r["branch"] = None
                else:
                    self.r["notes"].append(f"the tree ({self.tree}) is left on {self.r['branch']}, matching the folder "
                                           f"and build/buildroot; to go back: scripts/weekly-build.py --restore")
            else:
                self.rollback(mode)
        except Stopped as e:
            self.log(f"stopped: {e}")
            self.kill_child()
            self.r["outcome"] = "stopped"
            self.r["folder_ok"] = not self.touched_folder
            self.r["notes"].append(f"the job was stopped ({e})" + (": the folder may be half built, and the tree "
                                   f"and build/buildroot are left as they were at that moment" if self.touched_folder
                                   else ""))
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
                self.r["folder_ok"] = self.untouched_restore()
        finally:
            if not a.dry_run and os.path.exists(marker):
                os.unlink(marker)
            lock.release()
        return self.finish()

    def finish(self):
        text = render_report(self.r)
        save_json(os.path.join(self.run_dir, "result.json"), self.r)
        write(os.path.join(self.run_dir, "report.txt"), text)
        if not self.a.dry_run and not self.r.get("refused"):
            save_json(os.path.join(self.state, "last-result.json"), self.r)
        for line in text.splitlines():
            self.log("report: " + line)
        if self.r.get("dry_run"):
            subject = "[OSYR] Weekly build: dry run"
        elif self.r.get("refused"):
            subject = "[OSYR] Weekly build: not started"
        elif self.r.get("outcome") == "success":
            subject = "[OSYR] Weekly build: built and booted"
        else:
            subject = "[OSYR] Weekly build: FAILED" + ("" if self.r.get("folder_ok") else ", folder NOT working")
        self.mail(subject, text)
        return exit_code(self.r)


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


def restore(args):
    """After a successful weekly build left the tree on its branch: back to main, and Buildroot to main's version. The
    folder still holds the weekly image (build main normally to replace it)."""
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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tree", default=ROOT)
    ap.add_argument("--state", default=STATE)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--restore", action="store_true", help="tree back to main after a kept weekly branch")
    ap.add_argument("--no-mail", action="store_true")
    ap.add_argument("--offline", action="store_true", help="no network (then nothing is safe to update)")
    ap.add_argument("--deadline", default=None, help="ISO time (default: the next Monday 08:00)")
    ap.add_argument("--skip-night-test-guard", action="store_true")
    a = ap.parse_args(argv)
    a.state = os.path.abspath(a.state)
    if a.status:
        h = lock_holder(os.path.join(a.state, "lock"))
        print(f"weekly build running: {h}" if h else "no weekly build running")
        return 1 if h else 0
    if a.restore:
        return restore(a)
    job = Job(a)

    def on_signal(sig, _frame):
        raise Stopped(signal.Signals(sig).name)
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    return job.run()


if __name__ == "__main__":
    sys.exit(main())
