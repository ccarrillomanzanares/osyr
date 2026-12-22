"""osyr app — open and close graphical applications.

The applications are the ones of the system (the .desktop files of
/usr/share/applications; the terminal is left out: the assistant lives in
one) and the ones installed in the box ('osyr box install', see box.py).

An application opens on a workspace of its own, the first free one from the
third on (the second is the web browser's), and the screen goes there; the
assistant stays on its workspace (Super+1 goes back).
"""
import glob
import json
import os
import re
import shlex
import subprocess
import time

from . import box
from .result import Result, fail

SYSTEM_DIR = os.environ.get("OSYR_APPLICATIONS", "/usr/share/applications")
SKIP = re.compile(r"^foot")  # the terminal: closing "foot" would close the assistant
HOME_WORKSPACE = 1
# What a program says when it only knows the X11 display system and cannot reach one
NEEDS_X11 = re.compile(r"open (a )?display|cannot connect to X server|no display name|DISPLAY (is not set|environment variable)"
                       r"|could not connect to display|xcb.*could not|Gtk-WARNING.*cannot open display", re.I)
FIRST_WORKSPACE = 3  # 2 is the browser's (see /etc/sway/config)
INSTALLING = 75      # the Other browser's launcher: not downloaded yet, being fetched now (other_browser.start_install)


def x11_hint(app):
    """Why a program that needs X11 found no display, for the assistant to tell the user."""
    if not os.environ.get("DISPLAY"):
        return ("This program needs X11 and this session has no X server (this OSYR image has no Xwayland, or the "
                "session runs without it). Tell the user so, and offer to look for another program that does "
                "the same: osyr box search <words>")
    try:
        old = app["where"] == "box" and not box.has_x11()
    except box.BoxError:
        old = False
    if old:
        return ("This program needs X11. The session has it, but the box was made before OSYR had it. Ask the "
                "user to run: osyr box upgrade (it keeps the installed programs), then open the program again")
    return ("This program needs X11 and could not connect to the session's X server. Tell the user what the error "
            "says; the log of the session is ~/.local/state/osyr/sway.log")


def system_apps():
    out = []
    for path in sorted(glob.glob(os.path.join(SYSTEM_DIR, "*.desktop"))):
        app_id = os.path.basename(path)[:-len(".desktop")]
        if SKIP.match(app_id):
            continue
        try:
            entry = box.parse_desktop(open(path, encoding="utf-8", errors="replace").read())
        except OSError:
            continue
        a = box.app_entry(app_id, entry, os.environ.get("LANG", ""))
        if a:
            out.append(dict(a, where="system"))
    return out


def all_apps():
    return system_apps() + [dict(a, where="box") for a in box.apps()]


def command_of(app):
    """The program and arguments of the Exec line, without its %f-style placeholders."""
    try:
        words = shlex.split(app["exec"])
    except ValueError:
        words = app["exec"].split()
    words = [w for w in words if not re.fullmatch(r"%[a-zA-Z]", w)]
    while words and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]) or words[0] == "env"):
        words = words[1:]
    return words


def binary(app):
    words = command_of(app)
    return os.path.basename(words[0]) if words else ""


# The Other browser is Mozilla's Firefox ESR, but nothing in OSYR says that name (the owner's choice), so people and
# models who say "Firefox" found nothing: a web search for the word and "is it installed?" through `which firefox`
# (21 Dec 2026, the first day of v0.69.0). What they say for it, as found by said_other_browser().
OTHER_BROWSER_ID = "osyr-other-browser"
OTHER_BROWSER_SAID = {"other browser", "otro navegador", "outro navegador", "autre navigateur", "altre navegador",
                      "anderer browser", "altro browser", "second browser", "segundo navegador"}
OTHER_BROWSER_FILLER = {"the", "el", "mozilla", "browser", "navegador", "navigateur", "esr", "web"}


def said_other_browser(name):
    """Is this what a person says for the Other browser: Firefox, Mozilla, Mozilla Firefox, Firefox ESR, in any case
    (also "the other browser" and its words in the other languages)? A word more ("firefox beta") is not."""
    words = re.sub(r"[-_]+", " ", name.strip().lower()).split()
    text = " ".join(w for w in words if w not in ("the", "el", "o", "le", "il", "der"))
    if text in OTHER_BROWSER_SAID:
        return True
    rest = [w for w in words if w not in OTHER_BROWSER_FILLER]
    return rest == ["firefox"] or (rest == [] and "mozilla" in words)


def find(name):
    """The application the person means: by id, by name, or the only one that contains the words. "Firefox" and the
    like mean the Other browser (after an exact id, so that `osyr app run firefox-esr` still opens one of the box)."""
    apps, low = all_apps(), name.strip().lower()
    if said_other_browser(name) and not any(a["id"].lower() == low for a in apps):
        hit = [a for a in apps if a["id"] == OTHER_BROWSER_ID]
        if hit:
            return hit[0], []
    for test in (lambda a: a["id"].lower() == low, lambda a: a["name"].lower() == low,
                 lambda a: binary(a).lower() == low,
                 lambda a: low in a["id"].lower() or low in a["name"].lower()):
        hit = [a for a in apps if test(a)]
        if len(hit) == 1:
            return hit[0], []
        if hit:
            return None, hit
    return None, []


def box_processes():
    """(pid as the system sees it, command name) of what runs in the box; empty if it is stopped."""
    try:
        if not box.exists() or not box.running():
            return []
        p = box.pm("top", box.NAME, "hpid", "comm", timeout=20)
    except box.BoxError:
        return []
    out = []
    for line in p.stdout.splitlines()[1:]:
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            out.append((int(parts[0]), parts[1].strip()))
    return out


def system_pids(name):
    try:
        p = subprocess.run(["pgrep", "-u", str(os.getuid()), "-x", name[:15]], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [int(x) for x in p.stdout.split() if x.isdigit()]


def own_processes(proc="/proc"):
    """{command name: [pid]} of this person's processes, read once (what pgrep -u <uid> -x <name> matches: the
    first 15 characters, /proc/<pid>/comm). The list of applications asked pgrep once per application, and on a slow
    computer with a browser open that took longer than the 3 minutes a caller waits (the VM, 21 Dec 2026: 89 s with
    Firefox closed, no answer with it open)."""
    out = {}
    uid = os.getuid()
    try:
        names = os.listdir(proc)
    except OSError:
        return out
    for n in names:
        if not n.isdigit():
            continue
        try:
            if os.stat(os.path.join(proc, n)).st_uid != uid:
                continue
            with open(os.path.join(proc, n, "comm"), encoding="utf-8", errors="replace") as f:
                comm = f.read().rstrip("\n")
        except OSError:
            continue
        out.setdefault(comm, []).append(int(n))
    return out


def pids(app, in_box=None, mine=None):
    """The application's processes. in_box: what box_processes() gave, if already asked; mine: what
    own_processes() gave, if already read."""
    name = binary(app)
    if not name:
        return []
    in_box = box_processes() if in_box is None else in_box
    if app["where"] == "box":
        return [pid for pid, comm in in_box if comm == name[:15]]
    theirs = {pid for pid, _ in in_box}  # the box may hold a program with the same name
    found = system_pids(name) if mine is None else mine.get(name[:15], [])
    return [pid for pid in found if pid not in theirs]


# --- sway ------------------------------------------------------------------------------

def sway(*args):
    if not os.environ.get("SWAYSOCK"):
        return None
    try:
        p = subprocess.run(["swaymsg", *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout if p.returncode == 0 else None


def free_workspace():
    """Goes to the first workspace without windows (never the assistant's). Its number, or None."""
    out = sway("-t", "get_workspaces")
    try:
        used = {w.get("num") for w in json.loads(out or "")}
    except ValueError:
        return None
    n = next(i for i in range(FIRST_WORKSPACE, 100) if i not in used)
    return n if sway("workspace", "number", str(n)) is not None else None


def focused_workspace():
    """The workspace the person is on now: (number, name), or None (no sway, or no focused workspace)."""
    out = sway("-t", "get_workspaces")
    try:
        for w in json.loads(out or ""):
            if isinstance(w, dict) and w.get("focused"):
                return w.get("num"), w.get("name")
    except ValueError:
        pass
    return None


def back_to(before):
    """Goes back to the workspace the person was on (or, when it is not known, to the assistant's)."""
    num, name = before if before else (None, None)
    if isinstance(num, int) and num > 0:
        sway("workspace", "number", str(num))
    elif isinstance(name, str) and name:
        sway("workspace", name)
    else:
        sway("workspace", "number", str(HOME_WORKSPACE))


def sway_windows():
    """Every window of the session: {id: {"pid", "shell", "ws"}}, or None without sway."""
    out = sway("-t", "get_tree")
    try:
        tree = json.loads(out or "")
    except ValueError:
        return None
    found, stack = {}, [(tree, None)]
    while stack:
        n, ws = stack.pop()
        if n.get("type") == "workspace":
            ws = n.get("num")
        stack += [(c, ws) for c in n.get("nodes", []) + n.get("floating_nodes", [])]
        if n.get("pid"):
            found[n["id"]] = {"pid": n["pid"], "shell": n.get("shell", ""), "ws": ws}
    return found


def own_workspace(cons):
    """Moves these windows (one program's, which opened on the assistant's workspace) to the first
    free workspace, as 'osyr app run' opens one, and shows it there. Its number, or None."""
    out = sway("-t", "get_workspaces")
    try:
        used = {w.get("num") for w in json.loads(out or "")}
    except ValueError:
        return None
    n = next(i for i in range(FIRST_WORKSPACE, 100) if i not in used)
    for con in cons:
        if sway(f"[con_id={con}]", "move", "container", "to", "workspace", "number", str(n)) is None:
            return None
    return n if sway("workspace", "number", str(n)) is not None else None


def window_nodes(app):
    """The sway windows of this application (nodes of the tree, each with its workspace
    number as "ws", and "floating" for a dialog): those of its processes, and those that carry its name (a program
    started by a script has another process name) on its side of the fence. The box may
    hold a program the system has too, like the terminal."""
    out = sway("-t", "get_tree")
    try:
        tree = json.loads(out or "")
    except ValueError:
        return []
    in_box = box_processes()
    boxed, mine = {pid for pid, _ in in_box}, set(pids(app, in_box))
    want = {app["id"].lower(), binary(app).lower(), app["id"].lower().split(".")[-1]}
    found, stack = [], [(tree, None, False)]
    while stack:
        n, ws, floating = stack.pop()
        if n.get("type") == "workspace":
            ws = n.get("num")
        stack += [(c, ws, floating) for c in n.get("nodes", [])]
        stack += [(c, ws, True) for c in n.get("floating_nodes", [])]
        pid = n.get("pid")
        if not pid:
            continue
        name = (n.get("app_id") or (n.get("window_properties") or {}).get("class") or "").lower()
        named = name in want and (pid in boxed) == (app["where"] == "box")
        if pid in mine or named:
            found.append(dict(n, ws=ws, floating=floating))
    return found


def windows(app):
    """Ids of the sway windows of this application."""
    return [n["id"] for n in window_nodes(app)]


# --- commands --------------------------------------------------------------------------

def builtin():
    """What OSYR itself does for the person, which no program list shows: the Falken applications
    (asked in words, through the assistant; the browser is one of them). Without them, "what apps do
    you have" answered with the box's programs only, and "which browsers" with "none" (7 Dec)."""
    out = []
    try:
        from . import falkencli
        for info in falkencli.described():
            out.append({"id": info["name"], "name": info["name"].capitalize(), "where": "falken",
                        "about": (info.get("description") or "")[:160]})
    except Exception:
        pass
    return out


def other_browser_state():
    """(what the list says of the Other browser, whether it is open): "installed", "not downloaded yet" (it is fetched
    the first time it is opened), "being downloaded now" or "not safe to open"; (None, False) when that cannot be known
    (21 Dec 2026: a model said "Firefox is not installed" of a Firefox that was open). Nothing is changed or created."""
    try:
        from . import other_browser as ob
        try:
            program = ob.installed()[1]
        except ob.Refused as e:
            if e.code != "NOT_INSTALLED":
                return "not safe to open (osyr update other-browser status)", False
            busy = ob.condition(ob.fu.read_state(ob.base()), None)["state"] == "installing"
            return ("being downloaded now" if busy else "not downloaded yet"), False
        profile = os.path.join(os.path.expanduser("~"), ".local", "share", "falken", "other-browser", "profile")
        return "installed", bool(ob.running(program, profile))
    except Exception:
        return None, False


def listing(args):
    procs = box_processes()
    mine = own_processes()
    apps = []
    for a in all_apps():
        e = {"id": a["id"], "name": a["name"], "where": a["where"], "running": bool(pids(a, procs, mine))}
        if a["id"] == OTHER_BROWSER_ID:
            state, e["running"] = other_browser_state()
            e["also_called"] = "Firefox"
            if state:
                e["state"] = state
        apps.append(e)
    own = builtin()
    # (the built-in ones first: after a list of programs without a browser, the 4B answered "no browser is
    # installed; the only one is the built-in Browser" in 6 of 36 pilot 4 runs of browser-which-es, 11 Dec 2026)
    return Result(data={"built_in": own, "applications": apps},
                  text="\n".join([f"{a['name']} (built in, {a['where']}): {a['about']}" for a in own]
                                  + [f"{a['name']} ({a['id']}){' — Firefox' + (', ' + a['state'] if a.get('state') else '') if a.get('also_called') else ''}"
                                     f"{' — running' if a['running'] else ''}" for a in apps])
                  or "No applications.",
                  hint="To open a program: osyr app run <id>. The built-in ones (Falken applications) are "
                       "asked for in words, with their own tools; the web browser is the built-in Browser (osyr browser). To install another "
                       "program: osyr box install <program>")


def not_found(name, several):
    if several:
        return fail("APP_SEVERAL", "Say which one, by its id.",
                    {"matches": [{"id": a["id"], "name": a["name"]} for a in several[:8]]})
    return fail("APP_NOT_FOUND", f"It is not installed. See what there is: osyr app list. "
                f"To install it: osyr box install {name.lower().split()[0]}", {"name": name})


def subject(said, app):
    """Who an answer is about: the application's name; for one the person called by another name than its own
    ("Firefox" for the Other browser) it says what that is: "Firefox is OSYR's Other browser: it"."""
    if app["id"] == OTHER_BROWSER_ID and said.strip().lower() != app["name"].lower() and said_other_browser(said):
        return f"{'Firefox' if re.search('firefox|mozilla', said, re.I) else said.strip().capitalize()} is OSYR's {app['name']}: it"
    return app["name"]


def run(args):
    app, several = find(args.app)
    if not app:
        return not_found(args.app, several)
    words = command_of(app)
    if not words:
        return fail("APP_BROKEN", None, {"id": app["id"]})
    files = []
    for f in args.file:
        path = f if "://" in f else os.path.abspath(os.path.expanduser(f))
        if "://" not in f and not os.path.exists(path):
            return fail("APP_NO_SUCH_FILE", "Find it first: osyr files find <words>", {"file": f})
        files.append(path)
    if not os.environ.get("WAYLAND_DISPLAY"):
        return fail("APP_NO_SESSION", "Applications open from the graphical session.")
    if app["where"] == "box":
        try:
            box.ensure()
        except box.BoxError as e:
            return fail(e.code, e.hint, e.data)
        cwd = box.home()
        cmd = [box.PODMAN, "exec", "--user", f"{os.getuid()}:{os.getgid()}", "-w", cwd, *box.env_args()]
        cmd = cmd + ["-it", box.NAME, *words, *files] if app["terminal"] else cmd + [box.NAME, *words, *files]
    else:
        cmd = [*words, *files]
    if app["terminal"]:
        from . import a11y  # (the system's settings, and the person's contrast and font size)
        cmd = [*a11y.foot_command(), "--title", app["name"], "-e", *cmd]
    before = focused_workspace()   # (where the person is: a failed start brings them back here)
    workspace = free_workspace()
    try:
        # (podman's settings pinned to the image's, box.podman_env: for the terminal too, which starts podman)
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             start_new_session=True, cwd=box.home(), env=box.podman_env() if app["where"] == "box" else None)
    except OSError as e:
        if workspace:
            back_to(before)
        return fail("APP_FAILED", None, {"error": str(e)})
    # A program that cannot start says so within a moment; one that opened keeps running
    try:
        p.wait(timeout=args.wait)
        err = (p.stderr.read() or b"").decode(errors="replace").strip()[-300:]
        if p.returncode != 0:
            if workspace:
                back_to(before)
            if p.returncode == INSTALLING and app["id"] == OTHER_BROWSER_ID:
                # (the launcher's own code for "not downloaded yet, being fetched now": not a failure)
                data = {"id": app["id"], "name": app["name"], "where": app["where"], "state": "downloading"}
                return Result(data=data, text=f"{subject(args.app, app)} is not open yet: it is not on this computer, so it "
                              "is being downloaded now (about 85 MB, its signature checked) and opens by itself when it "
                              "is ready.", hint="Tell the user it opens by itself when the download is done: nothing "
                              "else to do. Do not install Firefox another way.")
            if NEEDS_X11.search(err):
                return fail("APP_NEEDS_X11", x11_hint(app), {"id": app["id"], "error": err})
            return fail("APP_FAILED", "It closed right after starting. Tell the user what the error says.",
                        {"id": app["id"], "exit": p.returncode, "error": err})
    except subprocess.TimeoutExpired:
        pass
    data = {"id": app["id"], "name": app["name"], "where": app["where"]}
    if workspace:
        data["workspace"] = workspace
    return Result(data=data, text=f"{subject(args.app, app)} is open" + (f" on workspace {workspace}." if workspace else "."),
                  hint=(f"It is on workspace {workspace}: Super+{workspace} shows it, Super+{HOME_WORKSPACE} "
                        f"comes back to the assistant." if workspace else None))


def stop(args):
    app, several = find(args.app)
    if not app:
        return not_found(args.app, several)
    cons, left = windows(app), pids(app)
    if not cons and not left:
        return fail("APP_NOT_RUNNING", None, {"id": app["id"]}, text=f"{app['name']} is not open.")
    for con in cons:  # asked to close, as with the window's own button: it can still ask to save
        sway(f"[con_id={con}]", "kill")
    if cons:
        time.sleep(1.5)
        left = pids(app)
    if left and (args.force or not cons):
        for pid in left:  # (the box's programs run as the user: they are stopped like any other)
            try:
                os.kill(pid, 15)
            except OSError:
                pass
        time.sleep(1)
        left = pids(app)
    if left or windows(app):
        return fail("APP_STILL_OPEN", "It may be asking whether to save: look at its window. "
                    f"To close it anyway: osyr app stop {app['id']} --force", {"id": app["id"]})
    return Result(data={"id": app["id"], "closed": True}, text=f"{app['name']} closed.")


def register(sub):
    p = sub.add_parser("app", help="open and close applications")
    a = p.add_subparsers(dest="cmd", required=True)
    a.add_parser("list", help="the applications there are, and which are open").set_defaults(func=listing)
    r = a.add_parser("run", help="open an application, optionally with a file or address")
    r.add_argument("app")
    r.add_argument("file", nargs="*")
    r.add_argument("--wait", type=float, default=3, help="seconds to see whether it starts (default 3)")
    r.set_defaults(func=run)
    s = a.add_parser("stop", help="close an application")
    s.add_argument("app")
    s.add_argument("--force", action="store_true", help="close it even if it does not answer")
    s.set_defaults(func=stop)
    from . import drive  # (drive uses this module: imported here to avoid a loop)
    drive.register(a)
