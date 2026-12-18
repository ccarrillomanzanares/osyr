"""osyr shell — runs a command for the agent, and keeps the saved permissions.

The design is in docs/SHELL-DESIGN.md. What may run is decided before, by
shellguard and by the person's answer in osyr-chat; this module only runs it:
as the user, with bash, without a keyboard (and, unless it is an administrator command,
without a terminal), with a time limit, with the same
English output whatever the system language, and with the output trimmed for
the model and saved whole to a file.
"""
from . import ownfolders
from . import security
from . import fence
import ctypes
import json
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
        # Also: what a line leaves behind and orphans (a daemon, a program that left its group) is handed to the chat, not
        # to init, so that end_line() finds it among the chat's descendants.
        if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
            return False, "child subreaper: " + os.strerror(ctypes.get_errno())
    except (OSError, AttributeError, ValueError) as e:
        return False, f"{type(e).__name__}: {e}"
    return True, ""


PR_GET_DUMPABLE, PR_SET_DUMPABLE, PR_SET_CHILD_SUBREAPER = 3, 4, 36
FENCE_EXEC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fence_exec.py")
LINE_ID = "OSYR_LINE_ID"   # (in the environment of an administrator line only: the mark its leftovers are found by)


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


def descendants():
    """The pids of every process that descends from this one (children, and with PR_SET_CHILD_SUBREAPER also what was
    orphaned under them), zombies included."""
    parent = {}
    try:
        names = os.listdir("/proc")
    except OSError:
        return set()
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat") as f:
                parent[int(name)] = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
    me, found, grew = os.getpid(), set(), True
    while grew:
        grew = False
        for pid, ppid in parent.items():
            if pid not in found and (ppid == me or ppid in found):
                found.add(pid)
                grew = True
    return found


def end_line(p, mark, before=frozenset()):
    """An administrator line has returned: whatever it left running is ended, and sudo's memory of the password goes
    (sudo -k; sudo keeps it per terminal, timestamp_type=tty in /etc/sudoers.d/00-osyr-defaults, five minutes), so that
    nothing left behind can use it. What is ended: the line's process group; every program of this person that carries
    the line's random mark in its environment; and every descendant of the chat that did not exist before the line
    started (`before`: the pids then; with PR_SET_CHILD_SUBREAPER an orphan that left its group, changed session or cleared
    its environment is still among them), never by a name. The ones that are the chat's own children are reaped.
    Ctrl-C is held back while this runs, and sudo -k runs whatever happens."""
    old = None
    try:
        old = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})
    except (OSError, ValueError, AttributeError):
        pass
    try:
        killed = set()
        for _ in range(5):
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            pids = (set(_marked(mark)) | (descendants() - set(before))) - {p.pid} - killed
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            killed |= pids
            for pid in killed:
                try:
                    os.waitpid(pid, os.WNOHANG)   # (only the chat's own children can be reaped; the rest are not ours)
                except (ChildProcessError, OSError):
                    pass
            if not pids:
                break
            time.sleep(0.05)
        try:
            p.poll()
        except OSError:
            pass
    finally:
        try:
            security.forget()
        finally:
            if old is not None:
                signal.pthread_sigmask(signal.SIG_SETMASK, old)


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


def _child_admin():
    # An administrator command (the person said yes and typed the password for it) stays in
    # the chat's terminal session, so that sudo finds the password just typed. Its own
    # process group, to stop it whole on a timeout.
    os.setpgid(0, 0)
    _child()


def run(command, cwd, timeout=None, admin=False, unfenced=False):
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
    timed_out = False
    mark = secrets.token_hex(16)
    env = {**os.environ, **ENV, **({LINE_ID: mark} if admin else {})}
    argv, keep, ruleset = ["bash", "-c", script, "osyr-shell"], (), None
    if not admin and not unfenced:
        try:
            ruleset = fence.ruleset()
        except OSError as e:
            return {"ok": False, "code": "SANDBOX_UNAVAILABLE", "data": {"error": str(e)},
                    "hint": "This computer cannot keep a command away from the chat's terminal, so it was not run. "
                            "Tell the user to run it in a terminal."}, cwd
        argv, keep = [sys.executable, "-I", FENCE_EXEC, str(ruleset), "--", *argv], (ruleset,)
    before = descendants() if admin else frozenset()
    with open(out_path, "wb") as out, open(err_path, "wb") as err:
        try:
            p = subprocess.Popen(argv, cwd=cwd, env=env, pass_fds=keep,
                                 stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                 **({"preexec_fn": _child_admin} if admin else
                                    {"start_new_session": True, "preexec_fn": _child}))
        except OSError as e:
            return {"ok": False, "code": "SHELL_FAILED", "data": {"error": str(e)}}, cwd
        finally:
            if ruleset is not None:
                os.close(ruleset)
        try:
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
        finally:
            if admin:
                end_line(p, mark, before)   # (always: after a timeout, an interrupt, a second interrupt)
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
    if timed_out:
        return {"ok": False, "code": "TIMEOUT", "data": data,
                "hint": f"Stopped after {limit} s. If it really needs longer, call again with a larger "
                        f"timeout (up to {TIMEOUT_MAX}); programs that wait for the keyboard cannot run here."}, new_cwd
    return {"ok": rc == 0, "code": "OK" if rc == 0 else "EXIT_NONZERO", "data": data, "hint": hint}, new_cwd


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
