#!/usr/bin/env python3
"""OSYR — is the published image newer than the one running? (no network)

Usage: tests/image_cases.py     prints the cases that fail; exit code 1 if any.
A temporary git repository with two unrelated histories stands in for the OSYR
clone: the one before the history was started again (12 Nov 2026) and the one
after. image.is_newer() must offer the new image to a machine built from the old
history, with or without the old commit in its clone, and never go back.

The file-by-file update (file_cases): two temporary trees stand in for the root of
the published version and for the running system, a third directory for the free
slot, and a directory served as file:// for releases/. The list and the objects are
made by scripts/image-files.py and the manifest is signed with a test key, as
publish.sh does. What needs a real partition (mkfs, mounting) is left to the VM test.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import lzma
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="osyr-image-")
os.environ.update(OSYR_UPDATE_ROOT=TMP, OSYR_UPDATE_STATE=TMP, OSYR_UPDATE_SRC=os.path.join(TMP, "src"))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import image  # noqa: E402
image.TRIAL = os.path.join(TMP, "osyr-image-trial")  # never the machine's own
image.LOCK = os.path.join(TMP, "osyr-update.lock")
image.SLOT_LOCK = os.path.join(TMP, "osyr-update-slot.lock")
image.FAILING = os.path.join(TMP, "osyr-image-failing")
image.ACCOUNTS_PENDING = os.path.join(TMP, "run", "accounts-pending")

SRC = os.environ["OSYR_UPDATE_SRC"]
image.code.fetch = lambda: None


def git(*args, date=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    return subprocess.run(["git", "-C", SRC, *args], env=env, check=True, capture_output=True,
                          text=True).stdout.strip()


def commit(message, date):
    git("commit", "-q", "--allow-empty", "-m", message, date=date)
    return git("rev-parse", "HEAD")


def built(date):
    os.makedirs(os.path.join(TMP, "etc", "osyr"), exist_ok=True)
    with open(image.code.BUILD_INFO, "w") as f:
        f.write(f"COMMIT=x\nDIRTY=no\n{'DATE=' + date if date else ''}\n")


def script(name):
    """A script from scripts/ as a module (their names have a hyphen)."""
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), os.path.join(ROOT, "scripts", name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write(root, path, data=b"", mode=0o644, mtime=1700000000):
    p = os.path.join(root, path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    os.chmod(p, mode)
    os.utime(p, (mtime, mtime))
    return p


def tree(root, version):
    """The root of version 1 (the running one) or 2 (the published one)."""
    blob = bytes(range(256)) * 800  # the same in both: copied, never downloaded
    model = hashlib.sha256(b"model").digest() * 40000  # 1.28 MB: no object of its own
    os.makedirs(root)
    os.chmod(root, 0o755)  # (a root writable by its group is refused: check_root)
    write(root, "boot/bzImage", b"kernel %d" % version)
    write(root, "usr/bin/tool", b"#!/bin/sh\necho " + b"x" * version + b"\n", 0o755)
    write(root, "usr/bin/sudo", b"setuid", 0o4755)
    write(root, "usr/lib/libbig.so", blob, 0o755, 1700000123)
    write(root, "usr/bin/git", b"git", 0o755)
    os.link(f"{root}/usr/bin/git", f"{root}/usr/bin/git-shell")
    os.symlink("usr/lib", f"{root}/lib")
    os.symlink("lib" if version == 2 else "usr/lib", f"{root}/lib64")
    write(root, "etc/conf", b"value=%d\n" % version)  # same size, other content
    write(root, "etc/same", b"same\n", 0o600 if version == 2 else 0o644, 1700000000 + version)
    write(root, "etc/empty")
    write(root, "etc/twin", b"same\n")
    write(root, "usr/share/a b/ñ \n%41.txt", b"odd name\n")
    write(root, "usr/share/osyr/models/big.gguf", model)
    os.makedirs(f"{root}/var/empty")
    os.chmod(f"{root}/var/empty", 0o700)
    os.mkfifo(f"{root}/var/pipe", 0o640)
    if version == 1:
        write(root, "etc/old-only", b"gone in version 2\n")
        os.symlink("same", f"{root}/etc/was-link")  # a symlink is never followed for content
    else:
        write(root, "etc/new-only", b"new in version 2\n")
        write(root, "etc/was-link", b"same\n")
    for d, _, _ in os.walk(root):
        os.utime(d, (1700000500, 1700000500))


def snapshot(root):
    """{path: everything that must be the same in two equal trees}."""
    out, inodes = {}, {}
    for d, dirs, files in os.walk(root):
        for name in [""] + dirs + files:
            p = os.path.join(d, name).rstrip("/")
            st = os.lstat(p)
            row = [stat.S_IFMT(st.st_mode), st.st_uid, st.st_gid, int(st.st_mtime)]
            if stat.S_ISLNK(st.st_mode):
                row.append(os.readlink(p))
            else:
                row.append(stat.S_IMODE(st.st_mode))
            if stat.S_ISREG(st.st_mode):
                row += [open(p, "rb").read(), st.st_nlink,
                        inodes.setdefault(st.st_ino, os.path.relpath(p, root))]
            out[os.path.relpath(p, root)] = row
    return out


def file_cases(check):
    files = script("image-files")
    manifest_py = script("image-manifest")
    # The trees here are this user's: their "/" is this user's, not root's as in a real image
    me = (os.getuid(), os.getgid())
    files.ROOT_OWNER = image.ROOT_OWNER = me
    v1, v2, www = f"{TMP}/v1", f"{TMP}/v2", f"{TMP}/www"
    tree(v1, 1)
    tree(v2, 2)
    os.makedirs(www)
    image.WORK = f"{TMP}/work"
    image.OBJECTS_DIR = f"{TMP}/downloads"
    commit = "c" * 40
    # A root that is not the image's own (15 Dec 2026: tests/run.py built the list from an overlay whose
    # upper folder was the user's, so the new slot's "/" was uid 1001 mode 775; systemd-tmpfiles then made
    # nothing under /run and the login screen had no folder): the list is not made
    def build_refused(*args, **kw):
        try:
            files.build(*args, **kw)
        except SystemExit as e:
            return "root folder" in str(e)
        return False
    check("files-build-refuses-root-of-another-owner", build_refused(v2, f"{TMP}/www-bad", commit, jobs=1,
                                                                       owner=(0, 0)))
    os.chmod(v2, 0o775)
    check("files-build-refuses-root-writable-by-group", build_refused(v2, f"{TMP}/www-bad", commit, jobs=1))
    os.chmod(v2, 0o755)
    os.utime(v2, (1700000500, 1700000500))
    built = files.build(v2, www, commit, jobs=1)
    name = os.path.basename(built["list"])

    # The manifest, signed like publish.sh does (a test key in update-signers)
    key = f"{TMP}/key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", key], check=True)
    pub = open(key + ".pub").read().split()
    with open(image.code.SIGNERS, "w") as f:
        f.write(f'test@osyr namespaces="osyr-image" {pub[0]} {pub[1]}\n')
    with open(image.code.CONF, "w") as f:
        f.write(f"IMAGE_URL=file://{www}/osyr.img.xz\n")
    old_format = (f"VERSION=v9.9.9\nCOMMIT={commit}\nIMAGE=osyr.img.xz\nIMAGE_SHA256={'0' * 64}\n"
                  f"IMAGE_SIZE=4000000000\nROOT_OFFSET=1048576\nROOT_SIZE=7516192768\nROOT_SHA256={'0' * 64}\n"
                  f"UPDATE_IMAGE=osyr-update.img.xz\nUPDATE_SHA256={'0' * 64}\nUPDATE_SIZE=400000000\n"
                  f"UPDATE_ROOT_SHA256={'0' * 64}\nMODELS=\nEXPIRES=2099-01-01T00:00:00Z\n")

    def sign(text):
        m = f"{www}/osyr.img.xz.manifest"
        open(m, "w").write(text)
        if os.path.exists(m + ".sig"):
            os.unlink(m + ".sig")
        subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", key, "-n", "osyr-image", m], check=True,
                       capture_output=True)

    def refused(f, *args, word=""):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                f(*args)
        except image.ImageError as e:
            return word in str(e)
        return False

    def fill(*args):
        with contextlib.redirect_stdout(io.StringIO()):  # (its progress lines)
            return image.fill_tree(*args)

    # --- Where versions come from, how long a signed list is good, a withdrawn key ---------------
    sign(old_format)
    # Outside a test system the address is https and nothing else, and no file is read as one
    check("address-must-be-https", refused(image.latest, word="https://"))
    try:
        image.code.https_only("REPO", "http://example.org/osyr.git")
        check("repo-must-be-https", False, "no error")
    except RuntimeError as e:
        check("repo-must-be-https", "https://" in str(e), e)
    check("no-file-address-outside-tests", refused(image.get, f"file://{www}/osyr.img.xz.manifest", word="not an https"))
    with open(image.code.CONF, "w") as f:
        f.write(f"IMAGE_URL=file://{www}/osyr.img.xz\n")
    open(image.code.TESTING, "w").close()  # (from here on this is a test system, as in the VM)
    check("signed-list-accepted", image.latest()["VERSION"] == "v9.9.9")
    # A list past its signed date, or with none, is refused; a clock set back does not help
    sign(old_format.replace("EXPIRES=2099-01-01", "EXPIRES=2020-01-01"))
    check("expired-list-refused", refused(image.latest, word="ran out on 2020-01-01"))
    sign(old_format.replace("EXPIRES=2099-01-01T00:00:00Z\n", ""))
    check("list-with-no-date-refused", refused(image.latest, word="no date"))
    soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 86400))
    sign(old_format.replace("EXPIRES=2099-01-01T00:00:00Z", f"EXPIRES={soon}"))
    info = open(image.code.BUILD_INFO).read() if os.path.exists(image.code.BUILD_INFO) else None
    with open(image.code.BUILD_INFO, "w") as f:
        f.write("COMMIT=x\nDATE=" + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3 * 86400)) + "\n")
    check("clock-behind-the-installed-build", refused(image.latest, word="ran out"))
    if info is None:
        os.unlink(image.code.BUILD_INFO)
    else:
        open(image.code.BUILD_INFO, "w").write(info)
    check("list-good-until-tomorrow", image.latest()["VERSION"] == "v9.9.9")
    # A floor dated far after the clock (a false release taken, or the clock wrong): the message says
    # so, not "ran out", and the floor stays as it is
    with open(image.code.RELEASE, "w") as f:
        f.write(f"v8.0.0 {int(time.time()) + 400 * 86400}\n")
    check("future-floor-says-clock-or-reinstall", refused(image.latest, word="reinstall"))
    os.unlink(image.code.RELEASE)
    # A key in the list of withdrawn ones signs nothing any more
    sign(old_format)
    with open(image.code.REVOKED, "w") as f:
        f.write(f"# withdrawn\n{pub[0]} {pub[1]}\n")
    check("withdrawn-key-refused", refused(image.latest, word="not signed"))
    with open(image.code.REVOKED, "w") as f:
        f.write("# none\n")
    check("empty-withdrawn-list", image.latest()["VERSION"] == "v9.9.9")
    # The manifest the publisher writes carries the date
    check("publisher-writes-expires", "EXPIRES={time.strftime(" in open(manifest_py.__file__).read())

    # --- An image update: who signs and where versions come from are the new version's ------------
    a_root, b_root = f"{TMP}/slot-a", f"{TMP}/slot-b"
    shipped = {"update-signers": b"good-key\n", "update-revoked": b"# none\n",
               "update.conf": b"REPO=https://good\nCHANNEL=release\nAUTO_CHECK=yes\n", "llama.conf": b"CTX=auto\n"}
    for name_, data in shipped.items():
        write(a_root, f"etc/osyr/{name_}", data)
        write(b_root, f"etc/osyr/{name_}", data)
    write(a_root, "etc/osyr/update-signers", b"good-key\nplanted-key\n")
    write(a_root, "etc/osyr/update.conf", b"REPO=https://elsewhere\nCHANNEL=main\nAUTO_CHECK=no\n")
    write(a_root, "etc/osyr/llama.conf", b"CTX=8192\n")
    keep = {n: getattr(image.code, n) for n in ("overlay_files", "blob")}
    image.code.overlay_files = lambda base: {f"etc/osyr/{n}": None for n in shipped}
    image.code.blob = lambda base, path: shipped[os.path.basename(path)]
    try:
        os.unlink(image.code.TESTING)
        kept = image.merge_osyr_conf(a_root, b_root, "base")
        conf = open(f"{b_root}/etc/osyr/update.conf").read()
        check("signers-not-carried-over", open(f"{b_root}/etc/osyr/update-signers", "rb").read() == b"good-key\n"
              and "/etc/osyr/update-signers" in image.replaced and "/etc/osyr/update-signers" not in kept, kept)
        check("channel-and-address-not-carried-over", "REPO=https://good" in conf and "CHANNEL=release" in conf
              and "elsewhere" not in conf and "/etc/osyr/update.conf" in image.replaced, conf)
        check("own-choice-in-update-conf-stays", "AUTO_CHECK=no" in conf and "AUTO_CHECK=yes" not in conf, conf)
        check("other-settings-kept", open(f"{b_root}/etc/osyr/llama.conf", "rb").read() == b"CTX=8192\n"
              and kept == ["/etc/osyr/llama.conf"], kept)
        open(image.code.TESTING, "w").close()
        write(b_root, "etc/osyr/update-signers", b"good-key\n")
        kept = image.merge_osyr_conf(a_root, b_root, "base")
        check("test-system-keeps-its-signers", b"planted-key" in open(f"{b_root}/etc/osyr/update-signers", "rb").read())
    finally:
        for n, f in keep.items():
            setattr(image.code, n, f)
        open(image.code.TESTING, "w").close()

    sign(old_format)
    m = image.latest()
    check("files-old-manifest-whole-image", not image.has_files(m) and image.files_estimate(m, v1) is None)
    sign(old_format + manifest_py.files_fields(built["list"]))
    m = image.latest()
    check("files-manifest", image.has_files(m) and m["FILES"] == name and m["OBJECTS"] == "objects")
    # a machine with the code before this one reads the same manifest as it always did
    whole = image.plan(m, check_hash=False)
    check("files-manifest-old-readers", whole["KIND"] == "full" and whole["URL"].endswith("/osyr.img.xz")
          and whole["IMAGE_SIZE"] == "4000000000")
    with open(image.code.CONF, "a") as f:
        f.write("FILE_UPDATE=no\n")
    check("files-turned-off", not image.has_files(m))
    with open(image.code.CONF, "w") as f:
        f.write(f"IMAGE_URL=file://{www}/osyr.img.xz\n")

    entries = image.fetch_list(m)
    by = {e.path: e for e in entries}
    check("files-list", len(entries) == len(snapshot(v2)) and by["."].kind == "d"
          and by["usr/bin/git-shell"].kind == "h" and by["usr/bin/git-shell"].link == "usr/bin/git"
          and by["lib64"].link == "lib" and by["var/pipe"].kind == "p" and by["usr/bin/sudo"].mode == 0o4755
          and "usr/share/a b/ñ \n%41.txt" in by, str(sorted(by)))
    check("files-model-has-no-object", by["usr/share/osyr/models/big.gguf"].csize is None
          and by["usr/lib/libbig.so"].csize and by["etc/empty"].csize is None
          and not os.path.exists(f"{www}/objects/{image.object_name(by['etc/empty'].sha)}"))
    check("files-same-content-one-object", by["etc/same"].sha == by["etc/twin"].sha
          and built["objects"] == len({e.sha for e in entries if e.kind == "f" and e.csize}))

    # The list is only taken if it is the one the manifest signs
    good = open(built["list"], "rb").read()
    other = lzma.compress(lzma.decompress(good).replace(b"\t755\t", b"\t777\t"))
    open(built["list"], "wb").write(other)
    check("files-list-tampered", refused(image.fetch_list, m, word="signed manifest"))
    open(built["list"], "wb").write(good[:-1])
    check("files-list-cut", refused(image.fetch_list, m, word="signed manifest"))
    open(built["list"], "wb").write(good)
    check("files-list-name", refused(image.fetch_list, dict(m, FILES="../" + name), word="bad file names")
          and refused(image.fetch_list, dict(m, OBJECTS="../objects"), word="bad file names"))

    # ...and a list that says strange things is refused even if signed
    text = lzma.decompress(good).decode()
    row = "f\t644\t0\t0\t1\t1\t" + "a" * 64 + "\t9\t\t\t"
    for case, bad in (("header", text.replace("osyr-files 1", "osyr-files 2")),
                      ("dotdot", text + row + "etc/../../x\n"),
                      ("absolute", text + row + "/etc/x\n"),
                      ("no-parent", text + row + "nowhere/x\n"),
                      ("under-a-symlink", text + row + "lib/x\n"),
                      ("twice", text + row + "etc/conf\n"),
                      ("hard-link-to-nothing", text + "h\t644\t0\t0\t1\t\t\t\tetc/none\t\tetc/x\n"),
                      ("short-hash", text + row.replace("a" * 64, "a" * 63) + "etc/x\n"),
                      ("mode", text + row.replace("\t644\t", "\t17777\t") + "etc/x\n"),
                      ("root-of-another-owner", re.sub(r"(?m)^d\t755\t\d+\t\d+\t(.*\t\.)$",
                                                       rf"d\t755\t{me[0] + 1}\t{me[1]}\t\1", text)),
                      ("root-writable-by-group", re.sub(r"(?m)^d\t755\t(.*\t\.)$", r"d\t775\t\1", text)),
                      ("empty", "# osyr-files 1\n")):
        check(f"files-list-refuses-{case}", refused(image.parse_list, bad), case)
    check("files-list-accepts-a-good-row", len(image.parse_list(text + row + "etc/x\n")) == len(entries) + 1)

    # check: about how much, comparing sizes only (conf has the same size: not counted)
    want = {p for p in ("boot/bzImage", "usr/bin/tool", "etc/conf", "etc/new-only", "etc/was-link")}
    sizes = sum(by[p].csize for p in want - {"etc/conf", "boot/bzImage"})
    check("files-estimate", image.files_estimate(m, v1) == sizes + len(good), str(image.files_estimate(m, v1)))

    # The update: v1 is the running system, slot the free one
    slot = f"{TMP}/slot"
    os.makedirs(f"{slot}/lost+found")  # what mkfs leaves
    write(slot, "junk", b"left by something else")
    got = fill(m, entries, v1, slot, image.files_limit(m))
    check("files-downloads-only-what-changed", got["fetched"] == len(want)
          and got["bytes"] == sum(by[p].csize for p in want) == got["downloaded"]
          and got["copied"] == sum(1 for e in entries if e.kind == "f" and e.size) - len(want), str(got))
    try:
        image.verify_tree(entries, slot)
        check("files-verified", True)
    except image.ImageError as e:
        check("files-verified", False, str(e))
    a, b = snapshot(v2), snapshot(slot)
    check("files-result-is-the-published-root", a == b,
          str([p for p in set(a) | set(b) if a.get(p) != b.get(p)]))
    check("files-objects-kept-until-verified", len(os.listdir(image.OBJECTS_DIR)) == len(want))

    # A second time: the objects are already in /home
    shutil.rmtree(slot)
    os.makedirs(slot)
    got = fill(m, entries, v1, slot, image.files_limit(m))
    check("files-resumes", got["downloaded"] == 0 and got["fetched"] == len(want) and snapshot(slot) == a, str(got))

    # Nothing but the signed list passes the last check
    def spoil(case, word, change, undo):
        change()
        check(f"files-verify-refuses-{case}", refused(image.verify_tree, entries, slot, word=word), case)
        undo()
        check(f"files-verify-ok-after-{case}", not refused(image.verify_tree, entries, slot), case)

    def rewrite(path, data):
        st = os.lstat(f"{slot}/{path}")
        with open(f"{slot}/{path}", "wb") as f:
            f.write(data)
        os.utime(f"{slot}/{path}", (st.st_mtime, st.st_mtime))

    def touch_dir(path):
        os.utime(f"{slot}/{path}", (by[path].mtime, by[path].mtime))

    spoil("an-extra-file", "not in the list", lambda: write(slot, "etc/extra", b"x"),
          lambda: (os.unlink(f"{slot}/etc/extra"), touch_dir("etc")))
    spoil("an-extra-directory", "not in the list", lambda: os.mkdir(f"{slot}/var/empty/x"),
          lambda: (os.rmdir(f"{slot}/var/empty/x"), touch_dir("var/empty")))
    spoil("other-content", "content", lambda: rewrite("etc/conf", b"value=7\n"),
          lambda: rewrite("etc/conf", b"value=2\n"))
    spoil("other-mode", "mode", lambda: os.chmod(f"{slot}/usr/bin/sudo", 0o755),
          lambda: os.chmod(f"{slot}/usr/bin/sudo", 0o4755))
    spoil("other-directory-mode", "mode", lambda: os.chmod(f"{slot}/var/empty", 0o777),
          lambda: os.chmod(f"{slot}/var/empty", 0o700))
    spoil("other-time", "time", lambda: os.utime(f"{slot}/usr/lib/libbig.so", (5, 5)),
          lambda: os.utime(f"{slot}/usr/lib/libbig.so", (1700000123, 1700000123)))

    def relink(target):
        os.unlink(f"{slot}/lib64")
        os.symlink(target, f"{slot}/lib64")
        os.utime(f"{slot}/lib64", (by["lib64"].mtime,) * 2, follow_symlinks=False)
        touch_dir(".")
    spoil("other-symlink", "symlink target", lambda: relink("/tmp"), lambda: relink("lib"))

    def unlink_hard(copy):
        os.unlink(f"{slot}/usr/bin/git-shell")
        if copy:
            shutil.copy2(f"{slot}/usr/bin/git", f"{slot}/usr/bin/git-shell")
        else:
            os.link(f"{slot}/usr/bin/git", f"{slot}/usr/bin/git-shell")
        touch_dir("usr/bin")
    spoil("a-copy-for-a-hard-link", "", lambda: unlink_hard(True), lambda: unlink_hard(False))

    def remove_and_back(path):
        saved = open(f"{slot}/{path}", "rb").read()
        os.unlink(f"{slot}/{path}")
        return lambda: (write(slot, path, saved, by[path].mode, by[path].mtime),
                        touch_dir(os.path.dirname(path)))
    back = []
    spoil("a-missing-file", "missing", lambda: back.append(remove_and_back("etc/twin")), lambda: back[0]())

    def fifo_to_file(to_file):
        os.unlink(f"{slot}/var/pipe")
        if to_file:
            write(slot, "var/pipe", b"", 0o640, by["var/pipe"].mtime)
        else:
            os.mkfifo(f"{slot}/var/pipe", 0o640)
            os.chmod(f"{slot}/var/pipe", 0o640)
            os.utime(f"{slot}/var/pipe", (by["var/pipe"].mtime,) * 2)
        touch_dir("var")
    spoil("other-type", "type", lambda: fifo_to_file(True), lambda: fifo_to_file(False))

    # Extended attributes (capabilities are one), where the temporary directory has them
    try:
        os.setxattr(f"{v2}/usr/bin/tool", "user.osyr.test", b"\x00\x01cap")
        has_xattr = True
    except OSError:
        has_xattr = False
    if has_xattr:
        os.utime(f"{v2}/usr/bin/tool", (1700000000, 1700000000))
        out = f"{TMP}/www-x"
        r = files.build(v2, out, "d" * 40, have=f"{www}/objects", jobs=1)
        ex = image.parse_list(lzma.decompress(open(r["list"], "rb").read()).decode())
        check("files-xattr-listed", dict((e.path, e) for e in ex)["usr/bin/tool"].xattrs
              == (("user.osyr.test", b"\x00\x01cap"),) and r["new_objects"] == 0)
        check("files-verify-refuses-missing-xattr", refused(image.verify_tree, ex, slot,
                                                            word="extended attributes"))
        shutil.rmtree(slot)
        os.makedirs(slot)
        fill(m, ex, v1, slot)
        check("files-xattr-set", os.getxattr(f"{slot}/usr/bin/tool", "user.osyr.test") == b"\x00\x01cap"
              and not refused(image.verify_tree, ex, slot))
        os.setxattr(f"{slot}/etc/conf", "user.extra", b"1")
        check("files-verify-refuses-extra-xattr", refused(image.verify_tree, ex, slot,
                                                          word="extended attributes"))
        os.removexattr(f"{v2}/usr/bin/tool", "user.osyr.test")
        os.utime(f"{v2}/usr/bin/tool", (1700000000, 1700000000))

    def fresh():
        shutil.rmtree(slot, ignore_errors=True)
        os.makedirs(slot)
        shutil.rmtree(image.OBJECTS_DIR, ignore_errors=True)

    # Objects: what is unpacked must be the file in the list
    obj = f"{www}/objects/{image.object_name(by['etc/conf'].sha)}"
    saved = open(obj, "rb").read()
    open(obj, "wb").write(lzma.compress(b"value=7\n"))  # other content: xz gives another size or not
    fresh()
    check("files-object-other-content", refused(image.fill_tree, m, entries, v1, slot))
    open(obj, "wb").write(saved[:-9] + bytes([saved[-9] ^ 1]) + saved[-8:])  # same size, damaged
    fresh()
    check("files-object-damaged", refused(image.fill_tree, m, entries, v1, slot, word="signed list"))
    os.unlink(obj)
    fresh()
    check("files-object-not-published", refused(image.fill_tree, m, entries, v1, slot, word="not published"))
    open(obj, "wb").write(saved)
    # an object that unpacks to more than its file is cut at the listed size and refused
    bomb = f"{TMP}/bomb.xz"
    open(bomb, "wb").write(lzma.compress(b"value=2\n" + b"\0" * 50_000_000))
    check("files-object-longer-than-listed", refused(image.unpack_object, bomb, f"{TMP}/bomb.out", by["etc/conf"],
                                                     word="signed list")
          and not os.path.exists(f"{TMP}/bomb.out"))

    # When it is not worth it, or not possible: ImageError, and apply takes the whole image
    fresh()
    check("files-too-much-to-download", refused(image.fill_tree, m, entries, v1, slot, 10, word="files changed"))
    fresh()
    image.MAX_OBJECTS, keep = 2, image.MAX_OBJECTS
    check("files-too-many-changed", refused(image.fill_tree, m, entries, v1, slot, word="files changed"))
    image.MAX_OBJECTS = keep
    with open(f"{v1}/usr/share/osyr/models/big.gguf", "r+b") as f:
        f.write(b"another model")
    fresh()
    check("files-other-model-on-this-computer", refused(image.fill_tree, m, entries, v1, slot,
                                                        word="not published on its own"))
    check("files-estimate-same-size-model", image.files_estimate(m, v1) is not None)
    os.truncate(f"{v1}/usr/share/osyr/models/big.gguf", 5)
    check("files-estimate-other-model", image.files_estimate(m, v1) is None)

    # Publishing: releases/ keeps the new version and the previous one
    rel = f"{TMP}/releases"
    os.makedirs(rel)
    stages = {}
    for n, c in ((1, "1" * 40), (2, "2" * 40), (3, "3" * 40)):
        src, out = f"{TMP}/pub{n}", f"{TMP}/out{n}"
        os.makedirs(src)
        os.chmod(src, 0o755)
        write(src, "etc/common", b"in every version\n")
        write(src, f"etc/only-{n}", b"only in version %d\n" % n)
        if n < 3:
            write(src, "etc/first-two", b"in versions 1 and 2\n")
        r = files.build(src, out, c, have=f"{rel}/objects", jobs=1)
        stages[n] = (r, files.publish(out, rel, c))
        os.utime(f"{rel}/{files.list_name(c)}", (1700000000 + n, 1700000000 + n))
        # (the manifest is published after the files, as publish.sh does)
        open(f"{rel}/osyr.img.xz.manifest", "w").write(f"FILES={files.list_name(c)}\n")

    def published(n):
        return all(os.path.exists(f"{rel}/objects/{files.object_path(d)}")
                   for d in files.listed_objects(f"{rel}/{files.list_name(str(n) * 40)}"))
    check("publish-only-new-objects", stages[1][0]["new_objects"] == 3 and stages[2][0]["new_objects"] == 1
          and stages[2][1]["copied"] == 1, str(stages[2]))
    check("publish-keeps-two-versions", sorted(f for f in os.listdir(rel) if f.endswith(".files.xz"))
          == [files.list_name("2" * 40), files.list_name("3" * 40)] and published(2) and published(3))
    only1 = hashlib.sha256(b"only in version 1\n").hexdigest()
    check("publish-prunes-older-objects", not os.path.exists(f"{rel}/objects/{files.object_path(only1)}")
          and stages[3][1]["removed"] == 1 and stages[2][1]["removed"] == 0, str(stages[3][1]))
    r = files.publish(f"{TMP}/out3", rel, "3" * 40)  # again: nothing changes
    check("publish-again-changes-nothing", r["copied"] == 0 and r["removed"] == 0 and published(2) and published(3))


GETTY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr", "osyr-getty")


def getty(root, *args, flag=True):
    """osyr-getty with its files in root and a pretend agetty that prints what it was given."""
    fake = os.path.join(root, "agetty")
    if not os.path.exists(fake):
        write(root, "agetty", b'#!/bin/sh\necho "AGETTY $*"\n', 0o755)
    env = dict(os.environ, OSYR_INSTALL_INFO=f"{root}/etc/osyr/install.conf", OSYR_FSTAB=f"{root}/etc/fstab",
               OSYR_LOGIN_FLAG=f"{root}/run/osyr/autologin-done" if flag else f"{root}/etc/fstab/x/y", OSYR_AGETTY=fake)
    return subprocess.run(["sh", GETTY, *args], env=env, capture_output=True, text=True).stdout.strip()


def login_cases(check):
    """Who is logged in without a password on tty1 (osyr-getty), and what an image update carries."""
    def system(name, info, fstab="UUID=x / ext4 defaults 0 1\n"):
        r = f"{TMP}/login-{name}"
        write(r, "etc/fstab", fstab.encode())
        if info is not None:
            write(r, "etc/osyr/install.conf", info.encode())
        return r
    home = "UUID=h /home ext4 defaults 0 2\n"
    # (v0.60, docs/MULTIUSER-PLAN.md 2.2: the stick logs osyr in at every start; an installed machine never logs
    # anybody in by itself, encrypted or not. The screen, the text fallbacks and the list: tests/login_cases.py)
    usb = system("usb", None)
    check("login-usb-automatic", getty(usb, "--decide") == "autologin osyr")
    plain = system("plain", "ENCRYPTED=no\nSLOT=a\n", home)
    check("login-plain-asks-password", getty(plain, "--decide") == "password")
    enc = system("enc", "ENCRYPTED=yes\nSLOT=a\n", home)
    check("login-encrypted-asks-password", getty(enc, "--decide") == "password"
          and getty(enc, "--decide") == "password")
    # Whatever is unclear ends in the password, never in nothing
    odd = system("odd", "ENCRYPTED=maybe\n", home)
    check("login-unclear-record-asks", getty(odd, "--decide") == "password")
    empty = system("empty", "", home)
    check("login-empty-record-asks", getty(empty, "--decide") == "password")
    nofile = system("nofile", None, home)  # installed (/home in fstab) but the record is lost
    check("login-record-lost-asks", getty(nofile, "--decide") == "password")
    named = system("named", "ENCRYPTED=yes\nLOGIN_USER=ana\n", home)
    check("login-older-record-no-autologin", getty(named, "--decide") == "password")
    # The shipped files: the drop-in runs the script, which is executable
    drop = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "etc", "systemd", "system",
                             "getty@tty1.service.d", "autologin.conf")).read()
    check("login-dropin-runs-script", "ExecStart=-/usr/lib/osyr/osyr-getty %I $TERM" in drop
          and "--autologin" not in drop and os.access(GETTY, os.X_OK))
    # osyr update image carries the record to the new system: the choice survives
    for name, mode in (("plain", "password"), ("enc", "password")):
        src, dst = f"{TMP}/mig-{name}-src", f"{TMP}/mig-{name}-dst"
        info = open(f"{TMP}/login-{name}/etc/osyr/install.conf").read()
        write(src, "etc/osyr/install.conf", info.encode())
        write(src, "etc/fstab", home.encode())
        write(dst, "etc/fstab", b"UUID=n / ext4 defaults 0 1\n")
        os.makedirs(f"{src}/etc", exist_ok=True)
        with contextlib.redirect_stdout(io.StringIO()):
            image.migrate(src, dst, "b", None)
        got = open(f"{dst}/etc/osyr/install.conf").read()
        check(f"login-migrate-keeps-{name}", "ENCRYPTED=" + ("no" if name == "plain" else "yes") in got
              and "SLOT=b" in got and getty(dst, "--decide") == mode, got)
    # the new system's own script (which an update code delivers) reads the same record
    check("login-record-in-copy-list", "etc/osyr/install.conf" in image.COPY_FILES)


def merge_cut_cases(check):
    """Power cut in the middle of merge_accounts or drop_account: the account files are written one after another,
    and the merge (or the removal) is repeated at the next start. The repeat must end where an uninterrupted run
    ends, from any state the cut can leave: a person added by the cut run in dst's passwd but without a shadow line
    or an own group (as the order passwd, group, shadow, gshadow could leave) gets them, and keeps the source's
    memberships (they were never dst's to change); both when only the source is newer and when both are stale."""
    from osyr import multiuser as mu
    base = f"{TMP}/cut"
    files = ("passwd", "group", "shadow", "gshadow", "subuid", "subgid")
    ENV = "root:x:0:0:root:/root:/bin/sh\nnobody:x:65534:65534::/:/bin/false\n"

    def system(name, people, wheel, shadow):
        r = f"{base}/{name}"
        shutil.rmtree(r, ignore_errors=True)
        write(r, "etc/passwd", (ENV + "".join(f"{n}:x:{u}:{u}::/home/{n}:/bin/bash\n" for n, u in people)).encode())
        write(r, "etc/group", (f"root:x:0:\nwheel:x:10:{wheel}\n{mu.GROUP}:x:{mu.GID}:" + ",".join(n for n, _ in people)
                               + "\n" + "".join(f"{n}:x:{u}:\n" for n, u in people)).encode())
        write(r, "etc/shadow", ("root:!:1::::::\n" + "".join(f"{n}:{shadow[n]}::::::\n" for n, _ in people)).encode(),
              0o600)
        write(r, "etc/gshadow", ("root:::\n" + "".join(f"{n}:!::\n" for n, _ in people)).encode(), 0o600)
        subs = "".join(f"{n}:{100000 + 65536 * i}:65536\n" for i, (n, _) in enumerate(people))
        write(r, "etc/subuid", subs.encode())
        write(r, "etc/subgid", subs.encode())
        return r

    def state(r):
        return {f: sorted(open(f"{r}/etc/{f}").read().splitlines()) for f in files} \
            | {"shadow-mode": os.stat(f"{r}/etc/shadow").st_mode & 0o777}

    def copy(r, name):
        to = f"{base}/{name}"
        shutil.rmtree(to, ignore_errors=True)
        shutil.copytree(r, to)
        return to

    # The source (running) added cat, an administrator, and changed ben's password; the destination has ana and ben,
    # ben's password changed there later (it wins when both are stale), ana its only administrator
    src = system("src", [("ana", 1000), ("ben", 1001), ("cat", 1002)], "ben,cat",
                 {"ana": "$6$anaS:20000", "ben": "$6$benS:20100", "cat": "$6$catS:20200"})
    dst = system("dst", [("ana", 1000), ("ben", 1001)], "ana",
                 {"ana": "$6$anaD:19000", "ben": "$6$benD:20300"})
    plog = os.path.join(base, "cut-update.log")
    keep_log, image.code.UPDATE_LOG = image.code.UPDATE_LOG, plog
    real = image._write_table
    try:
        for both in (False, True):
            kind = "both-stale" if both else "normal"
            ref = copy(dst, f"ref-{kind}")
            image.merge_accounts(src, ref, both_stale=both)
            want = state(ref)
            # the states the former order (passwd, group, shadow, gshadow; then subuid, subgid) leaves
            for cut, done in (("passwd", ("passwd",)), ("group", ("passwd", "group")),
                              ("shadow", ("passwd", "group", "shadow"))):
                half = copy(dst, f"half-{kind}-{cut}")
                for f in done:
                    shutil.copy2(f"{ref}/etc/{f}", f"{half}/etc/{f}")
                image.merge_accounts(src, half, both_stale=both)
                got = state(half)
                check(f"merge-cut-after-{cut}-{kind}-converges", got == want,
                      {f: (got[f], want[f]) for f in want if got[f] != want[f]})
            # a cut at every write of today's order, then the merge again
            calls = []

            def counting(*a, **k):
                calls.append(a[0])
                return real(*a, **k)
            image._write_table = counting
            image.merge_accounts(src, copy(dst, "count"), both_stale=both)
            image._write_table = real
            for k in range(len(calls)):
                half = copy(dst, f"inj-{kind}-{k}")
                n = [0]

                def cutting(*a, **kw):
                    if n[0] == k:
                        raise OSError("power cut")
                    n[0] += 1
                    return real(*a, **kw)
                image._write_table = cutting
                try:
                    image.merge_accounts(src, half, both_stale=both)
                except OSError:
                    pass
                image._write_table = real
                image.merge_accounts(src, half, both_stale=both)
                got = state(half)
                check(f"merge-cut-at-write-{k}-{kind}-converges", got == want,
                      (os.path.basename(calls[k]), {f: (got[f], want[f]) for f in want if got[f] != want[f]}))
        # drop_account cut at every write, then repeated (as the pending removal is): it ends removed, not half
        ref = copy(src, "drop-ref")
        image.drop_account(ref, "cat", 1002)
        want = state(ref)
        calls = []

        def counting2(*a, **k):
            calls.append(a[0])
            return real(*a, **k)
        image._write_table = counting2
        image.drop_account(copy(src, "drop-count"), "cat", 1002)
        image._write_table = real
        for k in range(len(calls)):
            half = copy(src, f"drop-inj-{k}")
            n = [0]

            def cutting2(*a, **kw):
                if n[0] == k:
                    raise OSError("power cut")
                n[0] += 1
                return real(*a, **kw)
            image._write_table = cutting2
            try:
                image.drop_account(half, "cat", 1002)
            except OSError:
                pass
            image._write_table = real
            image.drop_account(half, "cat", 1002)
            got = state(half)
            check(f"drop-cut-at-write-{k}-converges", got == want,
                  (os.path.basename(calls[k]), {f: (got[f], want[f]) for f in want if got[f] != want[f]}))
    finally:
        image._write_table = real
        image.code.UPDATE_LOG = keep_log
    # the account files are flushed to the disk before they take the old one's place, and nothing is left behind
    t = f"{base}/w"
    write(t, "etc/shadow", b"root:!:1::::::\n", 0o600)
    synced = []
    real_fsync = os.fsync
    os.fsync = lambda fd: synced.append(fd) or real_fsync(fd)
    try:
        image._write_table(f"{t}/etc/shadow", {"root": "root:!:2::::::"}, 0o600)
    finally:
        os.fsync = real_fsync
    check("write-table-durable", len(synced) >= 2 and open(f"{t}/etc/shadow").read() == "root:!:2::::::\n"
          and os.stat(f"{t}/etc/shadow").st_mode & 0o777 == 0o600 and os.listdir(f"{t}/etc") == ["shadow"],
          (synced, os.listdir(f"{t}/etc")))


def people_cases(check, types):
    """Several people (docs/MULTIUSER-PLAN.md 2.3.5): both slots keep every account, whichever way an update, a keep or
    a rollback goes; a system that cannot open the encrypted homes is never the way to go."""
    from osyr import multiuser as mu
    base = f"{TMP}/people"
    ENV = "root:x:0:0:root:/root:/bin/sh\nnobody:x:65534:65534::/:/bin/false\n"

    def person(n, uid, shell="/bin/bash"):
        return f"{n}:x:{uid}:{uid}::/home/{n}:{shell}\n"

    def system(name, people, shadow=None, members=None, subs=None, groups_extra=""):
        r = f"{base}/{name}"
        shutil.rmtree(r, ignore_errors=True)
        pw = ENV + "".join(person(n, u) for n, u in people)
        gr = "root:x:0:\nwheel:x:10:" + ",".join(n for n, _ in people[:1]) + "\n" \
            f"{mu.GROUP}:x:{mu.GID}:" + ",".join(members if members is not None else [n for n, _ in people]) + "\n" \
            + "".join(f"{n}:x:{u}:\n" for n, u in people) + groups_extra
        sh = "root:!:1::::::\n" + "".join(f"{n}:{(shadow or {}).get(n, '$6$x')}:1::::::\n" for n, _ in people)
        write(r, "etc/passwd", pw.encode())
        write(r, "etc/group", gr.encode())
        write(r, "etc/shadow", sh.encode(), 0o600)
        write(r, "etc/gshadow", b"root:::\n", 0o600)
        text = "".join(f"{n}:{100000 + 65536 * i}:65536\n" for i, (n, _) in enumerate(people)) if subs is None else subs
        write(r, "etc/subuid", text.encode())
        write(r, "etc/subgid", text.encode())
        return r

    def lines(r, f):
        return open(f"{r}/etc/{f}").read().splitlines()

    def names(r):
        return [n for n, _ in mu.people(f"{r}/etc/passwd", f"{r}/etc/group")]

    def hash_of(r, who):
        return next(l.split(":")[1] for l in lines(r, "shadow") if l.startswith(who + ":"))

    # slot A (running) has ana and ben; slot B (the other) only ana: merge into B keeps both, with A's passwords and ranges
    a = system("a", [("ana", 1000), ("ben", 1001)], shadow={"ana": "$6$newA", "ben": "$6$benA"})
    b = system("b", [("ana", 1000)], shadow={"ana": "$6$oldB"})
    clash = image.merge_accounts(a, b)
    check("people-merge-adds-person", names(b) == ["ana", "ben"] and clash == [], (names(b), clash))
    check("people-merge-password-from-source", hash_of(b, "ana") == "$6$newA" and hash_of(b, "ben") == "$6$benA")
    check("people-merge-group-members", f"{mu.GROUP}:x:{mu.GID}:ana,ben" in lines(b, "group"), lines(b, "group"))
    check("people-merge-own-group", any(l.startswith("ben:x:1001:") for l in lines(b, "group")), lines(b, "group"))
    check("people-merge-subids", "ben:165536:65536" in lines(b, "subuid") and "ben:165536:65536" in lines(b, "subgid")
          and "ana:100000:65536" in lines(b, "subuid"), (lines(b, "subuid"), lines(b, "subgid")))
    check("people-merge-shadow-mode", os.stat(f"{b}/etc/shadow").st_mode & 0o777 == 0o600)
    # the other way, as a rollback does it: B is now running; ben's password changed and cat was added there
    write(b, "etc/passwd", (open(f"{b}/etc/passwd").read() + person("cat", 1002)).encode())
    write(b, "etc/group", (open(f"{b}/etc/group").read().replace(f"{mu.GID}:ana,ben", f"{mu.GID}:ana,ben,cat")
                           + "cat:x:1002:\n").encode())
    write(b, "etc/shadow", open(f"{b}/etc/shadow").read().replace("$6$benA", "$6$benB").encode() + b"cat:$6$cat:1::::::\n", 0o600)
    write(b, "etc/subuid", (open(f"{b}/etc/subuid").read() + "cat:231072:65536\n").encode())
    write(b, "etc/subgid", (open(f"{b}/etc/subgid").read() + "cat:231072:65536\n").encode())
    image.merge_accounts(b, a)
    check("people-back-adds-person", names(a) == ["ana", "ben", "cat"], names(a))
    check("people-back-password-changed", hash_of(a, "ben") == "$6$benB" and hash_of(a, "cat") == "$6$cat", lines(a, "shadow"))
    check("people-back-subids", "cat:231072:65536" in lines(a, "subuid") and "cat:231072:65536" in lines(a, "subgid"))
    check("people-back-system-users-stay", any(l.startswith("nobody:") for l in lines(a, "passwd")))
    # a range that overlaps another person's in the target is not carried, and the clash is told
    c = system("c", [("ana", 1000)], subs="ana:100000:65536\n")
    d = system("d", [("ana", 1000), ("dan", 1003)], subs="ana:100000:65536\ndan:100000:65536\n")
    clash = image.merge_accounts(d, c)
    check("people-subid-clash-told", clash == ["dan"] and "dan:100000:65536" not in lines(c, "subuid"), (clash, lines(c, "subuid")))
    # a person with two ranges (usermod --add-subuids) keeps both, another name's second range in the target stays,
    # and a repeat changes nothing (found in QEMU, 16 Dec 2026: one line per name was kept)
    e = system("e", [("ana", 1000), ("eve", 1004)], subs="ana:100000:65536\neve:165536:65536\neve:800000:65536\n")
    g = system("g", [("ana", 1000)], subs="ana:100000:65536\nbox:400000:65536\nbox:500000:65536\n")
    clash = image.merge_accounts(e, g)
    two = [l for l in lines(g, "subuid") if l.startswith("eve:")]
    check("people-subid-two-ranges-kept", clash == [] and two == ["eve:165536:65536", "eve:800000:65536"]
          and two == [l for l in lines(g, "subgid") if l.startswith("eve:")]
          and [l for l in lines(g, "subuid") if l.startswith("box:")] == ["box:400000:65536", "box:500000:65536"]
          and lines(g, "subuid").count("ana:100000:65536") == 1, (clash, lines(g, "subuid")))
    before = lines(g, "subuid")
    image.merge_accounts(e, g)
    check("people-subid-two-ranges-repeat", sorted(lines(g, "subuid")) == sorted(before), lines(g, "subuid"))
    # one of two ranges overlaps somebody else's: that one is told and left, the other is carried
    h = system("h", [("ana", 1000)], subs="ana:100000:65536\nbox:800000:65536\n")
    clash = image.merge_accounts(e, h)
    check("people-subid-one-of-two-clashes", clash == ["eve"] and [l for l in lines(h, "subuid") if l.startswith("eve:")]
          == ["eve:165536:65536"] and "box:800000:65536" in lines(h, "subuid"), (clash, lines(h, "subuid")))
    # an old slot without the people group: the person still arrives, with their own group
    old = system("old", [("ana", 1000)])
    write(old, "etc/group", b"root:x:0:\nana:x:1000:\n")
    image.merge_accounts(a, old)
    check("people-merge-old-slot-without-group", "ben" in [l.split(":")[0] for l in lines(old, "passwd")]
          and any(l.startswith("ben:x:1001:") for l in lines(old, "group")), lines(old, "group"))
    # A machine installed before v0.60 (one person, osyr, no people group) updated to a v0.60 image: osyr stays, with
    # the machine's password, and ends up in osyr-people (the image's group lists it), or every login is refused
    pre = system("pre060", [("osyr", 1000)], shadow={"osyr": "$6$mine"})
    write(pre, "etc/group", b"root:x:0:\nwheel:x:10:osyr\nosyr:x:1000:\n")
    img = system("img060", [("osyr", 1000)], shadow={"osyr": "$6$factory"})
    image.merge_accounts(pre, img)
    check("people-pre060-osyr-in-people", names(img) == ["osyr"] and hash_of(img, "osyr") == "$6$mine"
          and f"{mu.GROUP}:x:{mu.GID}:osyr" in lines(img, "group") and "wheel:x:10:osyr" in lines(img, "group"),
          (names(img), lines(img, "group")))
    # A v0.60 installed machine: the installer took the stick's osyr out and ana got uid 1000. The new image's osyr
    # (factory password, an administrator, uid 1000 too) must not come back with the update
    inst = system("inst", [("ana", 1000)], shadow={"ana": "$6$ana"}, subs="ana:100000:65536\n")
    img = system("img060b", [(mu.STICK_USER, 1000)], shadow={mu.STICK_USER: "$6$factory"},
                 subs=f"{mu.STICK_USER}:100000:65536\n")
    clash = image.merge_accounts(inst, img)
    users = [l.split(":")[0] for l in lines(img, "passwd")]
    check("people-stick-user-not-back", mu.STICK_USER not in users and "ana" in users
          and not any(l.startswith(mu.STICK_USER + ":") for l in lines(img, "shadow") + lines(img, "subuid"))
          and not any(l.startswith(f"{mu.STICK_USER}:x:1000:") for l in lines(img, "group"))
          and "wheel:x:10:ana" in lines(img, "group") and f"{mu.GROUP}:x:{mu.GID}:ana" in lines(img, "group"),
          (users, lines(img, "group"), lines(img, "subuid")))
    check("people-stick-user-uid-free", [l.split(":")[2] for l in lines(img, "passwd")].count("1000") == 1
          and clash == [] and "ana:100000:65536" in lines(img, "subuid"), (lines(img, "passwd"), clash))
    # wheel and osyr-people: the source's membership is the truth for the people it has. A person made no longer an
    # administrator on A stays so in B after a merge (a rollback, an update), and the other way; a promotion carries
    # too; a system account in wheel and a person the source lacks keep the destination's membership
    sa = system("adm-a", [("ana", 1000), ("ben", 1001)])
    sb = system("adm-b", [("ana", 1000), ("ben", 1001), ("zoe", 1002)])
    write(sb, "etc/group", open(f"{sb}/etc/group").read().replace("wheel:x:10:ana", "wheel:x:10:ana,ben,svc,zoe")
          .encode())
    image.merge_accounts(sa, sb)
    wheel = next(l for l in lines(sb, "group") if l.startswith("wheel:"))
    check("people-demote-carries-a-to-b", wheel == "wheel:x:10:ana,svc,zoe", wheel)
    # now B runs (a rollback): ana made no longer an administrator there, ben one again; merged back into A
    write(sb, "etc/group", open(f"{sb}/etc/group").read().replace("wheel:x:10:ana,svc,zoe", "wheel:x:10:ben,svc,zoe")
          .encode())
    write(sa, "etc/group", open(f"{sa}/etc/group").read().replace("wheel:x:10:ana", "wheel:x:10:ana,svc").encode())
    image.merge_accounts(sb, sa)
    wheel = next(l for l in lines(sa, "group") if l.startswith("wheel:"))
    check("people-demote-carries-b-to-a", wheel == "wheel:x:10:ben,svc,zoe", wheel)
    # out of osyr-people on the source (no login there): out of it on the destination too
    write(sa, "etc/group", open(f"{sa}/etc/group").read().replace(f"{mu.GID}:ana,ben,zoe", f"{mu.GID}:ana,zoe").encode())
    image.merge_accounts(sa, sb)
    check("people-group-membership-from-source", f"{mu.GROUP}:x:{mu.GID}:ana,zoe" in lines(sb, "group"),
          lines(sb, "group"))
    # both sides changed since they last agreed (both carry the stale mark): neither is the newer one, so in the managed
    # groups a person both have stays only where both say so (a demotion on either side holds); a person added on
    # one side keeps that side's; a system account keeps the destination's
    sa = system("both-a", [("ana", 1000), ("ben", 1001), ("zoe", 1002)])
    sb = system("both-b", [("ana", 1000), ("ben", 1001)])
    write(sa, "etc/group", open(f"{sa}/etc/group").read().replace("wheel:x:10:ana", "wheel:x:10:ben,zoe").encode())
    write(sb, "etc/group", open(f"{sb}/etc/group").read().replace("wheel:x:10:ana", "wheel:x:10:ana,svc").encode())
    image.mark_stale(sa, "b")
    image.mark_stale(sb, "a")
    image.merge_accounts(sa, sb)
    wheel = next(l for l in lines(sb, "group") if l.startswith("wheel:"))
    check("people-both-stale-least-privilege", wheel == "wheel:x:10:svc,zoe", wheel)
    # ...but never nobody: A made ben an administrator and took ana out, B still has ana as its only one. Least
    # privilege alone leaves wheel with no person (a system account does not count): both sides' administrators stay
    la = system("last-a", [("ana", 1000), ("ben", 1001)])
    lb = system("last-b", [("ana", 1000), ("ben", 1001)])
    write(la, "etc/group", open(f"{la}/etc/group").read().replace("wheel:x:10:ana", "wheel:x:10:ben").encode())
    write(lb, "etc/group", open(f"{lb}/etc/group").read().replace("wheel:x:10:ana", "wheel:x:10:ana,svc").encode())
    image.mark_stale(la, "b")
    image.mark_stale(lb, "a")
    image.merge_accounts(la, lb)
    wheel = next(l for l in lines(lb, "group") if l.startswith("wheel:"))
    check("people-both-stale-last-admin-kept", wheel == "wheel:x:10:ana,ben,svc", wheel)
    # (merged back into A, which has ben: a person is left, so least privilege holds and nobody is added)
    image.merge_accounts(lb, la, both_stale=True)
    wheel = next(l for l in lines(la, "group") if l.startswith("wheel:"))
    check("people-both-stale-person-left-no-fallback", wheel == "wheel:x:10:ben", wheel)
    # ...nor when the only administrator left is one being dropped right after the merge: on B ben was made an
    # administrator and ana removed (the removal note never carried); A still has ana as its only administrator. The
    # merge into A must not count ana, or dropping her empties wheel
    da = system("drop-a", [("ana", 1000), ("ben", 1001)])
    db = system("drop-b", [("ben", 1001)])
    try:
        image.merge_accounts(db, da, both_stale=True, dropping=[("ana", 1000)])
        image.drop_account(da, "ana", 1000)
        wheel = next(l for l in lines(da, "group") if l.startswith("wheel:"))
    except TypeError as e:
        wheel = str(e)
    check("people-both-stale-dropped-admin-not-counted", wheel == "wheel:x:10:ben", (wheel, lines(db, "group")))
    # passwords when both are stale: the one changed last wins, per person (shadow's last-change day); on the same day
    # the destination keeps its own; the update log says which side, never the hash
    pa = system("pw-a", [("ana", 1000), ("ben", 1001), ("cy", 1002)], shadow={"ana": "$6$anaA", "ben": "$6$benA",
                                                                              "cy": "$6$cyA"})
    pb = system("pw-b", [("ana", 1000), ("ben", 1001), ("cy", 1002)], shadow={"ana": "$6$anaB", "ben": "$6$benB",
                                                                              "cy": "$6$cyB"})
    write(pa, "etc/shadow", open(f"{pa}/etc/shadow").read().replace("ben:$6$benA:1:", "ben:$6$benA:20200:")
          .encode(), 0o600)
    write(pb, "etc/shadow", open(f"{pb}/etc/shadow").read().replace("ana:$6$anaB:1:", "ana:$6$anaB:20100:")
          .encode(), 0o600)
    plog = os.path.join(base, "pw-update.log")
    keep_log = image.code.UPDATE_LOG
    os.environ["OSYR_UPDATE_LOG"], image.code.UPDATE_LOG = plog, plog
    try:
        image.merge_accounts(pa, pb, both_stale=True)
    finally:
        image.code.UPDATE_LOG = keep_log
        os.environ.pop("OSYR_UPDATE_LOG", None)
    check("people-both-stale-newer-password-wins", hash_of(pb, "ana") == "$6$anaB" and hash_of(pb, "ben") == "$6$benA"
          and hash_of(pb, "cy") == "$6$cyB", lines(pb, "shadow"))
    told = open(plog).read() if os.path.exists(plog) else ""
    # the same day on both sides: the side that ran most recently wins, as the caller says (at a start the source,
    # the system that ran last; in apply, keep and rollback the destination, the running one)
    for recent, want in (("source", "$6$cyA"), ("destination", "$6$cyB")):
        ta = system(f"tie-a-{recent}", [("cy", 1002)], shadow={"cy": "$6$cyA"})
        tb = system(f"tie-b-{recent}", [("cy", 1002)], shadow={"cy": "$6$cyB"})
        try:
            image.merge_accounts(ta, tb, both_stale=True, recent=recent)
        except TypeError:
            pass
        check(f"people-both-stale-same-day-{recent}-ran-last-wins", hash_of(tb, "cy") == want, lines(tb, "shadow"))
    check("people-both-stale-password-choice-logged", told.count("password-chosen") == 3 and "$6$" not in told
          and '"user": "ben", "kept": "source"' in told and '"user": "ana", "kept": "destination"' in told, told)
    image.merge_accounts(pa, pb, both_stale=False)
    check("people-one-stale-password-from-source", hash_of(pb, "ana") == "$6$anaA" and hash_of(pb, "cy") == "$6$cyA",
          lines(pb, "shadow"))
    # ...and only then: one side marked, the source's membership is the truth as before
    sb = system("both-b2", [("ana", 1000), ("ben", 1001)])
    write(sb, "etc/group", open(f"{sb}/etc/group").read().replace("wheel:x:10:ana", "wheel:x:10:ana,svc").encode())
    image.merge_accounts(sa, sb, both_stale=False)
    wheel = next(l for l in lines(sb, "group") if l.startswith("wheel:"))
    check("people-one-stale-source-wins", wheel == "wheel:x:10:ben,svc,zoe", wheel)
    # other groups still unite (a membership OSYR does not manage is never taken away)
    sa = system("oth-a", [("ana", 1000)], groups_extra="render:x:105:\n")
    sb = system("oth-b", [("ana", 1000)], groups_extra="render:x:105:ana\n")
    image.merge_accounts(sa, sb)
    check("people-other-groups-unite", "render:x:105:ana" in lines(sb, "group"), lines(sb, "group"))
    # A person removed on the running slot is taken out of the other one too (a merge only adds): gone from its account
    # files, own group, memberships and ranges; the others and the system accounts stay; never a system account
    oth = system("oth", [("ana", 1000), ("dan", 1001)], shadow={"ana": "$6$a", "dan": "$6$d"})
    write(oth, "etc/group", (open(f"{oth}/etc/group").read().replace("wheel:x:10:ana", "wheel:x:10:ana,dan")).encode())
    gone = image.drop_account(oth, "dan")
    check("people-removed-on-other-slot", gone and names(oth) == ["ana"]
          and not any(l.startswith("dan:") for f in ("passwd", "shadow", "group", "subuid", "subgid") for l in lines(oth, f))
          and "wheel:x:10:ana" in lines(oth, "group") and f"{mu.GROUP}:x:{mu.GID}:ana" in lines(oth, "group")
          and os.stat(f"{oth}/etc/shadow").st_mode & 0o777 == 0o600, (lines(oth, "passwd"), lines(oth, "group")))
    check("people-drop-never-system-account", not image.drop_account(oth, "nobody") and not image.drop_account(oth, "dan")
          and any(l.startswith("nobody:") for l in lines(oth, "passwd")))
    # carried by a rollback / keep (migrate, fresh=False): the person added while B ran exists in A, with the files listed
    # (the ranges go by merge_subids, never by a copy over its result; login.defs is always the new image's)
    check("people-copy-list", not {"etc/subuid", "etc/subgid", "etc/login.defs"} & set(image.COPY_FILES))
    for rel, src_text in (("etc/fstab", "UUID=r / ext4 defaults 0 1\nUUID=h /home ext4 defaults 0 2\n"),):
        write(b, rel, src_text.encode())
        write(a, rel, b"UUID=n / ext4 defaults 0 1\n")
    write(b, "etc/login.defs", b"SUB_UID_MIN 100000\n")
    write(a, "etc/login.defs", b"HOME_MODE 0700\n")
    mark = f"{a}{mu.STALE_ACCOUNTS}"
    image.mark_stale(a, "b")
    check("people-stale-mark-written", open(mark).read() == "b\n")
    with contextlib.redirect_stdout(io.StringIO()):
        image.migrate(b, a, "a", None, fresh=False)
    check("people-rollback-keeps-added-person", names(a) == ["ana", "ben", "cat"] and hash_of(a, "ben") == "$6$benB", names(a))
    check("people-rollback-keeps-target-login-defs", open(f"{a}/etc/login.defs").read() == "HOME_MODE 0700\n")
    check("people-migrate-clears-target-mark", not os.path.exists(mark))
    # an update (migrate, fresh): the new image's login.defs stays, whatever the running system has (a stock one
    # before v0.60); the running system's ranges go by merge_subids: an ordinary one is carried, one that overlaps
    # another person's on the new system is refused and stays refused (no copy of the whole file after the merge)
    fst = (b"UUID=r / ext4 defaults 0 1\nUUID=h /home ext4 defaults 0 2\n", b"UUID=n / ext4 defaults 0 1\n")
    run_src = system("upd-src", [("ana", 1000), ("ben", 1001), ("dan", 1003)],
                     subs="ana:100000:65536\nben:300000:65536\ndan:100000:65536\n")
    new_img = system("upd-img", [("ana", 1000)], subs="ana:100000:65536\n")
    write(run_src, "etc/fstab", fst[0])
    write(new_img, "etc/fstab", fst[1])
    write(run_src, "etc/login.defs", b"UID_MAX 60000\n")
    write(new_img, "etc/login.defs", b"HOME_MODE 0700\nUID_MAX 59999\n")
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        image.migrate(run_src, new_img, "b", None, fresh=True)
    check("people-update-keeps-new-login-defs", open(f"{new_img}/etc/login.defs").read()
          == "HOME_MODE 0700\nUID_MAX 59999\n", open(f"{new_img}/etc/login.defs").read())
    check("people-update-overlap-stays-refused", not any(l.startswith("dan:") for l in lines(new_img, "subuid")
                                                         + lines(new_img, "subgid")) and "dan" in said.getvalue(),
          (lines(new_img, "subuid"), said.getvalue()))
    check("people-update-ranges-carried", "ben:300000:65536" in lines(new_img, "subuid")
          and "ben:300000:65536" in lines(new_img, "subgid") and "ana:100000:65536" in lines(new_img, "subuid"),
          lines(new_img, "subuid"))
    # a machine from before v0.60 (one person, osyr, the range its image shipped) updated: osyr keeps a range, so its
    # box (rootless podman) still works; also when that machine had no subuid file at all
    for kind, subs in (("with", "osyr:100000:65536\n"), ("without", None)):
        pre = system(f"pre-{kind}", [("osyr", 1000)], shadow={"osyr": "$6$mine"})
        if subs is None:
            os.unlink(f"{pre}/etc/subuid")
            os.unlink(f"{pre}/etc/subgid")
        img = system(f"img-{kind}", [("osyr", 1000)], shadow={"osyr": "$6$factory"})
        write(pre, "etc/group", b"root:x:0:\nwheel:x:10:osyr\nosyr:x:1000:\n")
        write(pre, "etc/fstab", fst[0])
        write(img, "etc/fstab", fst[1])
        with contextlib.redirect_stdout(io.StringIO()):
            image.migrate(pre, img, "b", None, fresh=True)
        check(f"people-pre060-{kind}-subids-osyr-range", "osyr:100000:65536" in lines(img, "subuid")
              and "osyr:100000:65536" in lines(img, "subgid") and hash_of(img, "osyr") == "$6$mine",
              (lines(img, "subuid"), lines(img, "subgid")))
    # a running system that is itself marked stale takes the other's accounts first, so no newer password is lost
    e = system("e", [("ana", 1000)], shadow={"ana": "$6$oldE"})
    f = system("f", [("ana", 1000)], shadow={"ana": "$6$newF"})
    write(f, "etc/fstab", b"UUID=n / ext4 defaults 0 1\n")
    write(e, "etc/fstab", b"UUID=r / ext4 defaults 0 1\nUUID=h /home ext4 defaults 0 2\n")
    image.mark_stale(e, "b")
    with contextlib.redirect_stdout(io.StringIO()):
        image.migrate(e, f, "b", None, fresh=False)
    check("people-stale-source-merged-first", hash_of(f, "ana") == "$6$newF" and hash_of(e, "ana") == "$6$newF"
          and not os.path.exists(f"{e}{mu.STALE_ACCOUNTS}"))
    # ... but never from a freshly written image: its accounts are the factory's (the stick's osyr, uid 1000)
    e2 = system("e2", [("ana", 1000)], shadow={"ana": "$6$oldE"})
    f2 = system("f2", [("osyr", 1000)], shadow={"osyr": "$6$factory"})
    write(e2, "etc/fstab", b"UUID=r / ext4 defaults 0 1\nUUID=h /home ext4 defaults 0 2\n")
    image.mark_stale(e2, "b")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            image.migrate(e2, f2, "b", None)
        refused = False
    except image.ImageError:
        refused = True
    check("people-stale-never-merged-from-fresh-image", refused and names(e2) == ["ana"]
          and os.path.exists(f"{e2}{mu.STALE_ACCOUNTS}"), names(e2))

    # the boot merge of a marked slot (osyr update image accounts)
    g = system("g", [("ana", 1000)], shadow={"ana": "$6$oldG"})
    h = system("h", [("ana", 1000), ("eve", 1004)], shadow={"ana": "$6$newH", "eve": "$6$eve"})
    keep = {n: getattr(image, n) for n in ("need_root", "state", "Mounts", "WORK")}

    class Fake:
        done = []

        def mount(self, dev, where, *opts):
            return h

        def close(self):
            pass
    image.need_root = lambda action: None
    image.state = lambda: ("sig", "a", "b")
    image.Mounts = Fake
    image.slots.part = lambda sig, n: f"/dev/fake{n}"
    try:
        r0 = image.image_accounts(types.SimpleNamespace(), root=g)
        check("people-boot-merge-unmarked-nothing", r0.ok and names(g) == ["ana"] and hash_of(g, "ana") == "$6$oldG")
        image.mark_stale(g, "b")
        r1 = image.image_accounts(types.SimpleNamespace(), root=g)
    finally:
        for n, v in keep.items():
            setattr(image, n, v)
    check("people-boot-merge-marked", r1.ok and names(g) == ["ana", "eve"] and hash_of(g, "ana") == "$6$newH"
          and not os.path.exists(f"{g}{mu.STALE_ACCOUNTS}"), (r1.code, names(g)))

    # Account changes written down (image.ACCOUNTS_PENDING, on /home: both slots see it) and never carried: a power cut
    # or a killed `osyr people` between the change and its carry. The next start carries them, whichever slot it is
    pend_cases(check, types, system, names, hash_of, lines)

    # a system that cannot open encrypted homes: below 0.60, or without the tool, the module or the kernel options
    keys = f"{base}/homekeys"
    check("people-no-keyfiles-none", not image.has_keyfiles(keys))
    os.makedirs(keys)
    write(keys, ".lock")
    check("people-lock-only-is-none", not image.has_keyfiles(keys))
    write(keys, "0123456789abcdef0123456789abcdef.json", b"{}")
    check("people-keyfiles-found", image.has_keyfiles(keys))
    check("people-059-refused", image.homekey_gap("0.59.3") is not None and image.homekey_gap("0.60.0") is None
          and image.homekey_gap("0.61.2") is None and image.homekey_gap("1.0.0") is None and image.homekey_gap("v1") is not None)
    # the manifests' form is the tag (publish.sh: VERSION=v0.60.0); a test build adds a suffix
    check("people-tag-form-read", image.homekey_gap("v0.60.0") is None and image.homekey_gap("v99.0.0-test") is None
          and image.homekey_gap("v0.59.3") is not None and image.homekey_gap("0.6x") is not None
          and image.version_tuple("v0.60.1") == (0, 60), image.homekey_gap("v0.60.0"))
    ok = f"{base}/new-ok"
    write(ok, mu.HELPER.lstrip("/"))
    write(ok, mu.PAM_MODULE.lstrip("/"))
    check("people-new-root-ok", image.homekey_gap("0.60.0", ok) is None, image.homekey_gap("0.60.0", ok))
    nohelper = f"{base}/new-nohelper"
    write(nohelper, mu.PAM_MODULE.lstrip("/"))
    check("people-no-helper-refused", "osyr-homekey" in (image.homekey_gap("0.60.0", nohelper) or ""))
    nopam = f"{base}/new-nopam"
    write(nopam, mu.HELPER.lstrip("/"))
    check("people-no-pam-refused", "login module" in (image.homekey_gap("0.60.0", nopam) or ""))
    write(ok, "boot/config", b"CONFIG_FS_ENCRYPTION=y\n")
    check("people-kernel-options-refused", "FS_ENCRYPTION_ALGS" in (image.homekey_gap("0.60.0", ok) or ""))
    write(ok, "boot/config", b"CONFIG_FS_ENCRYPTION=y\nCONFIG_FS_ENCRYPTION_ALGS=y\n")
    check("people-kernel-options-ok", image.homekey_gap("0.60.0", ok) is None)

    # apply refuses an older version when there are key files, before anything is downloaded
    keep = {n: getattr(image, n) for n in ("need_root", "state", "latest", "installed_image", "is_newer", "plan",
                                           "files_estimate", "has_keyfiles")}
    served = {"VERSION": "0.59.0", "COMMIT": "1" * 40, "IMAGE_SIZE": "1"}
    image.need_root = lambda action: None
    image.state = lambda: ("sig", "a", "b")
    image.latest = lambda: served
    image.installed_image = lambda: None
    image.is_newer = lambda new, base_: True
    image.plan = lambda m, check_hash=True: m
    image.files_estimate = lambda m: None
    try:
        image.has_keyfiles = lambda *a: True
        r = image.image_apply(types.SimpleNamespace(confirm=None, json=True))
        check("people-apply-old-refused", not r.ok and r.code == "UPDATE_IMAGE_NO_HOMES", (r.code, r.text))
        image.has_keyfiles = lambda *a: False
        r = image.image_apply(types.SimpleNamespace(confirm=None, json=True))
        check("people-apply-old-allowed-without-keys", r.code == "CONFIRM_REQUIRED", r.code)
        served["VERSION"] = "0.60.0"
        image.has_keyfiles = lambda *a: True
        r = image.image_apply(types.SimpleNamespace(confirm=None, json=True))
        check("people-apply-060-asks", r.code == "CONFIRM_REQUIRED", r.code)
    finally:
        for n, v in keep.items():
            setattr(image, n, v)

    # rollback to a slot that cannot open the homes is refused, with key files; with none it goes on
    prev = f"{base}/prev"
    write(prev, "boot/bzImage")
    write(prev, "etc/osyr/build-info", b"COMMIT=" + b"d" * 40 + b"\nVERSION=0.59.0\n")
    keep = {n: getattr(image, n) for n in ("need_root", "state", "Mounts", "read_trial", "has_keyfiles", "installed_image")}

    class Prev:
        done = []

        def mount(self, dev, where, *opts):
            return prev

        def close(self):
            pass
    image.need_root = lambda action: None
    image.state = lambda: ("sig", "b", "a")
    image.Mounts = Prev
    image.read_trial = lambda: None
    image.slots.part = lambda sig, n: f"/dev/fake{n}"
    try:
        image.has_keyfiles = lambda *a: True
        r = image.image_rollback(types.SimpleNamespace(confirm=None, json=True))
        check("people-rollback-downgrade-refused", not r.ok and r.code == "UPDATE_IMAGE_NO_HOMES", (r.code, r.text))
        image.has_keyfiles = lambda *a: False
        r = image.image_rollback(types.SimpleNamespace(confirm=None, json=True))
        check("people-rollback-old-ok-without-keys", r.code == "CONFIRM_REQUIRED", r.code)
    finally:
        for n, v in keep.items():
            setattr(image, n, v)

    # the model's saved prompt: nobody's with several people; with one, only that person's (or an older unnamed one)
    two = system("llama-two", [("ana", 1000), ("ben", 1001)])
    one = system("llama-one", [("ana", 1000)])
    slotdir = warmup_dir = image.warmup.SLOTS_DIR
    for r in (two, one):
        os.makedirs(f"{r}/{slotdir}", exist_ok=True)
    for r in (two, one):
        write(r, f"{slotdir}/prefix-u1000-aaaaaaaaaaaaaaaa.bin", b"x" * 10, mtime=1700000100)
        write(r, f"{slotdir}/prefix-u1001-bbbbbbbbbbbbbbbb.bin", b"y" * 10, mtime=1700000200)
    out = io.StringIO()
    for n in ("a", "b"):
        os.makedirs(f"{base}/llama-dst-{n}", exist_ok=True)
    with contextlib.redirect_stdout(out):
        got2 = image.carry_llama_slot(two, f"{base}/llama-dst-a")
        got1 = image.carry_llama_slot(one, f"{base}/llama-dst-b")
    check("people-llama-two-nothing-carried", got2 is None and not os.path.exists(f"{base}/llama-dst-a/{slotdir}"), got2)
    check("people-llama-one-own-file-only", got1 == "prefix-u1000-aaaaaaaaaaaaaaaa.bin", (got1, out.getvalue()))


def pend_cases(check, types, system, names, hash_of, lines):
    from osyr import multiuser as mu
    keep = {n: getattr(image, n) for n in ("need_root", "state", "Mounts", "WORK", "ACCOUNTS_PENDING", "LOCK",
                                           "SLOT_LOCK")}
    keep_part = image.slots.part
    roots, mounted = {}, []
    work = os.path.join(TMP, "pend")
    os.makedirs(work, exist_ok=True)

    class Slots:
        def mount(self, dev, where, *opts):
            if dev not in roots:
                raise OSError(f"cannot mount {dev}")
            mounted.append((dev, "ro" if "ro" in opts else "rw"))
            return roots[dev]

        def close(self):
            pass
    image.need_root = lambda action: None
    image.Mounts, image.WORK = Slots, work
    image.slots.part = lambda sig, n: f"/dev/fake{n}"
    image.ACCOUNTS_PENDING = os.path.join(work, "home", ".osyr-accounts", "pending")
    image.LOCK, image.SLOT_LOCK = os.path.join(work, "u.lock"), os.path.join(work, "s.lock")
    taking = image.ACCOUNTS_PENDING + ".taking"

    def two(tag):
        a = system(f"pa-{tag}", [("ana", 1000)], shadow={"ana": "$6$newA"})        # dan removed, ana's password new
        b = system(f"pb-{tag}", [("ana", 1000), ("dan", 1001)], shadow={"ana": "$6$oldB", "dan": "$6$d"})
        roots.clear()
        roots.update({"/dev/fake2": a, "/dev/fake3": b})
        mounted.clear()
        return a, b
    try:
        # the file: root's own folder 0700, file 0600, synced lines; a link in its place is refused
        image.pending_add("a")
        image.pending_add("a", "dan", 1001)
        d = os.path.dirname(image.ACCOUNTS_PENDING)
        check("pend-folder-0700-file-0600", stat.S_IMODE(os.lstat(d).st_mode) == 0o700
              and stat.S_IMODE(os.lstat(image.ACCOUNTS_PENDING).st_mode) == 0o600
              and open(image.ACCOUNTS_PENDING).read() == "a -\na dan 1001\n", open(image.ACCOUNTS_PENDING).read())
        check("pend-waiting", image.pending_waiting())
        os.unlink(image.ACCOUNTS_PENDING)
        os.rename(d, d + ".real")
        os.symlink(d + ".real", d)
        try:
            image.pending_add("a")
            refused = False
        except OSError:
            refused = True
        check("pend-link-refused", refused and not os.path.exists(os.path.join(d + ".real", "pending")))
        os.unlink(d)
        os.rename(d + ".real", d)
        os.symlink("/nonexistent-target", image.ACCOUNTS_PENDING)
        try:
            image.pending_add("a")
            refused = False
        except OSError:
            refused = True
        check("pend-file-link-refused", refused)
        os.unlink(image.ACCOUNTS_PENDING)
        # the folder: a wrong mode is closed again; another owner (as when someone else made it) is refused
        os.chmod(d, 0o755)
        image.pending_add("a")
        check("pend-folder-mode-closed", stat.S_IMODE(os.lstat(d).st_mode) == 0o700)
        keep_euid = image.os.geteuid
        image.os.geteuid = lambda: keep_euid() + 1
        try:
            image.pending_add("a")
            refused = False
        except OSError as e:
            refused = "not root's own folder" in str(e)
        finally:
            image.os.geteuid = keep_euid
        check("pend-folder-other-owner-refused", refused and open(image.ACCOUNTS_PENDING).read() == "a -\n")
        os.unlink(image.ACCOUNTS_PENDING)
        # hostile or broken lines are left out (and counted): another slot letter, a name the system would not give,
        # a uid that is not plain digits or outside the people's range, extra fields, a very long line
        plog = os.path.join(work, "pend-update.log")
        keep_ulog = image.code.UPDATE_LOG
        os.environ["OSYR_UPDATE_LOG"], image.code.UPDATE_LOG = plog, plog
        try:
            got = image._pending_parse(b"a -\nc -\nb -\na Dan 1001\na dan 1001\na dan 99\na dan 70000\na dan x1\n"
                                       b"a dan 1001 extra\na  dan 1001\na dan -1\na ../x 1001\n"
                                       + "a dan ١٠٠١\n".encode() + b"a " + b"d" * 5000 + b" 1001\n"
                                       b"b eve -\n\n-\na\n")
        finally:
            image.code.UPDATE_LOG = keep_ulog
            os.environ.pop("OSYR_UPDATE_LOG", None)
        check("pend-hostile-lines-ignored", got == [("a", None, None), ("b", None, None), ("a", "dan", 1001),
                                                     ("b", "eve", None)], got)
        ev = [json.loads(x) for x in open(plog)] if os.path.exists(plog) else []
        warned = [x for x in ev if x["event"] == "warning" and x.get("code") == "PENDING_LINE_IGNORED"]
        # (each bad line by its number, at warning level, at most 40 plain characters of it)
        check("pend-bad-line-warned-with-number", [x["line"] for x in warned] == [2, 4, 6, 7, 8, 9, 10, 11, 12, 13, 14,
                                                                                  17, 18]
              and all(len(x["start"]) <= 40 and re.fullmatch(r"[A-Za-z0-9 ._?-]*", x["start"]) for x in warned)
              and warned[3]["start"] == "a dan 70000", warned)
        # more than the cap: refused whole, the file kept as it is (never the first MiB taken and the rest lost)
        with open(image.ACCOUNTS_PENDING, "wb") as f:
            f.write(b"a -\n" * (image.PENDING_MAX // 4 + 1))
        try:
            image.pending_take()
            refused = False
        except OSError as e:
            refused = "kept as it is" in str(e) and image.ACCOUNTS_PENDING in str(e) and "sudo mv" in str(e)
        check("pend-too-big-refused-kept", refused and os.path.getsize(image.ACCOUNTS_PENDING) > image.PENDING_MAX
              and not os.path.exists(image.ACCOUNTS_PENDING + ".taking"))
        os.unlink(image.ACCOUNTS_PENDING)
        # /home not mounted (an installed disk's notes would go under the mount point, hidden once it is mounted):
        # nothing written, nothing made
        keep_vol, keep_path = image.PENDING_VOLUME, image.ACCOUNTS_PENDING
        image.PENDING_VOLUME = os.path.join(work, "home2")
        image.ACCOUNTS_PENDING = os.path.join(work, "home2", ".osyr-accounts", "pending")
        try:
            image.pending_add("a")
            refused = False
        except OSError as e:
            refused = "not mounted" in str(e)
        finally:
            image.PENDING_VOLUME, image.ACCOUNTS_PENDING = keep_vol, keep_path
        check("pend-home-not-mounted-refused", refused and not os.path.exists(os.path.join(work, "home2")))
        # the place of the notes is a test's own only in a test (OSYR_TEST) or not as root
        keep_env = {k: os.environ.get(k) for k in ("OSYR_ACCOUNTS_PENDING", "OSYR_TEST")}
        os.environ["OSYR_ACCOUNTS_PENDING"] = "/tmp/elsewhere"
        os.environ.pop("OSYR_TEST", None)
        image.os.geteuid = lambda: 0
        try:
            as_root = image._test_path("OSYR_ACCOUNTS_PENDING", "/home/.osyr-accounts/pending")
            os.environ["OSYR_TEST"] = "1"
            in_test = image._test_path("OSYR_ACCOUNTS_PENDING", "/home/.osyr-accounts/pending")
        finally:
            image.os.geteuid = keep_euid
            for k, v in keep_env.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        check("pend-override-not-for-root", as_root == "/home/.osyr-accounts/pending" and in_test == "/tmp/elsewhere",
              (as_root, in_test))

        # 1. a change on A, then a crash, then A starts again: the boot merge carries it to B (mark, dan dropped)
        a, b = two("1")
        image.pending_add("a")
        image.pending_add("a", "dan", 1001)
        image.state = lambda: ("sig", "a", "b")
        r = image.image_accounts(types.SimpleNamespace(), root=a)
        check("pend-crash-boot-same-slot-carried", r.ok and names(b) == ["ana"] and hash_of(a, "ana") == "$6$newA"
              and open(f"{b}{mu.STALE_ACCOUNTS}").read() == "a\n" and not image.pending_waiting()
              and mounted == [("/dev/fake3", "rw")], (r.code, r.text, names(b), mounted))

        # 2. a change on A while apply wrote B, then a power cut before apply carried it, then B starts (the trial):
        #    B merges A's accounts and loses dan; nothing is marked on A
        a, b = two("2")
        image.pending_add("a", "dan", 1001)
        image.pending_add("a")
        image.state = lambda: ("sig", "b", "a")
        r = image.image_accounts(types.SimpleNamespace(), root=b)
        check("pend-crash-boot-other-slot-merged", r.ok and names(b) == ["ana"] and hash_of(b, "ana") == "$6$newA"
              and not os.path.exists(f"{a}{mu.STALE_ACCOUNTS}") and not os.path.exists(f"{b}{mu.STALE_ACCOUNTS}")
              and not image.pending_waiting() and mounted == [("/dev/fake2", "ro")],
              (r.code, r.text, names(b), mounted))
        # 3. ...and a rollback to A from there (migrate, fresh=False): dan does not come back, A keeps its password
        write(a, "etc/fstab", b"UUID=n / ext4 defaults 0 1\n")
        write(b, "etc/fstab", b"UUID=r / ext4 defaults 0 1\nUUID=h /home ext4 defaults 0 2\n")
        with contextlib.redirect_stdout(io.StringIO()):
            image.migrate(b, a, "a", None, fresh=False)
        check("pend-then-rollback-no-removed-back", names(a) == ["ana"] and hash_of(a, "ana") == "$6$newA", names(a))

        # 4. the uid is the person's: a person made later with the same name (another uid) is never dropped
        a, b = two("4")
        image.pending_add("a", "dan", 1999)
        image.state = lambda: ("sig", "a", "b")
        r = image.image_accounts(types.SimpleNamespace(), root=a)
        check("pend-drop-only-that-uid", r.ok and names(b) == ["ana", "dan"]
              and open(f"{b}{mu.STALE_ACCOUNTS}").read() == "a\n", (r.code, names(b)))
        os.unlink(f"{b}{mu.STALE_ACCOUNTS}")

        # 5. the carry cut short (the other slot does not mount): everything stays taken, and the next take adds
        #    what was written down meanwhile
        a, b = two("5")
        image.pending_add("a", "dan", 1001)
        image.state = lambda: ("sig", "a", "b")
        roots.pop("/dev/fake3")
        r = image.image_accounts(types.SimpleNamespace(), root=a)
        check("pend-carry-failed-stays-taken", not r.ok and os.path.exists(taking)
              and not os.path.exists(image.ACCOUNTS_PENDING) and "a dan 1001" in open(taking).read(), r.code)
        image.pending_add("a")
        roots["/dev/fake3"] = b
        got = image.pending_take()
        check("pend-leftover-merged-into-next-take", got == [("a", "dan", 1001), ("a", None, None)]
              and not os.path.exists(image.ACCOUNTS_PENDING), got)
        r = image.image_accounts(types.SimpleNamespace(), root=a)
        check("pend-carried-after-retry", r.ok and names(b) == ["ana"] and not image.pending_waiting(), r.text)
        os.unlink(f"{b}{mu.STALE_ACCOUNTS}")

        # 6. apply (holding the other slot): the other system's changes merged into this one before it is written
        #    over; this system's own stay written down for accounts_later
        a, b = two("6")
        image.pending_add("b")
        image.pending_add("a", "dan", 1001)
        image.state = lambda: ("sig", "b", "a")
        r = image.image_accounts(types.SimpleNamespace(), root=b, holding=True)
        check("pend-apply-merges-theirs-keeps-mine", r.ok and names(b) == ["ana"] and hash_of(b, "ana") == "$6$newA"
              and mounted == [("/dev/fake2", "ro")] and image.pending_take() == [("b", None, None)], (r.text, mounted))
        image.pending_done()
        # 6b. both sides changed: B (running) removed dan and never carried it, and A changed something B lacks (B's
        #     mark): the boot merge from A must not bring dan back here; A loses him too, and is marked
        a, b = two("6b")
        # (both stale: ana's password changed on A later than B's, so A's wins; a tie would keep B's)
        write(a, "etc/shadow", open(f"{a}/etc/shadow").read().replace("ana:$6$newA:1:", "ana:$6$newA:20100:").encode(),
              0o600)
        write(b, "etc/passwd", open(f"{b}/etc/passwd").read().replace("dan:x:1001:1001::/home/dan:/bin/bash\n", "")
              .encode())
        write(a, "etc/passwd", (open(f"{a}/etc/passwd").read() + "dan:x:1001:1001::/home/dan:/bin/bash\n").encode())
        image.pending_add("b", "dan", 1001)
        image.mark_stale(b, "a")
        image.mark_stale(a, "b")
        image.state = lambda: ("sig", "b", "a")
        r = image.image_accounts(types.SimpleNamespace(), root=b)
        check("pend-both-sides-removed-stays-removed", r.ok and names(b) == ["ana"] and names(a) == ["ana"]
              and hash_of(b, "ana") == "$6$newA" and open(f"{a}{mu.STALE_ACCOUNTS}").read() == "b\n"
              and not image.pending_waiting(), (r.text, names(a), names(b)))
        # 7. nothing written down, nothing marked: nothing mounted
        mounted.clear()
        r = image.image_accounts(types.SimpleNamespace(), root=b)
        check("pend-nothing-nothing-mounted", r.ok and not mounted, mounted)
    finally:
        for n, v in keep.items():
            setattr(image, n, v)
        image.slots.part = keep_part


def log_cases(check, types):
    """Why an update did what it did goes to the update log the report sends (8 Dec 2026: "Updating file by
    file was not possible (...)" was only on the terminal)."""
    log = os.path.join(TMP, "update.log")
    os.environ["OSYR_UPDATE_LOG"] = log
    image.code.UPDATE_LOG = log
    m = {"VERSION": "v9", "COMMIT": "9" * 40, "IMAGE_SIZE": "1", "FILES": "x"}
    names = ("need_root", "state", "latest", "installed_image", "is_newer", "plan", "files_estimate", "has_files",
             "files_update", "download", "run", "IDLE", "esp_dir")
    keep = {n: getattr(image, n) for n in names}
    keep_part = image.slots.part

    slot_seen = []

    def no_files(*a):
        with image.other_slot_free(0) as free:   # (what a password change meanwhile finds: the slot is apply's)
            slot_seen.append(free)
        raise image.ImageError("objects/ab/cdef: sha256 mismatch (HTTP 200, 4096 bytes)")

    def no_download(*a):
        raise image.ImageError("download: HTTP 524")
    image.need_root = lambda action: None
    image.state = lambda: ("sig", "a", "b")
    image.latest = lambda: dict(m)
    image.installed_image = lambda: None
    image.is_newer = lambda new, base: True
    image.plan = lambda m_, check_hash=True: m_
    image.files_estimate = lambda m_: None
    image.has_files = lambda m_: True
    image.files_update, image.download = no_files, no_download
    image.run = lambda args, check=True, **kw: types.SimpleNamespace(stdout="", returncode=0)
    image.IDLE = os.path.join(TMP, "run", "no-idle")
    image.slots.part = lambda sig, n: "/dev/fake2"
    esp = os.path.join(TMP, "apply-esp")
    os.makedirs(os.path.join(esp, "osyr", "grub"), exist_ok=True)
    genv = os.path.join(esp, "osyr", "grub", "grubenv")
    image.esp_dir = lambda sig, mounts: esp
    # apply never changes what was set up for the next start, nor writes the slot it starts next: a rollback to B or a
    # keep of B not restarted yet (grubenv slot=b, or try=b) wait for the restart; this system (A) on trial, not kept
    # yet or not kept at all, waits too. Refused before the question when the trial record says so, and again holding
    # the slot; the update log says "later", not "fail"; nothing written, the trial record and grubenv untouched
    for name, env, trial, want, said in (
            ("rollback-armed", ("b", ""), None, "UPDATE_IMAGE_RESTART_FIRST", "go back"),
            ("keep-armed", ("a", "b"), {"slot": "b", "image": "e" * 40, "state": "pending"},
             "UPDATE_IMAGE_RESTART_FIRST", "start the new version"),
            ("running-trial", ("b", ""), {"slot": "a", "image": "e" * 40, "state": "waiting"}, "UPDATE_IMAGE_TRIAL",
             "still being checked"),
            ("running-unkept", ("b", ""), {"slot": "a", "image": "e" * 40, "state": "unkept", "problem": "x"},
             "UPDATE_IMAGE_TRIAL", "not kept")):
        image.slots.write_grubenv(genv, *env)
        image.clear_trial()
        if trial:
            image.write_trial(trial)
        rec, grub = image.read_trial(), open(genv, "rb").read()
        open(log, "w").close()
        with contextlib.redirect_stdout(io.StringIO()):
            asked = image.image_apply(types.SimpleNamespace(confirm=None, json=True))
            r = image.code.logged("update image apply", image.image_apply)(
                types.SimpleNamespace(confirm=image.token_for(m, "b"), json=True))
        ev = [json.loads(x) for x in open(log)]
        check(f"apply-refused-{name}", not r.ok and r.code == want and said in r.text and not slot_seen
              and image.read_trial() == rec and open(genv, "rb").read() == grub
              and [(x["event"], x["code"]) for x in ev] == [("later", want)], (r.code, r.text, slot_seen, ev))
        if name == "running-trial":   # (where nobody logs in at the screen: the way out is named)
            check("apply-refused-running-trial-names-way-out", "sudo osyr update image keep" in r.text
                  and "sudo osyr update image rollback" in r.text and "update image keep" in r.hint, (r.text, r.hint))
        check(f"apply-refused-{name}-before-question", asked.code == (want if name.startswith("running") else
                                                                     "CONFIRM_REQUIRED"), asked.code)
    # a record of this system's trial left behind once grubenv already starts it with nothing armed (confirm wrote
    # grubenv, then the power went before the record was cleared) is not a trial: apply clears it and goes on; a
    # real one (grubenv still names the other system) refuses as above
    image.slots.write_grubenv(genv, "a", "")
    image.write_trial({"slot": "a", "image": "e" * 40, "state": "waiting"})
    open(log, "w").close()
    asked = image.image_apply(types.SimpleNamespace(confirm=None, json=True))
    ev = [json.loads(x) for x in open(log)]
    check("apply-clears-settled-trial-record", asked.code == "CONFIRM_REQUIRED" and image.read_trial() is None
          and not slot_seen and [x["event"] for x in ev] == ["trial-record-cleared"], (asked.code, ev))
    # a trial record that cannot be removed is said, in the update log and to the caller
    keep_trial = image.TRIAL
    image.TRIAL = os.path.join(TMP, "trial-dir")
    os.makedirs(os.path.join(image.TRIAL, "x"), exist_ok=True)
    open(log, "w").close()
    err = image.clear_trial()
    ev = [json.loads(x) for x in open(log)]
    check("clear-trial-failure-said", err and image.TRIAL in err and [(x["event"], x.get("code")) for x in ev]
          == [("warning", "UPDATE_IMAGE_TRIAL_NOT_CLEARED")], (err, ev))
    shutil.rmtree(image.TRIAL)
    image.TRIAL = keep_trial
    open(log, "w").close()
    # a version not kept earlier in slot B: once apply starts writing B, 'keep' must not arm it
    image.write_trial({"slot": "b", "image": "e" * 40, "state": "unkept", "problem": "x"})
    image.slots.write_grubenv(genv, "a", "")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            r = image.code.logged("update image apply", image.image_apply)(
                types.SimpleNamespace(confirm=image.token_for(m, "b"), json=True))
    finally:
        for n, f in keep.items():
            setattr(image, n, f)
        image.slots.part = keep_part
    with image.other_slot_free(0) as free_after:
        pass
    check("apply-holds-the-other-slot", slot_seen == [False] and free_after is True, (slot_seen, free_after))
    check("apply-forgets-unkept-trial-first", r.code == "UPDATE_IMAGE_FAILED" and image.read_trial() is None,
          image.read_trial())
    env = image.slots.read_grubenv(genv)
    check("apply-leaves-grubenv-alone-on-failure", env.get("slot") == "a" and env.get("try") == "", env)
    lines = [json.loads(x) for x in open(log)] if os.path.exists(log) else []
    fb = [x for x in lines if x["event"] == "fallback"]
    fl = [x for x in lines if x["event"] == "fail"]
    check("log-files-fallback-reason", fb and fb[0]["code"] == "FILES_UPDATE_FAILED" and "sha256 mismatch" in fb[0]["error"]
          and fb[0]["command"] == "update image apply" and fb[0]["version"] == "v9", lines)
    check("log-apply-failure-reason", r.code == "UPDATE_IMAGE_FAILED" and fl and fl[0]["code"] == "UPDATE_IMAGE_FAILED"
          and "HTTP 524" in fl[0]["error"], lines)
    # the success line says how the update went (laptop test of 10 Dec 2026: "ok v0.52.0, 234 s" did not say
    # file by file or whole image, nor how much was reused or downloaded)
    for how in ("files", "image"):
        open(log, "w").close()
        names2 = names + ("image_accounts", "files_update", "Mounts", "migrate", "sync_code", "enable_units", "esp_dir", "set_boot", "write_trial",
                          "mark_reboot", "locked", "copy_models", "clear_trial", "write_root")
        keep2 = {n: getattr(image, n) for n in names2}
        keep_rk = image.code.read_kv
        fake_mounts = type("M", (), {"mount": lambda self, dev, where, *o: where, "close": lambda self: None})
        dl = os.path.join(TMP, "dl.img")
        open(dl, "wb").write(b"x" * 1234)
        image.need_root = lambda action: None
        image.state = lambda: ("sig", "a", "b")
        image.latest = lambda: dict(m)
        image.installed_image = lambda: None
        image.is_newer = lambda new, base: True
        image.plan = lambda m_, check_hash=True: dict(m_, KIND="image")
        image.files_estimate = lambda m_: None
        image.has_files = lambda m_: how == "files"
        image.files_update = lambda *a: {"copied": 17000, "fetched": 97, "bytes": 115600000, "downloaded": 97}
        image.download = lambda d: dl
        image.write_root = lambda *a: None
        image.run = lambda args, check=True, **kw: types.SimpleNamespace(stdout="", returncode=0)
        image.IDLE = os.path.join(TMP, "run", "no-idle")
        image.slots.part = lambda sig, n: "/dev/fake2"
        image.Mounts = fake_mounts
        image.migrate = lambda *a, **k: []
        image.sync_code = lambda new: None
        image.enable_units = lambda new: None
        image.esp_dir = lambda sig, mounts: TMP
        image.set_boot = lambda *a, **k: None
        image.write_trial = lambda *a, **k: None
        image.clear_trial = lambda *a, **k: None
        image.mark_reboot = lambda *a, **k: None
        image.copy_models = lambda *a, **k: None
        image.code.read_kv = lambda path: {"COMMIT": "9" * 40}
        order = []
        image.image_accounts = lambda a_, **k: order.append(("accounts", k)) or image.Result(True, "OK")
        image.write_root = lambda *a: order.append("write")
        image.files_update = lambda *a: order.append("write") or {"copied": 17000, "fetched": 97, "bytes": 115600000,
                                                                  "downloaded": 97}
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                r = image.code.logged("update image apply", image.image_apply)(
                    types.SimpleNamespace(confirm=image.token_for(m, "b"), json=True))
                if how == "image":   # the other slot's accounts could not be merged: nothing written
                    order2 = []
                    image.image_accounts = lambda a_, **k: image.fail("UPDATE_IMAGE_FAILED", text="Could not merge.")
                    image.write_root = image.files_update = lambda *a: order2.append("write")
                    r2 = image.image_apply(types.SimpleNamespace(confirm=image.token_for(m, "b"), json=True))
                    check("apply-refused-when-accounts-not-merged", r2.code == "UPDATE_IMAGE_FAILED" and not order2,
                          (r2.code, order2))
        finally:
            for n, f in keep2.items():
                setattr(image, n, f)
            image.slots.part = keep_part
            image.code.read_kv = keep_rk
        check(f"apply-merges-other-slot-before-writing-{how}", order[:2] == [("accounts", {"holding": True}), "write"],
              order)
        lines = [json.loads(x) for x in open(log)]
        ok = [x for x in lines if x["event"] == "ok"]
        want = ({"kind": "files", "copied": 17000, "fetched": 97, "bytes": 115600000} if how == "files"
                else {"kind": "image", "bytes": 1234})
        check(f"log-apply-ok-says-how-{how}", r.code == "OK" and len(ok) == 1
              and all(ok[0].get(k) == v for k, v in want.items())
              and ok[0]["version"] == "v9" and "seconds" in ok[0], (r.code, lines))
    # a code-only update says its kind and how many files it touched (11 Dec 2026: the owner's laptop log line had neither)
    open(log, "w").close()
    image.code.logged("update apply", lambda a: image.Result(True, "OK", {"version": "v9", "kind": "code", "files": 12}))(None)
    got = [json.loads(x) for x in open(log)]
    check("log-apply-ok-says-how-code", len(got) == 1 and got[0].get("kind") == "code" and got[0].get("files") == 12, got)
    # a crash-free older line keeps its fields (parsers read t, command, event, code, version, seconds)
    check("log-apply-ok-keeps-old-fields", all(k in ok[0] for k in ("t", "command", "event", "code", "version", "seconds")))
    open(log, "w").close()
    # a question asked is not a failure; a crash is logged and raised
    image.code.logged("update code apply", lambda a: image.fail("CONFIRM_REQUIRED"))(None)
    try:
        image.code.logged("update code check", lambda a: 1 / 0)(None)
    except ZeroDivisionError:
        pass
    lines = [json.loads(x) for x in open(log)]
    check("log-crash-not-question", [x["event"] for x in lines] == ["crash"] and "ZeroDivisionError" in lines[0]["error"],
          lines)
    # every update command is wrapped (osyr update ...)
    import argparse
    ap = argparse.ArgumentParser()
    image.code.register(ap.add_subparsers())
    ns = ap.parse_args(["update", "image", "apply"])
    check("log-every-command-wrapped", ns.func is not image.image_apply and ns.func.__name__ == "image_apply")
    os.environ.pop("OSYR_UPDATE_LOG", None)


def trial_cases(check, types):
    """The trial start of a new version (9 Dec 2026, v0.47 on the HP laptop: installed without encryption,
    the person typed the password at tty1 at 362 s, the 5 minutes counted from the boot had run out and a
    version that worked was not kept, without a word). The clock starts at the login; a desktop that does
    not start, or dies, after the login is still not kept; a version not kept (for any reason, a kernel
    that does not load included) is said on the desktop, with how to keep it, and goes to the update log;
    nobody's choice made while the trial waits is undone."""
    from osyr import notify
    base = os.path.join(TMP, "trial")
    log = os.path.join(base, "update.log")
    os.makedirs(os.path.join(base, "esp", "osyr", "grub"), exist_ok=True)
    os.environ["OSYR_UPDATE_LOG"] = log
    grubenv = os.path.join(base, "esp", "osyr", "grub", "grubenv")
    info = os.path.join(base, "install.conf")
    saved = {n: getattr(image, n) for n in ("need_root", "state", "esp_dir", "installed_image", "healthy",
                                            "WORK", "migrate", "set_boot", "run", "mark_reboot")}
    saved_slots = (image.slots.INSTALL_INFO, image.slots.part, image.slots.running)
    saved_notify = (notify.send_to_admin, notify.send)
    saved_log = image.code.UPDATE_LOG
    sent, shown = [], []
    healthy = image.healthy

    # logind's records: only a login at tty1 (where the desktop starts) counts
    sess = os.path.join(base, "sessions")

    def session(name, **kv):
        write(sess, name, "".join(f"{k}={v}\n" for k, v in kv.items()).encode())
    session("3", UID="0", USER="root", CLASS="user", TTY="tty1", VTNR="1", STATE="active")
    session("4", UID="1000", USER="osyr", CLASS="user", TTY="ttyS0", STATE="active")
    session("c1", UID="984", USER="greeter", CLASS="greeter", STATE="online")
    check("trial-login-not-root-serial", not image.logged_in(sess))
    session("5", UID="1000", USER="osyr", CLASS="user", TTY="tty1", VTNR="1", STATE="active")
    check("trial-login-tty1", image.logged_in(sess))
    check("trial-login-none", not image.logged_in(os.path.join(base, "nothing")))

    # the model: failed, or restarting after a failure, is not working
    check("trial-model-running", image.model_ok("ActiveState=active\nSubState=running\nNRestarts=0\n"))
    check("trial-model-auto-restart", not image.model_ok("ActiveState=activating\nSubState=auto-restart\nNRestarts=1\n"))
    check("trial-model-restarted", not image.model_ok("ActiveState=active\nSubState=running\nNRestarts=2\n"))
    check("trial-model-failed", not image.model_ok("ActiveState=failed\nSubState=failed\nNRestarts=0\n"))
    check("trial-model-idle-not-needed", image.model_ok("ActiveState=inactive\nSubState=dead\nNRestarts=0\nResult=success\n"))
    check("trial-model-start-limit-hit", image.model_ok("ActiveState=failed\nSubState=failed\nNRestarts=0\nResult=start-limit-hit\n"))
    check("trial-model-crashed-not-excused", not image.model_ok("ActiveState=failed\nSubState=failed\nNRestarts=0\nResult=exit-code\n"))

    def fake(login_at, sway_from, sway_until=None):
        """healthy() on a pretend clock: the person logs in at login_at s; sway answers from sway_from s
        (None: never) until sway_until s (None: for good)."""
        now = [0.0]

        def sleep(s):
            now[0] += s

        def sway():
            return sway_from is not None and now[0] >= sway_from and (sway_until is None or now[0] < sway_until)
        return lambda wait, on_login=None, on_check=None: healthy(
            wait, login=lambda: now[0] >= login_at, check=lambda: (sway(), True),
            clock=lambda: now[0], sleep=sleep, on_login=on_login, on_check=on_check), now

    h, now = fake(362, 370)
    check("trial-login-after-6-min-healthy", h(image.HEALTH_WAIT) is None
          and 370 + image.STABLE <= now[0] < 380 + image.STABLE, now)
    h, now = fake(3 * 3600, 3 * 3600 + 20)
    check("trial-login-after-hours-healthy", h(image.HEALTH_WAIT) is None, now)
    h, now = fake(362, None)
    check("trial-no-desktop-after-login", h(image.HEALTH_WAIT) == "the desktop did not start"
          and now[0] >= 362 + image.HEALTH_WAIT, now)
    h, now = fake(10, 20, 35)
    check("trial-desktop-dies-not-kept", h(image.HEALTH_WAIT) == "the desktop did not start", now)
    h, now = fake(10, 290)
    check("trial-desktop-late-but-stable-kept", h(image.HEALTH_WAIT) is None, now)

    def boot(slot, env_slot, env_try=""):
        image.state = lambda: ("sig", slot, image.slots.other(slot))
        image.slots.running = lambda *a, **k: ("sig", slot)
        image.slots.write_grubenv(grubenv, env_slot, env_try)

    def lines():
        return [json.loads(x) for x in open(log)] if os.path.exists(log) else []

    def root_of(name, commit, kernel=True):
        r = os.path.join(base, "work", name)
        shutil.rmtree(r, ignore_errors=True)
        if kernel:
            write(r, "boot/bzImage")
        write(r, "etc/osyr/build-info", f"COMMIT={commit}\n".encode())
        return r
    C = "c" * 40
    try:
        image.need_root = lambda action: None
        image.esp_dir = lambda sig, mounts: os.path.join(base, "esp")
        image.installed_image = lambda: C
        image.code.UPDATE_LOG = log
        image.slots.INSTALL_INFO = info
        image.WORK = os.path.join(base, "work")
        image.run = lambda args, check=True, **kw: types.SimpleNamespace(stdout="", returncode=0)
        image.slots.part = lambda sig, n: f"/dev/fake{n}"
        moved, booted = [], []
        image.migrate = lambda src, dst, slot, b, fresh=True: moved.append((dst, slot, fresh))

        def set_boot(sig, esp, slot, try_=""):
            booted.append((slot, try_))
            image.slots.write_grubenv(grubenv, slot, try_)
        image.set_boot = set_boot
        image.mark_reboot = lambda: None
        notify.send_to_admin = lambda title, body="", **kw: sent.append((title, body)) or False
        notify.send = lambda title, body="", **kw: shown.append((title, body)) or True
        os.environ["XDG_STATE_HOME"] = os.path.join(base, "state")
        confirm = image.code.logged("update image confirm", image.image_confirm)
        quiet = contextlib.redirect_stdout(io.StringIO())

        # 1. logs in after 6 minutes: kept
        open(info, "w").write("DISK_ID=0xsig\nSLOT=a\n")
        image.write_trial({"slot": "b", "image": C, "state": "pending"})  # as apply leaves it
        boot("b", "a")
        image.healthy = fake(362, 370)[0]
        r = confirm(types.SimpleNamespace())
        env = image.slots.read_grubenv(grubenv)
        ev = [x["event"] for x in lines()]
        check("trial-late-login-kept", r.ok and env.get("slot") == "b" and env.get("try") == ""
              and "SLOT=b" in open(info).read() and not os.path.exists(image.TRIAL), (r.code, env))
        check("trial-late-login-logged", ev == ["trial", "login", "ok"] and lines()[1]["seconds"] >= 0, lines())

        # 2. the desktop fails after the login: not kept, said at once and in the log
        open(log, "w").close()
        boot("b", "a")
        image.healthy = fake(10, None)[0]
        r = confirm(types.SimpleNamespace())
        env = image.slots.read_grubenv(grubenv)
        t = image.read_trial()
        check("trial-broken-desktop-not-kept", not r.ok and r.code == "UPDATE_IMAGE_UNHEALTHY"
              and env.get("slot") == "a" and t and t["state"] == "unkept"
              and t["problem"] == "the desktop did not start", (r.code, env, t))
        check("trial-broken-desktop-told", sent and "/update keep" in sent[-1][1]
              and "sudo osyr update image keep" in sent[-1][1], sent)
        fl = [x for x in lines() if x["event"] == "fail"]
        check("trial-broken-desktop-logged", fl and fl[0]["code"] == "UPDATE_IMAGE_UNHEALTHY"
              and "the desktop did not start" in fl[0]["error"], lines())

        # 3. the next start is the previous version: the log says so once, the desktop once
        open(log, "w").close()
        boot("a", "a")
        r = confirm(types.SimpleNamespace())
        r2 = confirm(types.SimpleNamespace())
        fb = [x for x in lines() if x["event"] == "fallback"]
        check("trial-back-logged-once", r.ok and r2.ok and len(fb) == 1 and fb[0]["unkept"] == "b"
              and fb[0]["problem"] == "the desktop did not start", lines())
        n1 = image.image_notice(types.SimpleNamespace(), sleep=lambda s: None)
        n2 = image.image_notice(types.SimpleNamespace(), sleep=lambda s: None)
        check("trial-back-shown-once", n1.code == "UPDATE_IMAGE_NOT_KEPT" and len(shown) == 1
              and "went back to the version you had" in shown[0][1] and "/update keep" in shown[0][1]
              and n2.code == "OK", (n1.code, n2.code, shown))
        st = image.image_status(types.SimpleNamespace())
        check("trial-back-in-status", st.data.get("not_kept") and "update image keep" in st.text, st.text)

        # 4. keep, from the previous version: the new one starts again on trial, with the current state
        keep_root = root_of("keep", C)
        with quiet:
            r = image.code.logged("update image keep", image.image_keep)(types.SimpleNamespace())
        t = image.read_trial()
        check("trial-keep-from-previous", r.ok and r.data.get("trial") and booted[-1] == ("a", "b")
              and moved[-1] == (keep_root, "b", False) and t and t["state"] == "pending" and t["slot"] == "b",
              (r.code, r.text, booted, t))
        check("trial-keep-logged", [x["event"] for x in lines()][-1] == "retry", lines())

        # 5. ...and that start never reaches confirm (no kernel, a panic): the previous one says so
        open(log, "w").close()
        boot("a", "a")  # GRUB used try= and came back to A
        r = confirm(types.SimpleNamespace())
        t = image.read_trial()
        n = image.image_notice(types.SimpleNamespace(), sleep=lambda s: None)
        check("trial-no-start-told", r.ok and t and t["state"] == "unkept" and t["problem"] == image.NO_START
              and n.code == "UPDATE_IMAGE_NOT_KEPT" and image.NO_START in shown[-1][1], (t, n.code))
        check("trial-no-start-logged", [x["event"] for x in lines()] == ["fallback"], lines())

        # 6. after an apply not yet restarted (try= set) nothing is said: the trial is still to come
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        boot("a", "a", "b")
        r = confirm(types.SimpleNamespace())
        n = image.image_notice(types.SimpleNamespace(), wait=10, sleep=lambda s: None)
        check("trial-pending-silent", r.ok and image.read_trial()["state"] == "pending" and n.code == "OK",
              (image.read_trial(), n.code))

        # 7. a restart before anyone logged in: said in plain words too
        image.write_trial({"slot": "b", "image": C, "state": "waiting"})
        boot("a", "a")
        confirm(types.SimpleNamespace())
        image.image_notice(types.SimpleNamespace(), sleep=lambda s: None)
        check("trial-restart-before-login-told", shown and image.LATE in shown[-1][1], shown)

        # 8. /update undo (rollback) after a fallback: the unkept version is not made the good one
        #    without its check; it goes back on trial, as keep does
        before = len(booted)
        root_of("keep", C)
        with quiet:
            r = image.code.logged("update undo", image.image_rollback)(types.SimpleNamespace(confirm=None, json=True))
        env = image.slots.read_grubenv(grubenv)
        check("trial-undo-after-fallback-is-trial", r.ok and booted[before:] == [("a", "b")]
              and env.get("slot") == "a" and env.get("try") == "b", (r.code, booted[before:], env))

        # 9. keep refuses a record without an image, and a slot that holds another one
        image.write_trial({"slot": "b", "state": "unkept", "problem": "x"})
        boot("a", "a")
        r = image.image_keep(types.SimpleNamespace())
        check("trial-keep-needs-image", r.code == "UPDATE_IMAGE_NOTHING_TO_KEEP", r.code)
        image.write_trial({"slot": "b", "image": "d" * 40, "state": "unkept", "problem": "x"})
        with quiet:
            r = image.image_keep(types.SimpleNamespace())
        check("trial-keep-other-image-refused", r.code == "UPDATE_IMAGE_NO_NEW" and not image.read_trial(), r.code)
        r = image.image_keep(types.SimpleNamespace())
        check("trial-keep-nothing", r.code == "UPDATE_IMAGE_NOTHING_TO_KEEP", r.code)

        # 10. keep on the trial start that was not kept: it stays at once
        boot("b", "a")
        image.write_trial({"slot": "b", "image": C, "state": "unkept", "problem": "the AI model failed to start"})
        r = image.image_keep(types.SimpleNamespace())
        env = image.slots.read_grubenv(grubenv)
        check("trial-keep-running", r.ok and env.get("slot") == "b" and "SLOT=b" in open(info).read()
              and not os.path.exists(image.TRIAL), (r.code, env))

        # 10b. keep by an administrator (sudo over SSH or serial: no login at the screen) on a trial still waiting for
        #      the login: it stays at once, nothing else needed
        boot("b", "a")
        image.write_trial({"slot": "b", "image": C, "state": "waiting"})
        r = image.image_keep(types.SimpleNamespace())
        env = image.slots.read_grubenv(grubenv)
        check("trial-keep-waiting-without-login", r.ok and env.get("slot") == "b" and not os.path.exists(image.TRIAL),
              (r.code, env))

        # 11. while it waits for the login the person goes back (rollback, which leaves grubenv as it
        #     was: slot=a): not undone, and no notice about it later, whether the wait ends well or not
        for ends in (None, "the desktop did not start"):
            boot("b", "a")
            sent.clear()
            prev_root = root_of("prev", "a" * 40)
            token = hashlib.sha256(f"rollback:{'a' * 40}:a".encode()).hexdigest()[:8]

            def rollback_meanwhile(wait, on_login=None, on_check=None, ends=ends):
                with contextlib.redirect_stdout(io.StringIO()):
                    rr = image.image_rollback(types.SimpleNamespace(confirm=token, json=True))
                assert rr.ok, rr.text
                return ends
            image.healthy = rollback_meanwhile
            r = image.image_confirm(types.SimpleNamespace())
            env = image.slots.read_grubenv(grubenv)
            check(f"trial-rollback-while-waiting-stays-{'ok' if ends is None else 'bad'}",
                  r.ok and r.data.get("changed") and env.get("slot") == "a" and env.get("try") == ""
                  and not image.read_trial() and not sent,
                  (r.code, r.data, env, image.read_trial(), sent, open(info).read()))
        del prev_root

        # 12. while apply holds the other slot (writing it), keep and rollback refuse at once: nothing mounted,
        #     merged into or armed in grubenv (keep could arm try= on a half-written slot, rollback migrate into it)
        boot("a", "a")
        root_of("keep", C)
        root_of("prev", "a" * 40)
        image.write_trial({"slot": "b", "image": C, "state": "unkept", "problem": "x"})
        before = (len(moved), len(booted), open(grubenv, "rb").read())
        with image.slot_locked():
            rk = image.image_keep(types.SimpleNamespace())
            image.clear_trial()
            rr = image.image_rollback(types.SimpleNamespace(confirm=None, json=True))
        after = (len(moved), len(booted), open(grubenv, "rb").read())
        check("keep-refused-while-apply-writes", not rk.ok and rk.code == "UPDATE_IMAGE_BUSY" and after == before,
              (rk.code, rk.text))
        check("rollback-refused-while-apply-writes", not rr.ok and rr.code == "UPDATE_IMAGE_BUSY" and after == before,
              (rr.code, rr.text))
        # 13. rollback and keep hold the slot themselves while they merge into it: an account change meanwhile
        #     does not get it (it waits, written down, for accounts_later)
        seen = []

        def migrate_seen(src, dst, slot, b, fresh=True):
            with image.other_slot_free(0) as free:
                seen.append(free)
            moved.append((dst, slot, fresh))
        image.migrate = migrate_seen
        boot("b", "b")
        root_of("prev", "a" * 40)
        token = hashlib.sha256(f"rollback:{'a' * 40}:a".encode()).hexdigest()[:8]
        with quiet:
            rr = image.image_rollback(types.SimpleNamespace(confirm=token, json=True))
        boot("a", "a")
        root_of("keep", C)
        image.write_trial({"slot": "b", "image": C, "state": "unkept", "problem": "x"})
        with quiet:
            rk = image.image_keep(types.SimpleNamespace())
        with image.other_slot_free(0) as free_after:
            pass
        check("rollback-keep-hold-the-slot", rr.ok and rk.ok and seen == [False, False] and free_after,
              (rr.code, rr.text, rk.code, rk.text, seen))
        # 14. rollback's question in a terminal waits with no lock held (an unanswered prompt blocked every apply);
        #     once answered it takes the slot again and checks what the question was about: changed meanwhile (an
        #     update written over the previous system, a new version put on trial there), it refuses
        keep_stdin = sys.stdin
        sys.stdin = types.SimpleNamespace(isatty=lambda: True)
        asked = []
        try:
            for case in ("free", "prev-changed", "on-trial"):
                boot("b", "b")
                image.clear_trial()
                root_of("prev", "a" * 40)
                before = (len(moved), open(grubenv, "rb").read())

                def answer(prompt, case=case):
                    with image.slot_held() as free:
                        asked.append(free)
                    if case == "prev-changed":
                        root_of("prev", "e" * 40)
                    elif case == "on-trial":
                        image.write_trial({"slot": "a", "image": C, "state": "pending"})
                    return "y"
                image.yesno.input = answer
                with quiet:
                    rr = image.image_rollback(types.SimpleNamespace(confirm=None, json=False))
                after = (len(moved), open(grubenv, "rb").read())
                if case == "free":
                    check("rollback-question-holds-no-lock", rr.ok and asked[-1] is True
                          and image.slots.read_grubenv(grubenv).get("slot") == "a", (rr.code, rr.text, asked))
                else:
                    check(f"rollback-question-rechecked-{case}", not rr.ok and rr.code == "UPDATE_IMAGE_FAILED"
                          and "while the question waited" in rr.text and after == before and asked[-1] is True,
                          (rr.code, rr.text, after == before))
        finally:
            sys.stdin = keep_stdin
            image.yesno.__dict__.pop("input", None)
            image.clear_trial()
        # 15. confirm kept this start (grubenv slot=b written) and the power went before the trial record was
        #     cleared: the next start's confirm removes the leftover (else every apply refused for good); the clear
        #     failing at the end of a confirm is said in its result
        open(log, "w").close()
        boot("b", "b")
        image.write_trial({"slot": "b", "image": C, "state": "waiting"})
        r = confirm(types.SimpleNamespace())
        check("trial-leftover-cleared-by-next-confirm", r.ok and image.read_trial() is None
              and [x["event"] for x in lines()] == ["trial-record-cleared"], (r.code, image.read_trial(), lines()))
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        boot("b", "a")
        image.healthy = fake(10, 20)[0]
        keep_clear = image.clear_trial
        image.clear_trial = lambda: "the trial record x could not be removed (Read-only file system)"
        try:
            r = confirm(types.SimpleNamespace())
        finally:
            image.clear_trial = keep_clear
        check("trial-confirm-says-record-not-cleared", r.ok and r.data.get("trial_not_cleared")
              and "could not be removed" in r.text and image.slots.read_grubenv(grubenv).get("slot") == "b",
              (r.code, r.text))
        r = confirm(types.SimpleNamespace())
        check("trial-confirm-record-gone-next-start", r.ok and image.read_trial() is None, image.read_trial())

        # 16. an orderly shutdown or restart while the check runs, with nothing failed, is not a failure: the trial
        #     goes on at the next start (at most MAX_STARTS in all); anything else falls back as before
        class Cut(BaseException):
            """the computer stopped here (the confirm process is gone)"""
        SHUT = "1234 stop reboot.target start\n"
        keep_model = image.model_ok
        image.model_ok = lambda shown=None: True
        sent.clear()
        shown.clear()

        def start(slot_env, after_login, result=None, cut=True):
            """one start of the trial version: GRUB cleared try=; confirm runs; `after_login(on_login, on_check)` is
            what happens before the computer is stopped"""
            boot("b", slot_env)

            def h(wait, on_login=None, on_check=None):
                after_login(on_login, on_check)
                if cut:
                    raise Cut()
                return result
            image.healthy = h
            try:
                return confirm(types.SimpleNamespace())
            except Cut:
                return None

        def rearm(jobs=SHUT):
            return image.image_rearm(types.SimpleNamespace(), jobs=jobs)
        env_of = lambda: image.slots.read_grubenv(grubenv)   # noqa: E731
        open(log, "w").close()
        image.clear_trial()
        # 16a. stopped during the login wait (nobody logged in): armed again, start 2 counted
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        start("a", lambda li, ck: None)
        check("rearm-before-login-start-1", image.read_trial()["starts"] == 1 and image.read_trial()["state"] == "waiting")
        r = rearm()
        t = image.read_trial()
        check("rearm-before-login", r.data.get("rearmed") and env_of().get("slot") == "a" and env_of().get("try") == "b"
              and t["state"] == "pending" and t["rearmed"] and t["starts"] == 1, (r.text, env_of(), t))
        check("rearm-logged", [x["event"] for x in lines()][-1] == "rearmed", lines()[-1])
        # 16b. start 2: logged in, the desktop answers, stopped before the 45 s: armed again
        def mid(li, ck):
            li()
            ck(True, 10.0)
        start("a", mid)
        check("rearm-start-2-counted", image.read_trial()["starts"] == 2 and image.read_trial()["state"] == "waiting")
        r = rearm()
        check("rearm-after-login-before-stable", r.data.get("rearmed") and env_of().get("try") == "b"
              and image.read_trial()["starts"] == 2 and not os.path.exists(image.FAILING), (r.text, env_of()))
        # 16c. start 3: the bound is reached: no more re-arms, the previous version starts and says why
        start("a", mid)
        r = rearm()
        check("rearm-bound-reached", not r.data.get("rearmed") and env_of().get("try") == "" and env_of().get("slot") == "a"
              and image.read_trial()["starts"] == image.MAX_STARTS and "too many starts" in r.text, (r.text, env_of()))
        boot("a", "a")
        confirm(types.SimpleNamespace())
        t = image.read_trial()
        check("rearm-bound-fallback-truthful", t["state"] == "unkept" and "3 times" in t["problem"]
              and "restarted" in t["problem"], t)
        # 16d. the check was failing (the desktop did not answer 40 s after the login), then the person stops it
        image.write_trial({"slot": "b", "image": C, "state": "pending"})

        def failing(li, ck):
            li()
            ck(False, 40.0)
        start("a", failing)
        r = rearm()
        check("rearm-refused-failing-check", not r.data.get("rearmed") and env_of().get("try") == ""
              and os.path.exists(image.FAILING) and "failing" in r.text, (r.text, env_of()))
        boot("a", "a")
        confirm(types.SimpleNamespace())
        check("rearm-failing-falls-back-truthful", image.read_trial()["state"] == "unkept"
              and image.read_trial()["problem"] == image.FAILING_TEXT, image.read_trial())
        # a desktop still starting right after the login is not failing
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        start("a", lambda li, ck: (li(), ck(False, 5.0)))
        check("rearm-desktop-still-starting-ok", rearm().data.get("rearmed"), env_of())
        # 16e. the model failed (checked at the shutdown itself)
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        start("a", mid)
        image.model_ok = lambda shown=None: False
        r = rearm()
        image.model_ok = lambda shown=None: True
        check("rearm-refused-model-failed", not r.data.get("rearmed") and env_of().get("try") == "", (r.text, env_of()))
        # 16f. the check ended not well (record unkept, even if the re-arm comes after): never armed, and confirm
        #      takes away a try= that was armed while it was ending
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        boot("b", "a")

        def arm_then_bad(wait, on_login=None, on_check=None):
            image.slots.write_grubenv(grubenv, "a", "b")   # (a re-arm made as the check was ending)
            return "the desktop did not start"
        image.healthy = arm_then_bad
        r = confirm(types.SimpleNamespace())
        check("rearm-late-bad-check-disarmed", not r.ok and env_of().get("try") == "" and env_of().get("slot") == "a"
              and not rearm().data.get("rearmed") and env_of().get("try") == "", (r.code, env_of()))
        # 16g. not a shutdown (the service stopped by hand), or a shutdown with nothing on trial
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        start("a", mid)
        check("rearm-not-a-shutdown", not rearm("").data.get("rearmed") and not rearm("1 start foo.service\n").data.get("rearmed")
              and env_of().get("try") == "", env_of())
        image.clear_trial()
        check("rearm-no-trial-nothing", not rearm().data.get("rearmed") and env_of().get("try") == "")
        # 16h. power cut: nothing of the re-arm written, so the previous version starts and says it was restarted;
        #      cut between grubenv and the record: the trial still starts and confirm counts it
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        start("a", mid)
        boot("a", "a")   # (power went before the re-arm ran)
        confirm(types.SimpleNamespace())
        check("rearm-power-cut-no-rearm", image.read_trial()["problem"] == image.late_text({"starts": 1})
              == image.LATE and env_of() == {"slot": "a", "try": ""}, (image.read_trial(), env_of()))
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        start("a", mid)
        keep_wt = image.write_trial

        def cut_write(rec):
            raise Cut()
        image.write_trial = cut_write
        try:
            rearm()
        except Cut:
            pass
        finally:
            image.write_trial = keep_wt
        check("rearm-cut-between-writes", env_of().get("try") == "b" and image.read_trial()["state"] == "waiting", env_of())
        start("a", mid)
        check("rearm-cut-between-writes-counted", image.read_trial()["starts"] == 2, image.read_trial())
        # 16i. a rollback races with it: after the re-arm, rollback's set_boot takes try= away; before it, the record
        #      is gone and the re-arm does nothing; keep (the person's choice) clears try= too
        for order in ("rearm-first", "rollback-first"):
            image.write_trial({"slot": "b", "image": C, "state": "pending"})
            start("a", mid)
            prev_root = root_of("prev", "a" * 40)
            token = hashlib.sha256(f"rollback:{'a' * 40}:a".encode()).hexdigest()[:8]
            if order == "rearm-first":
                rearm()
            with quiet:
                rr = image.image_rollback(types.SimpleNamespace(confirm=token, json=True))
            if order == "rollback-first":
                rearm()
            check(f"rearm-race-{order}", rr.ok and env_of().get("slot") == "a" and env_of().get("try") == ""
                  and image.read_trial() is None, (rr.code, rr.text, env_of()))
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        start("a", mid)
        rearm()
        boot("b", "a", "")
        with quiet:
            rk = image.image_keep(types.SimpleNamespace())
        check("rearm-race-keep", rk.ok and env_of().get("slot") == "b" and env_of().get("try") == "", env_of())
        # 16j. what the person sees: "being checked" once for each start, "kept" when it is kept
        image.clear_trial()
        shown.clear()
        sent.clear()
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        start("a", lambda li, ck: None)
        boot("b", "a")
        n1 = image.image_notice(types.SimpleNamespace(), sleep=lambda s: None)
        n2 = image.image_notice(types.SimpleNamespace(), sleep=lambda s: None)
        check("trial-checking-notice-once", n1.code == "UPDATE_IMAGE_CHECKING" and n2.code == "OK" and len(shown) == 1
              and "few minutes" in shown[0][1] and "keep working" in shown[0][1], (n1.code, n2.code, shown))
        image.healthy = fake(5, 6)[0]
        boot("b", "a")
        r = confirm(types.SimpleNamespace())
        check("trial-kept-notice", r.ok and sent and sent[-1][0] == image.KEPT[0], sent)
        image.model_ok = keep_model

        # 17. the review's cases (20 Dec)
        image.model_ok = lambda shown=None: True
        real_shutting = image.shutting_down
        flag = [False]
        image.shutting_down = lambda listing=None: flag[0] if listing is None else real_shutting(listing)
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        # 17a. the real healthy() and on_check: a probe that fails because the computer is being stopped (the session
        #      ends in parallel) is not a failure; one before the shutdown is
        for name, stopping in (("during-shutdown", True), ("before-shutdown", False)):
            image.write_trial({"slot": "b", "image": C, "state": "pending"})
            image.clear_trial() if False else None
            now_ = [0.0]
            flag[0] = False

            def sleep_(sec, now_=now_, stopping=stopping):
                now_[0] += sec
                if stopping and now_[0] >= 20:
                    flag[0] = True
                if now_[0] >= 100:
                    raise Cut()
            boot("b", "a")
            image.healthy = lambda wait, on_login=None, on_check=None, now_=now_, sleep_=sleep_: healthy(
                wait, login=lambda: True, check=lambda: (now_[0] < 10, True), clock=lambda: now_[0],
                sleep=sleep_, on_login=on_login, on_check=on_check)
            try:
                confirm(types.SimpleNamespace())
            except Cut:
                pass
            marked = os.path.exists(image.FAILING)
            flag[0] = True
            r = rearm()
            flag[0] = False
            if stopping:
                check(f"rearm-probe-failing-{name}-not-a-failure", not marked and r.data.get("rearmed"), (marked, r.text))
            else:
                check(f"rearm-probe-failing-{name}-refused", marked and not r.data.get("rearmed")
                      and image.read_trial()["problem"] == image.FAILING_TEXT, (marked, r.text))
            with contextlib.suppress(OSError):
                os.unlink(image.FAILING)
        # 17b. logout, then shutdown: the real healthy() waits for a login again (no failure, no keep)
        now_ = [0.0]
        logged = [True]
        states = []

        def sleep_lo(sec):
            now_[0] += sec
            if now_[0] >= 30:
                logged[0] = False   # logged out at 30 s; sway is gone
            if now_[0] >= 400:
                raise Cut()
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        boot("b", "a")
        image.healthy = lambda wait, on_login=None, on_check=None: healthy(
            wait, login=lambda: logged[0], check=lambda: (now_[0] < 30, True), clock=lambda: now_[0], sleep=sleep_lo,
            on_login=on_login, on_check=on_check)
        flag[0] = True
        try:
            r = confirm(types.SimpleNamespace())
        except Cut:
            r = None
        r2 = rearm()
        check("rearm-logout-then-shutdown", r is None and not os.path.exists(image.FAILING) and r2.data.get("rearmed")
              and env_of().get("slot") == "a" and image.read_trial()["state"] == "pending", (r, r2.text, env_of()))
        flag[0] = False
        # 17c. a trial record that cannot be written at the start: not kept, said
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        boot("b", "a")
        keep_wt = image.write_trial
        image.write_trial = lambda rec: None
        try:
            r = confirm(types.SimpleNamespace())
        finally:
            image.write_trial = keep_wt
        check("trial-record-not-written-not-kept", not r.ok and r.code == "UPDATE_IMAGE_CONFIRM_FAILED"
              and env_of().get("slot") == "a", (r.code, env_of()))
        # 17d. rearm on a pending (re-armed) record: stopped before confirm wrote anything; it counts as a start
        image.write_trial({"slot": "b", "image": C, "state": "pending", "rearmed": True, "starts": 1})
        boot("b", "a")
        r = rearm()
        t = image.read_trial()
        check("rearm-pending-record-counted", r.data.get("rearmed") and t["starts"] == 2 and env_of().get("try") == "b",
              (r.text, t))
        boot("b", "a")
        r = rearm()   # (starts 2 + this one = 3: the bound)
        t = image.read_trial()
        check("rearm-pending-record-bound", not r.data.get("rearmed") and "restarted 3 times" in t["problem"]
              and env_of().get("try") == "", (r.text, t))
        boot("a", "a")
        confirm(types.SimpleNamespace())
        check("rearm-pending-bound-truthful", "restarted 3 times" in image.read_trial()["problem"], image.read_trial())
        # 17e. a failed disarm: said in the record and the log, the check still not kept; the start that follows
        #      an unkept record of this trial never begins a new trial
        image.write_trial({"slot": "b", "image": C, "state": "pending"})
        boot("b", "a")
        keep_esp = image.esp_dir
        calls = [0]

        def esp_flaky(sig, mounts):
            calls[0] += 1
            if calls[0] >= 2:
                raise OSError("ESP will not mount")
            return keep_esp(sig, mounts)
        image.esp_dir = esp_flaky
        image.healthy = fake(5, None)[0]
        try:
            r = confirm(types.SimpleNamespace())
        finally:
            image.esp_dir = keep_esp
        t = image.read_trial()
        check("disarm-failed-said", not r.ok and t["state"] == "unkept" and "ESP will not mount" in t.get("disarm_failed", "")
              and any(x.get("code") == "UPDATE_IMAGE_DISARM_FAILED" for x in lines()), (r.code, t))
        image.slots.write_grubenv(grubenv, "a", "b")   # (the cut left try= armed)
        boot("b", "a")
        image.healthy = lambda *a, **k: (_ for _ in ()).throw(AssertionError("a new trial began"))
        r = confirm(types.SimpleNamespace())
        t2 = image.read_trial()
        check("unkept-record-never-new-trial", r.ok and r.data.get("unkept") and t2["state"] == "unkept"
              and t2["id"] == t["id"] and env_of().get("slot") == "a", (r.code, r.data, t2))
        # 17f. soft-reboot and kexec do not go through GRUB: never re-armed; the real list-jobs format is read
        listing = ("  77 reboot.target       start waiting\n  78 systemd-reboot.service start waiting\n"
                   " 120 osyr-boot-rearm.service stop running\n")
        check("shutdown-jobs-parsed", real_shutting(listing) and not real_shutting("  5 osyr-llama.service restart running\n"))
        check("shutdown-soft-reboot-kexec-not", not real_shutting(" 9 soft-reboot.target start waiting\n")
              and not real_shutting(" 9 kexec.target start waiting\n") and real_shutting(" 3 poweroff.target start waiting\n"))
        image.shutting_down = real_shutting
        # 17g. the unit's ordering as designed: stopped before osyr-boot-ok and the model, with /home still mounted,
        #      by the default dependencies (Before/Conflicts with shutdown.target), enabled by the preset
        unit = open(os.path.join(ROOT, "board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-rearm.service")).read()
        kv = {}
        for ln in unit.splitlines():
            if "=" in ln and not ln.startswith("#"):
                k, v = ln.split("=", 1)
                kv.setdefault(k, []).append(v)
        check("rearm-unit-ordering", {"osyr-boot-ok.service", "osyr-llama.service", "local-fs.target"} <= set(kv["After"][0].split())
              and kv["RequiresMountsFor"] == ["/home"] and "DefaultDependencies" not in kv
              and kv["ExecStop"] == ["/usr/bin/osyr update image rearm"] and kv["RemainAfterExit"] == ["yes"]
              and kv["Type"] == ["oneshot"] and not any(x in kv for x in ("Before", "Conflicts")), kv)
        preset = open(os.path.join(ROOT, "board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset")).read()
        check("rearm-unit-enabled", "enable osyr-boot-rearm.service" in preset)
        image.model_ok = keep_model
    finally:
        for n, f in saved.items():
            setattr(image, n, f)
        image.slots.INSTALL_INFO, image.slots.part, image.slots.running = saved_slots
        notify.send_to_admin, notify.send = saved_notify
        image.code.UPDATE_LOG = saved_log
        os.environ.pop("OSYR_UPDATE_LOG", None)
        os.environ.pop("XDG_STATE_HOME", None)


def main():
    names, failed = [], []

    def check(name, ok, detail=""):
        names.append(name)
        if not ok:
            failed.append(name)
            print(f"FAIL {name} {detail}")

    os.makedirs(SRC)
    git("init", "-q", "-b", "old")
    old1 = commit("v0.30.0", "2026-11-04T07:00:00Z")
    old2 = commit("v0.31.0", "2026-11-10T07:00:00Z")
    git("checkout", "-q", "--orphan", "main")
    new1 = commit("base tree", "2026-11-12T07:00:00Z")
    new2 = commit("v0.32.0", "2026-11-13T17:00:00Z")
    missing = "1" * 40

    built("2026-11-04T07:40:21Z")
    check("same-history-newer", image.is_newer(new2, new1))
    check("same-history-not-back", not image.is_newer(new1, new2))
    check("same-commit", not image.is_newer(new2, new2))
    check("nothing-installed", image.is_newer(new2, None))
    check("old-history-newer", image.is_newer(new2, old1))
    check("old-history-newer-in-old", image.is_newer(old2, old1))
    check("old-commit-not-in-clone", image.is_newer(new2, missing))
    # An old signed manifest replayed to a machine that is already on the new history
    built("2026-11-13T17:31:53Z")
    check("old-history-not-back", not image.is_newer(old2, new2))
    check("unknown-base-not-back", not image.is_newer(new1, missing))

    # apply installs the manifest that was checked: a server that answers differently the second
    # time is not asked a second time
    import types
    served = []
    def one_more():
        served.append({"VERSION": f"v{len(served) + 1}", "COMMIT": f"{len(served) + 1:040d}", "IMAGE_SIZE": "1"})
        return served[-1]
    keep = {n: getattr(image, n) for n in ("need_root", "state", "latest", "installed_image", "is_newer",
                                           "plan", "files_estimate")}
    image.need_root = lambda action: None
    image.state = lambda: ("sig", "a", "b")
    image.latest = one_more
    image.installed_image = lambda: None
    image.is_newer = lambda new, base: True
    image.plan = lambda m, check_hash=True: m
    image.files_estimate = lambda m: None
    try:
        r = image.image_apply(types.SimpleNamespace(confirm=None, json=True))
    finally:
        for n, f in keep.items():
            setattr(image, n, f)
    check("apply-one-manifest", len(served) == 1 and r.code == "CONFIRM_REQUIRED"
          and r.confirm == image.token_for(served[0], "b"), (len(served), r.code))
    log_cases(check, types)
    trial_cases(check, types)
    built(None)
    try:
        image.is_newer(new2, missing)
        check("no-date-refused", False, "no error")
    except image.ImageError:
        check("no-date-refused", True)
    try:
        image.is_newer(missing, new1)
        check("new-commit-must-exist", False, "no error")
    except image.ImageError:
        check("new-commit-must-exist", True)

    file_cases(check)
    login_cases(check)
    people_cases(check, types)
    merge_cut_cases(check)
    shutil.rmtree(TMP, ignore_errors=True)
    print(f"{len(names) - len(failed)}/{len(names)} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
