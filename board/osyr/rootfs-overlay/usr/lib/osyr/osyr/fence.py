"""osyr fence — the kernel keeps a line without the administrator's rights away from the chat's terminal (Landlock).

A line the assistant runs is a program of the person, and the person's own programs may open the terminal devices
(/dev/pts/N is theirs; /proc/<pid>/fd/0 of another program leads there): a line could print a fake password question in
the chat's window and read what is typed. Text checks cannot close that (a path can be built in a hundred ways); the
kernel can. Before the line starts, a Landlock ruleset is made that handles every file right and allows everything
except the terminal devices: every entry of / other than /dev, every entry of /dev other than pts, ptmx, tty, tty<N>,
console and vcs*. What the line reaches is judged by the file it ends at, so a link, '..', /proc/<pid>/fd/N,
/proc/<pid>/root/dev/pts/N or /dev/char/136:N is refused just like /dev/pts/N (tests/security_cases.py checks it with a
pty of its own). Serial ports (ttyUSB*, ttyACM*, ttyS*) stay. Listing /dev and /dev/pts still works (read_dir only).

The ruleset is made here, in the chat; fence_exec.py (a small Python program started by python3 -I) applies it to
itself with no_new_privs and starts bash, so nothing but plain system calls runs between fork and exec (the chat has
threads; a preexec_fn would run Python code there). no_new_privs also means a line without rights gets no setuid or
file-capability rights: sudo, newuidmap/newgidmap (rootless podman started by hand in a line), unix_chkpwd,
the D-Bus helper (docs/SECURITY.md).

A computer whose kernel has no Landlock cannot fence: shell.run refuses a line without rights then, unless the
chat asked the person about this very line and passes unfenced=True.
"""
import ctypes
import os
import stat
import struct

SYS_CREATE, SYS_ADD, SYS_RESTRICT = 444, 445, 446      # (the same numbers on x86_64 and arm64)
CREATE_VERSION = 1
RULE_PATH_BENEATH = 1
# access rights by the ABI that added them
EXECUTE, WRITE_FILE, READ_FILE, READ_DIR, REMOVE_DIR, REMOVE_FILE = 1 << 0, 1 << 1, 1 << 2, 1 << 3, 1 << 4, 1 << 5
MAKE_CHAR, MAKE_DIR, MAKE_REG, MAKE_SOCK, MAKE_FIFO, MAKE_BLOCK, MAKE_SYM = (1 << n for n in range(6, 13))
REFER, TRUNCATE, IOCTL_DEV = 1 << 13, 1 << 14, 1 << 15
ABI1 = (1 << 13) - 1
FILE_RIGHTS = EXECUTE | WRITE_FILE | READ_FILE | TRUNCATE | IOCTL_DEV
TERMINAL_NAMES = ("pts", "ptmx", "tty", "console")


def _libc():
    return ctypes.CDLL(None, use_errno=True)


def abi():
    """The Landlock ABI version of this kernel, or 0 when it has none (not built, not enabled, or blocked)."""
    try:
        v = _libc().syscall(SYS_CREATE, None, 0, CREATE_VERSION)
    except (OSError, AttributeError):
        return 0
    return v if v > 0 else 0


def handled(version):
    mask = ABI1
    if version >= 2:
        mask |= REFER
    if version >= 3:
        mask |= TRUNCATE
    if version >= 5:
        mask |= IOCTL_DEV
    return mask


def available():
    return abi() >= 1


def terminal_name(name):
    """Is this entry of /dev one of the chat's terminal devices (or a place they come in)?"""
    return name in TERMINAL_NAMES or (name.startswith("tty") and name[3:].isdigit()) or name.startswith("vcs")


def _add(libc, fd, path, access):
    if os.path.islink(path):
        return
    try:
        pfd = os.open(path, os.O_PATH | os.O_CLOEXEC | os.O_NOFOLLOW)
    except OSError:
        return
    try:
        if not stat.S_ISDIR(os.fstat(pfd).st_mode):
            access &= FILE_RIGHTS   # (the kernel refuses directory rights on anything but a directory)
        attr = struct.pack("=Qi", access, pfd)
        if libc.syscall(SYS_ADD, fd, RULE_PATH_BENEATH, attr, 0) != 0:
            raise OSError(ctypes.get_errno(), "landlock_add_rule " + path)
    finally:
        os.close(pfd)


def ruleset(root="/"):
    """The file descriptor of a ruleset that allows everything but the terminal devices. Raises OSError when the kernel
    cannot make one. Symbolic links are left out of the rules (a link in / or /dev is followed to the file it leads
    to when the line opens it, and that file is judged: /dev/stdin leads to the line's own descriptor 0, /dev/fd/0 too)."""
    libc = _libc()
    version = abi()
    if version < 1:
        raise OSError(38, "no Landlock in this kernel")
    full = handled(version)
    attr = struct.pack("=Q", full)
    fd = libc.syscall(SYS_CREATE, attr, len(attr), 0)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset")
    try:
        _add(libc, fd, root, READ_DIR)
        dev = os.path.join(root, "dev")
        for name in os.listdir(root):
            if name != "dev":
                _add(libc, fd, os.path.join(root, name), full)
        _add(libc, fd, dev, READ_DIR)
        for name in os.listdir(dev):
            if not terminal_name(name):
                _add(libc, fd, os.path.join(dev, name), full)
    except BaseException:
        os.close(fd)
        raise
    return fd
