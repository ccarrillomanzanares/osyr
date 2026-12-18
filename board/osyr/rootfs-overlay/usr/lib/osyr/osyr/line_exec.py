"""osyr line_exec — the first program of an administrator line, inside the control group made for that line (shell.py).

Usage (started by shell.run, through `systemd-run --user --scope`, which moves this very process into the new scope
before it execs us, with a pipe's write end kept open for it):
    python3 -I line_exec.py FD UNIT -- PROGRAM ARGS...   (each of PROGRAM and ARGS written in hexadecimal)
It reads its own control group (/proc/self/cgroup), checks that it is the scope UNIT, writes "OK <path>" to FD and
closes it, then execs PROGRAM. So nothing of the line runs before it is in its control group, and the chat learns the
group's path from the line's first process, before the line could move anywhere. On any failure it writes
"FAIL <why>" and exits 125 without running the line. When the chat had to point systemd-run at the person's runtime
folder (its own XDG_RUNTIME_DIR was missing or elsewhere), OSYR_LINE_RUNTIME holds the value the line must get back
("" for none), and it is put back before the line starts. (Hexadecimal, because systemd-run expands "$NAME" and "$$" in the
command it is given: a line's own "$$" would reach bash as "$".) Standard library only."""
import os
import sys


def main():
    try:
        fd, unit = int(sys.argv[1]), sys.argv[2]
        if sys.argv[3] != "--" or len(sys.argv) < 5:
            raise ValueError("usage")
    except (ValueError, IndexError) as e:
        sys.stderr.write(f"osyr-line: {e}\n")
        os._exit(125)
    try:
        path = ""
        with open("/proc/self/cgroup") as f:
            for line in f:
                if line.startswith("0::"):
                    path = line[3:].strip()
        if not path.endswith("/" + unit):
            raise OSError(0, f"not in its own control group ({path or 'none'})")
        os.write(fd, f"OK {path}\n".encode())
        os.close(fd)
    except OSError as e:
        try:
            os.write(fd, f"FAIL {e.strerror or e}\n".encode())
        except OSError:
            pass
        sys.stderr.write(f"osyr-line: {e.strerror or e}\n")
        os._exit(125)
    saved = os.environ.pop("OSYR_LINE_RUNTIME", None)
    if saved is not None:
        if saved:
            os.environ["XDG_RUNTIME_DIR"] = saved
        else:
            os.environ.pop("XDG_RUNTIME_DIR", None)
    try:
        argv = [bytes.fromhex(a).decode("utf-8", "surrogateescape") for a in sys.argv[4:]]
        os.execvp(argv[0], argv)
    except (OSError, ValueError) as e:
        sys.stderr.write(f"osyr-line: cannot start the command: {e}\n")
        os._exit(127)


main()
