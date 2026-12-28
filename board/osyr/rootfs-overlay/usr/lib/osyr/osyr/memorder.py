"""OSYR — the order in which programs are ended when memory runs out (docs/ARCHITECTURE.md, "When memory runs out").

20 Dec 2026, on the owner's 7 GB laptop with 7 browser tabs: the kernel ended the sound (pipewire, pipewire-pulse,
wireplumber), the session's message bus and the diagnostic tunnel, each 0.1-3 MB and at oom_score_adj 200 (what
systemd's user manager gives its services by default), before the 659 MB web page at 0 that freed the memory. Since
then each kind of program has its place (a higher oom_score_adj is ended first; the kernel adds it, in thousandths of
the memory, to the program's size):

    900 browser tabs not on show (cog and its WebKit processes: the browser sets it, apps/browser)
    800 the tab on show, the diagrams editor's engine, the embedding model (osyr-embed.service)
    700 the Debian box's programs (podman --oom-score-adj)
    600 the vision model; 500 the language model and the speech recogniser (they load again when asked)
    100 ordinary user services (DefaultOOMScoreAdjust, /etc/systemd/user.conf.d/osyr-memorder.conf)
      0 system services
   -100 the session: sway, the chat and its terminal, the bars, the notices, the idle watcher, the user manager, the
        session's message bus, PipeWire and WirePlumber, the vault (it holds the unlocked vault: losing it only
        locks it), the diagnostic tunnel
    (100 too: what a person or the assistant runs, started at -100 from the session and raised at its start
    (at_least(PROGRAMS)): the terminals (osyr-term), the launcher's programs, osyr commands, the assistant's
    command lines, the Falken applications)
   -200 the screen locker (swaylock), last of all

A program may raise its own value, and lower it again down to the lowest value root gave one of its parents (the
session's -200: getty@tty1.service; the user services' -100: user@.service). own() is how an OSYR program takes its
place; diag_text() is the problem report's oom.txt. The pressure killer (systemd-oomd) acts before the kernel, on the
browser's tabs only (osyr-web.slice): docs/ARCHITECTURE.md.
"""
import os
import re
import subprocess

TAB_HIDDEN = 900
TAB_SHOWN = 800
ENGINE = 800        # an embedded web engine the person works in (the diagrams editor)
BOX = 700
USER_SERVICES = 100
PROGRAMS = 100      # what a person or the assistant runs: a terminal's programs, osyr commands, the Falken apps
SESSION = -100
LOCKER = -200


def own(value):
    """This process takes its place in the order (and its children after it). False when the kernel refused (a value
    below what root gave this process's parents: a login over SSH, a test): the program goes on as it was."""
    try:
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write(str(int(value)))
        return True
    except (OSError, ValueError):
        return False


def at_least(value):
    """Raises this process to `value` when it is lower (never lowers it): a program started from the session (-100)
    takes an ordinary program's place, PROGRAMS, so that a runaway one is not outlived by the session alone."""
    try:
        with open("/proc/self/oom_score_adj") as f:
            if int(f.read().strip()) >= int(value):
                return True
    except (OSError, ValueError):
        return False
    return own(value)


# --- oom.txt: what the journal says about programs ended for memory -----------------------------------------------

# The kernel's line (mm/oom_kill.c): "<why>: Killed process <pid> (<name>) total-vm:..kB, anon-rss:..kB, file-rss:..kB,
# shmem-rss:..kB, UID:.. pgtables:..kB oom_score_adj:<n>"
KERNEL = re.compile(r"Killed process \d+ \((?P<name>.{0,64}?)\) total-vm:\d+kB, anon-rss:(?P<anon>\d+)kB, "
                    r"file-rss:(?P<file>\d+)kB, shmem-rss:(?P<shmem>\d+)kB.*?oom_score_adj:(?P<adj>-?\d+)")
# systemd-oomd's (src/oom/oomd-manager.c): "Killed <cgroup> due to memory pressure for <cgroup> being A% > B% for >
# <time> with reclaim activity", or "... due to memory used (..) / total (..) and swap used (..) / total (..) ..."
OOMD = re.compile(r"Killed (?P<cg>/\S{0,512}) due to (?P<why>memory pressure|memory used|swap used)"
                  r"(?: for \S+ being (?P<now>[\d.]+)% > (?P<limit>[\d.]+)%)?")
WHEN = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)")
NAME_OK = re.compile(r"[^A-Za-z0-9._:+-]")
TAB_SCOPE = re.compile(r"osyr-web-(t[1-9][0-9]{0,8})-[0-9a-f]{1,16}\.scope")


def clean_name(name):
    """A program's kernel name (15 bytes, the program's own choice): only plain characters, never a command line."""
    return NAME_OK.sub("?", name)[:32] or "?"


def unit_kind(cgroup):
    """What oomd ended, from its control group's last part: a browser tab by its number, else the unit's own name."""
    last = cgroup.rstrip("/").rsplit("/", 1)[-1]
    m = TAB_SCOPE.fullmatch(last)
    return f"a browser tab ({m.group(1)})" if m else clean_name(last)


def parse(lines):
    """[event] from journal lines (journalctl -o short-iso): {"when", "by": "kernel"|"systemd-oomd", "what", ...}."""
    out = []
    for line in lines:
        w = WHEN.match(line)
        when = w.group(1) if w else "?"
        m = KERNEL.search(line)
        if m:
            mb = (int(m.group("anon")) + int(m.group("file")) + int(m.group("shmem"))) // 1024
            out.append({"when": when, "by": "kernel", "what": clean_name(m.group("name")), "mb": mb,
                        "adj": int(m.group("adj"))})
            continue
        m = OOMD.search(line) if "systemd-oomd" in line else None
        if m:
            ev = {"when": when, "by": "systemd-oomd", "what": unit_kind(m.group("cg")), "why": m.group("why")}
            if m.group("now"):
                ev["pressure"], ev["limit"] = m.group("now"), m.group("limit")
            out.append(ev)
    return out


def render(boots):
    """oom.txt's text from [(label, events or None when the journal could not be read)]."""
    text = ["Programs ended because memory ran out (the kernel's OOM killer and systemd-oomd; names only).", ""]
    for label, events in boots:
        if events is None:
            text.append(f"{label}: the journal could not be read")
        elif not events:
            text.append(f"{label}: none")
        else:
            text.append(f"{label}: {len(events)}")
            for e in events[-50:]:
                if e["by"] == "kernel":
                    text.append(f"  {e['when']} kernel ended {e['what']} ({e['mb']} MB, oom_score_adj {e['adj']})")
                else:
                    extra = f", pressure {e['pressure']}% > {e['limit']}%" if "pressure" in e else ""
                    text.append(f"  {e['when']} systemd-oomd ended {e['what']} ({e['why']}{extra})")
        text.append("")
    return "\n".join(text)


# The programs whose place the report shows (their kernel names: a fixed list, never what else the person runs)
WATCHED = ("sway", "swaylock", "swayidle", "systemd", "dbus-daemon", "dbus-broker", "pipewire", "pipewire-pulse",
           "wireplumber", "mako", "foot", "falken-tabbar", "osyr-chat", "osyr-vault", "osyr-tabbar", "osyr-status",
           "cog", "WPEWebProcess", "WPENetworkProcess", "osyr-browser", "osyr-browser-bi", "llama-server", "conmon", "ssh", "sshd", "greetd",
           "systemd-oomd")


def live_order(proc="/proc"):
    """{name: sorted set of oom_score_adj} of the WATCHED programs running now (any user's)."""
    seen = {}
    for pid in os.listdir(proc):
        if not pid.isdigit():
            continue
        try:
            with open(os.path.join(proc, pid, "comm")) as f:
                name = f.read().strip()
            if name not in WATCHED:
                continue
            with open(os.path.join(proc, pid, "oom_score_adj")) as f:
                adj = int(f.read().strip())
        except (OSError, ValueError):
            continue
        seen.setdefault(name, set()).add(adj)
    return {k: sorted(v) for k, v in seen.items()}


def journal(start, run=subprocess.run):
    """Lines of one boot's kernel messages and systemd-oomd's, or None (no journal, or not readable)."""
    lines, ok = [], False
    for args in (["-k"], ["-t", "systemd-oomd"]):
        try:
            p = run(["journalctl", "-b", str(start), "--no-pager", "-q", "-o", "short-iso", *args],
                    stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            continue
        if p.returncode == 0:
            ok = True
            lines += p.stdout.decode("utf-8", "replace").splitlines()
    return lines if ok else None


def diag_text(run=subprocess.run, proc="/proc"):
    """The problem report's oom.txt: what was ended for memory in this start and the one before, and the place of the
    session's programs now."""
    boots = []
    for start, label in ((0, "this start"), (-1, "the start before")):
        lines = journal(start, run)
        boots.append((label, None if lines is None else parse(lines)))
    text = [render(boots), "Their place now (oom_score_adj; higher is ended first):"]
    order = live_order(proc)
    for name in WATCHED:
        if name in order:
            text.append(f"  {name}: {' '.join(str(v) for v in order[name])}")
    try:
        with open("/proc/vmstat") as f:
            kills = next((ln.split()[1] for ln in f if ln.startswith("oom_kill ")), "?")
    except OSError:
        kills = "?"
    text.append(f"Kernel OOM kills since this start: {kills}")
    return "\n".join(text)
