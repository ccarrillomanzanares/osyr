#!/usr/bin/env python3
"""OSYR — the installer's security (docs/SECURITY-PLAN.md 3.2 and 3.1, the small way): the passphrase rule, the
recovery key, the LUKS parameters, the /home line and crypttab it writes, the system's personal state on the
encrypted /home (osyr/privstate.py) and what `osyr update image` does with both (osyr/image.py).

Usage: python3 -B tests/install_cases.py     prints the cases that fail; exit code 1 if any.
No root, no disk: a pretend cryptsetup records what it is given, folders in a temporary place stand for the roots
and the store, and binding is a function the test replaces. What needs a real disk (LUKS, mounts, the boot order) is
in tests/run.py's install part.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-install-"))
os.environ.update(OSYR_UPDATE_ROOT=TMP, OSYR_UPDATE_STATE=TMP, OSYR_UPDATE_SRC=os.path.join(TMP, "src"))
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
from osyr import image, privstate, warmup  # noqa: E402
from osyr import multiuser as mu  # noqa: E402

FAILED, COUNT = [], [0]
ME = os.getuid()


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


def write(root, rel, text="", mode=None):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    if mode is not None:
        os.chmod(p, mode)
    return p


inst = load("osyr_install", os.path.join(OVERLAY, "usr", "bin", "osyr-install"))
SRC = open(os.path.join(OVERLAY, "usr", "bin", "osyr-install")).read()


# --- the passphrase ---------------------------------------------------------------------------------------------

def passphrase_cases():
    check("min-is-12", inst.MIN_PASSPHRASE == 12)
    for p in ("short-one", "aaaaaaaaaaaaaaa", "abababababababab", "abcabcabcabcabc", "osyrosyrosyr1", "Password1234!",
              "qwertyuiop123", "1234567890abcd", "osyr-osyr-2026", "carolcarol-osyr", "zyxwvutsrq0987"):
        check(f"refused {p!r}", inst.passphrase_problem(p, ["carol"]) is not None)
    for p in ("tea kettle river lamp", "correct horse battery", "my dog likes rain", "Ühlenbruch Ofen Möwe",
              "osyr and the green bicycle"):
        check(f"accepted {p!r}", inst.passphrase_problem(p, ["carol"]) is None, inst.passphrase_problem(p, ["carol"]))
    msg = inst.passphrase_problem("short")
    check("short-says-the-number-and-words", "12" in msg and "words" in msg, msg)
    check("no-character-class-rule", inst.passphrase_problem("onlylowercaseletterswords") is None)
    check("prompt-says-household", "belongs to the" in SRC and "household" in SRC and "everyone who starts this computer" in SRC)
    check("recovery-key-for-the-administrator", "for the administrator of this computer" in SRC)


# --- the recovery key ---------------------------------------------------------------------------------------------

def recovery_cases():
    keys = {inst.new_recovery_key() for _ in range(200)}
    k = next(iter(keys))
    groups = k.split("-")
    check("key-shape", len(groups) == inst.RECOVERY_GROUPS and all(len(g) == inst.RECOVERY_GROUP for g in groups), k)
    check("key-alphabet", all(c in inst.RECOVERY_ALPHABET for g in groups for c in g), k)
    check("key-no-lookalikes", not set("0o1li") & set(inst.RECOVERY_ALPHABET))
    import math
    bits = inst.RECOVERY_GROUPS * inst.RECOVERY_GROUP * math.log2(len(inst.RECOVERY_ALPHABET))
    check("key-over-128-bits", bits > 128, bits)
    check("keys-differ", len(keys) == 200)
    # written to a new file, 0600; never over an existing file or through a link
    path = os.path.join(TMP, "rk")
    inst.write_recovery_key(path, k)
    check("key-file-0600", stat.S_IMODE(os.stat(path).st_mode) == 0o600 and open(path).read() == k + "\n")
    try:
        inst.write_recovery_key(path, k)
        check("key-file-not-overwritten", False)
    except FileExistsError:
        check("key-file-not-overwritten", True)
    os.symlink(os.path.join(TMP, "elsewhere"), os.path.join(TMP, "rk-link"))
    try:
        inst.write_recovery_key(os.path.join(TMP, "rk-link"), k)
        check("key-file-not-through-a-link", False)
    except OSError:
        check("key-file-not-through-a-link", not os.path.exists(os.path.join(TMP, "elsewhere")))
    # shown, then one group typed back; wrong answers show it again; 'cancel' stops
    answers = []
    real_ask, real_below = inst.ask, inst.secrets.randbelow
    inst.secrets.randbelow = lambda n: 2
    try:
        prompts = []
        inst.ask = lambda prompt: (prompts.append(prompt), answers.pop(0))[1]
        for given, want in ((["", "nope", groups[2]], True), ([groups[2].upper(), " " + groups[2], groups[2]], True),
                            (["cancel"], False), (["x", "y", groups[2].upper()], False)):
            answers[:] = given
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                got = inst.show_recovery_key(k)
            check(f"key-confirm-{given}", got is want and k in out.getvalue() and "group number 3" in prompts[-1]
                  and "lowercase" in prompts[-1] and "lowercase, with the dashes" in out.getvalue(), out.getvalue()[-200:])
    finally:
        inst.ask, inst.secrets.randbelow = real_ask, real_below


# --- cryptsetup: named parameters, keys never on a command line ------------------------------------------------------

def luks_cases():
    bin_ = os.path.join(TMP, "bin")
    log = os.path.join(TMP, "cryptsetup.log")
    write(bin_, "cryptsetup", f"""#!/usr/bin/env python3
import sys, json
args = sys.argv[1:]
keyfile = None
if args[0] == "luksAddKey":
    keyfile = open(args[-1]).read()
with open({log!r}, "a") as f:
    f.write(json.dumps({{"args": args, "stdin": sys.stdin.read(), "keyfile": keyfile}}) + "\\n")
""", 0o755)
    old = os.environ["PATH"]
    os.environ["PATH"] = bin_ + os.pathsep + old
    try:
        inst.luks_format("/dev/fake4", "tea kettle river lamp", "bcdef-ghjkn-prstu-vx234-56789-bcdef")
    finally:
        os.environ["PATH"] = old
    import json
    calls = [json.loads(line) for line in open(log)]
    fmt, add = calls[0], calls[1]
    a = fmt["args"]
    check("format-named-parameters", a[0] == "luksFormat" and a[a.index("--cipher") + 1] == "aes-xts-plain64"
          and a[a.index("--key-size") + 1] == "512" and a[a.index("--pbkdf") + 1] == "argon2id"
          and a[a.index("--type") + 1] == "luks2" and "--label" in a, a)
    check("format-no-memory-forced", "--pbkdf-memory" not in a and "--iter-time" not in a)
    check("format-key-on-stdin", fmt["stdin"] == "tea kettle river lamp")
    check("addkey-existing-on-stdin-new-from-pipe", add["args"][0] == "luksAddKey" and add["stdin"] == "tea kettle river lamp"
          and add["keyfile"] == "bcdef-ghjkn-prstu-vx234-56789-bcdef" and add["args"][-1].startswith("/dev/fd/"), add)
    check("keys-never-in-argv", not any("kettle" in w or "bcdef-" in w for c in calls for w in c["args"]))
    check("no-key-file-written", not any(n.startswith(("rk.", "recovery")) for n in os.listdir(TMP)))


# --- what the installer writes on the new root ------------------------------------------------------------------------

def root_cases():
    for enc in (True, False):
        r = os.path.join(TMP, f"root-{enc}")
        write(r, "etc/fstab", "")
        write(r, "etc/passwd", "root:x:0:0::/root:/bin/sh\nosyr:x:1000:1000::/home/osyr:/bin/bash\nana:x:1001:1001::/home/ana:/bin/bash\n")
        write(r, "etc/group", "root:x:0:\nwheel:x:10:osyr,ana,root\n")
        os.makedirs(os.path.join(r, "etc", "osyr"), exist_ok=True)
        inst.INSTALL_INFO = "/etc/osyr/install.conf"
        inst.configure_root(r, 0x1234, "uuid-home", {"model": "M"}, enc)
        fstab = open(os.path.join(r, "etc", "fstab")).read()
        check(f"fstab-nosuid-nodev-{enc}", fstab.split()[1:4] == ["/home", "ext4", "defaults,nosuid,nodev"]
              and "noexec" not in fstab, fstab)
        rec = open(os.path.join(r, "etc", "osyr", "install.conf")).read()
        check(f"record-admins-{enc}", "ADMINS=osyr,ana\n" in rec, rec)
        if enc:
            ct = open(os.path.join(r, "etc", "crypttab")).read()
            line = [l for l in ct.splitlines() if l.startswith("home ")][0]
            check("crypttab-no-discard", "discard" not in line and "luks" in line and "tries=0" in line, line)
    check("mkfs-encrypt-feature", '"-O", "encrypt", "-b", "4096"' in SRC)
    from osyr import diskcrypt
    check("one-parameter-set", diskcrypt.format_options()[:6] == ["--type", "luks2", "--cipher", "aes-xts-plain64", "--key-size", "512"]
          and diskcrypt.pbkdf_options()[:2] == ["--pbkdf", "argon2id"] and "diskcrypt.format_options()" in SRC
          and "diskcrypt.pbkdf_options()" in SRC and "argon2id" not in SRC.split("def luks_format")[1].split("def private_places")[0])
    check("admins-default", inst.admins(os.path.join(TMP, "nothing-here")) == ["osyr"])
    # the first person named at install is the record's administrator; no automatic login is written
    r = os.path.join(TMP, "root-person")
    write(r, "etc/fstab", "")
    write(r, "etc/passwd", "root:x:0:0::/root:/bin/sh\n")
    write(r, "etc/group", "root:x:0:\n")
    os.makedirs(os.path.join(r, "etc", "osyr"), exist_ok=True)
    um = os.umask(0o077)   # (an installer started from a shell with umask 077: the record must still be readable)
    try:
        inst.configure_root(r, 0x1234, "uuid-home", {"model": "M"}, True, "ana")
    finally:
        os.umask(um)
    check("record-readable-by-everyone", stat.S_IMODE(os.stat(os.path.join(r, "etc/osyr/install.conf")).st_mode) == 0o644)
    rec = open(os.path.join(r, "etc", "osyr", "install.conf")).read()
    check("record-admins-person", "ADMINS=ana\n" in rec and "LOGIN_USER" not in rec and "AUTOLOGIN" not in rec.upper(), rec)
    check("machine-flags-folder", stat.S_IMODE(os.stat(os.path.join(r, "var/lib/osyr")).st_mode) == 0o755)
    check("journal-folder-as-tmpfiles", stat.S_IMODE(os.stat(os.path.join(r, "var/log/journal")).st_mode) == 0o2755)
    check("journal-folder-group", "chown(path, 0, gid)" in SRC and 'f[0] == "systemd-journal"' in SRC)


def main_cases():
    """--passphrase-file needs --recovery-key-file (a new file) and a passphrase that holds; nothing is touched before."""
    pp = write(TMP, "pp-weak", "osyrosyr1234\n")
    good = write(TMP, "pp-good", "tea kettle river lamp\n")
    existing = write(TMP, "rk-there", "x")
    fake_disk = {"name": "vdb", "path": "/dev/vdb", "size": str(64 * 10 ** 9), "unusable": None, "children": []}
    keep = (inst.disks, inst.install, inst.factory_problem, inst.needed_space, os.geteuid, inst.shutil.which, inst.BOOT)
    installed = []
    PHRASE = mu.phrase_of(bytes(range(32)))
    inst.disks = lambda: [dict(fake_disk)]
    inst.install = lambda *a, **k: (installed.append((a, k)), PHRASE)[1]
    upw = write(TMP, "user-pw", "blue garden under snow\n")
    weak_upw = write(TMP, "user-pw-weak", "short\n")
    who = ["--user", "ana", "--user-password-file", upw, "--user-phrase-file"]
    inst.factory_problem = lambda: None
    inst.needed_space = lambda d: None
    inst.shutil.which = lambda t: "/bin/" + t
    boot = os.path.join(TMP, "boot")
    for f in ("boot.img", "core-pc.img", "bootx64.efi"):
        write(boot, f, "x")
    inst.BOOT = boot
    os.geteuid = lambda: 0
    inst.INSTALL_INFO = os.path.join(TMP, "no-record")
    try:
        for label, extra, want_rc, want in (
                ("weak", ["--passphrase-file", pp, "--recovery-key-file", os.path.join(TMP, "rk-a")], 1, "too easy"),
                ("no-key-file", ["--passphrase-file", good], 1, "--recovery-key-file"),
                ("key-file-exists", ["--passphrase-file", good, "--recovery-key-file", existing], 1, "already exists"),
                ("no-user", ["--passphrase-file", good, "--recovery-key-file", os.path.join(TMP, "rk-c")], 1, "--user NAME"),
                ("bad-user", ["--passphrase-file", good, "--recovery-key-file", os.path.join(TMP, "rk-d"), "--user", "Ana.B",
                              "--user-password-file", upw, "--user-phrase-file", os.path.join(TMP, "ph-d")], 1, "not accepted"),
                ("system-user", ["--passphrase-file", good, "--recovery-key-file", os.path.join(TMP, "rk-d"), "--user", "root",
                                 "--user-password-file", upw, "--user-phrase-file", os.path.join(TMP, "ph-d")], 1, "system"),
                ("weak-user-pw", ["--passphrase-file", good, "--recovery-key-file", os.path.join(TMP, "rk-d"), "--user", "ana",
                                  "--user-password-file", weak_upw, "--user-phrase-file", os.path.join(TMP, "ph-d")], 1, "files"),
                ("phrase-file-exists", ["--passphrase-file", good, "--recovery-key-file", os.path.join(TMP, "rk-d"), *who,
                                        existing], 1, "already exists"),
                ("no-phrase-file", ["--passphrase-file", good, "--recovery-key-file", os.path.join(TMP, "rk-d"), "--user", "ana",
                                    "--user-password-file", upw], 1, "--user-phrase-file"),
                ("ok", ["--passphrase-file", good, "--recovery-key-file", os.path.join(TMP, "rk-b"), *who,
                        os.path.join(TMP, "ph-b")], 0, "recovery key is in")):
            installed.clear()
            sys.argv = ["osyr-install", "--disk", "/dev/vdb", "--confirm", "vdb", *extra]
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = inst.main()
            said = out.getvalue() + err.getvalue()
            check(f"main-{label}", rc == want_rc and want in said and bool(installed) == (rc == 0), f"{rc} {said[-300:]}")
        key = open(os.path.join(TMP, "rk-b")).read().strip()
        check("main-key-given-to-install", installed and installed[0][1].get("recovery") == key, str(installed)[:200])
        check("main-key-not-printed", key not in said)
        check("main-person-given-to-install", installed and installed[0][1].get("person") == ("ana", "blue garden under snow"),
              str(installed)[:200])
        ph = os.path.join(TMP, "ph-b")
        check("main-phrase-to-new-file", open(ph).read().strip() == PHRASE and stat.S_IMODE(os.stat(ph).st_mode) == 0o600)
        check("main-phrase-not-printed", PHRASE not in said and "blue garden" not in said)
        check("main-says-password-at-start", "ana's password" in said, said[-300:])
        check("main-osyr-name-allowed", inst.name_problem("osyr") is None and inst.name_problem("root") is not None
              and inst.name_problem("osyr-x") is not None)
        # interactive: only the user name and the password are asked
        asked, secrets_asked = [], []
        real_ask, real_rp = inst.ask, inst.read_password
        inst.ask = lambda prompt: (asked.append(prompt), "ana")[1]
        inst.read_password = lambda prompt: (secrets_asked.append(prompt), "blue garden under snow")[1]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                got = inst.ask_person()
        finally:
            inst.ask, inst.read_password = real_ask, real_rp
        check("asks-only-name-and-password", got == ("ana", "blue garden under snow") and len(asked) == 1
              and len(secrets_asked) == 2 and "user name" in asked[0], (asked, secrets_asked))
    finally:
        inst.disks, inst.install, inst.factory_problem, inst.needed_space, os.geteuid, inst.shutil.which, inst.BOOT = keep


# --- the personal state on the encrypted /home (osyr/privstate.py) ----------------------------------------------------

def tree(name):
    r = os.path.join(TMP, name)
    write(r, "var/lib/iwd/HomeNet.psk", "[Security]\nPassphrase=x\n", 0o600)
    write(r, "var/lib/bluetooth/AA:BB/info", "key", 0o600)
    write(r, "var/spool/cron/crontabs/osyr", "* * * * * true\n", 0o600)
    write(r, "var/log/journal/abc/system.journal", "J1")
    write(r, "var/cache/private/osyr-llama/slots/prefix-u1000-aaaa.bin", "S")
    os.symlink("system.journal", os.path.join(r, "var/log/journal/abc/link"))
    os.chmod(os.path.join(r, "var/lib/iwd"), 0o700)
    return r


def privstate_cases():
    r = tree("ps-root")
    store = os.path.join(TMP, "ps-home", ".osyr-state")
    os.makedirs(os.path.dirname(store))
    bound, said = [], []
    n = privstate.setup(root=r, store=store, owner=ME, mounts={}, do_bind=lambda s, t: bound.append((s, t)),
                        say=said.append)
    check("setup-all-done", n == 0, said)
    check("setup-binds-every-place", [t for _, t in bound] == [os.path.join(r, p) for p, _ in privstate.PLACES], bound)
    check("store-closed", stat.S_IMODE(os.stat(store).st_mode) == 0o700
          and stat.S_IMODE(os.stat(os.path.join(store, privstate.HOMEKEYS)).st_mode) == 0o700
          and os.listdir(os.path.join(store, privstate.HOMEKEYS)) == [])
    check("moved-into-store", open(os.path.join(store, "iwd", "HomeNet.psk")).read().startswith("[Security]")
          and os.listdir(os.path.join(store, "llama-cache", "slots")) == []   # (saved prompts dropped, not moved)
          and os.readlink(os.path.join(store, "journal", "abc", "link")) == "system.journal")
    check("modes-kept", stat.S_IMODE(os.stat(os.path.join(store, "iwd")).st_mode) == 0o700
          and stat.S_IMODE(os.stat(os.path.join(store, "iwd", "HomeNet.psk")).st_mode) == 0o600)
    check("clear-copies-gone", all(os.listdir(os.path.join(r, p)) == [] for p, _ in privstate.PLACES),
          {p: os.listdir(os.path.join(r, p)) for p, _ in privstate.PLACES})
    check("nothing-personal-said", not any("HomeNet" in s or "prefix-u" in s for s in said), said)
    # a later start: something written in clear while not bound is added, nothing in the store replaced; a clear
    # file that differs from the store's is kept whole beside it, and said
    write(r, "var/lib/iwd/HomeNet.psk", "OLD", 0o600)
    write(r, "var/lib/iwd/Cafe.psk", "new", 0o600)
    bound.clear()
    said.clear()
    n = privstate.setup(root=r, store=store, owner=ME, mounts={}, do_bind=lambda s, t: bound.append((s, t)), say=said.append)
    check("merge-keeps-store", open(os.path.join(store, "iwd", "HomeNet.psk")).read().startswith("[Security]")
          and open(os.path.join(store, "iwd", "Cafe.psk")).read() == "new" and os.listdir(os.path.join(r, "var/lib/iwd")) == [])
    kept = [n_ for n_ in os.listdir(store) if n_.startswith("iwd.from-clear-")]
    check("differing-clear-copy-kept", len(kept) == 1 and open(os.path.join(store, kept[0], "HomeNet.psk")).read() == "OLD"
          and any("differ" in l and "iwd" in l for l in said), (kept, said))
    # the same again (identical copies): nothing more kept
    write(r, "var/lib/iwd/Cafe.psk", "new", 0o600)
    privstate.setup(root=r, store=store, owner=ME, mounts={}, do_bind=lambda s, t: None, say=said.append)
    check("identical-clear-copy-not-kept", len([n_ for n_ in os.listdir(store) if n_.startswith("iwd.from-clear-")]) == 1)
    # already bound from /home's device: left alone; something else mounted there: left alone and counted
    bound.clear()
    home_dir = os.path.dirname(store)
    table = {"/" + p: "/dev/mapper/home" for p, _ in privstate.PLACES}
    table[home_dir] = "/dev/mapper/home"
    check("bound-places-left-alone", privstate.setup(root=r, store=store, owner=ME, mounts=table,
                                                     do_bind=lambda s, t: bound.append((s, t)), say=said.append) == 0
          and bound == [])
    table["/var/lib/iwd"] = "/dev/sdz1"
    check("foreign-mount-counted", privstate.setup(root=r, store=store, owner=ME, mounts=table,
                                                   do_bind=lambda s, t: bound.append((s, t)), say=said.append) == 1
          and bound == [] and any("something else" in l for l in said))
    # shutdown: journald lets go before the journal is unbound; a failed unbind is said and counted
    events, lines = [], []

    class P:
        def __init__(self, rc):
            self.returncode, self.stdout, self.stderr = rc, "", "busy" if rc else ""
    got = privstate.stop(root="/", mounts={"/" + p: "/dev/mapper/home" for p, _ in privstate.PLACES},
                         journal_step=lambda w: events.append("journal " + w), say=lines.append,
                         umount=lambda path: (events.append("umount " + path), P(1 if path == "/var/lib/iwd" else 0))[1])
    check("stop-relinquish-before-journal-umount", events.index("journal relinquish-var") == events.index("umount /var/log/journal") - 1
          and len([e for e in events if e.startswith("umount")]) == len(privstate.PLACES), events)
    check("stop-failure-said", got == 1 and any("iwd" in l and "busy" in l for l in lines), lines)
    # the main entry: setup's failures do not fail the unit (its stop must still run)
    check("main-setup-exits-0", "setup()\n    return 0" in open(privstate.__file__).read())
    # the first move on an updated installation notes that the other slot may still hold copies
    rm = os.path.join(TMP, "ps-mark")
    write(rm, "etc/osyr/install.conf", "ENCRYPTED=yes\nSLOT=b\n")
    privstate.mark_other_slot(rm)
    check("other-slot-marked", open(privstate.other_slot_marker(rm)).read() == "a\n")
    # stopped half way (store folder made, not renamed): done again from the start
    r2 = tree("ps-half")
    store2 = os.path.join(TMP, "ps-home2", ".osyr-state")
    os.makedirs(os.path.join(store2, "iwd.new", "junk"), mode=0o700)
    os.chmod(store2, 0o700)
    privstate.setup(root=r2, store=store2, owner=ME, mounts={}, do_bind=lambda s, t: None, say=said.append)
    check("half-way-redone", os.listdir(os.path.join(store2, "iwd")) == ["HomeNet.psk"] and not os.path.exists(store2 + "/iwd.new"))
    # refusals: a store that is a link or someone else's; a place that is a link; /home not mounted
    r3 = tree("ps-refuse")
    os.symlink(os.path.join(TMP, "evil"), os.path.join(TMP, "ps-link-store"))
    check("store-link-refused", privstate.setup(root=r3, store=os.path.join(TMP, "ps-link-store"), owner=ME, mounts={},
                                                do_bind=lambda s, t: None, say=said.append) == len(privstate.PLACES)
          and os.listdir(os.path.join(r3, "var/lib/iwd")) == ["HomeNet.psk"])
    other = os.path.join(TMP, "ps-other-store")
    os.mkdir(other, 0o700)
    check("store-not-the-systems-refused", privstate.setup(root=r3, store=other, owner=ME + 1, mounts={},
                                                           do_bind=lambda s, t: None, say=said.append) == len(privstate.PLACES))
    r4 = tree("ps-linkplace")
    import shutil
    shutil.rmtree(os.path.join(r4, "var/lib/bluetooth"))
    os.symlink("/tmp", os.path.join(r4, "var/lib/bluetooth"))
    got = []
    n = privstate.setup(root=r4, store=os.path.join(TMP, "ps-home4"), owner=ME, mounts={},
                        do_bind=lambda s, t: got.append(t), say=said.append)
    check("place-link-left-alone", n == 1 and os.path.join(r4, "var/lib/bluetooth") not in got and len(got) == 4)
    lines = []
    check("home-not-mounted-nothing-done", privstate.setup(root="/", store=os.path.join(TMP, "nohome", ".osyr-state"),
                                                           mounts={"/": "/dev/sda2"}, say=lines.append) == len(privstate.PLACES)
          and not os.path.exists(os.path.join(TMP, "nohome")) and "not mounted" in lines[0], lines)
    # a place that does not exist yet is made (the model's cache before its first start)
    r5 = os.path.join(TMP, "ps-empty")
    os.makedirs(r5)
    got = []
    privstate.setup(root=r5, store=os.path.join(TMP, "ps-home5"), owner=ME, mounts={},
                    do_bind=lambda s, t: got.append(t), say=said.append)
    check("missing-places-made", len(got) == len(privstate.PLACES)
          and stat.S_IMODE(os.stat(os.path.join(r5, "var/cache/private")).st_mode) == 0o700)
    # fill (the installer): the journal's folder without what is in it
    r6 = tree("ps-usb")
    store6 = os.path.join(TMP, "ps-home6", ".osyr-state")
    os.makedirs(os.path.dirname(store6))
    done = privstate.fill(r6, store6, names_without_contents=("journal",), owner=ME)
    check("fill-every-place", done == [n for _, n in privstate.PLACES], done)
    check("fill-journal-empty", os.listdir(os.path.join(store6, "journal")) == [])
    check("fill-wifi-there", os.listdir(os.path.join(store6, "iwd")) == ["HomeNet.psk"])
    # the record decides
    write(TMP, "rec-yes/etc/osyr/install.conf", "DATE=x\nENCRYPTED=yes\n")
    write(TMP, "rec-no/etc/osyr/install.conf", "ENCRYPTED=no\n")
    check("encrypted-yes", privstate.encrypted(os.path.join(TMP, "rec-yes")))
    check("encrypted-no", not privstate.encrypted(os.path.join(TMP, "rec-no")) and not privstate.encrypted(os.path.join(TMP, "none")))
    check("place-of", privstate.place_of("var/spool/cron/crontabs") == ("var/spool/cron", "cron")
          and privstate.place_of(warmup.SLOTS_DIR)[1] == "llama-cache" and privstate.place_of("var/lib/systemd/timesync") is None)
    check("mount-table-escapes", privstate.mount_table("/dev/x /a\\040b ext4 rw 0 0\n") == {"/a b": "/dev/x"})
    # the store is a dot-folder of root's on /home, never inside anybody's home
    check("store-is-a-dot-folder", privstate.STORE == "/home/.osyr-state")


def unit_cases():
    unit = open(os.path.join(OVERLAY, "etc/systemd/system/osyr-private-state.service")).read()
    drop = open(os.path.join(OVERLAY, "etc/systemd/system/sysinit.target.d/10-osyr-private-state.conf")).read()
    check("unit-condition", "ExecCondition=/usr/lib/osyr/osyr-private-state --check" in unit
          and "ConditionPathExists=/etc/osyr/install.conf" in unit)
    check("unit-order", "RequiresMountsFor=/home" in unit and "systemd-journal-flush.service" in unit
          and all(s in unit for s in ("iwd.service", "bluetooth.service", "crond.service", "osyr-llama.service"))
          and "DefaultDependencies=no" in unit and "ExecStop=" in unit)
    check("unit-wanted", "Wants=osyr-private-state.service" in drop)
    check("script-executable", os.access(os.path.join(OVERLAY, "usr/lib/osyr/osyr-private-state"), os.X_OK))
    p = subprocess.run([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from osyr import privstate; "
                        "privstate.INSTALL_INFO = sys.argv[2]; sys.exit(privstate.main(['--check']))",
                        os.path.join(OVERLAY, "usr/lib/osyr"), os.path.join(TMP, "rec-no/etc/osyr/install.conf")])
    check("check-says-not-encrypted", p.returncode == 1)
    check("secchecks-same-marker", __import__("osyr.secchecks", fromlist=["x"]).OTHER_SLOT_MARK == privstate.OTHER_SLOT_MARK)
    unit = open(os.path.join(OVERLAY, "etc/systemd/system/osyr-private-state.service")).read()
    check("unit-refuses-manual-stop", "RefuseManualStop=yes" in unit)
    check("install-wraps-fill-errors", "raise InstallError(f\"moving the system's personal settings" in SRC)
    check("passphrase-file-crlf", 'rstrip("\\r\\n")' in SRC)
    check("accents-warned", "accented letters" in SRC)
    check("secchecks-same-places", [p for p, _ in __import__("osyr.secchecks", fromlist=["x"]).PRIVATE_PLACES]
          == ["/" + p for p, _ in privstate.PLACES])


# --- osyr update image: the /home line, and the bound places not copied to the clear root ------------------------------

def update_cases():
    for line, want in (("/dev/mapper/home /home ext4 defaults 0 2\n", "/dev/mapper/home /home ext4 defaults,nosuid,nodev 0 2\n"),
                       ("UUID=x\t/home  ext4  defaults,nosuid 0 2\n", "UUID=x\t/home  ext4  defaults,nosuid,nodev 0 2\n"),
                       ("/dev/mapper/home /home ext4 defaults,nosuid,nodev 0 2\n", None),
                       ("x /home\n", None), ("# a /home b c\n", None), ("/dev/x /home ext4 suid,dev 0 2\n", None),
                       ("/dev/x /home ext4 noatime", "/dev/x /home ext4 noatime,nosuid,nodev")):
        got = image.home_line(line)
        check(f"home-line {line.strip()!r}", got == (want or line), repr(got))
        check(f"home-line-idempotent {line.strip()!r}", image.home_line(got) == got)

    def system(name, enc, unit):
        src, dst = os.path.join(TMP, f"up-{name}-src"), os.path.join(TMP, f"up-{name}-dst")
        write(src, "etc/osyr/install.conf", f"ENCRYPTED={'yes' if enc else 'no'}\n")
        write(src, "etc/fstab", "UUID=r / ext4 defaults 0 1\n/dev/mapper/home /home ext4 defaults 0 2\n")
        write(src, "var/lib/iwd/HomeNet.psk", "k", 0o600)
        write(src, "var/spool/cron/crontabs/osyr", "c")
        write(src, "var/lib/systemd/timesync/clock", "t")
        write(src, warmup.SLOTS_DIR + "/prefix-u1000-aaaaaaaaaaaaaaaa.bin", "S")
        write(dst, "etc/fstab", "UUID=n / ext4 defaults 0 1\n")
        write(dst, "var/lib/iwd/Stale.psk", "older copy", 0o600)   # (what an older version left on that slot)
        if enc:
            write(src, privstate.OTHER_SLOT_MARK.lstrip("/"), "b\n")
        if unit:
            write(dst, privstate.UNIT, "[Unit]\n")
        return src, dst
    keep = privstate.read_mounts
    privstate.read_mounts = lambda path="/proc/mounts": {"/" + p: "/dev/mapper/home" for p, _ in privstate.PLACES}
    try:
        for name, enc, unit, copied in (("bound", True, True, False), ("plain", False, True, True),
                                        ("going-back-to-older", True, False, True)):
            src, dst = system(name, enc, unit)
            with contextlib.redirect_stdout(io.StringIO()):
                image.migrate(src, dst, "b", None)
            there = [os.path.exists(os.path.join(dst, p)) for p in ("var/lib/iwd/HomeNet.psk", "var/spool/cron/crontabs/osyr",
                                                                    warmup.SLOTS_DIR + "/prefix-u1000-aaaaaaaaaaaaaaaa.bin")]
            check(f"update-{name}-personal-places-{'copied' if copied else 'not-copied'}", there == [copied] * 3, there)
            check(f"update-{name}-other-state-copied", os.path.exists(os.path.join(dst, "var/lib/systemd/timesync/clock")))
            stale = os.path.exists(os.path.join(dst, "var/lib/iwd/Stale.psk"))
            mark = privstate.other_slot_marker(src)
            mark_text = open(mark).read() if os.path.exists(mark) else None
            if name == "bound":
                check("update-bound-stale-copies-emptied", not stale and os.listdir(os.path.join(dst, "var/lib/iwd")) == [])
                check("update-bound-marker-cleared", mark_text is None, mark_text)
            elif name == "going-back-to-older":
                check("update-older-marker-set", mark_text == "b\n", mark_text)
            else:
                check("update-plain-no-marker", mark_text is None, mark_text)
            fstab = open(os.path.join(dst, "etc/fstab")).read()
            check(f"update-{name}-home-line-hardened", "/home ext4 defaults,nosuid,nodev 0 2" in fstab
                  and fstab.count(" /home ") == 1, fstab)
        # not bound now (a start where /home did not open): copied, so the new system moves them in itself
        privstate.read_mounts = lambda path="/proc/mounts": {}
        src, dst = system("unbound", True, True)
        with contextlib.redirect_stdout(io.StringIO()):
            image.migrate(src, dst, "b", None)
        check("update-unbound-copied", os.path.exists(os.path.join(dst, "var/lib/iwd/HomeNet.psk")))
    finally:
        privstate.read_mounts = keep
    check("crypttab-carried-as-is", "etc/crypttab" in image.COPY_FILES)


# --- the first person (docs/MULTIUSER-PLAN.md 5, items 3-4) ------------------------------------------------------------

def person_cases():
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    import people_cases as pc
    from osyr import people
    sys_, acc, hk = pc.machine(people_=(("osyr", 1000, True),))
    target = sys_.prefix
    write(target, "var/spool/cron/crontabs/osyr", "* * * * * x\n")
    write(target, "home/.osyr-state/cron/crontabs/osyr", "* * * * * x\n")
    phrase = inst.first_person(target, "ana", "blue garden under snow", sys_)
    check("first-person-stick-account-gone", "osyr:" not in open(sys_.passwd).read()
          and not os.path.exists(os.path.join(target, "var/spool/cron/crontabs/osyr"))
          and not os.path.exists(os.path.join(target, "home/.osyr-state/cron/crontabs/osyr")))
    check("first-person-admin", sys_.admins() == ["ana"] and pc.groups_of(sys_, "ana") == {mu.GROUP, "wheel"},
          pc.groups_of(sys_, "ana"))
    check("first-person-useradd-M", any(c[0].endswith("useradd") and "-M" in c for c in acc.calls))
    check("first-person-encrypted-home", [c["argv"] for c in hk.calls()][:1] == [["create", "ana"]]
          and phrase == hk.state()["people"]["ana"]["phrase"])
    check("first-person-no-ageing", people.ageing_fields(pc.shadow_line(sys_, "ana")) == [])
    check("first-person-password-not-in-argv", "blue garden" not in " ".join(pc.all_argv(acc, hk)))
    # --no-encrypt: the volume made nothing in /home, the state folder and homekeys come with the first person
    sys_, acc, hk = pc.machine(people_=(("osyr", 1000, True),))
    shutil.rmtree(os.path.join(sys_.prefix, "home/.osyr-state"))
    phrase = inst.first_person(sys_.prefix, "ana", "blue garden under snow", sys_)
    keys = os.path.join(sys_.prefix, "home/.osyr-state/homekeys")
    check("install-no-encrypt-person-store-made", phrase and sys_.admins() == ["ana"] and os.path.isdir(keys)
          and stat.S_IMODE(os.stat(keys).st_mode) == 0o700
          and stat.S_IMODE(os.stat(os.path.dirname(keys)).st_mode) == 0o700, sys_.admins())
    # the name osyr chosen again
    sys_, acc, hk = pc.machine(people_=(("osyr", 1000, True),))
    inst.first_person(sys_.prefix, "osyr", "blue garden under snow", sys_)
    check("first-person-named-osyr", sys_.admins() == ["osyr"] and ["create", "osyr"] in [c["argv"] for c in hk.calls()])
    # a refusal stops the installation with the reason
    sys_, acc, hk = pc.machine()
    sys_.helper_env = hk.env(OSYR_HOMEKEY_FAKE_FORCE="create=IO")
    try:
        inst.first_person(sys_.prefix, "ana", "blue garden under snow", sys_)
        check("first-person-failure-raises", False)
    except inst.InstallError as e:
        check("first-person-failure-raises", "ana" in str(e))
    # the phrase typed back after the install (shown again until it is right)
    phrase = mu.phrase_of(bytes(range(32)))
    groups = phrase.split("-")

    class Pick:
        def sample(self, pop, k):
            return [0, 5]
    real = people.confirm_phrase

    def confirm(io_, ph, name, tries=3, rng=None):
        return real(io_, ph, name, tries, Pick())
    people.confirm_phrase = confirm
    lines = iter(["x", "y", groups[0].lower(), groups[5]])
    real_stdin = sys.stdin
    sys.stdin = io.StringIO("\n".join(lines) + "\n")
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ok = inst.check_phrase("ana", phrase)
    finally:
        sys.stdin = real_stdin
        people.confirm_phrase = real
    check("install-phrase-typed-back", ok and out.getvalue().count(phrase) >= 2, out.getvalue()[-300:])
    sys.stdin = io.StringIO("")
    try:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ok = inst.check_phrase("ana", phrase)
    finally:
        sys.stdin = real_stdin
    check("install-phrase-not-checked-says-recovery", not ok and "osyr people recovery" in out.getvalue())
    check("home-not-copied", 'copy_tree(f"{src}/home"' not in SRC and "first_person(mnt, *person)" in SRC)
    check("helper-chrooted", "/usr/sbin/chroot" in SRC and "helper_in(target)" in SRC)
    check("no-factory-check-for-stick-account", '"osyr" in left' not in SRC)


def main():
    passphrase_cases()
    recovery_cases()
    luks_cases()
    root_cases()
    main_cases()
    privstate_cases()
    unit_cases()
    update_cases()
    person_cases()
    print(f"{COUNT[0] - len(FAILED)}/{COUNT[0]} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
