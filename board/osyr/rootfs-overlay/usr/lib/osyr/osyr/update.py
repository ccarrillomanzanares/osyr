"""osyr update code — updates OSYR's scripts and configuration from git.

It only covers what goes in the image overlay (board/osyr/rootfs-overlay):
scripts, the CLI, configuration. Packages, kernel or defconfig need a new
image; 'check' says so. Whole images are updated A/B with 'osyr update image'
(image.py).

Three-way merge per file, so local changes are not overwritten:
  base   = version from the installed commit (/etc/osyr/build-info or the last
           update), new = the repository's, current = the system's.
  - only the repository changed  -> the new one is installed
  - only the system changed      -> it is kept
  - both changed                 -> the local one is kept; the new one is left
                                    alongside as <file>.osyr-new
Before touching anything, what was there is copied to /var/lib/osyr/updates/<date>/,
and 'rollback' puts it back as it was.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from osyr import yesno

from .result import Result, fail

ROOT = os.environ.get("OSYR_UPDATE_ROOT", "/")  # system root (tests)
CONF = os.path.join(ROOT, "etc/osyr/update.conf")
SIGNERS = os.path.join(ROOT, "etc/osyr/update-signers")
REVOKED = os.path.join(ROOT, "etc/osyr/update-revoked")   # keys withdrawn: nothing they signed is taken
TESTING = os.path.join(ROOT, "etc/osyr/testing")          # made by the tests' own set-up; no release ships it
BUILD_INFO = os.path.join(ROOT, "etc/osyr/build-info")
STATE = os.environ.get("OSYR_UPDATE_STATE", "/var/lib/osyr")
SRC = os.environ.get("OSYR_UPDATE_SRC") or os.path.join(STATE, "src")  # shared with image.py
CURRENT = os.path.join(STATE, "code-commit")
UPDATES = os.path.join(STATE, "updates")
OVERLAY = "board/osyr/rootfs-overlay"
USER_AREA = "home/"  # the user can plant links there: the updater never reads, writes or removes in it
# Who may sign: when a release changes these, its copy replaces a locally changed one (with backup)
TRUST = ("etc/osyr/update-signers", "etc/osyr/update-revoked")
# Changes outside the overlay that only arrive with a new image
IMAGE_PATHS = ("configs/", "board/osyr/kernel/", "board/osyr/post-build.sh",
               "board/osyr/post-image.sh", "board/osyr/users.txt", "board/osyr/genimage.cfg",
               "board/osyr/grub", "external.mk", "Config.in", "package/", "scripts/sign-release.sh")


# Why an update did what it did (8 Dec 2026: "Updating file by file was not possible (...)" was only on the
# terminal, and the report had no trace of it). One JSON line per event: the command, an event word, the result's
# code and the reason as the error gave it (system paths and codes; an update reads nothing of the person's).
# Written by root only, in /home (the one place both system slots share, as the downloads), and to the journal
# (syslog) by anyone. osyr-diag sends its last lines (update-log.txt).
UPDATE_LOG = os.environ.get("OSYR_UPDATE_LOG", "/home/.osyr-update.log")
UPDATE_LOG_MAX = 256 * 1024


def log_event(command, event, **kw):
    """One line in the update log and the journal. Never fails the caller."""
    line = json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "command": command, "event": event,
                       **{k: (str(v)[:500] if isinstance(v, str) else v) for k, v in kw.items()}}, ensure_ascii=False)
    try:
        import syslog
        syslog.openlog("osyr-update")
        syslog.syslog(syslog.LOG_WARNING if event in ("fail", "fallback", "crash", "warning") else syslog.LOG_INFO, line)
    except (ImportError, OSError):
        pass
    if os.geteuid() != 0 and not os.environ.get("OSYR_UPDATE_LOG"):
        return
    try:
        if os.path.exists(UPDATE_LOG) and os.path.getsize(UPDATE_LOG) > UPDATE_LOG_MAX:
            os.replace(UPDATE_LOG, UPDATE_LOG + ".old")
        fd = os.open(UPDATE_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


# Refusals that only mean "not now" (a new version still on trial, a keep or rollback waiting for the restart): the
# update log says "later", not "fail"
LATER = ("UPDATE_IMAGE_TRIAL", "UPDATE_IMAGE_RESTART_FIRST")


def logged(command, func):
    """func(args), with its outcome in the update log: a failed result's code and error, or the crash."""
    def run(args):
        t0 = time.monotonic()
        try:
            res = func(args)
        except Exception as e:
            log_event(command, "crash", error=f"{type(e).__name__}: {e}", seconds=round(time.monotonic() - t0, 1))
            raise
        if isinstance(res, Result) and res.code in LATER:
            log_event(command, "later", code=res.code, seconds=round(time.monotonic() - t0, 1))
        elif isinstance(res, Result) and not res.ok and res.code not in ("CONFIRM_REQUIRED", "NEEDS_ROOT"):
            log_event(command, "fail", code=res.code, error=(res.data or {}).get("error") or res.text or "",
                      seconds=round(time.monotonic() - t0, 1))
        elif isinstance(res, Result) and res.ok and res.code == "OK" and command.endswith("apply"):
            data = res.data or {}
            more = {k: data[k] for k in ("kind", "files", "copied", "fetched", "bytes") if k in data}
            log_event(command, "ok", code=res.code, version=data.get("version"), **more,
                      seconds=round(time.monotonic() - t0, 1))
        return res
    run.__name__ = getattr(func, "__name__", "run")
    return run


def read_kv(path):
    out = {}
    try:
        for line in open(path):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def git(*args, check=True, binary=False):
    p = subprocess.run(["git", "-C", SRC, *args], capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=300)
    if check and p.returncode != 0:
        raise RuntimeError(p.stderr.decode(errors="replace").strip() or "git failed")
    return p.stdout if binary else p.stdout.decode(errors="replace")


def blob(commit, path):
    """Contents of path at commit, or None if it does not exist there."""
    if not commit:
        return None
    p = subprocess.run(["git", "-C", SRC, "show", f"{commit}:{path}"],
                       capture_output=True, stdin=subprocess.DEVNULL)
    return p.stdout if p.returncode == 0 else None


def live(path):
    try:
        with open(os.path.join(ROOT, path), "rb") as f:
            return f.read()
    except OSError:
        return None


def overlay_files(commit):
    out = git("ls-tree", "-r", "--full-tree", commit, OVERLAY)
    files = {}
    for line in out.splitlines():
        meta, path = line.split("\t", 1)
        mode = meta.split()[0]
        rel = path[len(OVERLAY) + 1:]
        if rel.startswith(USER_AREA):
            continue  # root never works inside the user's folder (osyr-skel-sync copies skel/ there)
        if mode in ("100644", "100755"):
            files[rel] = mode
    return files


def installed_commit():
    try:
        c = open(CURRENT).read().strip()
        if c:
            return c
    except OSError:
        pass
    c = read_kv(BUILD_INFO).get("COMMIT", "")
    return c if c and c != "unknown" else None


def need_root(action):
    if os.geteuid() != 0 and "OSYR_UPDATE_ROOT" not in os.environ:
        return fail("NEEDS_ROOT", f"Run: sudo osyr update code {action} (in the OSYR chat the user types /update)",
                    text="Updating OSYR code needs administrator rights.")
    return None


def testing():
    """True only on a test system: the marker file is in no published image. With it an address
    need not be https and the update settings stay across an image update, as the tests need."""
    return os.path.exists(TESTING)


def https_only(name, url):
    """An address of update.conf: nothing but https outside a test system (the signature says who
    made a version; https keeps others from choosing which signed version a laptop is shown)."""
    if not url.startswith("https://") and not testing():
        raise RuntimeError(f"{name} in /etc/osyr/update.conf must be an https:// address")
    return url


class NoRelease(Exception):
    """There is no version signed by a key in update-signers."""
    hint = "There is no signed OSYR release yet."


class BadDate(NoRelease):
    """A signed date later than this computer's clock: the clock is wrong, or the release is false."""
    hint = ("Check this computer's date and time (they are set from the network once it is online), "
            "then try again.")


# A signed date may be this far ahead of the clock (time zones, a clock a little behind); no more.
# The date inside a tag is the signer's word: a stolen key could date a tag years ahead, and a laptop
# that took it as its floor would refuse every genuine release after it (docs/KEY-STOLEN.md section 5).
CLOCK_MARGIN = 86400


def day(t):
    return time.strftime("%Y-%m-%d", time.gmtime(t))


def floor_problem(now=None):
    """What is wrong with the floor (the date of the release applied last) for this clock, or None.
    A floor later than the clock means the clock is wrong or that release was false; it is never
    lowered here: if the clock is right, only a reinstall clears it."""
    have, floor = applied_release()
    now = time.time() if now is None else now
    if floor <= now + CLOCK_MARGIN:
        return None
    return (f"the release installed last ({have}) is dated {day(floor)}, later than this computer's clock "
            f"({day(now)}). If the clock is wrong, set it right and try again. If the clock is right, that "
            "release was not a genuine OSYR release: reinstall OSYR from a USB made with the image on "
            "ccmai.org/osyr")


RELEASE = os.path.join(STATE, "release")   # the signed release applied last: "name date" (root's file)
verified = {}                              # the release fetch() last accepted: {"tag", "date"}


def tag_inside(tag):
    """(name, date) written inside the signed tag itself, or (None, 0) if it is not a tag object.
    The name of a ref is whatever the server says; these two are under the signature."""
    p = subprocess.run(["git", "-C", SRC, "cat-file", "tag", f"refs/tags/{tag}"], capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=60)
    name, date = None, 0
    if p.returncode == 0:
        for line in p.stdout.decode(errors="replace").split("\n\n", 1)[0].splitlines():
            if line.startswith("tag "):
                name = line[4:].strip()
            elif line.startswith("tagger "):
                parts = line.rsplit(" ", 2)
                date = int(parts[1]) if len(parts) == 3 and parts[1].isdigit() else 0
    return name, date


def applied_release():
    """(name, date) of the signed release applied last, or (None, 0)."""
    try:
        name, date = open(RELEASE).read().split()
        return name, int(date)
    except (OSError, ValueError):
        return None, 0


def verified_tag():
    """The highest v* tag with a valid signature (key in update-signers) whose signed text names
    that same version. A release signed before the one applied last is never given: a server
    cannot offer an old version again, under its own name or under a higher one. Nor one dated
    more than CLOCK_MARGIN after the clock: its date would become the floor."""
    tags = git("tag", "-l", "v*", "--sort=-v:refname").split()
    have, floor = applied_release()
    now = time.time()
    problem = floor_problem(now)
    if problem:
        raise BadDate(problem)
    for tag in tags:
        p = subprocess.run(["git", "-C", SRC, "-c", "gpg.format=ssh",
                            "-c", f"gpg.ssh.allowedSignersFile={SIGNERS}",
                            *(["-c", f"gpg.ssh.revocationFile={REVOKED}"] if os.path.exists(REVOKED) else []),
                            "verify-tag", tag],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        if p.returncode != 0:
            continue
        name, date = tag_inside(tag)
        if name != tag:
            continue   # a signed tag served under another name
        if date < floor:
            raise NoRelease(f"the newest signed release offered ({tag}) was signed before the one "
                            f"installed ({have})")
        if date > now + CLOCK_MARGIN:   # never applied, so never a floor
            raise BadDate(f"the newest signed release offered ({tag}) is dated {day(date)}, later than "
                          f"this computer's clock ({day(now)}). If the clock is wrong, set it right and "
                          "try again. If the clock is right, that release is not genuine and is not taken")
        verified.update(tag=tag, date=date)
        return tag
    raise NoRelease(f"none of {len(tags)} tag(s) is signed by a key in {SIGNERS}")


def write_current(commit):
    """CURRENT (the commit the code is at) replaced whole: a new file flushed to the disk, renamed over the old one,
    the folder flushed. A power cut leaves the old commit or the new one, never an empty or half file."""
    tmp = CURRENT + ".tmp"
    try:
        os.unlink(tmp)  # left by a cut: never written through (it could be a link)
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644)
    with os.fdopen(fd, "w") as f:
        f.write(commit + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, CURRENT)
    fd = os.open(os.path.dirname(CURRENT) or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def record_release():
    """After a release was applied: its name and date become the floor for the next ones."""
    if verified.get("tag"):
        os.makedirs(STATE, exist_ok=True)
        tmp = RELEASE + ".tmp"
        with open(tmp, "w") as f:
            f.write(f"{verified['tag']} {verified['date']}\n")
        os.replace(tmp, RELEASE)


def fetch():
    """Downloads and returns (commit, repo, source). Channel 'release' (default):
    the latest signed version; 'main': the tip of the branch, unsigned."""
    conf = read_kv(CONF)
    repo = https_only("REPO", conf.get("REPO", "https://github.com/ccarrillomanzanares/osyr"))
    branch = conf.get("BRANCH", "main")
    channel = conf.get("CHANNEL", "release")
    if os.environ.get("OSYR_UPDATE_RELEASE_ONLY"):
        channel = "release"  # (the code a new image is brought up to is always a signed release)
    if not os.path.isdir(os.path.join(SRC, ".git")):
        os.makedirs(STATE, exist_ok=True)
        p = subprocess.run(["git", "clone", "--quiet", "--branch", branch, repo, SRC],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=600)
        if p.returncode != 0:
            shutil.rmtree(SRC, ignore_errors=True)
            raise RuntimeError(p.stderr.decode(errors="replace").strip())
    git("remote", "set-url", "origin", repo)
    git("fetch", "--quiet", "--tags", "--force", "origin", branch)
    verified.clear()
    if channel == "main":
        return git("rev-parse", "FETCH_HEAD").strip(), repo, f"{branch} (unsigned)"
    tag = verified_tag()
    return git("rev-parse", f"{tag}^{{commit}}").strip(), repo, f"{tag} (signed)"


def is_older(new, base):
    """Is new older than what is installed? (the version never goes back)"""
    if not base or new == base:
        return False
    return subprocess.run(["git", "-C", SRC, "merge-base", "--is-ancestor", new, base],
                          capture_output=True).returncode == 0


def plan(base, new):
    """What to do with each overlay file when going from base to new."""
    base_ok = bool(base) and subprocess.run(
        ["git", "-C", SRC, "cat-file", "-e", f"{base}^{{commit}}"],
        capture_output=True).returncode == 0
    new_files = overlay_files(new)
    old_files = overlay_files(base) if base_ok else {}
    steps = {"update": [], "add": [], "remove": [], "conflict": [], "kept": []}
    for path, mode in sorted(new_files.items()):
        b = blob(base, f"{OVERLAY}/{path}") if base_ok else None
        n = blob(new, f"{OVERLAY}/{path}")
        cur = live(path)
        if cur == n:
            continue
        if cur is None:
            steps["add"].append({"path": path, "mode": mode})
        elif not base_ok or cur == b:  # no known base: update (with backup)
            steps["update"].append({"path": path, "mode": mode})
        elif n == b:
            continue  # only the user changed it: keep it
        elif path in TRUST and not testing():
            # who may sign is the new version's, as in an image update (image.NOT_KEPT): a changed
            # copy kept here would keep a withdrawn key trusted (docs/KEY-STOLEN.md, rehearsal)
            steps["update"].append({"path": path, "mode": mode})
        else:
            steps["conflict"].append({"path": path, "mode": mode})
    for path in sorted(set(old_files) - set(new_files)):
        cur = live(path)
        if cur is None:
            continue
        if cur == blob(base, f"{OVERLAY}/{path}"):
            steps["remove"].append({"path": path})
        else:
            steps["kept"].append({"path": path})
    image = []
    if base_ok:
        changed = git("diff", "--name-only", base, new).splitlines()
        image = [p for p in changed if p.startswith(IMAGE_PATHS)]
    commits = []
    if base_ok:
        commits = git("log", "--format=%h %s", f"{base}..{new}").splitlines()
    return steps, image, commits, base_ok


def token_for(new, steps):
    raw = json.dumps([new, steps], sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()[:8]


def summary(new, steps, image, commits, base_ok):
    lines = [f"Latest: {new[:10]}"]  # the source (signed tag or branch) is added by the caller
    if commits:
        lines += ["Commits:"] + [f"  {c}" for c in commits[:15]]
        if len(commits) > 15:
            lines.append(f"  ... and {len(commits) - 15} more")
    if not base_ok:
        lines.append("Installed version unknown: every file that differs will be replaced (with backup).")
    labels = {"update": "update", "add": "new", "remove": "remove",
              "conflict": "local changes kept, new version saved as .osyr-new",
              "kept": "removed upstream but changed locally, kept"}
    for k, label in labels.items():
        for s in steps[k]:
            lines.append(f"  [{label}] /{s['path']}")
    if image:
        lines.append("These changes need a new image (not applied here):")
        lines += [f"  {p}" for p in image]
    return lines


def mode_for(path, git_mode):
    if path.startswith("etc/sudoers.d/"):
        return 0o440
    return 0o755 if git_mode == "100755" else 0o644


def write_file(path, data, git_mode):
    dest = os.path.join(ROOT, path)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    # A new file (O_EXCL, so no name can have been prepared) changed through its
    # descriptor: no link is followed. Then moved over the destination.
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest), prefix=".osyr-tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            os.fchmod(f.fileno(), mode_for(path, git_mode))
            if os.geteuid() == 0:
                os.fchown(f.fileno(), 0, 0)
        os.replace(tmp, dest)  # atomic: a script is never left half-written
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def code_check(args):
    r = need_root("check")
    if r:
        return r
    try:
        new, repo, branch = fetch()
    except NoRelease as e:
        return Result(True, "UPDATE_NO_RELEASE", {"error": str(e)}, e.hint, text=f"No signed release: {e}")
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        return fail("UPDATE_FETCH_FAILED", "Check the network with: osyr net status",
                    {"error": str(e)}, text=f"Could not download the OSYR code: {e}")
    base = installed_commit()
    if is_older(new, base):
        return Result(True, "UPDATE_NONE", {"installed": base, "latest": new, "source": branch},
                      text=f"Installed code is newer than {branch}: nothing to do.")
    steps, image, commits, base_ok = plan(base, new)
    n = sum(len(v) for k, v in steps.items() if k != "kept")
    data = {"installed": base, "latest": new, "repo": repo, "source": branch,
            "changes": steps, "needs_image": image, "commits": commits}
    if n == 0:
        return Result(True, "UPDATE_NONE", data,
                      "A new image is needed for the remaining changes." if image else None,
                      text="\n".join(["OSYR code is up to date."] +
                                     summary(new, steps, image, [], base_ok)[1:]))
    return Result(True, "UPDATE_AVAILABLE", data, "Type /update in the OSYR chat (or: sudo osyr update code apply)",
                  text="\n".join([f"Source: {branch}"] + summary(new, steps, image, commits, base_ok)))


NOTIFIED = os.path.join(STATE, "update-notified")
REBOOT_MARK = "/run/osyr/reboot-needed"  # the chat (/update) offers to restart if it exists


def mark_reboot():
    try:
        os.makedirs(os.path.dirname(REBOOT_MARK), exist_ok=True)
        open(REBOOT_MARK, "a").close()
        os.utime(REBOOT_MARK)  # the chat checks whether the date changed
    except OSError:
        pass


def has_code_backup():
    try:
        return any(not d.endswith(".undone") for d in os.listdir(UPDATES))
    except OSError:
        return False


def code_notify(args):
    """For osyr-update-check.timer: checks and, if there is something new not yet
    announced, says so on the desktop. Once per version."""
    if read_kv(CONF).get("AUTO_CHECK", "yes") != "yes":
        return Result(True, "UPDATE_CHECK_DISABLED", text="Automatic update check disabled in " + CONF)
    from . import image
    if os.path.exists(image.slots.INSTALL_INFO):
        ires = image.image_check(args)
        if ires.code == "UPDATE_AVAILABLE":
            return notify_once(ires, ires.data["commit"], "New OSYR version available",
                               f"OSYR {ires.data['version']}: type /update in the OSYR chat. Help: Super+F1")
    res = code_check(args)
    if res.code == "UPDATE_FETCH_FAILED":  # no network: normal on a laptop, try again tomorrow
        return Result(True, "UPDATE_CHECK_SKIPPED", res.data, text="No network: update check skipped")
    latest = (res.data or {}).get("latest")
    if res.code not in ("UPDATE_AVAILABLE", "UPDATE_NONE") or not latest:
        return res
    needs_image = bool((res.data or {}).get("needs_image"))
    if res.code == "UPDATE_NONE" and not needs_image:
        return res
    if res.code == "UPDATE_AVAILABLE":
        n = sum(len(v) for k, v in res.data["changes"].items() if k != "kept")
        return notify_once(res, latest, "OSYR update available",
                           f"{n} file(s) to update. Type /update in the OSYR chat. Help: Super+F1")
    from . import image
    if os.path.exists(image.slots.INSTALL_INFO):
        return res  # installed on disk: the new version arrives with update image when it is published
    return notify_once(res, latest, "New OSYR image available",
                       "Some changes need a new image: download it from ccmai.org/osyr")


def notify_once(res, key, title, body):
    """Notifies an administrator once per version (key)."""
    try:
        with open(NOTIFIED) as f:
            if f.read().strip() == key:
                return res  # already notified about this version
    except OSError:
        pass
    from . import notify
    # an update is the administrators' business: to the one on screen, otherwise kept for the next one who logs in
    sent = notify.send_to_admin(title, body)
    if sent:  # neither shown nor kept: it does not count as notified, repeat next time
        os.makedirs(STATE, exist_ok=True)
        with open(NOTIFIED, "w") as f:
            f.write(key + "\n")
    res.data["notified"] = sent
    return res


def code_apply(args):
    r = need_root("apply")
    if r:
        return r
    try:
        new, _, branch = fetch()
    except NoRelease as e:
        return Result(True, "UPDATE_NO_RELEASE", {"error": str(e)}, e.hint, text=f"No signed release: {e}")
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        return fail("UPDATE_FETCH_FAILED", "Check the network with: osyr net status",
                    {"error": str(e)}, text=f"Could not download the OSYR code: {e}")
    base = installed_commit()
    if is_older(new, base):
        return Result(True, "UPDATE_NONE", {"installed": base, "latest": new},
                      text=f"Installed code is newer than {branch}: nothing to do.")
    steps, image, commits, base_ok = plan(base, new)
    if not any(steps[k] for k in ("update", "add", "remove", "conflict")):
        return Result(True, "UPDATE_NONE", {"latest": new}, text="OSYR code is up to date.")

    # Confirmation: the contract asks for a token; in a terminal a yes is enough
    token = token_for(new, steps)
    if args.confirm != token:
        lines = summary(new, steps, image, commits, base_ok)
        # Where it comes from is part of the question, not only of 'check'
        lines.insert(0, f"Source: {branch}" + ("" if "(signed)" in branch else
                                               " -- NO SIGNATURE IS CHECKED on this channel (development only)"))
        if not args.json and sys.stdin.isatty() and args.confirm is None:
            print("\n".join(lines))
            if not yesno.yes(yesno.typed("Apply these changes? [y/N] ")):
                return Result(True, "UPDATE_CANCELLED", text="Nothing changed.")
        else:
            return Result(False, "CONFIRM_REQUIRED", {"latest": new, "changes": steps},
                          f"Run: sudo osyr update code apply --confirm {token}",
                          confirm=token, text="\n".join(lines))

    # Backup of everything about to be touched
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bdir = os.path.join(UPDATES, stamp)
    os.makedirs(os.path.join(bdir, "files"), exist_ok=True)
    manifest = {"from": base, "to": new, "date": stamp, "saved": [], "added": []}
    for k in ("update", "remove"):
        for s in steps[k]:
            src = os.path.join(ROOT, s["path"])
            dst = os.path.join(bdir, "files", s["path"])
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst, follow_symlinks=False)  # a link is saved as a link, not as its target
            st = os.lstat(src)
            manifest["saved"].append({"path": s["path"], "mode": st.st_mode & 0o7777,
                                      "uid": st.st_uid, "gid": st.st_gid})
    manifest["added"] = [s["path"] for s in steps["add"]] + \
                        [s["path"] + ".osyr-new" for s in steps["conflict"]]
    with open(os.path.join(bdir, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1)

    for s in steps["update"] + steps["add"]:
        write_file(s["path"], blob(new, f"{OVERLAY}/{s['path']}"), s["mode"])
    for s in steps["conflict"]:
        write_file(s["path"] + ".osyr-new", blob(new, f"{OVERLAY}/{s['path']}"), s["mode"])
    for s in steps["remove"]:
        os.unlink(os.path.join(ROOT, s["path"]))
    write_current(new)
    record_release()
    version_error = sync_version()

    touched = [s["path"] for k in ("update", "add", "remove") for s in steps[k]]
    hint, live_lines = go_live(touched)
    data = {"from": base, "to": new, "changes": steps, "backup": bdir, "needs_image": image,
            "version_error": version_error, "kind": "code", "files": len(touched)}
    lines = [f"Updated to {new[:10]}: {len(touched)} files."] + live_lines
    if version_error:
        lines.append(f"The version in /etc/osyr/build-info and /etc/os-release was not updated: {version_error}")
    if steps["conflict"]:
        lines.append("Local changes kept; compare with the .osyr-new files:")
        lines += [f"  /{s['path']}" for s in steps["conflict"]]
    lines.append("Undo with: /update undo in the OSYR chat (or: sudo osyr update code rollback)")
    return Result(True, "OK", data, hint, text="\n".join(lines))


def restore_file(saved, dest, s):
    """Puts a saved file back as a new file moved over dest: a link at dest is replaced,
    never written through, and owner and mode are set on the new file, not on a target."""
    if os.path.islink(saved):
        if os.path.lexists(dest):
            os.unlink(dest)
        os.symlink(os.readlink(saved), dest)
        return
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest), prefix=".osyr-tmp-")
    try:
        with os.fdopen(fd, "wb") as f, open(saved, "rb") as src:
            shutil.copyfileobj(src, f)
            os.fchmod(f.fileno(), s["mode"])
            if os.geteuid() == 0:
                os.fchown(f.fileno(), s["uid"], s["gid"])
        st = os.stat(saved)
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def sync_version():
    """After the files are in place: build-info and os-release follow the code now there. Run by the NEW code in a
    fresh process (this one still has the old code in memory: the first update to a version with this would
    never write it). None if it worked, else what went wrong; never a reason to fail the update."""
    code_dir = os.path.join(ROOT, "usr/lib/osyr")
    try:
        p = subprocess.run([sys.executable, "-I", "-c",
                            "import sys; sys.path.insert(0, sys.argv[1]); from osyr import version; version.sync()",
                            code_dir], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return f"{type(e).__name__}: {e}"
    if p.returncode != 0:
        return f"exit {p.returncode}: {(p.stderr or p.stdout).strip()[-300:]}"
    return None


def code_rollback(args):
    r = need_root("rollback")
    if r:
        return r
    try:
        last = sorted(d for d in os.listdir(UPDATES) if not d.endswith(".undone"))[-1]
    except (OSError, IndexError):
        return fail("UPDATE_NO_BACKUP", text="There is no update to undo.")
    bdir = os.path.join(UPDATES, last)
    with open(os.path.join(bdir, "manifest.json")) as f:
        m = json.load(f)
    # Backups made by older versions may list files in the user's folder: root leaves them alone
    for path in m["added"]:
        if path.startswith(USER_AREA):
            continue
        try:
            os.unlink(os.path.join(ROOT, path))
        except FileNotFoundError:
            pass
    for s in m["saved"]:
        if s["path"].startswith(USER_AREA):
            continue
        dest = os.path.join(ROOT, s["path"])
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        restore_file(os.path.join(bdir, "files", s["path"]), dest, s)
    if m.get("from"):
        write_current(m["from"])
    else:
        try:
            os.unlink(CURRENT)
        except FileNotFoundError:
            pass
    os.rename(bdir, bdir + ".undone")
    version_error = sync_version()
    touched = [s["path"] for s in m["saved"]] + list(m["added"])
    hint, live_lines = go_live(touched)
    return Result(True, "OK", {"restored": m.get("from"), "undone": m["to"], "version_error": version_error}, hint,
                  text="\n".join([f"Restored the code from before {m['date']}."] + live_lines
                        + ([f"The version in build-info and os-release was not updated: {version_error}"]
                           if version_error else [])))


def go_live(touched):
    """Puts what changed into use without restarting (osyr.live); restart only if needed.
    Returns (hint, lines for the person)."""
    if ROOT != "/":
        return None, []  # root of another slot or of tests: nothing running to touch
    from . import live
    p = live.plan(touched)
    done, session_ok = live.apply_system(p)
    lines = []
    if done:
        lines.append("Restarted now: " + ", ".join(done) + ".")
    if any(u.startswith("osyr-llama") for u in done):
        lines.append("The AI model is reloading (about a minute).")
    if p["session"] and not session_ok:
        p["reboot"].append("the desktop session")
    if p["reboot"]:
        mark_reboot()
        return "Restart the computer to finish: " + ", ".join(p["reboot"]) + " is read at start-up.", lines
    if p["session"]:
        lines.append("The OSYR chat reloads the rest by itself (no restart needed); "
                     "if you updated from a terminal, type /update in the chat.")
    else:
        lines.append("Nothing to restart: the changes are already in use.")
    return None, lines


def register(sub):
    p = sub.add_parser("update", help="update OSYR")
    s = p.add_subparsers(dest="action", required=True)
    c = s.add_parser("code", help="scripts and configuration from the OSYR git repository")
    cs = c.add_subparsers(dest="code_action", required=True)
    cs.add_parser("check", help="download and show what would change").set_defaults(func=code_check)
    a = cs.add_parser("apply", help="apply the changes (asks first)")
    a.add_argument("--confirm", metavar="TOKEN")
    a.set_defaults(func=code_apply)
    cs.add_parser("rollback", help="undo the last update").set_defaults(func=code_rollback)
    cs.add_parser("notify", help="check and tell the desktop once per new version (daily timer)"
                  ).set_defaults(func=code_notify)
    from . import image
    image.register(s)
    from . import other_browser  # (the other browser's engine, outside the image: docs/SECURITY.md 17)
    other_browser.register(s)
    for name, sp in s.choices.items():  # (every update command's failures go to the update log)
        subs = [x for x in sp._actions if x.__class__.__name__ == "_SubParsersAction"]
        for child, cp in (subs[0].choices.items() if subs else []):
            f = cp.get_default("func")
            if f is not None:
                cp.set_defaults(func=logged(f"update {name} {child}", f))
    a = s.add_parser("apply", help="install what is new: the whole system if there is a new version "
                     "(installed OSYR), otherwise the code (asks first)")
    a.add_argument("--confirm", metavar="TOKEN")
    a.set_defaults(func=logged("update apply", update_apply))
    u = s.add_parser("undo", help="undo the last update (code first, then the whole system)")
    u.add_argument("--confirm", metavar="TOKEN", help="(whole system) the token it asked for")
    u.set_defaults(func=logged("update undo", update_undo))
    s.add_parser("notify", help="same as 'code notify'").set_defaults(func=code_notify)


def update_apply(args):
    """/update: a whole new version if there is one (it brings the code too), otherwise the code."""
    from . import image
    if os.path.exists(image.slots.INSTALL_INFO):
        r = image.image_check(args)
        if r.code == "UPDATE_AVAILABLE":
            return image.image_apply(args)
        if r.code not in ("UPDATE_NONE", "UPDATE_IMAGE_NOT_INSTALLED") and not args.json:
            print(r.text)
    return code_apply(args)


def update_undo(args):
    """Undoes the last update: a code update of this root or, if there is none, the image one."""
    if has_code_backup():
        return code_rollback(args)
    from . import image
    return image.image_rollback(args)  # asks in the terminal; without one, asks for the token
