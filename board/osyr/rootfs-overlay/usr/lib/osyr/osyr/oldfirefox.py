"""Takes away the copy of Mozilla's Firefox that v0.69.0 to v0.76.0 downloaded to /home/.osyr/firefox
(docs/FIREFOX-MAIN-PLAN.md 1.6). Root's: osyr-old-firefox.service, started after osyr-boot-ok.service ends.

Only once the running system version is the kept one (grubenv starts it and no trial record names it): until then a
return to the previous version must find its copy. Safe to run on any machine in any state:
- it removes exactly /home/.osyr/firefox and nothing else;
- every folder on the way is opened from the one above with no link followed, and must be root's and writable by
  nobody else; the folder itself must be root's or the account osyr-firefox's, and a real folder;
- inside, links are removed as links, nothing is followed, nothing on another device or mount point is touched.
Anything else stops it, with the reason in the update log. The account osyr-firefox stays."""
import contextlib
import os
import pwd
import stat

PARTS = ("home", ".osyr", "firefox")
ACCOUNT, ACCOUNT_UID = "osyr-firefox", 971      # (board/osyr/users.txt)
MAX_DEPTH = 40
FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
MOUNTINFO = "/proc/self/mountinfo"


class Refused(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def log(event, **kw):
    """The update log and the journal (and this unit's own output)."""
    from . import update
    print("old Firefox copy:", event, " ".join(f"{k}={v}" for k, v in kw.items()), flush=True)
    update.log_event("update image", event, **kw)


def account_uid():
    try:
        return pwd.getpwnam(ACCOUNT).pw_uid
    except KeyError:
        return ACCOUNT_UID


def kept():
    """True when the running system version is the kept one. False whenever that cannot be told."""
    from . import image, slots
    try:
        sig, cur = slots.running()
        with image.locked():
            trial = image.read_trial()
            if trial is None and os.path.lexists(image.TRIAL):
                return False        # (a record that cannot be read)
            if trial and trial.get("slot") == cur:
                return False
            mounts = image.Mounts()
            try:
                esp = mounts.mount(slots.part(sig, 1), f"{image.WORK}/old-firefox-esp")
                env = slots.read_grubenv(f"{esp}/osyr/grub/grubenv")
            finally:
                mounts.close()
        return env.get("slot") == cur
    except (slots.SlotError, image.ImageError, OSError):
        return False


def mounted_under(path, mountinfo=None):
    """Is anything mounted on path or below it? True when that cannot be read."""
    try:
        with open(mountinfo or MOUNTINFO, encoding="utf-8", errors="surrogateescape") as f:
            points = [line.split()[4] for line in f if len(line.split()) > 4]
    except OSError:
        return True
    points = [p.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")
              for p in points]
    return any(p == path or p.startswith(path + "/") for p in points)


def empty(fd, dev, depth, freed):
    """Everything inside the open folder fd. freed: [bytes, entries], added to as they go."""
    for name in os.listdir(fd):
        st = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if st.st_dev != dev:
            raise Refused("OTHER_DEVICE")
        if stat.S_ISDIR(st.st_mode):
            if depth >= MAX_DEPTH:
                raise Refused("TOO_DEEP")
            sub = os.open(name, FLAGS, dir_fd=fd)
            try:
                if os.fstat(sub).st_dev != dev:
                    raise Refused("OTHER_DEVICE")
                empty(sub, dev, depth + 1, freed)
            finally:
                os.close(sub)
            os.rmdir(name, dir_fd=fd)
        else:
            os.unlink(name, dir_fd=fd)
        freed[0] += st.st_blocks * 512
        freed[1] += 1


def remove(top="/", root_uid=0, owner_uid=None, mountinfo=None):
    """(code, bytes freed, entries removed). top: where /home is looked for (the tests: a tree of theirs).
    code: NOT_THERE, REMOVED, or why it was not (or not wholly)."""
    owner_uid = account_uid() if owner_uid is None else owner_uid
    target = os.path.join(top, *PARTS)
    freed, fds = [0, 0], []
    try:
        fds.append(os.open(top, FLAGS))
        for i, part in enumerate(PARTS):
            st = os.fstat(fds[-1])
            if st.st_uid != root_uid or st.st_mode & 0o022:
                raise Refused("UNEXPECTED_PARENT")
            try:
                fds.append(os.open(part, FLAGS, dir_fd=fds[-1]))
            except FileNotFoundError:
                return "NOT_THERE", 0, 0
            except OSError:         # (a link or a file where a folder goes: ENOTDIR, ELOOP)
                raise Refused("NOT_A_FOLDER" if i == len(PARTS) - 1 else "UNEXPECTED_PARENT")
        st = os.fstat(fds[-1])
        if st.st_uid not in (root_uid, owner_uid) or st.st_mode & 0o022:
            raise Refused("UNEXPECTED_OWNER")
        if mounted_under(target, mountinfo):
            raise Refused("MOUNTED")
        empty(fds[-1], st.st_dev, 0, freed)
        os.rmdir(PARTS[-1], dir_fd=fds[-2])
        return "REMOVED", freed[0] + st.st_blocks * 512, freed[1]
    except Refused as e:
        return e.code, freed[0], freed[1]
    except OSError:
        return "NOT_REMOVED", freed[0], freed[1]
    finally:
        for fd in fds:
            with contextlib.suppress(OSError):
                os.close(fd)


def main():
    if os.geteuid() != 0:
        print("osyr-old-firefox: run by systemd, as root")
        return 1
    if not os.path.lexists(os.path.join("/", *PARTS)):
        return 0
    if not kept():
        log("old-firefox-kept-for-now", why="this system version is not the kept one")
        return 0
    code, size, entries = remove()
    if code == "NOT_THERE":
        return 0
    if code == "REMOVED":
        log("old-firefox-removed", bytes=size, entries=entries)
        return 0
    log("warning", code="OLD_FIREFOX_" + code, bytes=size, entries=entries)
    return 1
