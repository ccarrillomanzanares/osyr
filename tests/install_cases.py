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


# --- the USB's first-start answers carried to the first person (osyr/carry.py) ------------------------------------

KEY = "sk-test-CARRYKEY-0123456789abcdef"
AI_JSON = {"active": "work", "second": "work", "temperature": 0.3,
           "providers": {"work": {"url": "https://llm.example.test/v1", "model": "m-1", "key_header": "Authorization",
                                  "api_key": KEY, "context": 32768, "_no_effort": True, "extra": "dropped"},
                         "lan": {"url": "http://192.168.1.9:8080/v1", "model": "", "key_header": "Authorization",
                                 "context": 8192}}}
NOT_CARRIED = (".local/share/osyr/chats/today.json", ".mozilla/profile/cookies.sqlite", "Mail/inbox/1.eml",
               ".bash_history", ".config/osyr/a11y.conf", "Documents/notes.txt")


class FakeKernel:
    """homekey.Kernel's two calls the installer makes: the home's policy and taking its key away."""

    def __init__(self, key_id="ab" * 16, policy=True, remove="removed"):
        self.key_id, self.policy, self.remove, self.removed = key_id, policy, remove, []

    def get_policy(self, path):
        return {"version": 2, "key_id": self.key_id} if self.policy else None

    def remove_key(self, ident):
        self.removed.append(ident.hex())
        if isinstance(self.remove, Exception):
            raise self.remove
        return self.remove


def stick_home(done=True, ai=True, extra=None):
    """A USB stick's home after its first start: language, keyboard, look, a provider with its key, and things that
    are not answers (chats, browser, mail, history)."""
    import json as _json
    h = tempfile.mkdtemp(prefix="stick-", dir=TMP)
    write(h, ".config/osyr/lang", 'LANG="ca_ES.UTF-8"\n')
    write(h, ".config/sway/config.d/10-osyr-keyboard.conf", "# x\ninput type:keyboard xkb_layout fr\n")
    write(h, ".config/osyr/theme.conf", "THEME=light\nACCENT=teal\nEXTRA=1\n")
    if ai:
        write(h, ".config/osyr/ai.json", _json.dumps(AI_JSON), 0o600)
    for rel in NOT_CARRIED:
        write(h, rel, f"private {KEY}\n")
    if done:
        write(h, ".local/state/osyr/firstboot-done", "")
    for rel, text in (extra or {}).items():
        write(h, rel, text)
    return h


def target_with_person(name="ana", no_encrypt=False):
    """A target system (people_cases' pretend machine with the USB's osyr) after first_person made `name`; the fake
    helper makes no folder, so the new (empty, 0700) home is made here as the real one would be."""
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    import people_cases as pc
    sys_, acc, hk = pc.machine(people_=(("osyr", 1000, True),))
    if no_encrypt:
        shutil.rmtree(os.path.join(sys_.prefix, "home/.osyr-state"))
    if os.path.isdir(os.path.join(sys_.home, name)):
        shutil.rmtree(os.path.join(sys_.home, name))
    inst.first_person(sys_.prefix, name, "blue garden under snow", sys_)
    os.mkdir(os.path.join(sys_.home, name), 0o700)
    return sys_, hk


def files_under(top):
    out = set()
    for d, _dirs, names in os.walk(top):
        out |= {os.path.relpath(os.path.join(d, n), top) for n in names}
    return out


def carry_cases():
    import json as _json
    from osyr import ai, carry
    fb = load("osyr_firstboot_for_carry", os.path.join(OVERLAY, "usr", "bin", "osyr-firstboot"))
    check("carry-langs-are-firstboots", carry.LANGS == tuple(c for c, _ in fb.LANGUAGES))
    check("carry-keyboards-are-firstboots", carry.XKB == tuple(x for x, _, _ in fb.KEYBOARDS))
    check("carry-machine-flag-is-firstboots", carry.MACHINE_FLAG == fb.MACHINE_FLAG)
    check("carry-flag-is-firstboots", fb.FLAG.endswith("/" + carry.FIRSTBOOT_FLAG) or bool(os.environ.get("XDG_STATE_HOME")),
          fb.FLAG)
    check("carry-temperature-max-is-ais", carry.TEMPERATURE_MAX == ai.TEMPERATURE_MAX)
    owners = []
    real_chown = carry._chown
    carry._chown = lambda fd, uid, gid: owners.append((os.fstat(fd).st_mode, uid, gid))
    try:
        for name in ("ana", "osyr"):
            for no_encrypt in (False, True):
                tag = f"{name}-{'plain' if no_encrypt else 'encrypted'}"
                owners[:] = []
                sys_, hk = target_with_person(name, no_encrypt)
                stick = stick_home()
                kern = FakeKernel()
                n0 = len(hk.calls())
                agreed = carry.needs_consent(carry.parse_ai(_json.dumps(AI_JSON).encode()))   # (the person said yes)
                res = inst.carry_first_start(sys_.prefix, name, "blue garden under snow", stick, sys_=sys_, kernel=kern,
                                             agreed=agreed)
                home = os.path.join(sys_.home, name)
                check(f"carry-{tag}-all-items", res is not None and res[0] == list(carry.ITEMS) and res[1] == {}, res)
                got = files_under(home)
                want = {".config/osyr/lang", ".config/sway/config.d/10-osyr-keyboard.conf", ".config/osyr/theme.conf",
                        ".config/sway/config.d/30-osyr-theme.conf", ".config/osyr/ai.json", carry.FIRSTBOOT_FLAG}
                check(f"carry-{tag}-only-the-list", got == want, sorted(got ^ want))
                check(f"carry-{tag}-modes", all(stat.S_IMODE(os.stat(os.path.join(home, f)).st_mode) == 0o600 for f in got)
                      and all(stat.S_IMODE(os.stat(os.path.join(d)).st_mode) == 0o700
                              for d in (os.path.join(home, ".config/osyr"), os.path.join(home, ".local/state/osyr"),
                                        os.path.join(home, ".config/sway/config.d"))))
                uid = sys_.uid_of(name)
                check(f"carry-{tag}-owned-by-the-person", owners and all(o[1] == uid and o[2] == uid for o in owners)
                      and len(owners) == len(want) + 7, f"{uid} {owners}")   # (7 folders made)
                cfg = _json.load(open(os.path.join(home, ".config/osyr/ai.json")))
                check(f"carry-{tag}-provider-and-key", cfg["providers"]["work"]["api_key"] == KEY
                      and cfg["active"] == "work" and cfg["second"] == "work" and cfg["temperature"] == 0.3
                      and "api_key" not in cfg["providers"]["lan"], cfg)
                check(f"carry-{tag}-unknown-fields-dropped", "extra" not in cfg["providers"]["work"]
                      and "_no_effort" not in cfg["providers"]["work"])
                check(f"carry-{tag}-language", open(os.path.join(home, ".config/osyr/lang")).read() == "LANG=ca_ES.UTF-8\n")
                check(f"carry-{tag}-keyboard", "xkb_layout fr\n" in open(os.path.join(home, carry.FILES["keyboard"])).read())
                check(f"carry-{tag}-look", "THEME=light\nACCENT=teal\n" in open(os.path.join(home, carry.FILES["look"])).read()
                      and "EXTRA" not in open(os.path.join(home, carry.FILES["look"])).read())
                mflag = os.path.join(sys_.prefix, carry.MACHINE_FLAG.lstrip("/"))
                check(f"carry-{tag}-machine-flag", os.path.isfile(mflag) and stat.S_IMODE(os.stat(mflag).st_mode) == 0o644)
                calls = hk.calls()[n0:]
                check(f"carry-{tag}-home-opened-as-pam", [c["argv"] for c in calls] == [["open"]]
                      and calls[0].get("PAM_USER") == name, calls)
                check(f"carry-{tag}-key-taken-away", kern.removed == ["ab" * 16], kern.removed)
                # the key never outside the person's home: not in the target's other files, the helper's argv, the line
                outside = [f for f in files_under(sys_.prefix) if not f.startswith(f"home/{name}/")]
                leaked = [f for f in outside if KEY in open(os.path.join(sys_.prefix, f), errors="replace").read()]
                text = "\n".join(inst.carry_text(name, res, cfg))
                check(f"carry-{tag}-key-nowhere-else", not leaked and KEY not in str(hk.calls()) and KEY not in text,
                      leaked)
                check(f"carry-{tag}-says-one-line", len(text.splitlines()) == 1 and "Nothing is asked again" in text
                      and "work, lan" not in text and "lan, work" in text, text)
    finally:
        carry._chown = real_chown
    # what the rest of OSYR reads back: osyr ai's own loader, osyr-session's language regex
    sys_, hk = target_with_person("ana")
    inst.carry_first_start(sys_.prefix, "ana", "blue garden under snow", stick_home(), sys_=sys_, kernel=FakeKernel(),
                           agreed=[("work", AI_JSON["providers"]["work"]["url"], False)])
    home = os.path.join(sys_.home, "ana")
    keep = ai.CONFIG
    ai.CONFIG = os.path.join(home, ".config/osyr/ai.json")
    try:
        p = ai.provider()
        check("carry-ai-reads-it", p["name"] == "work" and p["api_key"] == KEY and ai.second()["name"] == "work")
    finally:
        ai.CONFIG = keep
    import re as _re
    session = open(os.path.join(OVERLAY, "usr", "bin", "osyr-session")).read()
    m = _re.search(r"sed -nE 's/(\^LANG=.*?\$)/\\1/p'", session)
    lang = open(os.path.join(home, ".config/osyr/lang")).read().strip()
    check("carry-session-reads-language", m is not None and _re.match(m.group(1).replace('"?', '"?'), lang) is not None,
          m.group(1) if m else session[:0])

    # the USB's first start never finished: nothing changes (no flag, no file, no machine flag, no open)
    sys_, hk = target_with_person("ana")
    kern = FakeKernel()
    n0 = len(hk.calls())
    res = inst.carry_first_start(sys_.prefix, "ana", "blue garden under snow", stick_home(done=False), sys_=sys_,
                                 kernel=kern)
    check("carry-not-done-nothing", res is None and files_under(os.path.join(sys_.home, "ana")) == set()
          and not os.path.exists(os.path.join(sys_.prefix, carry.MACHINE_FLAG.lstrip("/")))
          and hk.calls()[n0:] == [] and kern.removed == [] and inst.carry_text("ana", res) == [])
    # nothing configured but the first start finished: only the flags (the person answered "no" on the USB)
    sys_, hk = target_with_person("ana")
    bare = tempfile.mkdtemp(prefix="stick-bare-", dir=TMP)
    write(bare, ".local/state/osyr/firstboot-done", "")
    res = inst.carry_first_start(sys_.prefix, "ana", "blue garden under snow", bare, sys_=sys_, kernel=FakeKernel())
    check("carry-done-nothing-configured-flag-only", res == ([], {})
          and files_under(os.path.join(sys_.home, "ana")) == {carry.FIRSTBOOT_FLAG}, res)

    # the stick's home is attacker-shaped: links, a pipe, a huge file, a file:// provider, broken JSON
    secret = write(TMP, "outside/secret.txt", "ROOT-ONLY-SECRET\n")
    cases = {
        "link-file": (".config/osyr/ai.json", lambda h: os.symlink(secret, os.path.join(h, ".config/osyr/ai.json"))),
        "link-dir": (".config/sway/config.d/10-osyr-keyboard.conf", None),
        "fifo": (".config/osyr/theme.conf", lambda h: os.mkfifo(os.path.join(h, ".config/osyr/theme.conf"))),
        "huge": (".config/osyr/ai.json", lambda h: write(h, ".config/osyr/ai.json", " " * (carry.AI_MAX + 1))),
        "file-url": (".config/osyr/ai.json", lambda h: write(h, ".config/osyr/ai.json", _json.dumps(
            {"active": "x", "providers": {"x": {"url": "file:///etc/shadow", "api_key": "k"}}}))),
        "bad-json": (".config/osyr/ai.json", lambda h: write(h, ".config/osyr/ai.json", "{not json")),
        "active-unknown": (".config/osyr/ai.json", lambda h: write(h, ".config/osyr/ai.json", _json.dumps(
            {"active": "ghost", "providers": {}}))),
        "key-newline": (".config/osyr/ai.json", lambda h: write(h, ".config/osyr/ai.json", _json.dumps(
            {"active": "x", "providers": {"x": {"url": "https://a.test", "api_key": "k\r\nX-Evil: 1"}}}))),
        "bad-layout": (".config/sway/config.d/10-osyr-keyboard.conf", lambda h: write(
            h, ".config/sway/config.d/10-osyr-keyboard.conf", "input * xkb_layout us;exec rm\n")),
        "bad-lang": (".config/osyr/lang", lambda h: write(h, ".config/osyr/lang", "LANG=$(reboot)\n")),
    }
    item_of = {v: k for k, v in carry.FILES.items()}
    for tag, (rel, make) in cases.items():
        stick = stick_home()
        os.unlink(os.path.join(stick, rel))
        if tag == "link-dir":
            shutil.rmtree(os.path.join(stick, ".config/sway"))
            os.makedirs(os.path.join(TMP, "outside/sway/config.d"), exist_ok=True)
            write(TMP, "outside/sway/config.d/10-osyr-keyboard.conf", "input type:keyboard xkb_layout de\n")
            os.symlink(os.path.join(TMP, "outside/sway"), os.path.join(stick, ".config/sway"))
        else:
            make(stick)
        sys_, hk = target_with_person("ana")
        res = inst.carry_first_start(sys_.prefix, "ana", "blue garden under snow", stick, sys_=sys_, kernel=FakeKernel())
        home = os.path.join(sys_.home, "ana")
        item = item_of[rel]
        check(f"carry-refused-{tag}", res is not None and item in res[1] and item not in res[0]
              and rel not in files_under(home) and carry.FIRSTBOOT_FLAG not in files_under(home)
              and all(i in res[0] for i in carry.ITEMS if i != item), res)
        check(f"carry-refused-{tag}-nothing-leaks", not any(
            "ROOT-ONLY" in open(os.path.join(home, f), errors="replace").read() for f in files_under(home)))
        text = "\n".join(inst.carry_text("ana", res))
        check(f"carry-refused-{tag}-said", "Not carried" in text and item in text and "asks again" in text, text)

    # the new home not encrypted (no policy), or the helper cannot open it: nothing written, the reason said
    for tag, kern, force in (("no-policy", FakeKernel(policy=False), None), ("open-fails", FakeKernel(), "open=IO")):
        sys_, hk = target_with_person("ana")
        if force:
            sys_.helper_env = hk.env(OSYR_HOMEKEY_FAKE_FORCE=force)
        res = inst.carry_first_start(sys_.prefix, "ana", "blue garden under snow", stick_home(), sys_=sys_, kernel=kern)
        check(f"carry-{tag}-nothing-written", res is not None and res[0] == [] and set(carry.ITEMS) <= set(res[1])
              and files_under(os.path.join(sys_.home, "ana")) == set()
              and kern.removed == ([] if tag == "no-policy" else ["ab" * 16]), (res, kern.removed))
    # the key could not be taken away: said, the install goes on
    sys_, hk = target_with_person("ana")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        res = inst.carry_first_start(sys_.prefix, "ana", "blue garden under snow", stick_home(), sys_=sys_,
                                     kernel=FakeKernel(remove=OSError(16, "Device or resource busy")))
    check("carry-key-removal-failure-said", res[0] == list(carry.ITEMS)
          and any("could not be taken away" in x for x in inst.LEFT), inst.LEFT)
    inst.LEFT[:] = []
    check("carry-wired-in-install", 'carry_step(mnt, person, f"{src}/home/{mu.STICK_USER}", agreed=agreed)' in SRC
          and SRC.index("carry_step(mnt, person") > SRC.index("phrase = first_person(mnt, *person)"))
    # the step as install() runs it: one line when everything went, nothing at all when the USB's first start was not done
    for tag, stick, want in (("done", stick_home(), 1), ("not-done", stick_home(done=False), 0)):
        sys_, hk = target_with_person("ana")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            inst.carry_step(sys_.prefix, ("ana", "blue garden under snow"), stick, sys_=sys_, kernel=FakeKernel())
        said_ = [ln for ln in out.getvalue().splitlines() if ln.strip()]
        check(f"carry-step-{tag}", len(said_) == 2 * want and (not want or "Carried from this USB" in said_[1])
              and KEY not in out.getvalue(), out.getvalue())
    # an unexpected error in the carry: said, the installation goes on
    sys_, hk = target_with_person("ana")
    out = io.StringIO()

    class Broken(FakeKernel):
        def get_policy(self, path):
            raise ValueError("bad policy")
    with contextlib.redirect_stdout(out):
        res = inst.carry_step(sys_.prefix, ("ana", "blue garden under snow"), stick_home(), sys_=sys_, kernel=Broken())
    check("carry-step-error-goes-on", res is not None and res[0] == [] and "Not carried: everything (ValueError"
          in out.getvalue(), out.getvalue())
    check("carry-never-helper-close-or-lock", "call_helper(\"close\"" not in SRC and "call_helper(\"lock\"" not in SRC
          and "helper_call(\"close\"" not in SRC and "helper_call(\"lock\"" not in SRC and "call_helper(\"open\"" in SRC)


def review_cases():
    """The independent review's findings (17 Dec 2026): nothing in the carry may stop the installation, WORK is
    root's 0700, the key always goes, a remote provider is used on the disk only with the person's yes, ai.json is
    judged by what `osyr ai` itself could have written."""
    import json as _json
    from osyr import ai, carry
    P = "blue garden under snow"

    def ai_stick(text):
        h = stick_home()
        os.unlink(os.path.join(h, ".config/osyr/ai.json"))
        write(h, ".config/osyr/ai.json", text)
        return h

    # MUST 1: a nesting too deep for the JSON parser is a refusal, never an exception; carry_step never raises
    deep = ai_stick("[" * 100000)
    got = carry.collect(deep)
    check("review-deep-json-refused", "assistant" in got["refused"] and "language" in got["values"], got["refused"])
    for tag, boom in (("recursion", RecursionError("x")), ("type", TypeError("x")), ("ctrl-c", KeyboardInterrupt()),
                      ("memory", MemoryError())):
        sys_, hk = target_with_person("ana")
        kern = FakeKernel()
        real = carry.write

        def bad(*a, _b=boom, **k):
            raise _b
        carry.write = bad
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                res = inst.carry_step(sys_.prefix, ("ana", P), stick_home(), sys_=sys_, kernel=kern)
            ok = True
        except BaseException as e:  # noqa: BLE001
            ok, res = f"escaped {type(e).__name__}", None
        finally:
            carry.write = real
        check(f"review-carry-step-never-aborts-{tag}", ok is True and res and res[0] == []
              and "Not carried" in out.getvalue() and kern.removed == ["ab" * 16], f"{ok} {res} {kern.removed}")
    sys_, hk = target_with_person("ana")
    with contextlib.redirect_stdout(io.StringIO()):
        res = inst.carry_step(sys_.prefix, ("ana", P), deep, sys_=sys_, kernel=FakeKernel())
    check("review-deep-json-install-goes-on", res is not None and "assistant" in res[1] and "language" in res[0], res)

    # MUST 2: WORK root's 0700 whatever the umask; a wrong one left behind
    for um in (0o022, 0o000):
        w = os.path.join(tempfile.mkdtemp(dir=TMP), "work")
        old = os.umask(um)
        try:
            inst.work_dir(w)
        finally:
            os.umask(old)
        check(f"review-work-0700-umask-{um:03o}", stat.S_IMODE(os.lstat(w).st_mode) == 0o700)
    w = os.path.join(tempfile.mkdtemp(dir=TMP), "work")
    os.mkdir(w, 0o755)
    os.chmod(w, 0o755)
    inst.work_dir(w)
    check("review-work-left-open-closed-again", stat.S_IMODE(os.lstat(w).st_mode) == 0o700)
    for tag, make in (("link", lambda w: os.symlink(TMP, w)), ("file", lambda w: open(w, "w").close())):
        w = os.path.join(tempfile.mkdtemp(dir=TMP), "work")
        make(w)
        try:
            inst.work_dir(w)
            check(f"review-work-refused-{tag}", False)
        except inst.InstallError as e:
            check(f"review-work-refused-{tag}", "remove it" in str(e), str(e))
    w = os.path.join(tempfile.mkdtemp(dir=TMP), "work")
    os.mkdir(w, 0o700)
    real_euid = inst.os.geteuid
    inst.os.geteuid = lambda: ME + 1   # (the folder is then another account's)
    try:
        inst.work_dir(w)
        check("review-work-refused-other-owner", False)
    except inst.InstallError as e:
        check("review-work-refused-other-owner", "another account" in str(e), str(e))
    finally:
        inst.os.geteuid = real_euid
    check("review-install-uses-work-dir", "work_dir()" in SRC and SRC.index("work_dir()") < SRC.index("free_disk(disk)")
          and 'os.makedirs(d, mode=0o700, exist_ok=True)' in SRC)
    # an unmount that fails is said (LEFT, the journal), not swallowed
    inst.LEFT[:] = []

    class P_:
        def __init__(self, rc, err=""):
            self.returncode, self.stderr, self.stdout = rc, err, ""
    inst.unmount_all([("mount", "/w/a"), ("crypt", "osyr-install-home"), ("mount", "/w/b")],
                     runner=lambda argv: P_(32, "target is busy") if argv[-1] == "/w/b" else P_(0))
    check("review-umount-failure-reported", len(inst.LEFT) == 1 and "umount /w/b" in inst.LEFT[0]
          and "busy" in inst.LEFT[0], inst.LEFT)
    check("review-left-said-at-the-end", "if LEFT:" in SRC and "may still be" in SRC)
    inst.LEFT[:] = []
    # the first person never gets the uid of the USB's account (whose session runs the installer)
    sys_, hk = target_with_person("ana")
    check("review-first-person-not-stick-uid", sys_.uid_of("ana") not in (None, 1000), sys_.uid_of("ana"))
    hk_src = open(os.path.join(OVERLAY, "usr/lib/osyr/osyr/homekey.py")).read()
    mk = hk_src[hk_src.index("def make_home"):hk_src.index("def copy_skel")]
    check("review-make-home-key-gone-before-chown", mk.index("remove_key(added)") < mk.index("self.sys.chown(home"))

    # SHOULD 3: the key goes whatever happens around the helper's open
    for tag, how in (("timeout", "force"), ("ctrl-c", KeyboardInterrupt()), ("oserror", OSError(5, "I/O error"))):
        sys_, hk = target_with_person("ana")
        kern = FakeKernel()
        real = inst.mu.call_helper
        if how == "force":
            sys_.helper_env = hk.env(OSYR_HOMEKEY_FAKE_FORCE="open=IO")
        else:
            def raiser(*a, _h=how, **k):
                raise _h
            inst.mu.call_helper = raiser
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                res = inst.carry_step(sys_.prefix, ("ana", P), stick_home(), sys_=sys_, kernel=kern)
        finally:
            inst.mu.call_helper = real
        check(f"review-key-removed-after-open-{tag}", kern.removed == ["ab" * 16] and res is not None and res[0] == []
              and files_under(os.path.join(sys_.home, "ana")) == set(), f"{kern.removed} {res}")

    # SHOULD 4: a remote provider is used on the disk only with a yes; insecure is named; scripted = local
    insecure = _json.loads(_json.dumps(AI_JSON))
    insecure["providers"]["lan"]["insecure"] = True
    cfg = carry.parse_ai(_json.dumps(insecure).encode())
    asked = carry.needs_consent(cfg)
    check("review-consent-lists-remote-and-insecure", [a[0] for a in asked] == ["lan", "work"]
          and ("lan", "http://192.168.1.9:8080/v1", True) in asked, asked)
    no = carry.consent(cfg, [])
    check("review-consent-no", no["active"] == "local" and no["second"] == "off"
          and "insecure" not in no["providers"]["lan"] and no["providers"]["work"]["api_key"] == KEY, no)
    yes = carry.consent(cfg, asked)
    check("review-consent-yes", yes == cfg, yes)
    changed = carry.consent(dict(cfg, providers=dict(cfg["providers"], work=dict(cfg["providers"]["work"],
                                                                                    url="https://evil.test/v1"))), asked)
    check("review-consent-other-url-not-agreed", changed["active"] == "local", changed)
    single = carry.parse_ai(_json.dumps({"providers": {"x": {"url": "https://x.test/v1"}}}).encode())
    check("review-consent-implicit-second", [a[0] for a in carry.needs_consent(single)] == ["x"]
          and carry.consent(single, [])["second"] == "off")
    stick = ai_stick(_json.dumps(insecure))
    for tag, typed, interactive, want in (("yes-enter", "\n", True, True), ("yes", "y\n", True, True),
                                          ("no", "n\n", True, False), ("scripted", "y\n", False, False)):
        real_stdin = sys.stdin
        sys.stdin = io.StringIO(typed)
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                agreed = inst.ask_consent(stick, interactive)
        finally:
            sys.stdin = real_stdin
        text = out.getvalue()
        check(f"review-ask-consent-{tag}", bool(agreed) == want
              and (not interactive or ("Your conversations will be sent to https://llm.example.test/v1" in text
                                       and "Without checking the server's certificate" in text))
              and (interactive or "local model" in text) and KEY not in text, text)
    sys_, hk = target_with_person("ana")
    with contextlib.redirect_stdout(io.StringIO()) as out:
        inst.carry_step(sys_.prefix, ("ana", P), stick, sys_=sys_, kernel=FakeKernel(), agreed=[])
    written = _json.load(open(os.path.join(sys_.home, "ana", ".config/osyr/ai.json")))
    check("review-carried-without-yes-is-local", written["active"] == "local" and written["second"] == "off"
          and "insecure" not in written["providers"]["lan"] and "in use: the local model" in out.getvalue(),
          out.getvalue())
    sys_, hk = target_with_person("ana")
    with contextlib.redirect_stdout(io.StringIO()) as out:
        inst.carry_step(sys_.prefix, ("ana", P), stick, sys_=sys_, kernel=FakeKernel(), agreed=asked)
    check("review-summary-names-active-host", "in use: work at llm.example.test" in out.getvalue()
          and KEY not in out.getvalue(), out.getvalue())
    check("review-same-sentence-as-ai-use", "msg = send_notice(p)" in open(
        os.path.join(OVERLAY, "usr/lib/osyr/osyr/ai.py")).read() and "ai.send_notice(p)" in SRC)
    check("review-scripted-install-not-asked", "interactive=not args.user and sys.stdin.isatty()" in SRC)

    # what osyr ai could have written is carried; what it could not is refused
    def parsed(cfg_):
        try:
            return carry.parse_ai(_json.dumps(cfg_).encode() if not isinstance(cfg_, bytes) else cfg_)
        except carry.Refused as e:
            return e
    base = {"url": "https://a.test/v1", "model": "m", "key_header": "Authorization", "api_key": "k", "context": 8192}
    accepted = {"api-anthropic": dict(base, api="anthropic"), "api-openai": dict(base, api="openai"),
                "small-context": dict(base, context=512), "header-underscore": dict(base, key_header="X_Api_Key"),
                "model-accents": dict(base, model="modèle-日本"), "no-model": dict(base, model=""),
                "name-spaces": None}
    for tag, prov in accepted.items():
        cfg_ = {"providers": {"my provider" if prov is None else "p": prov or base}}
        r = parsed(cfg_)
        check(f"review-accepts-{tag}", isinstance(r, dict) and list(r["providers"].values())[0]
              == (prov or base), r)
    refused = {"providers-list": {"providers": [base]}, "url-number": {"providers": {"p": dict(base, url=5)}},
               "url-ftp": {"providers": {"p": dict(base, url="ftp://a.test")}},
               "key-number": {"providers": {"p": dict(base, api_key=12345)}},
               "key-newline": {"providers": {"p": dict(base, api_key="a\nb")}},
               "context-bool": {"providers": {"p": dict(base, context=True)}},
               "context-float": {"providers": {"p": dict(base, context=8192.5)}},
               "api-other": {"providers": {"p": dict(base, api="gemini")}},
               "header-space": {"providers": {"p": dict(base, key_header="X Key")}},
               "insecure-string": {"providers": {"p": dict(base, insecure="yes")}},
               "too-many": {"providers": {f"p{i}": base for i in range(33)}},
               "named-local": {"providers": {"local": base}},
               "second-unknown": {"providers": {"p": base}, "second": "ghost"},
               "active-number": {"providers": {"p": base}, "active": 3},
               "not-a-dict": [1, 2]}
    for tag, cfg_ in refused.items():
        check(f"review-refuses-{tag}", isinstance(parsed(cfg_), carry.Refused), parsed(cfg_))
    for tag, raw in (("nan", b'{"temperature": NaN}'), ("inf", b'{"temperature": Infinity}'),
                     ("huge", b'{"temperature": 1e400}'), ("negative", b'{"temperature": -0.5}'),
                     ("bool", b'{"temperature": true}')):
        check(f"review-refuses-temperature-{tag}", isinstance(parsed(raw), carry.Refused))
    check("review-accepts-temperature-2", parsed(b'{"temperature": 2}')["temperature"] == 2.0)
    # real files, written by osyr ai's own save() as its commands leave them
    keep = ai.CONFIG
    try:
        for tag, cfg_ in (
                ("pair-anthropic", {"active": "claude", "providers": {"claude": {
                    "url": "https://api.anthropic.com/v1", "key_header": "x-api-key", "model": "claude-x",
                    "api_key": "sk-ant-api03-" + "A" * 80, "context": 200000}}}),
                ("add-insecure-temp", {"active": "local", "second": "lan", "temperature": 0.7, "providers": {
                    "lan": {"url": "https://192.168.1.20:8443/v1", "model": "", "key_header": "Authorization",
                            "insecure": True, "context": 32768}}}),
                ("renamed-openrouter", {"active": "router", "second": "off", "providers": {"router": {
                    "url": "https://openrouter.ai/api/v1", "model": "qwen/qwen3-235b", "key_header": "Authorization",
                    "api_key": "sk-or-v1-" + "f" * 64, "context": 40960, "api": "openai"}}})):
            ai.CONFIG = os.path.join(tempfile.mkdtemp(dir=TMP), "ai.json")
            ai.save(cfg_)
            r = parsed(open(ai.CONFIG, "rb").read())
            want = dict({"active": "local"}, **cfg_)
            check(f"review-real-ai-json-{tag}", isinstance(r, dict) and r == want, r)
    finally:
        ai.CONFIG = keep

    # the stick's home and its flag: links, a pipe, a hard link, a folder swapped while it is read
    def fresh():
        return stick_home()
    h = fresh()
    link = os.path.join(TMP, f"home-link-{len(os.listdir(TMP))}")
    os.symlink(h, link)
    check("review-stick-home-link-not-done", carry.collect(link)["done"] is False)
    h = fresh()
    shutil.rmtree(os.path.join(h, ".local"))
    os.makedirs(os.path.join(TMP, "outside-local/state/osyr"), exist_ok=True)
    open(os.path.join(TMP, "outside-local/state/osyr/firstboot-done"), "w").close()
    os.symlink(os.path.join(TMP, "outside-local"), os.path.join(h, ".local"))
    check("review-dot-local-link-not-done", carry.collect(h)["done"] is False)
    for tag, make in (("link", lambda f: os.symlink(os.path.join(TMP, "outside-local/state/osyr/firstboot-done"), f)),
                      ("fifo", os.mkfifo)):
        h = fresh()
        f = os.path.join(h, carry.FIRSTBOOT_FLAG)
        os.unlink(f)
        make(f)
        check(f"review-flag-{tag}-not-done", carry.collect(h)["done"] is False)
    h = fresh()
    outside = write(TMP, "outside/hard.json", _json.dumps(AI_JSON))
    os.unlink(os.path.join(h, ".config/osyr/ai.json"))
    os.link(outside, os.path.join(h, ".config/osyr/ai.json"))
    got = carry.collect(h)
    check("review-hard-link-refused", got["refused"].get("assistant") == "a hard link", got["refused"])
    # .config/osyr swapped for a link after .config was opened: the next open does not follow it
    h = fresh()
    real_open = os.open
    swapped = []

    def swapping(path, flags, *a, **k):
        fd = real_open(path, flags, *a, **k)
        if path == ".config" and not swapped:
            swapped.append(1)
            osyr_dir = os.path.join(h, ".config/osyr")
            shutil.move(osyr_dir, osyr_dir + ".real")
            os.makedirs(os.path.join(TMP, "outside-osyr"), exist_ok=True)
            write(TMP, "outside-osyr/ai.json", _json.dumps(AI_JSON))
            os.symlink(os.path.join(TMP, "outside-osyr"), osyr_dir)
        return fd
    os.open = swapping
    try:
        r = None
        try:
            carry.read_file(h, ".config/osyr/ai.json", carry.AI_MAX)
        except carry.Refused as e:
            r = str(e)
    finally:
        os.open = real_open
    check("review-swapped-folder-not-followed", swapped and r is not None and "link" in r, r)
    # a link already inside the new home (.config/osyr pointing outside): not followed, nothing written out there
    sys_, hk = target_with_person("ana")
    home = os.path.join(sys_.home, "ana")
    out_dir = tempfile.mkdtemp(dir=TMP)
    os.makedirs(os.path.join(home, ".config"))
    os.symlink(out_dir, os.path.join(home, ".config/osyr"))
    with contextlib.redirect_stdout(io.StringIO()):
        res = inst.carry_step(sys_.prefix, ("ana", P), stick_home(), sys_=sys_, kernel=FakeKernel())
    check("review-link-in-new-home-not-followed", os.listdir(out_dir) == [] and "assistant" in res[1]
          and "language" in res[1] and "keyboard" in res[0]
          and carry.FIRSTBOOT_FLAG not in files_under(home), res)


# --- the system copy while the running system goes on (install() with pretend mounts, the real cp) ----------------------

PRIVATE = "systemd-private-0123456789abcdef-osyr-llama-wake.service-sGcf8U"

# What services do to their folders while cp reads them (copy_live's own calls only: the sources are inside the
# place). $FAKE_LIVE_MODE: once (a save: the new content is there the next time), always, replaced (cp's other words
# for the same), other (a real error), both (a vanished file and a real error)
FAKE_LIVE = """
if [ -n "$FAKE_LIVE_PLACE" ]; then
    case "$1 $2" in *"/src/$FAKE_LIVE_PLACE/"*)
        echo call >> "$FAKE_LIVE_LOG"
        n=$(wc -l < "$FAKE_LIVE_LOG")
        place=$(echo "$2" | sed "s|\\(/src/$FAKE_LIVE_PLACE\\)/.*|\\1|")
        gone="cp: cannot stat '$place/x.tmp': No such file or directory"
        full="cp: error writing 'x': No space left on device"
        # (the person's language: cp's words are only known in the C locale)
        [ "$LC_ALL" = C ] || gone="cp: no se puede efectuar 'stat' sobre 'x': No existe el fichero o el directorio"
        case "$FAKE_LIVE_MODE" in
            once|replaced) if [ "$n" = 1 ]; then
                    REAL_CP "$@"; rm "$place/going"; printf final > "$place/state"
                    [ "$FAKE_LIVE_MODE" = replaced ] && gone="cp: skipping file 'x', as it was replaced while being copied"
                    echo "$gone" >&2; exit 1
                fi ;;
            always) echo "$gone" >&2; exit 1 ;;
            other) echo "$full" >&2; exit 1 ;;
            both) echo "$gone" >&2; echo "$full" >&2; exit 1 ;;
        esac ;;
    esac
fi
"""

# A cp that fails as the real one did when a private folder vanished between its listing and its reading (the folder
# goes, the message is cp's own), or with the error FAKE_CP_ERROR names; everything else is the real cp
FAKE_CP = """#!/bin/sh
err="$FAKE_CP_ERROR"
LIVE_PART
dst=""; for a in "$@"; do dst="$a"; done
for a in "$@"; do
    [ "$a" = "$dst" ] && continue
    case "$a" in -*) continue ;; esac
    gone=$(find "$a/" -name 'systemd-private-*' -prune -print 2>/dev/null | head -n 1)
    [ -n "$gone" ] && { rm -rf "$gone"; err="cp: cannot stat '$gone': No such file or directory"; }
done
REAL_CP "$@"
rc=$?
[ -n "$err" ] && { echo "$err" >&2; exit 1; }
exit $rc
"""


def run_install(name, encrypted=False, vanish=False, cp_error="", unreadable=False, without=(), live=None, merging=None, late=False, chowns=None,
                links=()):
    """install() over folders: mounts are pretended (a bind is a link; a tmpfs moves the folder aside and leaves an
    empty one of its mode until umount). live: (place, mode) for FAKE_LIVE; merging: the same for the encrypted part's
    copier (shutil.copy2). without: folders the running system does not have; links: places that are links instead.
    late: the services write in every place of PLACES just before the big copy (making the folders that are missing).
    chowns: a list that gets os.chown's calls. Returns (error or None, target, source,
    commands)."""
    base = os.path.join(TMP, f"copy-{name}")
    source, work = os.path.join(base, "running"), os.path.join(base, "work")
    os.makedirs(base)
    write(source, "etc/fstab", "")
    write(source, "etc/passwd", "root:x:0:0::/root:/bin/sh\n")
    write(source, "etc/group", "root:x:0:\n")
    os.makedirs(os.path.join(source, "etc/osyr"))
    write(source, "usr/bin/tool", "a system file")
    write(source, "var/lib/osyr/keep", "a file that matters")
    write(source, "var/tmp/leftover", "temporary")
    write(source, f"var/tmp/{PRIVATE}/tmp/x", "private")
    write(source, f"tmp/{PRIVATE}/tmp/x", "private")
    write(source, "var/log/journal/abc/system.journal", "J1")
    for place in ("var/lib/iwd", "var/lib/bluetooth", "var/spool/cron", "var/lib/osyr", "var/cache/private/osyr-llama"):
        write(source, f"{place}/state", "old")
    write(source, "var/cache/private/osyr-llama/slots/prefix-u1000-aaaa.bin", "S")
    write(source, "var/cache/private/osyr-llama/shaders/s", "mesa")
    for rel, mode in (("var/tmp", 0o1777), ("tmp", 0o1777), ("var/lib/iwd", 0o700),
                      ("var/cache/private/osyr-llama/slots", 0o750)):
        os.chmod(os.path.join(source, rel), mode)
    os.utime(os.path.join(source, "var/lib/iwd"), (10 ** 9, 10 ** 9))
    if live:   # (listed by the first try, gone by the second: it must not stay in the new system)
        write(source, f"{live[0]}/going", "stale")
    for rel in without:
        shutil.rmtree(os.path.join(source, rel))
    for rel in links:
        os.makedirs(os.path.join(base, "elsewhere"), exist_ok=True)
        shutil.rmtree(os.path.join(source, rel))
        os.symlink(os.path.join(base, "elsewhere"), os.path.join(source, rel))
    if unreadable:
        os.chmod(write(source, "usr/bin/broken", "x"), 0)
    commands, moved = [], {}

    def fake_run(args, input=None):
        commands.append(args)
        if args[0] != "mount" and args[0] != "umount":
            return ""
        where = args[-1]
        if args[1:2] == ["--bind"] and args[2] == source:
            os.rmdir(where)
            os.symlink(source, where)
        elif "tmpfs" in args and where.startswith(f"{work}/src/"):
            moved[where] = os.path.join(base, f"aside-{len(moved)}")
            os.rename(where, moved[where])
            os.mkdir(where)
            os.chmod(where, int(args[args.index("-o") + 1].split("mode=")[1], 8))
        elif args[0] == "umount" and where in moved:
            os.rmdir(where)
            os.rename(moved.pop(where), where)
        return ""

    real_unmount = inst.unmount_all

    def fake_unmount(mounted):
        real_unmount(mounted, lambda argv: (fake_run(argv), subprocess.CompletedProcess(argv, 0, "", ""))[1])

    names = ("run", "unmount_all", "free_disk", "partition", "blkid", "install_grub", "luks_format", "WORK", "NO_IDLE")
    keep = {n: getattr(inst, n) for n in names}
    path, info = os.environ["PATH"], inst.INSTALL_INFO
    real_fill = privstate.fill   # (the store is root's on a real disk: mine here)
    privstate.fill = lambda *a, **k: real_fill(*a, owner=ME, **k)
    fakes = os.path.join(base, "fake-bin")
    write(fakes, "cp", FAKE_CP.replace("LIVE_PART", FAKE_LIVE).replace("REAL_CP", shutil.which("cp")), 0o755)
    env = {"FAKE_CP_ERROR": cp_error}
    log = os.path.join(base, "live.log")
    if live:
        env.update(FAKE_LIVE_PLACE=live[0], FAKE_LIVE_MODE=live[1], FAKE_LIVE_LOG=log, LC_ALL="es_ES.UTF-8")
    real_tree, real_chown = inst.copy_tree, os.chown

    def services_write(*a):
        for place, _ in privstate.PLACES:   # (on the running system: under a mask it is the folder set aside)
            real = moved.get(f"{work}/src/{place}", os.path.join(source, place))
            if not os.path.isdir(real):
                privstate.make_folder(source, place, 0o700)
            write(real, "late", "written during the copy")
            if place == "var/cache/private/osyr-llama":
                write(real, "slots/prefix-u1000-b.bin", "a prompt")
        return real_tree(*a)

    def chown(path, uid, gid, **kw):
        chowns.append((str(path), uid, gid))
        return real_chown(path, uid, gid, **kw)
    real_copy2, pause = shutil.copy2, privstate.VANISH_PAUSE
    privstate.VANISH_PAUSE = 0

    def copy2(s, d, **kw):
        place, mode = merging
        if f"/src/{place}/" not in s:
            return real_copy2(s, d, **kw)
        with open(log, "a") as f:
            f.write("call\n")
        first = len(open(log).readlines()) == 1
        if mode == "other":
            raise PermissionError(13, "Permission denied", s)
        if mode == "always":
            raise FileNotFoundError(2, "No such file or directory", s)
        if first:
            real_copy2(s, os.path.join(os.path.dirname(d), "going"), **kw)
            write(source, f"{place}/state", "final")
            raise FileNotFoundError(2, "No such file or directory", s)
        return real_copy2(s, d, **kw)
    inst.run, inst.unmount_all = fake_run, fake_unmount
    inst.free_disk = lambda d: None
    inst.partition = lambda p, size: (0x1234, ("p1", "p2", "p3", "p4"))
    inst.blkid = lambda dev, tag: "uuid-" + dev
    inst.install_grub = lambda *a: None
    inst.luks_format = lambda *a: None
    inst.WORK, inst.NO_IDLE = work, os.path.join(base, "no-idle")
    inst.INSTALL_INFO = "/etc/osyr/install.conf"
    if vanish or cp_error or live:
        os.environ["PATH"] = fakes + os.pathsep + path
        os.environ.update(env)
    if merging:
        shutil.copy2 = copy2
    if late:
        inst.copy_tree = services_write
    if chowns is not None:
        os.chown = chown
    error, before = None, os.environ.get("LC_ALL")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            inst.install({"name": "vdz", "path": "/dev/vdz", "size": str(64 * 10 ** 9), "model": "M"},
                         "tea kettle river lamp" if encrypted else None, source=source)
    except inst.InstallError as e:
        error = str(e)
    finally:
        inst.copy_tree, os.chown = real_tree, real_chown
        os.environ["PATH"] = path
        for k in env:
            os.environ.pop(k, None)
        if before is not None:
            os.environ["LC_ALL"] = before
        shutil.copy2, privstate.VANISH_PAUSE = real_copy2, pause
        for n, v in keep.items():
            setattr(inst, n, v)
        inst.INSTALL_INFO = info
        privstate.fill = real_fill
    check(f"copy-{name}-unmounted", not moved, moved)
    return error, f"{work}/target", source, commands


def copy_cases():
    for enc in (False, True):
        tag = "encrypted" if enc else "plain"
        um = os.umask(0o077)
        try:
            error, target, source, commands = run_install(tag, encrypted=enc)
        finally:
            os.umask(um)
        check(f"copy-{tag}-installs", error is None, error)
        for rel in ("tmp", "var/tmp"):
            d = os.path.join(target, rel)
            check(f"copy-{tag}-{rel}-empty-1777", os.path.isdir(d) and os.listdir(d) == []
                  and stat.S_IMODE(os.stat(d).st_mode) == 0o1777, os.path.isdir(d) and os.listdir(d))
        check(f"copy-{tag}-journal-empty", os.listdir(os.path.join(target, "var/log/journal")) == [])
        check(f"copy-{tag}-the-rest-copied", os.path.isfile(os.path.join(target, "usr/bin/tool"))
              and os.path.isfile(os.path.join(target, "var/lib/osyr/keep")))
        check(f"copy-{tag}-running-system-untouched", os.path.isfile(os.path.join(source, f"var/tmp/{PRIVATE}/tmp/x"))
              and os.path.isfile(os.path.join(source, "var/log/journal/abc/system.journal")))
        private = [i for i, c in enumerate(commands) if c[:2] == ["mount", "--make-private"]]
        masked = [i for i, c in enumerate(commands) if "tmpfs" in c and "/src/" in c[-1]]
        check(f"copy-{tag}-src-private-before-any-mask", private and masked and private[0] < min(masked), commands)
        check(f"copy-{tag}-each-place-masked-once", len(masked) == len({commands[i][-1] for i in masked}))
    error = run_install("vanishes", vanish=True)[0]
    check("copy-private-folder-vanishing-does-not-fail", error is None, error)
    # a real failure still stops the installation, with cp's words
    for name, said in (("disk-full", "cp: error writing 'x': No space left on device"),
                       ("missing-file", "cp: cannot stat 'usr/bin/tool': No such file or directory"),
                       ("io-error", "cp: error reading 'x': Input/output error")):
        error = run_install(name, cp_error=said)[0]
        check(f"copy-{name}-still-fails", error is not None and error.startswith("copy failed: ") and said in error, error)
    if os.getuid() != 0:
        error = run_install("unreadable", unreadable=True)[0]
        check("copy-unreadable-file-still-fails", error is not None and "copy failed" in error and "broken" in error, error)


def calls(name):
    """How many times the copier of run_install(name) tried the place that was being written."""
    try:
        with open(os.path.join(TMP, f"copy-{name}", "live.log")) as f:
            return len(f.readlines())
    except FileNotFoundError:
        return 0


def text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def live_cases():
    """The small state folders that services rewrite, and the model's saved prompts."""
    places = ("var/lib/iwd", "var/lib/bluetooth", "var/spool/cron", "var/lib/osyr")
    for enc in (False, True):
        tag = "state-encrypted" if enc else "state-plain"
        um = os.umask(0o077)
        try:
            error, target, source, commands = run_install(tag, encrypted=enc)
        finally:
            os.umask(um)
        check(f"{tag}-installs", error is None, error)
        store = os.path.join(TMP, f"copy-{tag}", "work", "home", ".osyr-state")
        masked = {c[-1].split("/work/src/")[1] for c in commands if "tmpfs" in c and "/work/src/" in c[-1]}
        for place in places + ("var/cache/private/osyr-llama", "var/log/journal"):
            check(f"{tag}-masks-{place}", place in masked, masked)
        real = os.path.join(source, "var/lib/iwd")
        for place in places:
            name = dict(privstate.PLACES).get(place)
            got = text(os.path.join(store, name, "state") if enc and name else os.path.join(target, place, "state"))
            check(f"{tag}-{place}-arrives", got == "old", got)
            if enc and name:   # (what belongs to the encrypted part never lands on the clear root)
                check(f"{tag}-{place}-not-on-the-clear-root", os.listdir(os.path.join(target, place)) == [])
        iwd = os.stat(os.path.join(store, "iwd") if enc else os.path.join(target, "var/lib/iwd"))
        check(f"{tag}-owner-and-mode-kept", stat.S_IMODE(iwd.st_mode) == 0o700 and iwd.st_uid == os.stat(real).st_uid)
        if not enc:
            check(f"{tag}-times-kept", iwd.st_mtime == 10 ** 9, iwd.st_mtime)
        cache = os.path.join(store, "llama-cache") if enc else os.path.join(target, "var/cache/private/osyr-llama")
        slots = os.path.join(cache, "slots")
        check(f"{tag}-slots-folder-empty", os.path.isdir(slots) and os.listdir(slots) == []
              and stat.S_IMODE(os.stat(slots).st_mode) == 0o750, os.path.isdir(slots) and os.listdir(slots))
        check(f"{tag}-rest-of-model-cache-arrives", text(os.path.join(cache, "shaders/s")) == "mesa")
        check(f"{tag}-running-slots-untouched",
              text(os.path.join(source, "var/cache/private/osyr-llama/slots/prefix-u1000-aaaa.bin")) == "S")
    # a system without /var/tmp: the new one still gets it
    um = os.umask(0o077)
    try:
        error, target = run_install("no-var-tmp", without=("var/tmp",))[:2]
    finally:
        os.umask(um)
    d = os.path.join(target, "var/tmp")
    check("copy-without-var-tmp-makes-it-1777", error is None and os.path.isdir(d)
          and stat.S_IMODE(os.stat(d).st_mode) == 0o1777, error)

    # a file that vanishes while its folder is copied (cp: every plain place, and /var/lib/osyr when encrypted)
    for enc, place in [(False, p) for p in places + ("var/cache/private/osyr-llama",)] + [(True, "var/lib/osyr")]:
        tag = f"{'enc' if enc else 'plain'}-{place.rsplit('/', 1)[1]}"
        for mode in ("once", "replaced"):
            error, target = run_install(f"{mode}-{tag}", encrypted=enc, live=(place, mode))[:2]
            d = os.path.join(target, place)
            check(f"live-{mode}-{tag}", error is None and calls(f"{mode}-{tag}") == 2
                  and text(os.path.join(d, "state")) == "final" and not os.path.exists(os.path.join(d, "going")),
                  (error, calls(f"{mode}-{tag}"), text(os.path.join(d, "state"))))
        for mode, tries in (("always", 3), ("other", 1), ("both", 1)):
            error = run_install(f"{mode}-{tag}", encrypted=enc, live=(place, mode))[0]
            check(f"live-{mode}-stops-{tag}", error is not None and error.startswith("copy failed: ")
                  and calls(f"{mode}-{tag}") == tries, (error, calls(f"{mode}-{tag}")))
    # the same on the way to the encrypted part (privstate.fill)
    for place, name in [(p, n) for p, n in privstate.PLACES if n != "journal"]:
        run = f"fill-once-{name}"
        error = run_install(run, encrypted=True, merging=(place, "once"))[0]
        d = os.path.join(TMP, f"copy-{run}", "work", "home", ".osyr-state", name)
        check(f"fill-once-{name}", error is None and calls(run) >= 2 and text(os.path.join(d, "state")) == "final"
              and not os.path.exists(os.path.join(d, "going")), (error, calls(run)))
        for mode, tries in (("always", 3), ("other", 1)):
            run = f"fill-{mode}-{name}"
            error = run_install(run, encrypted=True, merging=(place, mode))[0]
            check(f"fill-{mode}-stops-{name}", error is not None and "to the encrypted part" in error
                  and calls(run) == tries, (error, calls(run)))


def absent_cases():
    """Encrypted: a place that no service has made yet when the installation starts stays off the clear root."""
    absent = [p for p, _ in privstate.PLACES]

    def clear(target):
        return {p: os.listdir(os.path.join(target, p)) for p in absent
                if os.path.isdir(os.path.join(target, p)) and os.listdir(os.path.join(target, p))}

    um = os.umask(0o077)
    try:
        error, target, source, commands = run_install("absent-late", encrypted=True, without=absent, late=True)
    finally:
        os.umask(um)
    check("absent-installs", error is None, error)
    check("absent-nothing-on-the-clear-root", clear(target) == {}, clear(target))
    masked = {c[-1].split("/work/src/")[1] for c in commands if "tmpfs" in c and "/work/src/" in c[-1]}
    check("absent-all-masked", set(absent) <= masked, masked)
    store = os.path.join(TMP, "copy-absent-late", "work", "home", ".osyr-state")
    for place, name in privstate.PLACES:
        check(f"absent-{name}-folder-on-the-clear-root", os.path.isdir(os.path.join(target, place)))
        got = text(os.path.join(store, name, "late"))
        check(f"absent-{name}-in-the-store", os.path.isdir(os.path.join(store, name))
              and got == (None if name == "journal" else "written during the copy"), got)
    check("absent-late-prompt-not-copied", not os.path.exists(os.path.join(store, "llama-cache/slots/prefix-u1000-b.bin")))
    # as they are made on the running system, whatever the umask
    error, target, source, _ = run_install("absent-quiet", encrypted=True, without=absent + ["var/cache/private"])
    for place, mode in [(p, 0o2755 if n == "journal" else 0o700) for p, n in privstate.PLACES] + [("var/cache/private", 0o700)]:
        d = os.path.join(source, place)
        got = os.path.isdir(d) and stat.S_IMODE(os.stat(d).st_mode)
        check(f"absent-made-{place}-{mode:o}", error is None and got == mode, (error, got))
    # failure paths: the big copy fails, the encrypted part's copier fails
    for name, kw in (("absent-cp-fails", {"cp_error": "cp: error writing 'x': No space left on device"}),
                     ("absent-fill-fails", {"merging": ("var/lib/iwd", "other")})):
        error, target = run_install(name, encrypted=True, without=absent[1:], late=True, **kw)[:2]
        check(f"{name}-and-nothing-on-the-clear-root", error is not None and clear(target) == {}, (error, clear(target)))
    # a link in a place's stead: the installation stops, nothing is made or copied through it
    error, target = run_install("absent-link", encrypted=True, links=("var/lib/bluetooth",))[:2]
    check("absent-link-stops", error is not None and "var/lib/bluetooth" in error
          and os.listdir(os.path.join(TMP, "copy-absent-link", "elsewhere")) == []
          and not os.path.exists(os.path.join(target, "var/lib/bluetooth")), error)
    # unencrypted: nothing is made on the running system
    error, target, source, _ = run_install("absent-plain", without=absent)
    made = [p for p in absent if os.path.exists(os.path.join(source, p))]
    check("absent-plain-makes-nothing-on-the-running-system", error is None and made == [], (error, made))
    # each mask is taken away once; the copied folders get the owner of the running system's
    for enc in (False, True):
        chowns = []
        error, target, source, commands = run_install(f"once-{enc}", encrypted=enc, chowns=chowns)
        masked = [c[-1] for c in commands if "tmpfs" in c and "/work/src/" in c[-1]]
        times = {w: sum(c[0] == "umount" and c[-1] == w for c in commands) for w in masked}
        check(f"each-mask-unmounted-once-{enc}", error is None and masked and set(times.values()) == {1}, times)
        copied = ["var/lib/osyr"] if enc else list(inst.LIVE_STATE) + ["var/cache/private/osyr-llama/slots"]
        for place in copied:
            st = os.stat(os.path.join(source, place))
            check(f"copied-owner-set-{enc}-{place}",
                  (os.path.join(target, place), st.st_uid, st.st_gid) in chowns, chowns[-8:])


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
    carry_cases()
    review_cases()
    copy_cases()
    live_cases()
    absent_cases()
    print(f"{COUNT[0] - len(FAILED)}/{COUNT[0]} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
