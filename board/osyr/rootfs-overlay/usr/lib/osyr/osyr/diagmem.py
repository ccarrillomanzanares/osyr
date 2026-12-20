"""OSYR — who holds the memory, for the problem report (memory.txt, osyr-diag).

One line per program name: how many processes, how much memory they hold in RAM (VmRSS) and how much of theirs is in
swap (VmSwap), from /proc/PID/status; the top 25 by RAM. Only the program's name (comm) is read, never the command
line (it can hold addresses and file names), and a name is cut to plain letters and digits. Names of other people's
programs are not listed: all the processes of the other people on this computer are added up in one line. Kernel
threads have no memory of their own, and a process that ended or cannot be read is counted, not listed.
"""
import os
import re

TOP = 25
NAME = re.compile(r"[^A-Za-z0-9._+-]")


def read_status(pid, proc="/proc"):
    """(name, uid, rss kB, swap kB) of a process from /proc/PID/status, None if it cannot be read, and rss None for
    a kernel thread (no VmRSS line)."""
    try:
        with open(f"{proc}/{pid}/status", "rb") as f:
            text = f.read(8192).decode("utf-8", "replace")
    except OSError:
        return None
    name, uid, rss, swap = None, None, None, 0
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        if key == "Name":
            name = rest.strip()
        elif key == "Uid":
            try:
                uid = int(rest.split()[0])
            except (ValueError, IndexError):
                uid = None
        elif key in ("VmRSS", "VmSwap"):
            try:
                kb = int(rest.split()[0])
            except (ValueError, IndexError):
                continue
            if key == "VmRSS":
                rss = kb
            else:
                swap = kb
    if name is None or uid is None:
        return None
    return NAME.sub("?", name)[:15] or "?", uid, rss, swap


def collect(proc="/proc", me=None, first_person=1000):
    me = os.getuid() if me is None else me
    mine, others = {}, {"n": 0, "rss": 0, "swap": 0}
    kernel = unreadable = 0
    for entry in os.listdir(proc):
        if not entry.isdigit():
            continue
        got = read_status(entry, proc)
        if got is None:
            unreadable += 1
            continue
        name, uid, rss, swap = got
        if rss is None:
            kernel += 1
            continue
        if uid == me or uid < first_person:
            row = mine.setdefault(name, {"n": 0, "rss": 0, "swap": 0})
        else:
            row = others
        row["n"] += 1
        row["rss"] += rss
        row["swap"] += swap
    return mine, others, kernel, unreadable


def mb(kb):
    return f"{kb / 1024:.1f}"


def text(proc="/proc", me=None):
    mine, others, kernel, unreadable = collect(proc, me)
    rows = sorted(mine.items(), key=lambda kv: (-kv[1]["rss"], kv[0]))
    out = [f"Processes by program name, top {TOP} by memory in RAM (VmRSS from /proc/PID/status; the name only, never the "
           "command line):",
           f"{'count':>6} {'RAM MB':>9} {'swap MB':>9}  program"]
    for name, r in rows[:TOP]:
        out.append(f"{r['n']:>6} {mb(r['rss']):>9} {mb(r['swap']):>9}  {name}")
    rest = rows[TOP:]
    if rest:
        out.append(f"{sum(r['n'] for _, r in rest):>6} {mb(sum(r['rss'] for _, r in rest)):>9} "
                   f"{mb(sum(r['swap'] for _, r in rest)):>9}  ({len(rest)} more programs)")
    out.append(f"{sum(r['n'] for _, r in rows):>6} {mb(sum(r['rss'] for _, r in rows)):>9} "
               f"{mb(sum(r['swap'] for _, r in rows)):>9}  total of the lines above (this person's programs and the system's)")
    if others["n"]:
        out.append(f"{others['n']:>6} {mb(others['rss']):>9} {mb(others['swap']):>9}  other people's programs, added up "
                   "(their names are not listed)")
    out.append(f"Not listed: {kernel} kernel thread(s) (no memory of their own) and {unreadable} process(es) that ended "
               "or could not be read.")
    return "\n".join(out)
