"""OSYR's own folders in the person's home (~/.config/osyr, ~/.local/share/osyr, ~/.local/state/osyr): made closed to
every account but the person's (mode 0700), and closed again at each start when an older one is open.

The home itself is already 0700 (osyr-getty closes it at every start), so another account cannot get to these folders
anyway: this is a second lock, in depth. `osyr security status` (assistant.secret_places_private) reads their modes.
"""
import os


def makedirs(path):
    """Like os.makedirs(path, exist_ok=True), but every folder it has to make is created 0700 (Python gives the mode
    to the last one only, and the others get the umask's)."""
    missing, p = [], path
    while p and not os.path.isdir(p):
        missing.append(p)
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    for q in reversed(missing):
        try:
            os.mkdir(q, 0o700)
        except FileExistsError:
            pass


def close(home, uid):
    """Closes (0700) OSYR's folders in `home` that exist, belong to `uid` and are open to the group or others. Each is
    opened by name from the home with no link followed, and changed through that open folder: a link put in the
    place of one cannot send the change somewhere else. Returns the folders it closed, as paths below the home."""
    done = []
    try:
        top = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return done
    try:
        for rel in (".config/osyr", ".local/share/osyr", ".local/state/osyr"):
            fd = os.dup(top)
            try:
                for part in rel.split("/"):
                    nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    os.close(fd)
                    fd = nxt
                st = os.fstat(fd)
                if st.st_uid == uid and st.st_mode & 0o077:
                    os.fchmod(fd, 0o700)
                    done.append(rel)
            except OSError:
                pass   # (not there, a link, or not allowed: left as it is)
            finally:
                os.close(fd)
    finally:
        os.close(top)
    return done


if __name__ == "__main__":   # python3 -I ownfolders.py HOME UID  (osyr-getty, as root, at each start)
    import sys
    for r in close(sys.argv[1], int(sys.argv[2])):
        print(r)
