"""osyr fence_exec — applies the Landlock ruleset given as a file descriptor, then runs the command (see fence.py).

Usage (started by shell.run with python3 -I, the ruleset's descriptor kept open for it):
    python3 -I fence_exec.py FD -- PROGRAM ARGS...
Standard library only. On any failure it writes "osyr-fence: ..." to standard error and exits 125 without running the
command: a line is never run half fenced."""
import ctypes
import os
import sys


def main():
    try:
        fd = int(sys.argv[1])
        if sys.argv[2] != "--" or len(sys.argv) < 4:
            raise ValueError("usage")
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(38, 1, 0, 0, 0) != 0:   # PR_SET_NO_NEW_PRIVS
            raise OSError(ctypes.get_errno(), "no_new_privs")
        if libc.syscall(446, fd, 0) != 0:     # landlock_restrict_self
            raise OSError(ctypes.get_errno(), "landlock_restrict_self")
        os.close(fd)
    except (OSError, ValueError, IndexError) as e:
        sys.stderr.write(f"osyr-fence: {e}\n")
        os._exit(125)
    try:
        os.execvp(sys.argv[3], sys.argv[3:])
    except OSError as e:
        sys.stderr.write(f"osyr-fence: cannot start {sys.argv[3]}: {e}\n")
        os._exit(127)


main()
