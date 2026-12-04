"""Copies the files OSYR ships for the user's folder (/usr/share/osyr/skel/: .bashrc,
.bash_profile) into the home, as the user, when the shipped version changes.

Root never writes in /home (the code updater skips it), so a link planted there
cannot make root change anything else. Same three-way rule as 'osyr update code':
  base   = the shipped version copied last time (kept in ~/.local/state/osyr/skel-base),
  new    = the shipped one now, current = the user's file.
  - the user's file is as shipped last time -> the new one is installed
  - only the user changed it                -> it is kept
  - both changed, or the base is unknown    -> the user's is kept; the new one is
                                               left alongside as <file>.osyr-new
IMPORTANT: the two files under board/osyr/rootfs-overlay/home/osyr/ (.bashrc, .bash_profile) are
FROZEN, byte for byte, and must not be edited or removed. They stay only for systems that still
run an updater from before this change: that updater would see them gone from the new tree and
delete them from the user's home (.bash_profile starts the session). The copies in
usr/share/osyr/skel/ are the ones to edit from now on. The new updater ignores home/.

A file that is a link is the user's own arrangement (dotfiles managers): not touched.
"""
import os
import stat
import tempfile

SKEL = "/usr/share/osyr/skel"


def state_dir():
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"),
                        "osyr", "skel-base")


def read(path):
    """Contents of a regular file; None if it is missing, a link or anything else."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def write(path, data):
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".osyr-tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            os.fchmod(f.fileno(), 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def sync(skel=SKEL, home=None, base_dir=None):
    """Returns {name: what was done}: installed, current, kept, conflict, skipped."""
    home = home or os.path.expanduser("~")
    base_dir = base_dir or state_dir()
    done = {}
    try:
        names = sorted(os.listdir(skel))
    except OSError:
        return done
    for name in names:
        new = read(os.path.join(skel, name))
        if new is None:
            continue
        dest = os.path.join(home, name)
        base_path = os.path.join(base_dir, name)
        try:
            # What older versions of the updater left behind while writing here
            if os.path.lexists(dest + ".osyr-tmp"):
                os.unlink(dest + ".osyr-tmp")
            if os.path.islink(dest):
                done[name] = "skipped"
                continue
            cur, base = read(dest), read(base_path)
            if os.path.lexists(dest) and cur is None:
                done[name] = "skipped"  # a folder or something else with that name
            elif cur == new:
                done[name] = "current"
            elif cur is None and base == new:
                done[name] = "kept"  # the user deleted it: not brought back
            elif cur is None or (base is not None and cur == base):
                write(dest, new)
                done[name] = "installed"
            elif base == new:
                done[name] = "kept"  # only the user changed it
            else:
                if read(dest + ".osyr-new") != new:
                    write(dest + ".osyr-new", new)
                done[name] = "conflict"
            if done[name] in ("installed", "current") and base != new:
                write(base_path, new)
        except OSError as e:
            done[name] = f"error: {e}"
    return done
