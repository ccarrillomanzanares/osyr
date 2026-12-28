"""osyr shell — runs a command for the agent, and keeps the saved permissions.

The design is in docs/SHELL-DESIGN.md. What may run is decided before, by
shellguard and by the person's answer in osyr-chat; this module only runs it:
as the user, with bash, without a keyboard (and, unless it is an administrator command,
without a terminal), with a time limit, with the same
English output whatever the system language, and with the output trimmed for
the model and saved whole to a file.
"""
from . import memorder
from . import ownfolders
from . import security
from . import fence
import ctypes
import json
import errno
import os
import re
import secrets
import shlex
import signal
import subprocess
import sys
import time

STATE = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "osyr")
OUTPUTS = os.path.join(STATE, "shell")          # whole outputs, the newest KEEP of them
AUDIT = os.path.join(STATE, "shell.log")        # every request: command, class, answer, exit code
PERMISSIONS = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                           "osyr", "permissions.json")
KEEP = 20
AUDIT_MAX = 1024 * 1024
TIMEOUT, TIMEOUT_MAX = 60, 600
OUT_MAX, ERR_MAX = 2800, 700   # characters of stdout and stderr the model sees
NO_EDITOR = "/usr/lib/osyr/no-editor"
ENV = {"LC_ALL": "C", "LANG": "C", "NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200", "LINES": "50",
       "PAGER": "cat", "GIT_PAGER": "cat", "MANPAGER": "cat", "LESS": "-FRX", "SYSTEMD_PAGER": "", "SYSTEMD_COLORS": "0", "GIT_TERMINAL_PROMPT": "0",
       "DEBIAN_FRONTEND": "noninteractive",
       # No keyboard here: a program that starts an editor by itself (crontab -e, systemctl edit, git commit without
       # -m, visudo) gets a script that fails at once and says what to do instead (10 Dec 2026, pilot 2: 'crontab -e'
       # hung until the timeout)
       "EDITOR": NO_EDITOR, "VISUAL": NO_EDITOR, "SYSTEMD_EDITOR": NO_EDITOR, "GIT_EDITOR": NO_EDITOR,
       "FCEDIT": NO_EDITOR,
       # git, whatever the repository says: no program to watch the files, no command as a way to
       # reach a server, and no rewriting of the index by a command that only looks (which is
       # what would start a hook). They are settings of this one run: the person's own git
       # settings, name and hooks for commits stay as they are. (What a repository can still
       # make git run is asked about first: shellguard.git_repo_runs.)
       # A repository kept inside another has settings of its own, which nobody checked:
       # 'status' and 'diff' say whether it moved to another commit, without going into it.
       "GIT_OPTIONAL_LOCKS": "0", "GIT_CONFIG_COUNT": "3",
       "GIT_CONFIG_KEY_0": "core.fsmonitor", "GIT_CONFIG_VALUE_0": "false",
       "GIT_CONFIG_KEY_1": "protocol.ext.allow", "GIT_CONFIG_VALUE_1": "never",
       "GIT_CONFIG_KEY_2": "diff.ignoreSubmodules", "GIT_CONFIG_VALUE_2": "dirty"}


def protect_self():
    """The chat's own /proc/<pid> files (fd, fdinfo, environ, mem) stop being readable by the other programs of the same
    person, which is who the lines the assistant runs are: PR_SET_DUMPABLE 0. Without it a line could open
    /proc/$PPID/fd/0, which is the terminal the chat runs in, to show a fake password question on it or to read what
    the person types. Only this process: a program it starts (the line's bash) is dumpable again once it execs, and
    its own /proc files are its own. Returns (True, "") or (False, why not); the chat writes it down in its log.
    The chat's name, command line and state (/proc/<pid>/comm, cmdline, stat, status) stay readable for ps and pgrep."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
            return False, os.strerror(ctypes.get_errno())
        if libc.prctl(PR_GET_DUMPABLE, 0, 0, 0, 0) != 0:
            return False, "the setting did not hold"
        # (Until round 6 of the review the chat was also a child subreaper, to find a line's orphans among its own
        # descendants; that made every orphan of every line a zombie of the chat. An administrator line now has a
        # control group of its own, end_line() below.)
    except (OSError, AttributeError, ValueError) as e:
        return False, f"{type(e).__name__}: {e}"
    return True, ""


PR_GET_DUMPABLE, PR_SET_DUMPABLE = 3, 4
HERE = os.path.dirname(os.path.abspath(__file__))
FENCE_EXEC = os.path.join(HERE, "fence_exec.py")
LINE_EXEC = os.path.join(HERE, "line_exec.py")
LINE_ID = "OSYR_LINE_ID"   # (fallback route only: the mark an administrator line's leftovers are found by)
CGROUP_FS = "/sys/fs/cgroup"
SYSTEMD_RUN = "/usr/bin/systemd-run"
# How an administrator line is ended (end_line): "require" on the OSYR image (a control group of its own, or the line
# is not run), "auto" elsewhere (the control group when the computer can make one, else the fallback, which says so),
# "off" (the fallback only; for tests). Set from the image's own file, never from the environment.
CGROUP_MODE = "require" if os.path.exists("/etc/osyr/build-info") else "auto"
# Programs an administrator line left in the chat's session that could not be killed: {(pid, start time): name}. While
# one of them is alive, no administrator line runs (check_session(); it clears by itself when they are gone).
LEFTOVERS = {}


def leftover_hint(pids):
    """The result's hint for a refused administrator line (read by the model): the program's name and pid."""
    return (f"Not run: a program left by the previous administrator command is still running ({_named(pids)}). "
            + LEFTOVER_ADVICE.format(pid=" ".join(str(p) for p in pids)))


LEFTOVER_ADVICE = ("Do not try to stop it yourself; tell the user to run `sudo kill {pid}` in a terminal of their own, or "
                   "to restart the computer.")


def _named(pids):
    names = {p: n for (p, _), n in LEFTOVERS.items()}
    return ", ".join(f"{names.get(p) or _name(p)}, pid {p}" for p in pids)


def _stat(pid):
    """(ppid, process group, session, controlling terminal number, start time) of a process, or None."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            v = f.read().rsplit(")", 1)[1].split()
        return int(v[1]), int(v[2]), int(v[3]), int(v[4]), int(v[19])
    except (OSError, ValueError, IndexError):
        return None


def _table(since=0):
    """{pid: _stat(pid)} for every process this one can see (only the pids above `since` when it is given: the processes
    started after it, read in a fraction of the time of a whole pass)."""
    out = {}
    try:
        names = os.listdir("/proc")
    except OSError:
        return out
    for name in names:
        if name.isdigit() and int(name) > since:
            s = _stat(int(name))
            if s:
                out[int(name)] = s
    return out


def own_terminal():
    """The device number (as /proc/<pid>/stat writes it) of the chat's controlling terminal, 0 when it has none."""
    s = _stat(os.getpid())
    return s[3] if s else 0


_HZ = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100


def now_ticks():
    """Now, in the unit and from the origin of a process's start time in /proc/<pid>/stat (clock ticks since boot,
    CLOCK_BOOTTIME)."""
    return int(time.clock_gettime(time.CLOCK_BOOTTIME) * _HZ)


ANCESTORS = set()   # (the chat's ancestors as the last whole pass found them)


def _ancestors(table):
    me, out = os.getpid(), set()
    p = me
    while p in table and table[p][0] > 0 and table[p][0] not in out:
        p = table[p][0]
        out.add(p)
    if len(table) > 1 and 1 in table:   # (a whole pass: remembered for the quick ones, which do not see them)
        ANCESTORS.clear()
        ANCESTORS.update(out)
    return out | ANCESTORS


def protected(table, line_pid=0, base=frozenset()):
    """The pids that are the chat's own: the chat, its ancestors (the person's shell it was started from), and its
    descendants, what the chat itself starts (a voice player included). Since the chat is not a subreaper, nothing of a
    line becomes its descendant but the line's first process, line_pid, which is left out with all under it; an orphan
    goes to init or another subreaper, which may be an ancestor of the chat, so the descendants are counted from the
    chat alone, never from an ancestor. base: descendants already known (a whole pass's, for a pass that read only the
    newest processes)."""
    me = os.getpid()
    ancestors = _ancestors(table)
    mine = (set(base) - ancestors - ANCESTORS) | {me}
    grew = True
    while grew:
        grew = False
        for pid in sorted(table):
            if pid not in mine and pid != line_pid and table[pid][0] in mine and pid not in ancestors:
                mine.add(pid)
                grew = True
    return mine | ancestors


def strays(window, line_pid, table=None, keep=None):
    """The pids in the chat's session that started while the administrator line ran (window: (first, last) start times,
    now_ticks(); `last` None while the cleanup still runs) and are not the chat's own (protected()). Nothing that
    started at any other time is ever one: a helper the chat or the person's shell left in the session (wl-copy keeping
    the clipboard, a job of the shell) stays. Nor is a process whose parents, in the session, lead to one that was
    there before the line and is not an ancestor of the chat: a job of the person's shell that starts a child while the
    line runs (round 8). An orphan handed to init or a subreaper shows no such parent: if it started during the line it
    is one. A process leaves the session only with setsid, which also takes its controlling terminal away, and with it
    sudo's ticket (sudo keeps it per terminal and session)."""
    table = _table() if table is None else table
    keep = protected(table, line_pid) if keep is None else keep
    sid, (first, last) = os.getsid(0), window
    ancestors = _ancestors(table) if 1 in table else set(ANCESTORS)

    def info(pid):
        return table.get(pid) or _stat(pid)

    def theirs(pid):
        """Does this process descend, within the session, from one that was there before the line (not an ancestor of
        the chat's, not the line's)?"""
        seen = set()
        p = info(pid)[0]
        while p > 1 and p not in seen:
            seen.add(p)
            if p == line_pid or p in ancestors:
                return False
            st = info(p)
            if not st or st[2] != sid:
                return False
            if st[4] < first:
                return True
            p = st[0]
        return False

    return sorted(pid for pid, s in table.items()
                  if s[2] == sid and pid not in keep and pid != line_pid and first <= s[4]
                  and (last is None or s[4] <= last) and not theirs(pid))


def _kill_exact(pid, start):
    """SIGKILL to this pid only if it is still the process that started at `start` (a pidfd: no pid reuse)."""
    try:
        fd = os.pidfd_open(pid)
    except (OSError, AttributeError):
        return False
    try:
        s = _stat(pid)
        if not s or s[4] != start:
            return False
        signal.pidfd_send_signal(fd, signal.SIGKILL)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def _own_cgroup(pid="self"):
    try:
        with open(f"/proc/{pid}/cgroup") as f:
            return next((l[3:].strip() for l in f if l.startswith("0::")), None)
    except OSError:
        return None


def sweep(window, line_pid=0, passes=60):
    """Kills the processes the administrator line left in the chat's session (strays(): started during the line, not
    the chat's own), pass after pass until four passes in a row find none (at most `passes`). A whole pass reads every
    process (some milliseconds); between two of them, quick passes read only the processes newer than the line (a
    process that keeps changing its pid is new). Each one is killed by its process group when no process of the chat's
    is in that group (one call, which a fork in progress cannot escape), and by its pid (a pidfd: never another process
    that got the same pid). No control group is ever frozen. Returns (found, alive): the pids found, and
    {(pid, start): name} of those still alive at the end. Does nothing for a chat with no controlling terminal: there is
    no session terminal to keep then, and on a test host it would be someone else's session."""
    if not own_terminal():
        return [], {}
    found, quiet, me = [], 0, os.getpid()
    since = max(line_pid - 1, 0)
    full = _table()
    keep = protected(full, line_pid)
    seen = {}
    for k in range(passes):
        if k % 4 == 0 and k:
            full = _table()
            keep = protected(full, line_pid)
        table = full if k % 4 == 0 else _table(since)
        kept = keep if k % 4 == 0 else protected(table, line_pid, keep)
        now = strays(window, line_pid, table, kept)
        if not now:
            quiet += 1
            if quiet >= 4:
                break
            continue
        quiet = 0
        # (a group is killed whole only when every process of it is a stray: never a job's leader that was there before)
        stray_set = set(now)
        members = {}
        for t in (full, table):
            for x, st in t.items():
                if st[2] == os.getsid(0):
                    members.setdefault(st[1], set()).add(x)
        mine_group = _stat(me)[1] if _stat(me) else 0
        for pid in now:
            if pid not in found:
                found.append(pid)
            seen[pid] = table[pid][4]
            pgid = table[pid][1]
            alive_members = {x for x in members.get(pgid, ()) if _stat(x)}
            if pgid > 1 and pgid != mine_group and alive_members <= stray_set:
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except OSError:
                    pass
            _kill_exact(pid, table[pid][4])
        time.sleep(0.002)
    time.sleep(0.05)
    alive = {}
    for pid, start in seen.items():
        st = _stat(pid)
        if st and st[4] == start and _state(pid) not in ("Z", "X"):
            alive[(pid, start)] = _name(pid)
    return found, alive


def _state(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return "X"


def _name(pid):
    try:
        with open(f"/proc/{pid}/comm") as f:
            return f.read().strip()
    except OSError:
        return "?"


def check_session():
    """Before an administrator line (before its password is asked for): are programs an earlier administrator line left
    and that could not be killed still running? They are tried once more; the pids of those still alive are returned
    ([]: all clear), and while there are any no administrator line runs. Nothing else is looked at."""
    for (pid, start) in list(LEFTOVERS):
        st = _stat(pid)
        if st and st[4] == start and _state(pid) not in ("Z", "X"):
            _kill_exact(pid, start)
    time.sleep(0.02 if LEFTOVERS else 0)
    for (pid, start) in list(LEFTOVERS):
        st = _stat(pid)
        if not st or st[4] != start or _state(pid) in ("Z", "X"):
            del LEFTOVERS[(pid, start)]
    return sorted(pid for pid, _ in LEFTOVERS)


def _marked(mark):
    """The processes of this person whose environment carries this line's mark (found in /proc/<pid>/environ, which a
    program of the same person can read unless it made itself undumpable or cleared its environment)."""
    want = f"{LINE_ID}={mark}".encode()
    found = []
    try:
        names = os.listdir("/proc")
    except OSError:
        return found
    for name in names:
        if not name.isdigit() or int(name) == os.getpid():
            continue
        try:
            with open(f"/proc/{name}/environ", "rb") as f:
                if want in f.read(1_000_000).split(b"\0"):
                    found.append(int(name))
        except OSError:
            continue
    return found


def user_runtime():
    """The person's runtime folder, where their user manager listens (systemd/private): /run/user/<uid>, else
    $XDG_RUNTIME_DIR (a test host); only a folder the person owns that no one else can write to. None when neither."""
    for d in (f"/run/user/{os.getuid()}", os.environ.get("XDG_RUNTIME_DIR") or ""):
        # (round 8: the standard place first; a folder only if it is the person's own and nobody else can write in it)
        try:
            st = os.stat(d) if d else None
        except OSError:
            continue
        if st and st.st_uid == os.getuid() and not st.st_mode & 0o022 \
                and os.path.exists(os.path.join(d, "systemd", "private")):
            return d
    return None


def cgroup_possible():
    """Can this computer give an administrator line a control group of its own: cgroup v2 with cgroup.kill (Linux 5.14),
    systemd-run, and the person's user manager running (its private socket)? (Asked before each administrator line.)"""
    try:
        with open("/proc/self/cgroup") as f:
            own = next((l[3:].strip() for l in f if l.startswith("0::")), None)
    except OSError:
        return False
    return bool(own and own != "/" and os.path.exists(os.path.join(CGROUP_FS + own, "cgroup.kill"))
                and os.access(SYSTEMD_RUN, os.X_OK) and user_runtime())


SYSTEMCTL = "/usr/bin/systemctl"


def kill_cgroup(path, wait=5.0):
    """Ends every process in this control group at once (cgroup.kill: the kernel kills all members, whatever their user,
    and a fork in progress cannot escape it) and waits until the group is empty (cgroup.events says populated 0). The
    group is the user manager's to remove: an empty scope stops by itself and, made with --collect, is forgotten. (Until
    round 7 the chat removed the directory itself, and the manager kept the unit "active" without a group.) If the unit is
    still there a second later, it is stopped through the manager. Returns "" or why it failed."""
    base = CGROUP_FS + path
    try:
        with open(os.path.join(base, "cgroup.kill"), "w") as f:
            f.write("1")
    except FileNotFoundError:
        return ""   # (already gone: empty, and removed by the manager)
    except OSError as e:
        if e.errno == errno.ENODEV:
            return ""   # (being removed by the manager: empty)
        return f"cgroup.kill: {e.strerror}"
    end = time.monotonic() + wait
    while True:
        try:
            with open(os.path.join(base, "cgroup.events")) as f:
                if "populated 0" in f.read():
                    break
        except FileNotFoundError:
            break
        except OSError as e:
            if e.errno == errno.ENODEV:
                break   # (the group was being removed by the manager: empty, gone)
            return f"cgroup.events: {e.strerror}"
        if time.monotonic() > end:
            return "the control group did not empty"
        time.sleep(0.005)
    end = time.monotonic() + 1.0
    while os.path.exists(base) and time.monotonic() < end:
        time.sleep(0.01)
    if os.path.exists(base):
        runtime = user_runtime()
        try:
            subprocess.run([SYSTEMCTL, "--user", "stop", os.path.basename(path)], capture_output=True, timeout=10,
                           env={**os.environ, **({"XDG_RUNTIME_DIR": runtime} if runtime else {})})
        except (OSError, subprocess.SubprocessError):
            pass
    return ""


def cgroup_members(path):
    """{(pid, start): name} of the processes still in this control group."""
    out = {}
    try:
        with open(os.path.join(CGROUP_FS + path, "cgroup.procs")) as f:
            pids = [int(x) for x in f.read().split()]
    except (OSError, ValueError):
        return out
    for pid in pids:
        st = _stat(pid)
        if st:
            out[(pid, st[4])] = _name(pid)
    return out


def _line_cgroup(rfd):
    """The control group the line's first process reported from inside it (line_exec.py), or None when it did not."""
    try:
        os.set_blocking(rfd, False)
        data = os.read(rfd, 4096).decode("utf-8", "replace")
    except (OSError, BlockingIOError):
        return None
    for line in data.splitlines():
        if line.startswith("OK /"):
            return line[3:].strip()
    return None


def end_line(p, mark, first=0, cgroup=None):
    """An administrator line has returned (or timed out, or was interrupted): whatever it left running is ended, and
    sudo's memory of the password goes (sudo -k; sudo keeps it per terminal and session, timestamp_type=tty in
    /etc/sudoers.d/00-osyr-defaults, five minutes), so that nothing left behind can use it. Returns a dict for the log.

    cgroup (the route on the OSYR image): the line ran in a control group of its own; cgroup.kill ends every process
    still in it at once. A process of the person's can move itself to another control group of the person's before
    that, so the chat's session is then searched (sweep(): what started there since `first`, the line's start, and is
    not the chat's own): what is found is killed. What could not be killed is remembered (LEFTOVERS): no administrator
    line runs while it lives (check_session()). Without a cgroup (fallback, a test host): the line's process group and
    the processes that carry its mark are killed, then the same sweep. The caller holds Ctrl-C back while this runs
    (run()); sudo -k runs whatever happens."""
    info = {"cleanup": "cgroup" if cgroup else "fallback"}
    try:
        if cgroup:
            why = kill_cgroup(cgroup)
            if why:
                info["cgroup_error"] = why
                LEFTOVERS.update(cgroup_members(cgroup))
        for _ in range(1 if cgroup else 5):
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                os.kill(p.pid, signal.SIGKILL)   # (its first process, even if it left its group; our child, not reaped)
            except OSError:
                pass
            pids = [] if cgroup else _marked(mark)
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            if not pids:
                break
            time.sleep(0.05)
        try:
            p.wait(timeout=5)
        except (subprocess.TimeoutExpired, OSError):
            pass
        found, alive = sweep((first, None), p.pid)
        if found:
            info["strays"] = len(found)
        LEFTOVERS.update(alive)
        if LEFTOVERS:
            info["leftovers"] = sorted(pid for pid, _ in LEFTOVERS)
    finally:
        security.forget()
    return info


class _HeldInterrupt:
    """Ctrl-C while an administrator line runs and is ended. Before: it interrupts the wait, as always. From hold() on
    (and from the moment the first one arrives) it is only noted, and release() raises it once end_line has run. So
    the cleanup and sudo -k can never be skipped by a Ctrl-C, whenever it comes, even between the wait returning and
    the cleanup starting (round 6). Only the main thread can set a handler; elsewhere Python does not deliver
    KeyboardInterrupt to this code at all."""

    def __init__(self):
        self.armed, self.pending, self.prev = True, False, None
        try:
            self.prev = signal.signal(signal.SIGINT, self._on_int)
        except (ValueError, OSError):
            self.prev = None

    def _on_int(self, sig, frame):
        if self.prev is signal.SIG_IGN:
            return   # (the chat was ignoring Ctrl-C at this moment: it still is)
        if self.armed:
            self.armed = False   # (a second one, from here on, is only noted)
            raise KeyboardInterrupt
        self.pending = True

    def hold(self):
        self.armed = False

    def release(self):
        if self.prev is not None:
            try:
                signal.signal(signal.SIGINT, self.prev)
            except (ValueError, OSError):
                pass
        if self.pending:
            self.pending = False
            raise KeyboardInterrupt


def fence_available():
    """Can a line without the administrator's rights be fenced off from the chat's terminal on this kernel?"""
    return fence.available()


def trim(text, limit):
    """The beginning and the end, with a line saying how much is missing."""
    if len(text) <= limit:
        return text, False
    head, tail = limit * 2 // 3, limit // 3
    cut = len(text) - head - tail
    return f"{text[:head]}\n[... {cut} characters left out ...]\n{text[-tail:]}", True


def _child():
    # A program that tries to read the keyboard gets an error instead of stopping.
    signal.signal(signal.SIGTTIN, signal.SIG_IGN)
    signal.signal(signal.SIGTTOU, signal.SIG_IGN)
    # The assistant's command lines are ordinary programs when memory runs out (100), not the chat's -100
    memorder.at_least(memorder.PROGRAMS)


def _child_admin():
    # An administrator command (the person said yes and typed the password for it) stays in
    # the chat's terminal session, so that sudo finds the password just typed. Its own
    # process group, to stop it whole on a timeout.
    os.setpgid(0, 0)
    _child()


def _admin_line(bash, cwd, out, err, limit, mark, use_cgroup):
    """Runs an administrator line in the chat's terminal session and ends it (end_line). Returns (exit code, timed out,
    end_line's dict). use_cgroup: through `systemd-run --user --scope` (which moves its own process into a new scope of
    the person's user manager and then execs, so the line keeps this session and terminal and sudo's ticket applies)
    and line_exec.py, which reports the scope from inside it before the line starts. When it never reports, the line
    did not start: the dict then says {"cleanup": "none"}."""
    rfd = wfd = None
    if use_cgroup:
        rfd, wfd = os.pipe()
        unit = f"osyr-line-{mark}"
        argv = [SYSTEMD_RUN, "--user", "--scope", "--quiet", "--collect", f"--unit={unit}",
                "--description=OSYR chat: one administrator command", "--",
                sys.executable, "-I", LINE_EXEC, str(wfd), unit + ".scope", "--",
                *(a.encode("utf-8", "surrogateescape").hex() for a in bash)]   # (systemd-run expands $ in what it runs)
        env, keep = line_env({}), (wfd,)
        runtime = user_runtime()
        if runtime and runtime != env.get("XDG_RUNTIME_DIR"):
            # (systemd-run finds the user manager through XDG_RUNTIME_DIR; line_exec gives the line back its own value)
            env["OSYR_LINE_RUNTIME"] = env.get("XDG_RUNTIME_DIR", "")
            env["XDG_RUNTIME_DIR"] = runtime
    else:
        argv, env, keep = bash, line_env({LINE_ID: mark}), ()
    held = _HeldInterrupt()
    interrupted, timed_out, rc, p, info, first = False, False, -9, None, {}, now_ticks() - 1
    try:
        try:
            first = now_ticks() - 1   # (start times are whole ticks: one tick of margin)
            p = subprocess.Popen(argv, cwd=cwd, env=env, pass_fds=keep, stdin=subprocess.DEVNULL, stdout=out,
                                 stderr=err, preexec_fn=_child_admin)
        except OSError as e:
            held.hold()
            info = {"cleanup": "none", "error": str(e)}
            return 127, False, info
        finally:
            if wfd is not None:
                os.close(wfd)
        try:
            rc = p.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            timed_out = True
        except KeyboardInterrupt:
            interrupted = True
    except KeyboardInterrupt:
        interrupted = True
    finally:
        if p is not None:
            for _ in range(5):   # (a Ctrl-C that comes before hold() is noted and the cleanup starts again)
                try:
                    held.hold()
                    cgroup = _line_cgroup(rfd) if rfd is not None else None
                    if use_cgroup and cgroup is None:
                        info = {"cleanup": "none"}   # (the line did not start: only systemd-run's process to end)
                        try:
                            os.killpg(p.pid, signal.SIGKILL)
                        except OSError:
                            pass
                        try:
                            p.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            pass
                    else:
                        info = end_line(p, mark, first, cgroup)
                    break
                except KeyboardInterrupt:
                    interrupted = True
        if rfd is not None:
            os.close(rfd)
        try:
            held.release()
        except KeyboardInterrupt:
            interrupted = True
    if interrupted:
        raise KeyboardInterrupt
    if p is not None and p.returncode is not None and not timed_out:
        rc = p.returncode
    return rc, timed_out, info


# The PATH of a line that runs one of the image's sudo -n programs outside the fence (shellguard.wrapper_shape): its
# command word is a bare name, and it must be the image's program (round 7)
WRAPPER_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
# Never given to the assistant's lines: the person's key agent signs without asking for a passphrase
AGENT_ENV = ("SSH_AUTH_SOCK", "SSH_AGENT_PID")


def line_env(extra):
    """The environment of one of the assistant's command lines."""
    return {k: v for k, v in {**os.environ, **ENV, **extra}.items() if k not in AGENT_ENV
            and not k.startswith("FALKEN_GRANT")}   # (the browser's ticket is for the applications, never a line)



def run(command, cwd, timeout=None, admin=False, unfenced=False, wrapper=False):
    """Runs it and returns (result for the model, new current folder).
    admin: the command was approved as an administrator command. Any other command starts in
    a new session with no controlling terminal: it cannot use the password sudo remembers for
    the chat's window, nor open /dev/tty to write on it. Either way the command leads its own
    process group (in the second case, the whole session), which a timeout kills.
    A line without the administrator's rights also starts fenced off from the chat's terminal by the kernel (fence.py).
    Without Landlock it does not run (code SANDBOX_UNAVAILABLE) unless unfenced=True: the chat sets that only after
    asking the person about this very line. An administrator line is not fenced (sudo needs the terminal); when it
    returns, what it left behind is ended and sudo forgets the password (end_line)."""
    try:
        limit = max(1, min(int(timeout or TIMEOUT), TIMEOUT_MAX))
    except (TypeError, ValueError):
        limit = TIMEOUT
    os.makedirs(OUTPUTS, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 10**9:09d}"
    out_path, err_path, cwd_path = (os.path.join(OUTPUTS, f"{stamp}.{x}") for x in ("out", "err", "cwd"))
    if not os.path.isdir(cwd):
        cwd = os.path.expanduser("~")
    # The folder a 'cd' leaves is written to a file, for the next command. By a pwd that the line cannot replace: a
    # function or an alias of the line's own may take the name 'pwd' (or 'builtin', 'command'...), so the program
    # file is named by a spelling of its path that the line cannot know (random '/.' and '//' in it); and the file's
    # name is written in the script itself, not taken from a variable the line could set.
    pwd = "/usr/bin" + "".join(secrets.choice(("/.", "//")) for _ in range(32)) + "/pwd"
    script = f"{command}\n__osyr_rc=$?\n{pwd} -P > {shlex.quote(cwd_path)} 2>/dev/null\nexit $__osyr_rc\n"
    t0 = time.monotonic()
    mark = secrets.token_hex(16)
    bash = ["bash", "-c", script, "osyr-shell"]
    cleanup = None
    if admin:
        left = check_session()
        if left:
            security.forget()
            return {"ok": False, "code": "ADMIN_LEFTOVER", "data": {"pids": left}, "hint": leftover_hint(left)}, cwd
        route = "cgroup" if CGROUP_MODE != "off" and cgroup_possible() else "fallback"
        if route == "fallback" and CGROUP_MODE == "require":
            security.forget()   # (the chat may have had the password typed for it already)
            return {"ok": False, "code": "CGROUP_UNAVAILABLE", "data": {"cleanup": "none"},
                    "hint": "Not run: on this computer the chat could not give the administrator command a control "
                            "group of its own (the user's systemd is not answering), and without one what it leaves "
                            "running cannot be ended for sure. Tell the user to run it in a terminal."}, cwd
        with open(out_path, "wb") as out, open(err_path, "wb") as err:
            if route == "cgroup":
                rc, timed_out, cleanup = _admin_line(bash, cwd, out, err, limit, mark, True)
                if cleanup.get("cleanup") == "none":
                    err.flush()
                    try:
                        with open(err_path, "rb") as f:
                            cleanup["error"] = f.read(2000).decode("utf-8", "replace").strip()
                    except OSError:
                        pass
                if cleanup.get("cleanup") == "none" and CGROUP_MODE != "require":
                    # (the scope could not be made and the line never started: run it the old way, which says so)
                    out.seek(0)
                    out.truncate()
                    err.seek(0)
                    err.truncate()
                    rc, timed_out, cleanup = _admin_line(bash, cwd, out, err, limit, mark, False)
                    cleanup["cgroup_failed"] = True
            else:
                rc, timed_out, cleanup = _admin_line(bash, cwd, out, err, limit, mark, False)
        if cleanup.get("cleanup") == "none":
            security.forget()
            why = cleanup.get("error") or ""
            return {"ok": False, "code": "CGROUP_FAILED", "data": {"error": why[:300], "cleanup": "none"},
                    "hint": "Not run: the chat could not give the administrator command a control group of its own, "
                            "and without one what it leaves running cannot be ended for sure. Tell the user to run it "
                            "in a terminal."}, cwd
        keep = False
    else:
        argv, keep, ruleset = bash, (), None
        if not unfenced:
            try:
                ruleset = fence.ruleset()
            except OSError as e:
                return {"ok": False, "code": "SANDBOX_UNAVAILABLE", "data": {"error": str(e)},
                        "hint": "This computer cannot keep a command away from the chat's terminal, so it was not run. "
                                "Tell the user to run it in a terminal."}, cwd
            argv, keep = [sys.executable, "-I", FENCE_EXEC, str(ruleset), "--", *argv], (ruleset,)
        env = line_env({})
        if wrapper:
            env = {k: v for k, v in env.items() if not k.startswith("BASH_FUNC_") and k not in ("BASH_ENV", "ENV",
                                                                                                 "CDPATH", "GLOBIGNORE")}
            env["PATH"] = WRAPPER_PATH
        with open(out_path, "wb") as out, open(err_path, "wb") as err:
            try:
                p = subprocess.Popen(argv, cwd=cwd, env=env, pass_fds=keep,
                                     stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                     start_new_session=True, preexec_fn=_child)
            except OSError as e:
                return {"ok": False, "code": "SHELL_FAILED", "data": {"error": str(e)}}, cwd
            finally:
                if ruleset is not None:
                    os.close(ruleset)
            timed_out = False
            try:
                rc = p.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                timed_out = True
                for sig in (signal.SIGTERM, signal.SIGKILL):
                    try:
                        os.killpg(p.pid, sig)
                    except OSError:
                        break
                    try:
                        p.wait(timeout=3)
                        break
                    except subprocess.TimeoutExpired:
                        continue
                rc = p.returncode if p.returncode is not None else -9
            except KeyboardInterrupt:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    pass
                p.wait()
                raise
        keep = bool(keep)
    seconds = round(time.monotonic() - t0, 1)

    def text_of(path):
        try:
            with open(path, "rb") as f:
                return f.read(4_000_000).decode("utf-8", errors="replace")
        except OSError:
            return ""
    stdout, stderr = text_of(out_path), text_of(err_path)
    if keep and rc == 125 and stderr.startswith("osyr-fence:"):
        for path in (out_path, err_path, cwd_path):
            try:
                os.unlink(path)
            except OSError:
                pass
        return {"ok": False, "code": "SANDBOX_FAILED", "data": {"error": stderr.strip()[:200]},
                "hint": "The command was not run: this computer could not fence it off from the chat's terminal. "
                        "Tell the user to run it in a terminal."}, cwd
    new_cwd = text_of(cwd_path).strip()
    if not (new_cwd and os.path.isdir(new_cwd)):
        new_cwd = cwd
    shown_out, cut_out = trim(stdout, OUT_MAX)
    shown_err, cut_err = trim(stderr, ERR_MAX)
    data = {"exit": rc, "stdout": shown_out, "stderr": shown_err, "seconds": seconds}
    if new_cwd != cwd:
        data["cwd"] = new_cwd
    hint = None
    if cleanup and cleanup.get("leftovers"):
        hint = ("It left a program running that could not be stopped (" + _named(cleanup["leftovers"]) + "): no "
                "administrator command runs until it is gone. "
                + LEFTOVER_ADVICE.format(pid=" ".join(str(x) for x in cleanup["leftovers"])))
    if cut_out or cut_err:
        data["truncated"] = True
        data["full_output"] = out_path if cut_out else err_path
        hint = f"The output was trimmed. To see more: osyr files read '{data['full_output']}' --from <n>"
    if "ModuleNotFoundError: No module named" in stdout + stderr:
        # (7 Dec: pygame installed in the box, the game run twice with OSYR's own python3)
        hint = ((hint + " ") if hint else "") + (
            "OSYR's python3 has no extra modules and no pip. Install the module in the box (osyr box install "
            "python3-<name>) and run the script there: osyr box run python3 <file>")
    for path in (cwd_path, *((err_path,) if not stderr else ()), *((out_path,) if not stdout else ())):
        try:
            os.unlink(path)
        except OSError:
            pass
    _prune()
    extra = {"cleanup": cleanup} if cleanup else {}   # (how the line was ended: osyr-chat logs it and takes it out)
    if timed_out:
        return {"ok": False, "code": "TIMEOUT", "data": data, **extra,
                "hint": f"Stopped after {limit} s. If it really needs longer, call again with a larger "
                        f"timeout (up to {TIMEOUT_MAX}); programs that wait for the keyboard cannot run here."}, new_cwd
    return {"ok": rc == 0, "code": "OK" if rc == 0 else "EXIT_NONZERO", "data": data, "hint": hint, **extra}, new_cwd


# --- Starting a service: is it really running? ------------------------------------------------------
# Pilot 3 (11 Dec 2026): after 'systemctl start lircd' returned, the model said the service was running while it had
# died at once ("no device found"). systemd answers a start before the program has had time to fail, so the answer
# is checked 2 s later and the model is given the state and, when it is not active, the last log lines.

SERVICE_WAIT = 2.0   # before a second look at a unit that is not active yet
SETTLE = 0.3         # before the first look: a program that cannot start dies in this time
SERVICE_BUDGET = 10.0  # the whole check, whatever the number of units
START_VERBS = {"start", "restart", "try-restart", "reload-or-restart", "condrestart"}
JOURNAL_LINES = 5


def started_units(command):
    """The units a command starts: [(unit, extra systemctl options)], from 'systemctl start a b', 'sudo systemctl
    restart x.service', 'service x start', 'systemctl enable --now x', each part of 'a && b'. [] if it starts none
    (other kinds of unit, patterns and a command that cannot be read are left alone)."""
    out = []
    for part in re.split(r"&&|\|\||;|\||\n", command or ""):
        try:
            words = shlex.split(part)
        except ValueError:
            continue
        while words and (words[0] in ("sudo", "env", "doas", "nohup", "command") or words[0].startswith("-")
                         or "=" in words[0].split("/")[0]):
            words = words[1:]
        if not words:
            continue
        prog, rest = os.path.basename(words[0]), words[1:]
        if prog == "systemctl":
            opts = [w for w in rest if w.startswith("-")]
            plain = [w for w in rest if not w.startswith("-")]
            verb = plain[0] if plain else ""
            if verb in START_VERBS or (verb == "enable" and "--now" in opts):
                extra = ["--user"] if "--user" in opts else []
                out += [(u, extra) for u in plain[1:]]
        elif prog == "service" and len(rest) == 2 and rest[1] in START_VERBS:
            out.append((rest[0], []))
    seen, units = set(), []
    for u, extra in out:
        name = u[:-8] if u.endswith(".service") else u
        if re.fullmatch(r"[A-Za-z0-9@_.:-]{1,80}", name) and "." not in name.replace("@", "") \
                and not name.endswith("@") \
                and (name, tuple(extra)) not in seen:
            seen.add((name, tuple(extra)))
            units.append((name, extra))
    return units[:4]


def _ctl(argv, cwd):
    try:
        p = subprocess.run(argv, cwd=cwd if os.path.isdir(cwd or "") else None, capture_output=True, text=True,
                           timeout=8, stdin=subprocess.DEVNULL, env={**os.environ, **ENV})
    except (OSError, subprocess.SubprocessError):
        return ""
    return (p.stdout or "").strip()


def unit_state(ctl, unit, extra):
    """(state, ok) of a unit from systemctl show: ok when it is active, or when it is a one-shot unit that ran and
    succeeded (inactive afterwards, unless RemainAfterExit). 'activating' is never ok yet."""
    props = {}
    for line in ctl(["systemctl", *extra, "show", "-p", "Type,Result,ActiveState", unit]).splitlines():
        k, _, v = line.partition("=")
        props[k.strip()] = v.strip()
    state = props.get("ActiveState") or "unknown"
    if state == "active":
        return state, True
    if state == "inactive" and props.get("Type") == "oneshot" and props.get("Result") == "success":
        return "finished", True
    return state, False


def after_start(command, res, cwd=None, wait=None, ctl=None, settle=None):
    """A shell result for a command that starts services: what each unit really is a moment later, in
    data['service'] ({unit: {'active': state, 'journal': [last lines]}}), and a hint that says so. Changes `res`
    in place and returns it; any other command, or a timeout, is returned as it was. The first look comes after
    SETTLE seconds and ends the matter for a unit that is active; the others get another look after `wait`
    (SERVICE_WAIT), and the whole check never takes more than SERVICE_BUDGET seconds."""
    if res.get("code") not in ("OK", "EXIT_NONZERO") or not isinstance(res.get("data"), dict):
        return res
    units = started_units(command)
    if not units:
        return res
    ctl = ctl or (lambda argv: _ctl(argv, cwd))
    pause = SERVICE_WAIT if wait is None else wait
    t0 = time.monotonic()
    time.sleep(SETTLE if settle is None else settle)
    states = {u: unit_state(ctl, u, extra) for u, extra in units}
    while any(not ok for _, ok in states.values()) and time.monotonic() - t0 + pause < SERVICE_BUDGET:
        time.sleep(pause)
        again = False
        for u, extra in units:
            if not states[u][1]:
                states[u] = unit_state(ctl, u, extra)
                again = again or states[u][0] == "activating"
        if not again:
            break
    report, bad = {}, []
    for unit, extra in units:
        state, ok = states[unit]
        entry = {"active": state}
        if not ok:
            lines = ctl(["journalctl", *extra, "-u", unit, "-n", str(JOURNAL_LINES), "--no-pager", "-o", "cat"])
            entry["journal"] = [ln[:200] for ln in lines.splitlines()[-JOURNAL_LINES:]]
            bad.append(unit)
        report[unit] = entry
    res["data"]["service"] = report
    if bad:
        note = ("Checked a moment later: " + ", ".join(f"{u} is {report[u]['active']}" for u in bad)
                + ", NOT running (its last log lines are in data.service). Do not tell the user it is running: "
                  "say what the log says is wrong, and ask before trying anything else.")
    else:
        note = "Checked a moment later: " + ", ".join(
            f"{u} is {'active' if report[u]['active'] == 'active' else 'finished (it ran and ended well)'}"
            for u in report) + "."
    res["hint"] = ((res["hint"] + " ") if res.get("hint") else "") + note
    return res


def _prune():
    try:
        names = sorted(n for n in os.listdir(OUTPUTS))
    except OSError:
        return
    stamps = sorted({n.rsplit(".", 1)[0] for n in names})
    for old in stamps[:-KEEP]:
        for n in names:
            if n.rsplit(".", 1)[0] == old:
                try:
                    os.unlink(os.path.join(OUTPUTS, n))
                except OSError:
                    pass


def audit(**kw):
    """One line per request. It stays on this computer: osyr-diag does not collect it."""
    try:
        ownfolders.makedirs(STATE)
        if os.path.exists(AUDIT) and os.path.getsize(AUDIT) > AUDIT_MAX:
            os.replace(AUDIT, AUDIT + ".old")
        with open(os.open(AUDIT, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a") as f:
            f.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), **kw}, ensure_ascii=False) + "\n")
    except OSError:
        pass


# --- Saved permissions ("yes, always") ----------------------------------------------------

def load():
    try:
        rules = json.load(open(PERMISSIONS))
        return [r for r in rules if isinstance(r, dict)] if isinstance(rules, list) else []
    except (OSError, ValueError):
        return []


def save(rules):
    ownfolders.makedirs(os.path.dirname(PERMISSIONS))
    tmp = PERMISSIONS + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(rules, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PERMISSIONS)


def add(rule):
    rules = load()
    if rule not in rules:
        rules.append(rule)
        save(rules)


def describe(rule):
    """One line for /permissions and for the question."""
    home = os.path.expanduser("~")
    short = lambda d: "~" + d[len(home):] if d == home or d.startswith(home + "/") else d  # noqa: E731
    if rule.get("osyr"):
        return f"'osyr {rule['osyr']}'"
    if rule.get("handover"):
        return f"handing tasks to {rule['handover']}"
    if rule.get("falken"):
        return f"letting {rule.get('provider')} use your {rule['falken']}"
    if rule.get("send"):
        return f"sending files in {short(rule['send'])} to {rule.get('provider')}"
    if rule.get("write"):
        return f"writing files in {short(rule['write'])}"
    if rule.get("program"):
        return f"'{(rule['program'] + ' ' + rule.get('sub', '')).strip()}' in {short(rule.get('dir', '?'))}"
    return json.dumps(rule)
