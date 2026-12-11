#!/usr/bin/env python3
"""OSYR — encrypted backups (osyr/backup.py, docs/BACKUP-PLAN.md).

Usage: tests/backup_cases.py     prints the cases that fail; exit code 1 if any.
A home folder in a temporary place is backed up to a folder standing in for the disk: what is saved and what never
is, that the disk holds no readable byte of it, dedup, verify, tampering, a wrong key, the questions of restore and
forget, and a full restore round trip into a second, empty home after typing the recovery phrase (a new install).
"""
import argparse
import hashlib
import json
import os
import stat
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

BASE = os.path.realpath(tempfile.mkdtemp(prefix="osyr-backup-"))
HOME = os.path.join(BASE, "home")
os.makedirs(HOME)
os.environ.update(HOME=HOME, LANG="en_US.UTF-8")
for v in ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "DBUS_SESSION_BUS_ADDRESS"):
    os.environ.pop(v, None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import backup  # noqa: E402

FAILED = []
TOTAL = 0
MARK = "PLAINTEXT-MARKER-8c1f"


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def put(rel, data, mode=None, home=HOME):
    p = os.path.join(home, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())
    if mode is not None:
        os.chmod(p, mode)


def ns(**kw):
    d = dict(json=True, wait=True, snapshot=None, only=None, to=None, confirm=None, scheduled=False, words=[])
    d.update(kw)
    return argparse.Namespace(**d)


def tree(home, skip=()):
    """{rel: (kind, mode, mtime_ns or None, sha256 or link)} of a folder."""
    out = {}
    for base, dirs, names in os.walk(home):
        for n in dirs + names:
            p = os.path.join(base, n)
            rel = os.path.relpath(p, home)
            if any(rel == s or rel.startswith(s + "/") for s in skip):
                continue
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                out[rel] = ("l", None, None, os.readlink(p))
            elif stat.S_ISDIR(st.st_mode):
                out[rel] = ("d", stat.S_IMODE(st.st_mode), None, None)
            else:
                with open(p, "rb") as f:
                    out[rel] = ("f", stat.S_IMODE(st.st_mode), st.st_mtime_ns, hashlib.sha256(f.read()).hexdigest())
    return out


def all_bytes(folder):
    data = b""
    for base, _, names in os.walk(folder):
        for n in names:
            with open(os.path.join(base, n), "rb") as f:
                data += f.read()
    return data


def phrase_cases():
    s = os.urandom(32)
    ph = backup.phrase_of(s)
    check("phrase-14-groups-of-4", len(ph.split("-")) == 14 and all(len(g) == 4 for g in ph.split("-")), ph)
    check("phrase-round-trip", backup.secret_of(ph) == s)
    check("phrase-spaces-lowercase-O-I-L", backup.secret_of(ph.lower().replace("-", " ").replace("0", "o")
                                                             .replace("1", "l")) == s)
    chars = ph.replace("-", "")
    for i in (0, 20, 55):
        wrong = chars[:i] + ("A" if chars[i] != "A" else "B") + chars[i + 1:]
        try:
            backup.secret_of(wrong)
            check(f"phrase-typo-caught-{i}", False, "accepted")
        except backup.Bad as e:
            check(f"phrase-typo-caught-{i}", e.code == "BACKUP_BAD_PHRASE", e.code)
    try:
        backup.secret_of(ph[:-5])
        check("phrase-short-refused", False)
    except backup.Bad:
        check("phrase-short-refused", True)


def left_out_cases():
    L = backup.left_out
    for rel in (".cache", ".local/share/containers", ".config/osyr/backup", ".local/share/osyr/sync",
                ".local/share/Trash"):
        check(f"never-{rel}", L(rel, os.path.basename(rel), True))
    check("model-file-left-out", L("bench-models/qwen.gguf", "qwen.gguf", False))
    check("model-file-upper-left-out", L("x/Model.GGUF", "Model.GGUF", False))
    check("web-cache-in-hidden-folder", L(".local/share/falken/browser/Cache", "Cache", True))
    check("own-cache-folder-kept", not L("Projects/cache", "cache", True))
    for rel in (".ssh", ".gnupg", ".config/osyr", ".local/share/osyr/passwords", ".local/share/osyr/chats",
                ".config/osyr/call", "Mail", "Notes"):
        check(f"saved-{rel}", not L(rel, os.path.basename(rel), True))
    check("netrc-saved", not L(".netrc", ".netrc", False))


def chat_cases():
    """The chat: what it runs without asking, what asks its own question, what it never runs."""
    src = open(os.path.join(ROOT, "board/osyr/rootfs-overlay/usr/bin/osyr-chat")).read()
    read_only = src.split("READ_ONLY = [", 1)[1].split("]\n", 1)[0]
    for w in ('("backup", "status")', '("backup", "list")', '("backup", "files")'):
        check(f"chat-read-only-{w}", w in read_only)
    unasked = src.split("UNASKED = [", 1)[1].split("]\n", 1)[0]
    for w in ('("backup", "restore")', '("backup", "forget")', '("backup", "schedule")'):
        check(f"chat-own-question-{w}", w in unasked)
    no_always = src.split("NO_ALWAYS = (", 1)[1].split("\n# ", 1)[0]
    for w in ('("backup", "restore")', '("backup", "forget")'):
        check(f"chat-no-always-{w}", w in no_always)
    check("chat-key-user-only", 'words[:2] == ["backup", "key"]' in src)
    check("chat-prompt-names-now", "backup now <disk>" in src)


def review_cases():
    """The independent review of 11 Dec 2026: one case for each finding."""
    import errno
    import glob
    home = os.path.join(BASE, "rhome")
    os.makedirs(os.path.join(home, "Docs/sub"))
    os.chmod(os.path.join(home, "Docs/sub"), 0o750)
    for n in "abc":
        put(f"Docs/{n}.txt", n * 1000, home=home)
    put("Docs/sub/deep.txt", "deep", home=home)
    target = os.path.join(BASE, "rdisk", backup.TOP)
    os.makedirs(target)
    k, _, _ = backup.keys(make=True)
    repo = backup.Repo(target, k)
    snap = backup.make_snapshot(repo, home=home)["name"]
    files = repo.snapshot(snap)["files"]
    # 1. a damaged piece: that file is skipped and the computer's copy left in place; the others come back
    idx = repo.index()
    pid = next(e for e in files if e["p"] == "Docs/a.txt")["c"][0]
    pack, off, ln = idx[pid]
    with open(repo.pack_path(pack), "r+b") as f:
        f.seek(off + 20)
        f.write(b"XXXX")
    for n in "abc":
        put(f"Docs/{n}.txt", "local " + n, home=home)
    r = backup.do_restore(repo, files, home)
    check("review1-damaged-file-left-in-place", open(os.path.join(home, "Docs/a.txt")).read() == "local a", r)
    check("review1-damaged-not-set-aside", not glob.glob(os.path.join(backup.ASIDE, "*", "Docs/a.txt")), r)
    check("review1-others-restored", open(os.path.join(home, "Docs/b.txt")).read() == "b" * 1000
          and r["restored"] == 2 and r["damaged"] == ["Docs/a.txt"], r)
    check("review1-no-temp-left", not glob.glob(os.path.join(home, "Docs/*.osyr-restore")))
    # 2. a failed write leaves no .tmp; forget's prune removes stale ones
    try:
        backup.write_file(os.path.join(BASE, "x.bin"), "not bytes")
    except TypeError:
        pass
    check("review2-write-failure-no-tmp", not os.path.exists(os.path.join(BASE, "x.bin.tmp")))
    stale = repo.p("index", "ab" * 16 + ".tmp")
    open(stale, "wb").write(b"half")
    backup.prune(repo)
    check("review2-prune-removes-tmp", not os.path.exists(stale))
    # 3. an error writing to the target fails the backup; an unreadable home file only counts
    put("Docs/new.txt", "new content", home=home)
    real_add = backup.Writer.add

    def broken(self, data, ext):
        raise OSError(errno.EIO, "I/O error")
    backup.Writer.add = broken
    try:
        backup.make_snapshot(repo, home=home)
        check("review3-target-error-fails", False, "no error")
    except OSError as e:
        check("review3-target-error-fails", e.errno == errno.EIO)
    finally:
        backup.Writer.add = real_add
    put("Docs/secret.txt", "x", 0o000, home=home)
    if os.geteuid() != 0:
        s2 = backup.make_snapshot(repo, home=home)
        check("review3-unreadable-source-counted", s2["unreadable"] == 1, s2)
    os.chmod(os.path.join(home, "Docs/secret.txt"), 0o600)
    # 4. the target inside the home (the home itself): never backed up into itself
    inner = os.path.join(home, backup.TOP)
    s4 = backup.make_snapshot(backup.Repo(inner, k), home=home, skip_real=[os.path.realpath(inner)])
    paths = [e["p"] for e in backup.Repo(inner, k).snapshot(s4["name"])["files"]]
    check("review4-target-skipped", not any(p.startswith(backup.TOP) for p in paths), paths[:5])
    check("review4-root-skipped", list(backup.walk(home, {os.path.realpath(home)})) == [])
    # 5. --only into an empty folder: the folders above come with their saved mode
    out = os.path.join(BASE, "ronly")
    os.makedirs(out)
    sel = backup.selected(files, ["Docs/sub/deep.txt"])
    check("review5-parents-selected", [e["p"] for e in sel] == ["Docs", "Docs/sub", "Docs/sub/deep.txt"],
          [e["p"] for e in sel])
    backup.do_restore(repo, sel, out)
    check("review5-parent-mode-kept", stat.S_IMODE(os.stat(os.path.join(out, "Docs/sub")).st_mode) == 0o750)


def main():
    phrase_cases()
    left_out_cases()
    chat_cases()
    disk = os.path.join(BASE, "usb")
    os.makedirs(disk)
    # a home with a bit of everything
    put("Notes/dentist.md", f"# Dentist\nTuesday 17:00 {MARK}\n")
    put("Documents/tax.txt", f"tax {MARK}\n" * 1000)
    big = os.urandom(9 << 20) + MARK.encode()        # three pieces
    put("Pictures/big.jpg", big)
    put(".ssh/id_ed25519", f"KEY {MARK}\n", 0o600)
    put(".config/osyr/ai.json", f'{{"key": "{MARK}"}}', 0o600)
    put(".local/share/osyr/passwords/vault.age", b"age-sealed" + os.urandom(100), 0o600)
    put(".local/share/osyr/chats/1.json", f'["{MARK}"]')
    put(".local/share/osyr/sync/keys.json", "device identity")
    put(".cache/thing", "cache")
    put("bench-models/model.gguf", os.urandom(4096))
    put("Projects/run.sh", "#!/bin/sh\necho hi\n", 0o755)
    put("empty.txt", "")
    os.makedirs(os.path.join(HOME, "Empty folder"))
    os.symlink("Notes/dentist.md", os.path.join(HOME, "dentist-link"))
    t = 1_700_000_000_000_000_000
    os.utime(os.path.join(HOME, "Documents/tax.txt"), ns=(t, t))

    r = backup.now(ns(where=disk)).as_dict()
    check("first-backup-ok", r["ok"] and r["data"].get("key_made") is True, r)
    check("first-backup-phrase-reminder", "key show" in (r.get("hint") or ""), r.get("hint"))
    check("key-file-private", stat.S_IMODE(os.stat(backup.KEY_FILE).st_mode) == 0o600
          and stat.S_IMODE(os.stat(backup.KEY_DIR).st_mode) == 0o700)
    raw = all_bytes(disk)
    check("disk-holds-no-plaintext", MARK.encode() not in raw and b"dentist" not in raw and b"Notes" not in raw,
          "found readable bytes")
    secret, _ = backup.load_key()
    check("disk-holds-no-key", secret not in raw and secret.hex().encode() not in raw)
    k = backup.Keys(secret)
    repo = backup.Repo(os.path.join(disk, backup.TOP), k)
    snap1 = repo.snapshots()[-1]
    paths = {e["p"] for e in repo.snapshot(snap1)["files"]}
    for p in ("Notes/dentist.md", ".ssh/id_ed25519", ".config/osyr/ai.json", ".local/share/osyr/passwords/vault.age",
              ".local/share/osyr/chats/1.json", "Projects/run.sh", "empty.txt", "Empty folder", "dentist-link"):
        check(f"in-backup-{p}", p in paths, sorted(paths))
    for p in (".local/share/osyr/sync/keys.json", ".cache/thing", "bench-models/model.gguf",
              ".config/osyr/backup/key.json"):
        check(f"not-in-backup-{p}", p not in paths)

    # dedup: nothing changed -> nothing new; a copy of the big picture -> no new piece
    packs_before = len(os.listdir(repo.p("index")))
    r2 = backup.now(ns(where=disk)).as_dict()
    check("second-backup-ok", r2["ok"], r2)
    check("unchanged-reads-nothing-new", r2["data"].get("new_bytes", 1 << 20) < 4096, r2["data"])
    put("Pictures/copy-of-big.jpg", big)
    r3 = backup.now(ns(where=disk)).as_dict()
    check("copy-stored-once", r3["ok"] and r3["data"]["new_bytes"] < 4096, r3["data"])
    check("few-packs", len(os.listdir(repo.p("index"))) <= packs_before + 2, os.listdir(repo.p("index")))

    # list, files, status
    li = backup.list_(ns(where=disk)).as_dict()
    check("list-three", li["ok"] and len(li["data"]["snapshots"]) == 3, li)
    fi = backup.files(ns(where=disk, words=["dentist"])).as_dict()
    check("files-finds-note", fi["ok"] and any(f["path"] == "~/Notes/dentist.md" for f in fi["data"]["files"]), fi)
    st = backup.status(ns()).as_dict()
    check("status-last", st["ok"] and disk in st["data"]["last"] and st["data"]["phrase_shown"] is False, st)

    v = backup.verify(ns(where=disk)).as_dict()
    check("verify-ok", v["ok"], v)

    # restore one file: the person's question first
    os.unlink(os.path.join(HOME, "Notes/dentist.md"))
    q = backup.restore(ns(where=disk, only=["Notes/dentist.md"])).as_dict()
    check("restore-asks", q["code"] == "CONFIRM_REQUIRED" and q["confirm"] and "1 files" in (q["hint"] or ""), q)
    check("restore-asked-nothing-done", not os.path.exists(os.path.join(HOME, "Notes/dentist.md")))
    bad = backup.restore(ns(where=disk, only=["Notes/dentist.md"], confirm="000000000000")).as_dict()
    check("restore-wrong-token-asks-again", bad["code"] == "CONFIRM_REQUIRED", bad)
    ok = backup.restore(ns(where=disk, only=["~/Notes/dentist.md"], confirm=None)).as_dict()
    ok = backup.restore(ns(where=disk, only=["~/Notes/dentist.md"], confirm=ok["confirm"])).as_dict()
    check("restore-one-file", ok["ok"] and open(os.path.join(HOME, "Notes/dentist.md")).read().startswith("# Dentist"),
          ok)
    # by its bare name, over a changed copy: the changed one is kept aside
    put("Notes/dentist.md", "changed here")
    q = backup.restore(ns(where=disk, only=["dentist.md"])).as_dict()
    check("restore-bare-name-asks", q["code"] == "CONFIRM_REQUIRED" and q["data"]["replace"] == 1, q)
    ok = backup.restore(ns(where=disk, only=["dentist.md"], confirm=q["confirm"])).as_dict()
    aside = ok["data"].get("aside") or ""
    kept = os.path.join(aside, "Notes/dentist.md")
    check("restore-keeps-aside", ok["ok"] and os.path.isfile(kept) and open(kept).read() == "changed here", ok)
    nothing = backup.restore(ns(where=disk, only=["Notes/dentist.md"])).as_dict()
    check("restore-same-nothing-asked", nothing["ok"] and nothing["data"].get("restored") == 0, nothing)
    miss = backup.restore(ns(where=disk, only=["nowhere.txt"])).as_dict()
    check("restore-nothing-matches", miss["code"] == "BACKUP_NOTHING_MATCHES", miss)

    # a new install: the phrase typed, everything restored into an empty home
    phrase = backup.phrase_of(secret)
    os.unlink(backup.KEY_FILE)
    nk = backup.list_(ns(where=disk)).as_dict()
    check("no-key-told", nk["code"] == "BACKUP_NO_KEY" and "key enter" in nk["hint"], nk)
    backup.save_key(backup.secret_of(phrase), True)
    new_home = os.path.join(BASE, "newhome")
    os.makedirs(new_home)
    q = backup.restore(ns(where=disk, snapshot=snap1, to=new_home)).as_dict()
    check("full-restore-asks", q["code"] == "CONFIRM_REQUIRED", q)
    ok = backup.restore(ns(where=disk, snapshot=snap1, to=new_home, confirm=q["confirm"])).as_dict()
    check("full-restore-ok", ok["ok"], ok)
    want = tree(HOME, skip=(".cache", ".local/state/osyr/tools.log", ".local/state/osyr/backup",
                            ".local/state/osyr/backup.json", ".local/share/osyr/sync", "bench-models/model.gguf",
                            ".config/osyr/backup", ".local/share/osyr/backup-aside", "Pictures/copy-of-big.jpg"))
    got = tree(new_home)
    diff = sorted(set(want.items()) ^ set(got.items()))
    check("full-restore-round-trip", not diff, diff[:6])
    check("round-trip-mode-kept", stat.S_IMODE(os.stat(os.path.join(new_home, "Projects/run.sh")).st_mode) == 0o755)
    check("round-trip-secret-mode-kept",
          stat.S_IMODE(os.stat(os.path.join(new_home, ".ssh/id_ed25519")).st_mode) == 0o600)
    check("round-trip-time-kept", os.stat(os.path.join(new_home, "Documents/tax.txt")).st_mtime_ns == t)
    check("round-trip-link", os.readlink(os.path.join(new_home, "dentist-link")) == "Notes/dentist.md")
    check("round-trip-no-temp", not any(n.endswith(".osyr-restore") for n in got))

    # another key, and tampering
    backup.save_key(os.urandom(32), True)
    wk = backup.list_(ns(where=disk)).as_dict()
    check("other-key-told", wk["code"] == "BACKUP_NOT_FOUND" and "key enter" in wk["hint"], wk)
    other = backup.Repo(os.path.join(disk, backup.TOP), backup.Keys(os.urandom(32)))
    other.path = repo.path
    try:
        other.check()
        check("wrong-key-refused", False)
    except backup.Bad as e:
        check("wrong-key-refused", e.code == "BACKUP_WRONG_KEY", e.code)
    backup.save_key(secret, True)
    idx = repo.index()
    pid = next(e["c"][1] for e in repo.snapshot(snap1)["files"] if e["p"] == "Pictures/big.jpg")
    pack, off, ln = idx[pid]
    pp = repo.pack_path(pack)
    with open(pp, "rb") as f:
        data = bytearray(f.read())
    data[off + 40] ^= 1
    with open(pp, "wb") as f:
        f.write(bytes(data))
    v = backup.verify(ns(where=disk)).as_dict()
    check("verify-finds-damage", v["code"] == "BACKUP_DAMAGED" and "Pictures/big.jpg" in v["data"].get("damaged", []),
          v)
    data[off + 40] ^= 1
    with open(pp, "wb") as f:
        f.write(bytes(data))
    sp = repo.p("snapshots", snap1)
    with open(sp, "rb") as f:
        s = bytearray(f.read())
    s[-3] ^= 1
    with open(sp, "wb") as f:
        f.write(bytes(s))
    try:
        repo.snapshot(snap1)
        check("snapshot-tamper-refused", False)
    except backup.Bad as e:
        check("snapshot-tamper-refused", e.code == "BACKUP_DAMAGED")
    s[-3] ^= 1
    with open(sp, "wb") as f:
        f.write(bytes(s))
    # a snapshot put in another's place does not open under the other name
    os.rename(sp, sp[:-4] + "0000")
    try:
        repo.snapshot(snap1[:-4] + "0000")
        check("snapshot-rename-refused", False)
    except backup.Bad:
        check("snapshot-rename-refused", True)
    os.rename(sp[:-4] + "0000", sp)

    # an interrupted backup: an index whose pack never arrived is ignored, its pieces stored again
    junk = "ab" * 16
    backup.write_file(repo.p("index", junk), k.seal(json.dumps({"f" * 32: [0, 10]}).encode(),
                                                     b"index:" + junk.encode()))
    check("half-pack-ignored", "f" * 32 not in repo.index())
    os.unlink(repo.p("index", junk))

    # forget: asked; frees packs no snapshot uses; never the last one
    snaps = repo.snapshots()
    q = backup.forget(ns(where=disk, snapshot=snaps[0])).as_dict()
    check("forget-asks", q["code"] == "CONFIRM_REQUIRED" and q["confirm"], q)
    check("forget-asked-nothing-done", repo.snapshots() == snaps)
    ok = backup.forget(ns(where=disk, snapshot=snaps[0], confirm=q["confirm"])).as_dict()
    check("forget-ok", ok["ok"] and repo.snapshots() == snaps[1:], ok)
    v = backup.verify(ns(where=disk)).as_dict()
    check("verify-after-forget", v["ok"], v)
    for sn in repo.snapshots()[:-1]:
        q = backup.forget(ns(where=disk, snapshot=sn)).as_dict()
        backup.forget(ns(where=disk, snapshot=sn, confirm=q["confirm"]))
    last = backup.forget(ns(where=disk, snapshot="latest")).as_dict()
    check("forget-never-last", last["code"] == "BACKUP_LAST_ONE", last)
    v = backup.verify(ns(where=disk)).as_dict()
    check("verify-after-forgetting-all-but-one", v["ok"], v)

    with backup.Lock(repo):
        try:
            with backup.Lock(repo):
                check("lock-refuses-second", False)
        except backup.Bad as e:
            check("lock-refuses-second", e.code == "BACKUP_BUSY")

    # the phrase is the person's: never without a terminal, never in JSON
    ks = backup.key(argparse.Namespace(what="show", json=True)).as_dict()
    check("key-show-user-only", ks["code"] == "USER_ONLY" and phrase not in json.dumps(ks), ks)
    _euid = os.geteuid
    os.geteuid = lambda: 0   # (sudo osyr backup key show)
    try:
        kr = backup.key(argparse.Namespace(what="show", json=False)).as_dict()
    finally:
        os.geteuid = _euid
    check("key-as-root-refused", kr["code"] == "NOT_AS_ROOT" and "without sudo" in json.dumps(kr), kr)

    # not connected: a scheduled run is skipped, a normal one fails
    sk = backup.now(ns(where="NOSUCHDISK", scheduled=True)).as_dict()
    check("scheduled-missing-disk-skipped", sk["ok"] and sk["code"] == "SKIPPED", sk)
    nd = backup.now(ns(where="NOSUCHDISK")).as_dict()
    check("missing-disk-fails", nd["code"] == "DISK_NOT_CONNECTED", nd)

    review_cases()

    keys_en = set(backup.TEXTS["en"])
    for lg in ("es", "fr", "ca", "de", "it", "pt"):
        check(f"texts-{lg}", set(backup.TEXTS[lg]) == keys_en, keys_en ^ set(backup.TEXTS[lg]))

    print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
