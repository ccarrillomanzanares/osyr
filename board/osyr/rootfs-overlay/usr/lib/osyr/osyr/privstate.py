"""OSYR — the system's personal state on the encrypted /home (docs/SECURITY-PLAN.md 3.1, the small way).

Only /home is encrypted on an installed disk: the root is a copy of the public image and stays in clear (the whole
way, with a small initramfs, is plan 5.1). What the system writes about the people under /var would stay in clear
with it: the wifi passwords (iwd), the Bluetooth pairing keys, the crontabs, the journal, and the local model's
saved prompt, which holds the person's memory notes (plan 1.6). So, when the installation is encrypted, each of
those folders lives in one folder of the SYSTEM on the encrypted volume, STORE (root's, 0700; not inside anybody's
home: several people may share one computer one day) and is bind-mounted onto its place at every start by
osyr-private-state.service: after /home is open, before the journal's flush and before the services that use them.

- First start of an installation made before this existed (v0.60.0): a place found in clear with no copy in the
  store yet is moved in once: copied into a new folder, written to disk, renamed into place, and only then emptied
  on the root. Stopped half way, the next start does it again from where it is.
- A place that already has its store but holds things in clear (written during a start when it was not bound: /home
  did not open, an older system after going back): what the store lacks is added, nothing in the store is
  replaced, and the clear copy is removed.
- Nothing is done unless /home is a mount of its own (never into the clear root's own /home folder), the store is a
  real folder of root's closed to others, and the place is a real folder (a link is left alone and said).
- Unencrypted installations and the USB stick: nothing at all (`--check`, the unit's ExecCondition).

osyr-install fills the store itself when it installs with encryption, so these never touch the clear disk; `osyr
update image` does not copy a bound place to the new root (image.py, migrate), which binds the same store.
The store also holds HOMEKEYS (root's, 0700, empty here): the per-person keys of several people's homes go there
later (docs/MULTIUSER-PLAN.md). The model's cache lives in the store too: the folder is root's, the files inside are the
model service's own (DynamicUser: systemd hands its cache folder to the service's account at each start), one saved
prompt per account by name (warmup.slot_name).
Every step is said on stdout (the journal, tag osyr-private-state): names of places only, never their contents.
"""
import os
import shutil
import stat
import subprocess
import sys
import time

STORE = "/home/.osyr-state"
HOMEKEYS = "homekeys"   # inside the store: root's 0700, filled by the per-person encryption later
INSTALL_INFO = "/etc/osyr/install.conf"
UNIT = "etc/systemd/system/osyr-private-state.service"   # a root that has it binds these places itself
FLUSHED = "/run/systemd/journal/flushed"                 # journald writes to /var/log/journal once this exists
# The other system slot may still hold these places in clear (osyr security status reads it; image.py clears it when it
# rewrites or empties that slot). Its content is the slot's letter: nothing personal.
OTHER_SLOT_MARK = "/var/lib/osyr/private-state-other-slot"
# Not moved in at the first start, deleted: the model's saved prompts (hundreds of MB; made again when needed)
# (nor copied by osyr-install: the folder comes, empty)
DROP_AT_FIRST_MOVE = {"llama-cache": ("slots",)}
# Copying a place while its services go on: a file listed a moment ago may have been renamed over or deleted. The
# whole folder is then copied again, this many times at most, after this pause (seconds).
VANISH_TRIES, VANISH_PAUSE = 3, 1.0
# (the place on the root, its name in the store)
PLACES = [("var/lib/iwd", "iwd"), ("var/lib/bluetooth", "bluetooth"), ("var/spool/cron", "cron"),
          ("var/log/journal", "journal"), ("var/cache/private/osyr-llama", "llama-cache")]
# Folders on the way to a place that must be closed when they are made here (systemd's own rule for DynamicUser)
CLOSED_PARENTS = {"var/cache/private"}
BIND_OPTIONS = "remount,bind,nosuid,nodev,noexec"
# By their full paths: this runs as root
MOUNT, UMOUNT, JOURNALCTL = "/usr/bin/mount", "/usr/bin/umount", "/usr/bin/journalctl"


def encrypted(root="/"):
    """True when this root is an installation with an encrypted /home (install.conf says ENCRYPTED=yes)."""
    try:
        with open(os.path.join(root, INSTALL_INFO.lstrip("/"))) as f:
            return "ENCRYPTED=yes" in (line.strip() for line in f)
    except OSError:
        return False


def has_unit(root):
    """True when the system at root binds the places itself (an older one, after going back, does not)."""
    return os.path.isfile(os.path.join(root, UNIT))


def place_of(rel):
    """The (place, name) that holds a path relative to the root ('var/spool/cron/crontabs'), or None."""
    rel = rel.strip("/")
    for place, name in PLACES:
        if rel == place or rel.startswith(place + "/"):
            return place, name
    return None


def unescape(field):
    """A path as /proc/self/mountinfo and /proc/mounts write it (a space is \\040)."""
    out, i = "", 0
    while i < len(field):
        if field[i] == "\\" and i + 3 < len(field) and field[i + 1:i + 4].isdigit():
            out += chr(int(field[i + 1:i + 4], 8))
            i += 4
        else:
            out += field[i]
            i += 1
    return out


def mount_table(text):
    """{mount point: source} from /proc/mounts' text; the last line of a point wins (the one in force)."""
    out = {}
    for line in (text or "").splitlines():
        f = line.split()
        if len(f) >= 4:
            out[unescape(f[1])] = unescape(f[0])
    return out


def read_mounts(path="/proc/mounts"):
    try:
        with open(path) as f:
            return mount_table(f.read())
    except OSError:
        return {}


def bound(rel, mounts=None):
    """True when the place that holds rel is a mount point on the running system (bound from the store)."""
    found = place_of(rel)
    table = read_mounts() if mounts is None else mounts
    return found is not None and "/" + found[0] in table


# --- copying without losing owners, modes or links ------------------------------------------------------------------

def _same_owner_and_mode(st, path):
    os.chown(path, st.st_uid, st.st_gid, follow_symlinks=False)
    if not stat.S_ISLNK(st.st_mode):
        os.chmod(path, stat.S_IMODE(st.st_mode))


def merge(src, dst, differ=None, skip=(), rel=""):
    """Copies what is under src into dst (an existing folder): folders are entered, a file or link already in dst
    is kept as it is (never replaced); differ, a list, gets the relative path of each such file whose content is
    not the same. skip: relative folders whose contents are not copied (the folder itself is). Owners, modes, times
    and extended attributes come along; sockets and pipes are not copied. Returns the number of entries copied."""
    import filecmp
    n = 0
    for name in sorted(os.listdir(src)):
        s, d = os.path.join(src, name), os.path.join(dst, name)
        here = os.path.join(rel, name)
        st = os.lstat(s)
        if stat.S_ISDIR(st.st_mode):
            made = not os.path.lexists(d)
            if made:
                os.mkdir(d, 0o700)
                n += 1
            elif os.path.islink(d) or not os.path.isdir(d):
                continue
            if here not in skip:
                n += merge(s, d, differ, skip, here)
            if made:   # (a folder that was already there keeps its own)
                _same_owner_and_mode(st, d)
                shutil.copystat(s, d, follow_symlinks=False)
        elif os.path.lexists(d):
            if differ is not None and stat.S_ISREG(st.st_mode) and (
                    not os.path.isfile(d) or os.path.islink(d) or not filecmp.cmp(s, d, shallow=False)):
                differ.append(here)
            continue
        elif stat.S_ISLNK(st.st_mode):
            os.symlink(os.readlink(s), d)
            _same_owner_and_mode(st, d)
            n += 1
        elif stat.S_ISREG(st.st_mode):
            shutil.copy2(s, d, follow_symlinks=False)
            _same_owner_and_mode(st, d)
            n += 1
    return n


def merge_live(src, dst, skip=()):
    """merge() into an empty folder while the services of src go on: again from the start when a file vanishes."""
    for left in reversed(range(VANISH_TRIES)):
        try:
            return merge(src, dst, skip=skip)
        except FileNotFoundError:
            if not left:
                raise
            empty(dst)
            time.sleep(VANISH_PAUSE)


def empty(path):
    """Removes what is in a folder (not the folder), never following a link."""
    for name in os.listdir(path):
        p = os.path.join(path, name)
        if os.path.isdir(p) and not os.path.islink(p):
            shutil.rmtree(p)
        else:
            os.unlink(p)


def make_folder(root, rel, mode=0o755):
    """Makes rel under root with its missing parents (closed ones where systemd wants them closed)."""
    path = root
    parts = rel.strip("/").split("/")
    for i, part in enumerate(parts):
        path = os.path.join(path, part)
        if not os.path.lexists(path):
            here = "/".join(parts[:i + 1])
            os.mkdir(path, 0o700 if here in CLOSED_PARENTS else mode)
    return path


def store_problem(store, owner=0):
    """Why the store cannot be used, or None (made, root's and 0700, when it does not exist yet)."""
    try:
        st = os.lstat(store)
    except FileNotFoundError:
        os.mkdir(store, 0o700)
        os.chmod(store, 0o700)
        st = os.lstat(store)
    if not stat.S_ISDIR(st.st_mode):
        return "the store is not a folder (a link?)"
    if st.st_uid != owner:
        return "the store is not the system's"
    if st.st_mode & 0o077:
        os.chmod(store, 0o700)
    keys = os.path.join(store, HOMEKEYS)
    try:
        kst = os.lstat(keys)
    except FileNotFoundError:
        os.mkdir(keys, 0o700)
        os.chmod(keys, 0o700)
        kst = os.lstat(keys)
    if not stat.S_ISDIR(kst.st_mode) or kst.st_uid != owner:
        return "the store's homekeys is not a folder of the system's"
    if kst.st_mode & 0o077:
        os.chmod(keys, 0o700)
    return None


def fill(src_root, store, names_without_contents=(), owner=0, mode_from=None):
    """osyr-install: makes the store on the new encrypted volume from the places of src_root (the USB's system).
    A place in names_without_contents gets its folder and not what is inside (the USB's journal is not this
    computer's), and the folders of DROP_AT_FIRST_MOVE arrive empty. mode_from: where to take each folder's owner and mode when src_root is masked (the real system).
    Returns [names filled]."""
    problem = store_problem(store, owner)
    if problem:
        raise OSError(problem)
    done = []
    for place, name in PLACES:
        dst = os.path.join(store, name)
        if os.path.lexists(dst):
            continue
        src = os.path.join(src_root, place)
        meta = os.path.join(mode_from or src_root, place)
        os.mkdir(dst, 0o755)
        if os.path.isdir(meta) and not os.path.islink(meta):
            _same_owner_and_mode(os.lstat(meta), dst)
        if name not in names_without_contents and os.path.isdir(src) and not os.path.islink(src):
            merge_live(src, dst, skip=DROP_AT_FIRST_MOVE.get(name, ()))
        done.append(name)
    return done


# --- at every start -------------------------------------------------------------------------------------------------

def run(args):
    p = subprocess.run(args, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        raise OSError(f"{os.path.basename(args[0])}: {(p.stderr or p.stdout).strip()[-200:]}")


def bind(src, target):
    run([MOUNT, "--bind", src, target])
    run([MOUNT, "-o", BIND_OPTIONS, target])


def other_slot_marker(root="/"):
    return os.path.join(root, OTHER_SLOT_MARK.lstrip("/"))


def mark_other_slot(root="/"):
    """Records that the other system slot may still hold these places in clear (it gave them to this one when it
    was updated): `osyr security status` says so until an update rewrites that slot (image.py clears it)."""
    try:
        with open(os.path.join(root, INSTALL_INFO.lstrip("/"))) as f:
            slot = next((l.strip()[5:] for l in f if l.startswith("SLOT=")), "")
    except OSError:
        slot = ""
    if slot not in ("a", "b"):
        return
    path = other_slot_marker(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(("b" if slot == "a" else "a") + "\n")


def journal(word):
    """journalctl --relinquish-var / --flush: journald lets go of /var/log/journal, or writes there again."""
    try:
        run([JOURNALCTL, f"--{word}"])
    except OSError as e:
        print(f"journal: {word} did not work ({e})", flush=True)


def setup(root="/", store=STORE, owner=0, mounts=None, do_bind=bind, journal_step=journal, say=print):
    """Binds every place from the store, moving what is in clear into it first. Returns the number of places that
    could not be done (0: all bound)."""
    table = read_mounts() if mounts is None else mounts
    home = os.path.dirname(store.rstrip("/")) or "/"
    if root == "/" and home not in table:
        say(f"{home} is not mounted: nothing done (the places stay on the system disk)")
        return len(PLACES)
    problem = store_problem(store, owner)
    if problem:
        say(f"{problem}: nothing done")
        return len(PLACES)
    failed, moved_any = 0, False
    home_dev = table.get(home)
    for place, name in PLACES:
        target = os.path.join(root, place)
        src = os.path.join(store, name)
        if "/" + place in table:
            if home_dev is not None and table["/" + place] == home_dev:
                say(f"{name}: already on the encrypted disk")
            else:
                failed += 1
                say(f"{name}: something else is mounted there: left alone")
            continue
        try:
            if not os.path.lexists(target):
                make_folder(root, place)   # (its closed parents too: /var/cache/private is 0700, as systemd wants)
            relinquished = False
            if name == "journal" and root == "/" and os.path.exists(FLUSHED):
                journal_step("relinquish-var")   # (started late: journald has the folder open; let it go first)
                relinquished = True
            moved = place_one(target, src, name, say)
            if moved:
                empty(target)
                moved_any = True
            do_bind(src, target)
            if relinquished:
                journal_step("flush")
            say(f"{name}: on the encrypted disk" + (f" ({moved} moved from the system disk)" if moved else ""))
        except OSError as e:
            failed += 1
            say(f"{name}: not done ({e}); it stays on the system disk this time")
    if moved_any and root == "/":
        try:
            mark_other_slot(root)
        except OSError as e:
            say(f"could not note that the other system slot may hold older copies ({e})")
    return failed


def place_one(target, src, name, say):
    """Makes the store's folder of one place, with what the root has there. Returns how many entries were moved
    in (the root's copy is emptied by the caller, after this has been written to disk)."""
    if os.path.islink(target) or (os.path.lexists(target) and not os.path.isdir(target)):
        raise OSError("the place is a link or not a folder: left alone")
    st = os.lstat(target)
    if not os.path.lexists(src):
        tmp = src + ".new"
        if os.path.lexists(tmp):
            shutil.rmtree(tmp)
        os.mkdir(tmp, 0o700)
        n = merge(target, tmp, skip=DROP_AT_FIRST_MOVE.get(name, ()))
        _same_owner_and_mode(st, tmp)
        os.sync()
        os.rename(tmp, src)
        os.sync()
        return max(n, 1) if os.listdir(target) else 0
    if os.path.islink(src) or not os.path.isdir(src):
        raise OSError("its folder in the store is a link or not a folder")
    if not os.listdir(target):
        return 0
    differ = []
    n = merge(target, src, differ)
    if differ:
        # A copy in clear that differs from the store's (going back to an older system, then forward again): never
        # dropped. All of it is kept beside the store's folder, and said.
        keep = f"{src}.from-clear-{time.strftime('%Y%m%d-%H%M%S')}"
        os.mkdir(keep, 0o700)
        merge(target, keep)
        _same_owner_and_mode(st, keep)
        say(f"{name}: {len(differ)} file(s) on the system disk differ from the encrypted copy; kept in "
            f"{os.path.basename(keep)} beside it")
    os.sync()
    return max(n, 1)   # (what was left in clear is removed even when the store had it all)


def stop(root="/", mounts=None, journal_step=journal, say=print, umount=None):
    """At shutdown: unbinds the places (the services that use them have stopped, and the unit stops before home.mount:
    it is ordered after local-fs.target), so /home can be closed. journald lets go of the journal first. Each failure
    is said; returns how many."""
    table = read_mounts() if mounts is None else mounts
    umount = umount or (lambda path: subprocess.run([UMOUNT, path], capture_output=True, text=True))
    failed = 0
    for place, name in reversed(PLACES):
        if "/" + place not in table:
            continue
        if name == "journal" and root == "/":
            journal_step("relinquish-var")
        p = umount(os.path.join(root, place))
        if p.returncode != 0:
            failed += 1
            say(f"{name}: could not be unbound ({(p.stderr or p.stdout or '').strip()[-200:]})")
    return failed


def main(argv):
    if argv[:1] == ["--check"]:
        return 0 if encrypted() else 1
    if os.geteuid() != 0:
        print("Run as root (osyr-private-state.service does it at each start).", file=sys.stderr)
        return 2
    if not encrypted():
        print("Not an installation with an encrypted /home: nothing to do.", flush=True)
        return 0
    if argv[:1] == ["--stop"]:
        stop()
        return 0
    # (failures are said in the journal and counted by osyr security status; the unit stays active so that its stop
    # still unbinds what was bound)
    setup()
    return 0
