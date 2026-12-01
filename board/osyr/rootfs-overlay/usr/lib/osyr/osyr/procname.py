"""OSYR — every OSYR program shows its own name in the process list.

Started through `#!/usr/bin/env python3`, all of them would be `python3` to ps, pgrep,
pkill, killall, pidof and top, so a `pkill python3` meant for a script of the user's
would also end the chat, the bar and OSYR's services (decided 1 Dec 2026: each one
carries its own name). own() is called by each program before anything else:

- the kernel's name (`/proc/self/comm`, 15 bytes at most), which pgrep, pkill, killall,
  pidof and top match by default, becomes the program's name;
- the command line (`/proc/self/cmdline`: `ps aux`, `pgrep -f`) loses the interpreter's
  words: `python3 /usr/bin/osyr-chat` becomes `/usr/bin/osyr-chat`, as a compiled program
  started by its path would be. It is written where the kernel keeps it, in this
  process's own memory (/proc/self/mem); Python keeps its own copy of the arguments.

Standard library only (there is no setproctitle in the image). Nothing here can stop a
program from starting: a name that cannot be set is left as it was.
"""
import os
import sys


def own(name, argv=None):
    """Names this process `name`; its command line becomes argv (default: the script's
    path and its arguments, or `name` and the arguments when started with -c)."""
    try:
        with open("/proc/self/comm", "w") as f:
            f.write(name[:15])
    except OSError:
        pass
    if argv is None:
        first = sys.argv[0] if sys.argv and os.path.basename(sys.argv[0]) == name else name
        argv = [first] + sys.argv[1:]
    try:
        cmdline(argv)
    except (OSError, ValueError, IndexError):
        pass


def cmdline(argv):
    """Writes argv over the process's command line, padded with zeros. Only when it fits in
    the space the kernel gave the original one (always, here: it is that one minus the
    interpreter's words)."""
    with open("/proc/self/stat", "rb") as f:
        fields = f.read().rsplit(b")", 1)[1].split()
    start, end = int(fields[45]), int(fields[46])   # arg_start and arg_end, fields 48 and 49 of proc(5)
    new = b"\0".join(os.fsencode(a) for a in argv) + b"\0"
    if not start or len(new) > end - start:
        return
    with open("/proc/self/mem", "r+b", buffering=0) as mem:
        mem.seek(start)
        mem.write(new.ljust(end - start, b"\0"))
