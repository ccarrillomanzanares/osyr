#!/usr/bin/env python3
"""OSYR — 'osyr update code' and the copy of the shipped shell files, with links in the way.

Usage: tests/update_cases.py     prints the cases that fail; exit code 1 if any. No root.
A temporary repository stands in for the OSYR clone and a temporary folder for the
system root. Where a case plants a link, the file it points to stands in for something
root must never touch (its content and mode are checked afterwards; the owner can only
be checked as root, so that is left to tests/vm-checks.sh).
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="osyr-update-")
SYS = os.path.join(TMP, "root")
os.environ.update(OSYR_UPDATE_ROOT=SYS, OSYR_UPDATE_STATE=os.path.join(TMP, "state"),
                  OSYR_UPDATE_SRC=os.path.join(TMP, "src"))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import skel, update  # noqa: E402

REAL_FETCH = update.fetch  # (the cases below put their own in its place)

SRC = os.environ["OSYR_UPDATE_SRC"]
OV = "board/osyr/rootfs-overlay/"
BASHRC_V1, BASHRC_V2, BASHRC_V3 = b"# shipped bashrc 1\n", b"# shipped bashrc 2\n", b"# shipped bashrc 3\n"
PROFILE = b"# shipped profile\n"
SECRET = b"root-only secret\n"


def git(*args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    return subprocess.run(["git", "-C", SRC, *args], check=True, capture_output=True, env=env,
                          text=True).stdout.strip()


def commit(message, files, remove=()):
    for path, data in files.items():
        p = os.path.join(SRC, OV, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
    for path in remove:
        os.unlink(os.path.join(SRC, OV, path))
    git("add", "-A")
    git("commit", "-q", "-m", message)
    return git("rev-parse", "HEAD")


def put(path, data, mode=0o644):
    p = os.path.join(SYS, path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if os.path.lexists(p):
        os.unlink(p)
    with open(p, "wb") as f:
        f.write(data)
    os.chmod(p, mode)
    return p


def victim(name="victim", data=SECRET):
    """Something root must not touch, outside the system root."""
    p = os.path.join(TMP, name)
    with open(p, "wb") as f:
        f.write(data)
    os.chmod(p, 0o600)
    return p


def untouched(p, data=SECRET):
    st = os.stat(p)
    return open(p, "rb").read() == data and stat.S_IMODE(st.st_mode) == 0o600 and st.st_uid == os.getuid()


def link(target, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.lexists(path):
        os.unlink(path)
    os.symlink(target, path)


def read(path):
    with open(os.path.join(SYS, path), "rb") as f:
        return f.read()


def apply(base, new):
    """Runs 'update code apply' for new, with base as the installed commit."""
    os.makedirs(update.STATE, exist_ok=True)
    with open(update.CURRENT, "w") as f:
        f.write(base + "\n")
    update.fetch = lambda: (new, "test", "test")
    steps = update.plan(base, new)[0]
    return update.code_apply(types.SimpleNamespace(confirm=update.token_for(new, steps), json=True))


def rollback():
    return update.code_rollback(types.SimpleNamespace(json=True))


def reset():
    shutil.rmtree(SYS, ignore_errors=True)
    shutil.rmtree(update.STATE, ignore_errors=True)
    os.makedirs(SYS)


def release_cases(check):
    """Signed releases: the name inside the signature is the one that counts, and none goes back."""
    key = os.path.join(TMP, "relkey")
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key], check=True)
    pub = open(key + ".pub").read().split()
    os.makedirs(os.path.dirname(update.SIGNERS), exist_ok=True)
    with open(update.SIGNERS, "w") as f:
        f.write(f'release@test namespaces="git" {pub[0]} {pub[1]}\n')

    def tag(name, commit, when, sign=True):
        env = dict(os.environ, GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="release@test",
                   GIT_COMMITTER_DATE=f"{when} +0000")
        subprocess.run(["git", "-C", SRC, "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}", "tag",
                        "-s" if sign else "-a", "-m", name, name, commit], check=True, capture_output=True, env=env)

    def offered():
        try:
            return update.verified_tag()
        except update.NoRelease as e:
            return f"refused: {e}"

    first, second = git("rev-list", "--max-parents=0", "HEAD").split()[0], git("rev-parse", "HEAD")
    for t in git("tag", "-l", "v*").split():
        git("tag", "-d", t)
    shutil.rmtree(update.STATE, ignore_errors=True)
    tag("v1.0.0", first, 1700001000)
    tag("v1.1.0", second, 1700002000)
    tag("v1.2.0", second, 1700003000, sign=False)
    check("release-highest-signed", offered() == "v1.1.0", offered())
    check("release-inside", update.tag_inside("v1.1.0") == ("v1.1.0", 1700002000), update.tag_inside("v1.1.0"))
    # the old release served under a higher name: the signature is good, the name inside is not that one
    git("update-ref", "refs/tags/v9.0.0", git("rev-parse", "refs/tags/v1.0.0"))
    check("release-other-name-skipped", offered() == "v1.1.0", offered())
    update.record_release()
    check("release-recorded", update.applied_release() == ("v1.1.0", 1700002000), update.applied_release())
    # the server takes the new release away: the old one is not offered in its place
    git("tag", "-d", "v1.1.0")
    check("release-never-back", offered().startswith("refused:") and "v1.0.0" in offered(), offered())
    tag("v1.3.0", second, 1700004000)
    check("release-newer-still-taken", offered() == "v1.3.0", offered())
    # a withdrawn key signs nothing any more, though update-signers still names it
    with open(update.REVOKED, "w") as f:
        f.write(f"# withdrawn\n{pub[0]} {pub[1]}\n")
    check("release-withdrawn-key", offered().startswith("refused: none of"), offered())
    with open(update.REVOKED, "w") as f:
        f.write("# none\n")
    check("release-empty-withdrawn-list", offered() == "v1.3.0", offered())
    os.unlink(update.REVOKED)
    # A date inside a tag later than the clock (beyond a day) is the signer's word only: such a tag is
    # not taken, so it never becomes the floor; the person is told to look at the clock
    now = int(time.time())
    tag("v1.4.0", second, now + 3 * 86400)
    try:
        update.verified_tag()
        check("release-future-date-refused", False, "taken")
    except update.BadDate as e:
        check("release-future-date-refused", "is dated" in str(e) and "clock" in str(e), e)
    check("release-future-date-not-floor", update.applied_release() == ("v1.1.0", 1700002000),
          update.applied_release())
    git("tag", "-d", "v1.4.0")
    tag("v1.4.0", second, now + 3600)   # an hour ahead: within the margin
    check("release-slightly-ahead-taken", offered() == "v1.4.0", offered())
    git("tag", "-d", "v1.4.0")
    # A floor already far ahead of the clock (a false release taken, or the clock wrong) is not lowered:
    # the laptop refuses, and says to set the clock or reinstall; code_check shows the clock hint
    with open(update.RELEASE, "w") as f:
        f.write(f"v8.0.0 {now + 400 * 86400}\n")
    check("release-future-floor-refused", offered().startswith("refused:") and "reinstall" in offered(), offered())
    check("release-future-floor-kept", update.applied_release() == ("v8.0.0", now + 400 * 86400))
    def bad_date():
        raise update.BadDate("x")
    update.fetch = bad_date
    r = update.code_check(types.SimpleNamespace(json=True))
    update.fetch = REAL_FETCH
    check("release-bad-date-hint", r.code == "UPDATE_NO_RELEASE" and "date and time" in (r.hint or ""), r.hint)
    with open(update.RELEASE, "w") as f:
        f.write("v1.1.0 1700002000\n")   # a floor recorded by an earlier version: read as before
    check("release-old-floor-still-works", offered() == "v1.3.0", offered())
    # the address is https and nothing else outside a test system; and the code a new image is
    # brought up to is a signed release whatever the channel says
    with open(update.CONF, "w") as f:
        f.write(f"REPO={SRC}\nCHANNEL=main\nBRANCH={git('rev-parse', '--abbrev-ref', 'HEAD').strip()}\n")
    try:
        REAL_FETCH()
        check("repo-https-only", False, "no error")
    except RuntimeError as e:
        check("repo-https-only", "https://" in str(e), e)
    open(update.TESTING, "w").close()
    subprocess.run(["git", "-C", SRC, "remote", "add", "origin", SRC], capture_output=True)
    os.environ["OSYR_UPDATE_RELEASE_ONLY"] = "1"
    try:
        got = REAL_FETCH()
        check("new-image-takes-signed-code-only", got[2] == "v1.3.0 (signed)", got)
    except (RuntimeError, update.NoRelease) as e:
        check("new-image-takes-signed-code-only", False, e)
    del os.environ["OSYR_UPDATE_RELEASE_ONLY"]
    subprocess.run(["git", "-C", SRC, "remote", "remove", "origin"], capture_output=True)
    os.unlink(update.TESTING)
    os.unlink(update.CONF)
    for t in git("tag", "-l", "v*").split():
        git("tag", "-d", t)
    shutil.rmtree(update.STATE, ignore_errors=True)


def withdrawal_cases(check):
    """docs/KEY-STOLEN.md, as rehearsed on 7 Dec 2026: a main key and a spare; the spare signs the
    release that withdraws the main key; after it, what the stolen key signs is passed over."""
    keys = {}
    for k in ("main", "spare", "spare2"):
        path = os.path.join(TMP, f"wd-{k}")
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", path], check=True)
        keys[k] = (path, " ".join(open(path + ".pub").read().split()[:2]))

    def signers(*names):
        return "".join(f'{n}@test namespaces="git,osyr-image" {keys[n][1]}\n' for n in names).encode()

    def trust(sig, rev):
        os.makedirs(os.path.dirname(update.SIGNERS), exist_ok=True)
        open(update.SIGNERS, "wb").write(sig)
        if rev is None:
            if os.path.exists(update.REVOKED):
                os.unlink(update.REVOKED)
        else:
            open(update.REVOKED, "wb").write(rev)

    def tag(name, commit, key, when):
        env = dict(os.environ, GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@test",
                   GIT_COMMITTER_DATE=f"{when} +0000")
        subprocess.run(["git", "-C", SRC, "-c", "gpg.format=ssh", "-c", f"user.signingkey={keys[key][0]}", "tag",
                        "-s", "-m", f"OSYR {name}", name, commit], check=True, capture_output=True, env=env)

    def offered():
        try:
            return update.verified_tag()
        except update.NoRelease as e:
            return f"refused: {e}"

    for t in git("tag", "-l", "v*").split():
        git("tag", "-d", t)
    shutil.rmtree(update.STATE, ignore_errors=True)
    head = git("rev-parse", "HEAD")
    revoked_main = f"# main, withdrawn\n{keys['main'][1]}\n".encode()
    trust(signers("main", "spare"), b"# none\n")
    tag("v2.0.0", head, "main", 1700010000)
    check("withdraw-main-signs-before", offered() == "v2.0.0", offered())
    # the withdrawing release, signed by the spare: taken with the trust the laptop already has
    tag("v2.0.1", head, "spare", 1700020000)
    check("withdraw-spare-release-taken", offered() == "v2.0.1", offered())
    # once it is applied (new update-signers and update-revoked), a higher tag signed by the stolen key
    # is passed over: the laptop stays on the withdrawing release and says it is up to date; it does not
    # print "none of ... is signed" (the doc said so before the rehearsal)
    trust(signers("spare", "spare2"), revoked_main)
    tag("v2.0.2", head, "main", 1700030000)
    check("withdraw-stolen-higher-tag-passed-over", offered() == "v2.0.1", offered())
    # ... even while update-signers still names it: update-revoked is enough
    trust(signers("main", "spare", "spare2"), revoked_main)
    check("withdraw-revoked-wins-over-signers", offered() == "v2.0.1", offered())
    # a laptop that took a false release which dropped the spare: the genuine withdrawal is not taken
    # (section 4: only a reinstall helps)
    trust(signers("main"), b"# none\n")
    tag("v2.0.3", head, "spare", 1700040000)
    check("withdraw-false-release-dropped-spare", offered() == "v2.0.2", offered())
    # update-revoked must hold the bare key ("ssh-ed25519 AAAA..."): a line copied whole from
    # update-signers (name, namespaces=) makes ssh-keygen refuse EVERY signature, the spare's too
    trust(signers("spare", "spare2"), f"# main\nmain@test namespaces=\"git,osyr-image\" {keys['main'][1]}\n".encode())
    check("withdraw-malformed-revoked-refuses-all", offered().startswith("refused: none of"), offered())
    # one wrong character in the key: it parses, it is another key, and the stolen one is NOT withdrawn
    # (the runbook checks the fingerprint with ssh-keygen -lf)
    typo = keys["main"][1][:-1] + ("A" if keys["main"][1][-1] != "A" else "B")
    trust(signers("main", "spare"), f"{typo}\n".encode())
    check("withdraw-typo-withdraws-nothing", offered() == "v2.0.3", offered())
    for t in git("tag", "-l", "v*").split():
        git("tag", "-d", t)
    trust(b"", None)
    os.unlink(update.SIGNERS)
    shutil.rmtree(update.STATE, ignore_errors=True)

    # --- a code update that changes who may sign replaces a locally changed copy ------------
    t1 = commit("trust 1", {"etc/osyr/update-signers": signers("main", "spare"),
                            "etc/osyr/update-revoked": b"# none\n"})
    t2 = commit("trust 2: main withdrawn", {"etc/osyr/update-signers": signers("spare", "spare2"),
                                            "etc/osyr/update-revoked": b"# none\n" + revoked_main})
    for testing in (False, True):
        reset()
        if testing:
            put("etc/osyr/testing", b"")
        local = signers("main", "spare") + b"# a key added here\n"
        put("etc/osyr/update-signers", local)
        put("etc/osyr/update-revoked", b"# none\n# a note added here\n")
        r = apply(t1, t2)
        got_s, got_r = read("etc/osyr/update-signers"), read("etc/osyr/update-revoked")
        if not testing:
            check("trust-files-replaced-by-code-update", r.ok and got_s == signers("spare", "spare2")
                  and got_r.endswith(revoked_main)
                  and not os.path.exists(os.path.join(SYS, "etc/osyr/update-signers.osyr-new")), r.text)
            saved = os.path.join(r.data["backup"], "files/etc/osyr/update-signers")
            check("trust-files-replaced-backed-up", os.path.isfile(saved) and open(saved, "rb").read() == local)
        else:
            # a test system keeps its own (as image.NOT_KEPT does): the tests plant their keys there
            check("trust-files-test-system-kept", r.ok and got_s == local
                  and os.path.exists(os.path.join(SYS, "etc/osyr/update-signers.osyr-new")), r.text)
    reset()


def shipped_trust_cases(check):
    """The shipped update-revoked: bare keys only (see withdraw-malformed-revoked-refuses-all), none of
    them still in update-signers, and every line one ssh-keygen reads."""
    etc = os.path.join(ROOT, OV, "etc/osyr")
    rev = [ln.split() for ln in open(os.path.join(etc, "update-revoked")) if ln.strip() and not ln.startswith("#")]
    check("shipped-revoked-bare-keys", all(len(f) == 2 and f[0].startswith(("ssh-", "ecdsa-", "sk-")) for f in rev),
          str(rev))
    p = subprocess.run(["ssh-keygen", "-lf", os.path.join(etc, "update-revoked")], capture_output=True, text=True)
    check("shipped-revoked-readable", p.returncode == 0 and len(p.stdout.splitlines()) == len(rev), p.stdout + p.stderr)
    signing = open(os.path.join(etc, "update-signers")).read()
    check("shipped-revoked-not-signing", not any(f[1] in signing for f in rev if len(f) == 2))


OLD_TAG = "v0.36.0"  # the last release: the updater installed systems run when they take this change
OLD_RUN = """
import os, sys, types
sys.path.insert(0, sys.argv[1])
from osyr import update
base, new = sys.argv[2], sys.argv[3]
update.fetch = lambda: (new, "test", "test")
os.makedirs(update.STATE, exist_ok=True)
open(update.CURRENT, "w").write(base + "\\n")
steps = update.plan(base, new)[0]
r = update.code_apply(types.SimpleNamespace(confirm=update.token_for(new, steps), json=True))
print(r.ok, r.code)
"""


def old_updater_case(check):
    """A system from the last release, updated by the last release's own code to this tree."""
    tag = subprocess.run(["git", "-C", ROOT, "rev-parse", "--verify", "-q", OLD_TAG + "^{commit}"],
                         capture_output=True, text=True).stdout.strip()
    if not tag:
        check("old-updater-tag-reachable", False, f"{OLD_TAG} is not in this repository: the case cannot run")
        return
    work = os.path.join(TMP, "old")
    lib, tree = os.path.join(work, "lib"), os.path.join(work, "tree")
    for d in (lib, tree):
        os.makedirs(d)
    ov = "board/osyr/rootfs-overlay"
    for sub, dest in ((ov + "/usr/lib/osyr/osyr", lib), (ov, tree)):
        a = subprocess.Popen(["git", "-C", ROOT, "archive", tag, sub], stdout=subprocess.PIPE)
        subprocess.run(["tar", "-x", "-C", dest], stdin=a.stdout, check=True)
        a.wait()
    lib = os.path.join(lib, ov, "usr/lib/osyr")
    # the repository: the release's overlay, then this tree's overlay
    shutil.rmtree(SRC)
    os.makedirs(SRC)
    git("init", "-q", "-b", "main")
    shutil.copytree(os.path.join(tree, ov), os.path.join(SRC, ov))
    old = commit("last release", {})
    files = subprocess.run(["git", "-C", ROOT, "ls-files", ov], capture_output=True, text=True).stdout.split("\n")
    shutil.rmtree(os.path.join(SRC, ov))
    for f in filter(None, files):
        os.makedirs(os.path.dirname(os.path.join(SRC, f)), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, f), os.path.join(SRC, f))
    new = commit("this tree", {})
    # the installed system: the release's overlay, scripts executable as post-build.sh leaves them
    reset()
    shutil.copytree(os.path.join(tree, ov), SYS, dirs_exist_ok=True)
    for sub in ("usr/bin", "usr/lib/osyr"):
        for n in os.listdir(os.path.join(SYS, sub)):
            p = os.path.join(SYS, sub, n)
            if os.path.isfile(p) and (n == "osyr" or n.startswith("osyr-")):
                os.chmod(p, 0o755)
    home = os.path.join(SYS, "home/osyr")
    before = {n: open(os.path.join(home, n), "rb").read() for n in os.listdir(home)}
    p = subprocess.run(["python3", "-I", "-c", OLD_RUN, lib, old, new], capture_output=True, text=True,
                       env=dict(os.environ))
    check("old-updater-apply-ok", p.stdout.strip() == "True OK", p.stdout[-300:] + p.stderr[-300:])
    check("old-updater-leaves-home", {n: open(os.path.join(home, n), "rb").read()
                                      for n in os.listdir(home)} == before
          and sorted(before) == [".bash_profile", ".bashrc"])
    check("old-updater-brings-skel-and-sync", all(os.path.isfile(os.path.join(SYS, f)) for f in (
        "usr/share/osyr/skel/.bashrc", "usr/share/osyr/skel/.bash_profile", "usr/lib/osyr/osyr-skel-sync")))
    notx = [os.path.join(sub, n) for sub in ("usr/bin", "usr/lib/osyr") for n in os.listdir(os.path.join(SYS, sub))
            if os.path.isfile(os.path.join(SYS, sub, n)) and (n == "osyr" or n.startswith("osyr-"))
            and not os.access(os.path.join(SYS, sub, n), os.X_OK)]
    check("old-updater-keeps-scripts-executable", not notx, str(notx))
    sudoers = os.path.join(SYS, "etc/sudoers.d")
    # (only the files this update wrote: the pretend system's own were unpacked from the tag at 0644)
    old_ov = os.path.join(tree, ov, "etc/sudoers.d")
    bad = [n for n in (os.listdir(sudoers) if os.path.isdir(sudoers) else [])
           if (not os.path.exists(os.path.join(old_ov, n))
               or open(os.path.join(old_ov, n), "rb").read() != open(os.path.join(sudoers, n), "rb").read())
           and stat.S_IMODE(os.stat(os.path.join(sudoers, n)).st_mode) != 0o440]
    check("old-updater-sudoers-0440", not bad, str(bad))
    skel_dir = os.path.join(SYS, "usr/share/osyr/skel")
    # The home holds the frozen files (untouched, no recorded base): each follows the shipped one, whether that is
    # still the same ("current") or has changed since (v0.71.0 added Tab completion to .bashrc: "installed")
    shipped = {n: open(os.path.join(skel_dir, n), "rb").read() for n in sorted(before)}
    res = skel.sync(skel_dir, home, os.path.join(work, "base"))
    want = {n: "current" if shipped[n] == before[n] else "installed" for n in shipped}
    check("old-updater-then-sync-follows-shipped", res == want and all(
        open(os.path.join(home, n), "rb").read() == shipped[n] for n in shipped), f"{res} != {want}")
    # a later version of the shipped file lands before the first login (the home still as the old updater left it,
    # no base recorded yet): it must still be followed
    for n, data in before.items():
        open(os.path.join(home, n), "wb").write(data)
    open(os.path.join(skel_dir, ".bashrc"), "wb").write(BASHRC_V2)
    res = skel.sync(skel_dir, home, os.path.join(work, "base-first"))
    check("old-updater-then-moved-on-sync-installed", res.get(".bashrc") == "installed"
          and open(os.path.join(home, ".bashrc"), "rb").read() == BASHRC_V2, str(res))


def main():
    failed, names = [], []

    def check(name, ok, detail=""):
        names.append(name)
        if not ok:
            failed.append(name)
            print(f"FAIL {name} {detail}")

    os.makedirs(SRC)
    git("init", "-q", "-b", "main")
    # v1: the old layout, the shell files in the overlay's home folder
    v1 = commit("v1", {"etc/osyr/a.conf": b"a1\n", "home/osyr/.bashrc": BASHRC_V1,
                       "home/osyr/.bash_profile": PROFILE})
    # v2: the new layout, and a.conf changed
    v2 = commit("v2", {"etc/osyr/a.conf": b"a2\n", "usr/share/osyr/skel/.bashrc": BASHRC_V1,
                       "usr/share/osyr/skel/.bash_profile": PROFILE},
                remove=("home/osyr/.bashrc", "home/osyr/.bash_profile"))
    # v3: a version in the old layout that still changes a file under home/ (a branch from v1)
    git("checkout", "-q", "-b", "old-layout", v1)
    v3 = commit("v3", {"home/osyr/.bashrc": BASHRC_V2, "etc/osyr/a.conf": b"a3\n"})
    git("checkout", "-q", "main")
    # v4: a new shipped .bashrc
    v4 = commit("v4", {"usr/share/osyr/skel/.bashrc": BASHRC_V2})

    # --- the tree itself: no file of the user's folder in the overlay -------------------
    shipped = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
    # The two files under home/osyr/ are frozen: an updater from before this change would remove
    # them from the user's home if they left the overlay (see skel.py)
    frozen = {}
    for dirpath, _, files in os.walk(os.path.join(shipped, "home")):
        for n in files:
            frozen[os.path.relpath(os.path.join(dirpath, n), shipped)] = subprocess.run(
                ["git", "hash-object", os.path.join(dirpath, n)], capture_output=True, text=True).stdout.strip()
    check("overlay-home-is-the-two-frozen-files", frozen == {
        "home/osyr/.bashrc": "fe170393e86cc92372842e1b24dc6d35dfbcc3fe",
        "home/osyr/.bash_profile": "2881e9039b4b70342187a5383121077e5dce6de7"}, str(frozen))
    # Whatever post-build.sh makes executable must be 100755 in git: the updater gives 0755
    # only to those, and would turn a script into 0644 the day it rewrites it
    listed = subprocess.run(["git", "-C", ROOT, "ls-files", "-s", "board/osyr/rootfs-overlay/usr/bin",
                             "board/osyr/rootfs-overlay/usr/lib/osyr"], capture_output=True, text=True).stdout
    wrong = []
    for line in listed.splitlines():
        meta, path = line.split("\t", 1)
        rel = path[len(OV):]
        if (rel == "usr/bin/osyr" or rel.startswith("usr/bin/osyr-") or rel.startswith("usr/lib/osyr/osyr-")) \
                and meta.split()[0] != "100755":
            wrong.append(rel)
    check("executables-are-100755-in-git", not wrong and "usr/bin/osyr" in listed, str(wrong))
    check("skel-has-both-files", all(os.path.isfile(os.path.join(shipped, "usr/share/osyr/skel", n))
                                     for n in (".bashrc", ".bash_profile")))
    check("plan-ignores-home", "home/osyr/.bashrc" not in update.overlay_files(v1)
          and "etc/osyr/a.conf" in update.overlay_files(v1))

    # --- apply: the old temporary names planted as links ----------------------------------
    reset()
    put("etc/osyr/a.conf", b"a1\n")
    put("home/osyr/.bashrc", BASHRC_V1)
    put("home/osyr/.bash_profile", PROFILE)
    v = victim()
    tmps = ("home/osyr/.bashrc.osyr-tmp", "home/osyr/.bash_profile.osyr-tmp", "etc/osyr/a.conf.osyr-tmp")
    for t in tmps:
        link(v, os.path.join(SYS, t))
    r = apply(v1, v3)  # in the old layout this changed ~/.bashrc and a.conf
    check("apply-old-tmp-link-ok", r.ok, r.text)
    check("apply-old-tmp-link-target-untouched", untouched(v))
    check("apply-updates-system-file", read("etc/osyr/a.conf") == b"a3\n")
    check("apply-leaves-home-alone", read("home/osyr/.bashrc") == BASHRC_V1
          and not os.path.lexists(os.path.join(SYS, "home/osyr/.bashrc.osyr-new")))
    check("apply-leaves-planted-links", all(os.path.islink(os.path.join(SYS, t)) for t in tmps))
    check("apply-leaves-no-temp-files",
          not [n for n in os.listdir(os.path.join(SYS, "etc/osyr")) if n.startswith(".osyr-tmp")])

    # --- apply, backup and undo with a link where the file is -----------------------------
    reset()
    v = victim("victim", b"a1\n")  # holds what v1 shipped, so the updater sees an unchanged file
    link(v, os.path.join(SYS, "etc/osyr/a.conf"))
    r = apply(v1, v2)
    check("apply-through-link-ok", r.ok, r.text)
    saved = os.path.join(r.data["backup"], "files/etc/osyr/a.conf")
    check("backup-saves-the-link-not-the-target", os.path.islink(saved) and os.readlink(saved) == v)
    check("apply-replaces-the-link", not os.path.islink(os.path.join(SYS, "etc/osyr/a.conf"))
          and read("etc/osyr/a.conf") == b"a2\n")
    check("apply-through-link-target-untouched", untouched(v, b"a1\n"))
    v_b = victim("victim-b")  # a new link planted where the file is, before the undo
    link(v_b, os.path.join(SYS, "etc/osyr/a.conf"))
    r = rollback()
    check("undo-ok", r.ok, r.text)
    check("undo-target-untouched", untouched(v_b))
    check("undo-restores-the-link", os.path.islink(os.path.join(SYS, "etc/osyr/a.conf"))
          and os.readlink(os.path.join(SYS, "etc/osyr/a.conf")) == v)

    # --- undo of a regular file, with a link planted where it goes back -------------------
    reset()
    put("etc/osyr/a.conf", b"a1\n", 0o640)
    r = apply(v1, v2)
    v_c = victim("victim-c")
    link(v_c, os.path.join(SYS, "etc/osyr/a.conf"))
    r = rollback()
    p = os.path.join(SYS, "etc/osyr/a.conf")
    check("undo-regular-over-link", r.ok and not os.path.islink(p) and read("etc/osyr/a.conf") == b"a1\n"
          and stat.S_IMODE(os.stat(p).st_mode) == 0o640, r.text)
    check("undo-regular-over-link-target-untouched", untouched(v_c))

    # --- undo of a backup made by an older version, which listed files in home/ ----------
    reset()
    put("etc/osyr/a.conf", b"a1\n")
    r = apply(v1, v2)
    bdir = r.data["backup"]
    os.makedirs(os.path.join(bdir, "files/home/osyr"))
    with open(os.path.join(bdir, "files/home/osyr/.bashrc"), "wb") as f:
        f.write(b"old copy\n")
    mf = os.path.join(bdir, "manifest.json")
    m = json.load(open(mf))
    m["saved"].append({"path": "home/osyr/.bashrc", "mode": 0o644, "uid": 1000, "gid": 1000})
    m["added"].append("home/osyr/.bashrc.osyr-new")
    json.dump(m, open(mf, "w"))
    v_d = victim("victim-d")
    link(v_d, os.path.join(SYS, "home/osyr/.bashrc"))
    link(v_d, os.path.join(SYS, "home/osyr/.bashrc.osyr-new"))
    r = rollback()
    check("undo-old-backup-leaves-home-alone", r.ok and untouched(v_d)
          and os.path.islink(os.path.join(SYS, "home/osyr/.bashrc"))
          and os.path.islink(os.path.join(SYS, "home/osyr/.bashrc.osyr-new")), r.text)

    # --- a normal update and its undo: content, mode ----------------------------------------
    reset()
    put("etc/osyr/a.conf", b"a1\n", 0o600)
    r = apply(v1, v2)
    p = os.path.join(SYS, "etc/osyr/a.conf")
    check("apply-plain", r.ok and read("etc/osyr/a.conf") == b"a2\n" and stat.S_IMODE(os.stat(p).st_mode) == 0o644
          and read("usr/share/osyr/skel/.bashrc") == BASHRC_V1, r.text)
    r = rollback()
    check("undo-plain", r.ok and read("etc/osyr/a.conf") == b"a1\n" and stat.S_IMODE(os.stat(p).st_mode) == 0o600
          and not os.path.exists(os.path.join(SYS, "usr/share/osyr/skel/.bashrc")), r.text)

    # --- the shipped shell files: copied into the home, as the user -------------------------
    home, base = os.path.join(TMP, "home"), os.path.join(TMP, "skel-base")
    sk = os.path.join(TMP, "skel")

    def ship(bashrc, profile=PROFILE):
        shutil.rmtree(sk, ignore_errors=True)
        os.makedirs(sk)
        open(os.path.join(sk, ".bashrc"), "wb").write(bashrc)
        open(os.path.join(sk, ".bash_profile"), "wb").write(profile)

    def hfile(name, data=None):
        p = os.path.join(home, name)
        if data is not None:
            open(p, "wb").write(data)
        return open(p, "rb").read() if os.path.isfile(p) and not os.path.islink(p) else None

    def sync():
        return skel.sync(sk, home, base)

    def fresh_home():
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(base, ignore_errors=True)
        os.makedirs(home)

    fresh_home()
    ship(BASHRC_V1)
    res = sync()
    check("skel-first-copy", hfile(".bashrc") == BASHRC_V1 and res[".bashrc"] == "installed"
          and stat.S_IMODE(os.stat(os.path.join(home, ".bashrc")).st_mode) == 0o644)
    check("skel-second-run-nothing", set(sync().values()) == {"current"})
    ship(BASHRC_V2)
    res = sync()
    check("skel-unchanged-local-is-updated", hfile(".bashrc") == BASHRC_V2 and res[".bashrc"] == "installed")
    hfile(".bashrc", b"# mine\n")
    ship(BASHRC_V2)
    check("skel-only-user-changed-kept", sync()[".bashrc"] == "kept" and hfile(".bashrc") == b"# mine\n"
          and hfile(".bashrc.osyr-new") is None)
    ship(BASHRC_V3)
    res = sync()
    check("skel-both-changed-conflict", res[".bashrc"] == "conflict" and hfile(".bashrc") == b"# mine\n"
          and hfile(".bashrc.osyr-new") == BASHRC_V3)
    os.unlink(os.path.join(home, ".bashrc"))
    sync()
    check("skel-deleted-and-changed-comes-back", hfile(".bashrc") == BASHRC_V3)
    os.unlink(os.path.join(home, ".bashrc"))
    sync()
    check("skel-deleted-by-user-stays-deleted", hfile(".bashrc") is None)

    # An old install: files as the old updater left them, nothing recorded yet
    fresh_home()
    ship(BASHRC_V1)
    hfile(".bashrc", BASHRC_V1)
    hfile(".bash_profile", PROFILE)
    res = sync()
    check("skel-old-install-same-file-recorded", set(res.values()) == {"current"}
          and open(os.path.join(base, ".bashrc"), "rb").read() == BASHRC_V1)
    ship(BASHRC_V2)
    check("skel-old-install-then-updated", sync()[".bashrc"] == "installed" and hfile(".bashrc") == BASHRC_V2)
    fresh_home()
    ship(BASHRC_V2)
    hfile(".bashrc", b"# mine, from the old install\n")
    res = sync()
    check("skel-old-install-changed-file-kept", res[".bashrc"] == "conflict"
          and hfile(".bashrc") == b"# mine, from the old install\n" and hfile(".bashrc.osyr-new") == BASHRC_V2)

    # A system from before skel/ (nothing recorded) whose shipped file has already moved on
    import hashlib
    check("skel-frozen-hashes-match-overlay", all(
        hashlib.sha256(open(os.path.join(shipped, "home/osyr", n), "rb").read()).hexdigest() == h
        for n, h in skel.FROZEN.items()) and len(skel.FROZEN) == 2)
    frozen_rc = open(os.path.join(shipped, "home/osyr/.bashrc"), "rb").read()
    frozen_bp = open(os.path.join(shipped, "home/osyr/.bash_profile"), "rb").read()
    fresh_home()
    ship(BASHRC_V2, frozen_bp)
    hfile(".bashrc", frozen_rc)
    hfile(".bash_profile", frozen_bp)
    res = sync()
    check("skel-first-base-untouched-follows", res[".bashrc"] == "installed" and hfile(".bashrc") == BASHRC_V2
          and open(os.path.join(base, ".bashrc"), "rb").read() == BASHRC_V2 and res[".bash_profile"] == "current")
    fresh_home()
    ship(BASHRC_V2, frozen_bp)
    hfile(".bashrc", frozen_rc + b"# mine\n")
    res = sync()
    check("skel-first-base-changed-conflict", res[".bashrc"] == "conflict"
          and hfile(".bashrc") == frozen_rc + b"# mine\n" and hfile(".bashrc.osyr-new") == BASHRC_V2)
    fresh_home()
    ship(BASHRC_V1)
    open(os.path.join(sk, ".osyr-tmp-abc123"), "wb").write(b"half")
    res = sync()
    check("skel-ignores-power-cut-leftover", ".osyr-tmp-abc123" not in res and hfile(".osyr-tmp-abc123") is None)

    # Links planted in the user's folder
    fresh_home()
    ship(BASHRC_V1)
    v = victim("victim-e")
    link(v, os.path.join(home, ".bashrc.osyr-tmp"))
    link(v, os.path.join(home, ".bash_profile.osyr-tmp"))
    link(v, os.path.join(home, ".bashrc.osyr-new"))
    hfile(".bashrc", b"# mine\n")
    sync()
    check("skel-old-tmp-names-removed", not os.path.lexists(os.path.join(home, ".bashrc.osyr-tmp"))
          and not os.path.lexists(os.path.join(home, ".bash_profile.osyr-tmp")))
    check("skel-conflict-over-planted-link", not os.path.islink(os.path.join(home, ".bashrc.osyr-new"))
          and hfile(".bashrc.osyr-new") == BASHRC_V1 and untouched(v))
    link(v, os.path.join(home, ".bashrc"))
    ship(BASHRC_V2)
    res = sync()
    check("skel-link-is-left-alone", res[".bashrc"] == "skipped" and os.readlink(os.path.join(home, ".bashrc")) == v
          and untouched(v))

    # --- the whole move of an existing install: the update, then the first session ----------
    for local in (None, b"# mine\n"):
        tag = "unchanged" if local is None else "changed"
        reset()
        put("etc/osyr/a.conf", b"a1\n")
        hdir = os.path.join(SYS, "home/osyr")
        put("home/osyr/.bashrc", local or BASHRC_V1)
        put("home/osyr/.bash_profile", PROFILE)
        r = apply(v1, v2)
        check(f"move-{tag}-apply-ok", r.ok, r.text)
        check(f"move-{tag}-apply-left-home", read("home/osyr/.bashrc") == (local or BASHRC_V1)
              and sorted(os.listdir(hdir)) == [".bash_profile", ".bashrc"])
        shipped_here = os.path.join(SYS, "usr/share/osyr/skel")
        check(f"move-{tag}-skel-installed", os.path.isfile(os.path.join(shipped_here, ".bashrc")))
        b = os.path.join(TMP, "state-" + tag)
        shutil.rmtree(b, ignore_errors=True)
        res = skel.sync(shipped_here, hdir, b)
        if local is None:
            check("move-unchanged-first-session", set(res.values()) == {"current"})
            r = apply(v2, v4)  # the next shipped version arrives by itself
            res = skel.sync(shipped_here, hdir, b)
            check("move-unchanged-next-version-arrives", r.ok and read("home/osyr/.bashrc") == BASHRC_V2
                  and res[".bashrc"] == "installed")
        else:
            check("move-changed-first-session", read("home/osyr/.bashrc") == local
                  and res[".bashrc"] == "conflict" and read("home/osyr/.bashrc.osyr-new") == BASHRC_V1
                  and res[".bash_profile"] == "current")

    old_updater_case(check)
    release_cases(check)
    withdrawal_cases(check)
    shipped_trust_cases(check)

    # the question before applying says where the code comes from, and that nothing is signed
    reset()
    put("home/osyr/.bashrc", BASHRC_V1)
    os.makedirs(update.STATE, exist_ok=True)
    q1 = commit("q1", {"etc/osyr/q.conf": b"q1\n"})
    q2 = commit("q2", {"etc/osyr/q.conf": b"q2\n"})
    put("etc/osyr/q.conf", b"q1\n")
    open(update.CURRENT, "w").write(q1 + "\n")
    for source, want in (("main (unsigned)", "NO SIGNATURE"), ("v9.9.9 (signed)", "Source: v9.9.9 (signed)")):
        update.fetch = lambda source=source: (q2, "test", source)
        r = update.code_apply(types.SimpleNamespace(confirm=None, json=True))
        check(f"question-names-source-{source.split()[0]}", r.code == "CONFIRM_REQUIRED" and want in r.text
              and ("NO SIGNATURE" in r.text) == ("unsigned" in source), r.text[:200])

    # --- the image build and the session call --------------------------------------------------
    pb = open(os.path.join(ROOT, "board/osyr/post-build.sh")).read()
    check("post-build-installs-skel-into-home", "usr/share/osyr/skel" in pb and "/home/osyr/" in pb)
    sess = open(os.path.join(shipped, "usr/bin/osyr-session")).read()
    check("session-runs-sync", "osyr-skel-sync" in sess)
    check("sync-script-is-executable", os.access(os.path.join(shipped, "usr/lib/osyr/osyr-skel-sync"), os.X_OK))

    shutil.rmtree(TMP, ignore_errors=True)
    print(f"{len(names) - len(failed)}/{len(names)} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
