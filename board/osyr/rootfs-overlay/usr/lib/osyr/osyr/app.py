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


# The browser (OSYR Browser) is built from Mozilla's Firefox ESR, but nothing in OSYR says that name (the owner's choice), so people and
# models who say "Firefox" found nothing: a web search for the word and "is it installed?" through `which firefox`
# (21 Dec 2026, the first day of v0.69.0). What they say for it, as found by said_other_browser().
OTHER_BROWSER_ID = "osyr-browser"
ENDING_WAIT = 15.0   # stop(): the most it waits for the browser to end once its windows are gone
OTHER_BROWSER_SAID = {"other browser", "otro navegador", "outro navegador", "autre navigateur", "altre navegador",
                      "anderer browser", "altro browser", "second browser", "segundo navegador",
                      "osyr browser", "navegador osyr"}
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
    if (said_other_browser(name) or said_image_browser(name)) and not any(a["id"].lower() == low for a in apps):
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
    if app["id"] == OTHER_BROWSER_ID and app["where"] == "system":
        # (its entry names the launcher, whose process is gone once the browser runs: the launcher says which it is)
        try:
            from . import other_browser
            pid = other_browser.running_pid()
        except Exception:  # noqa: BLE001 (not known: as when it does not run)
            pid = None
        return [pid] if pid else []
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
    found, stack = {}, [(tree, None, None)]
    while stack:
        n, ws, name = stack.pop()
        if n.get("type") == "workspace":
            ws, name = n.get("num"), n.get("name")
        stack += [(c, ws, name) for c in n.get("nodes", []) + n.get("floating_nodes", [])]
        if n.get("pid"):
            found[n["id"]] = {"pid": n["pid"], "shell": n.get("shell", ""), "ws": ws, "name": name}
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


def window_nodes(app, with_own=False):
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
    found, stack = [], [(tree, None, False)]
    while stack:
        n, ws, floating = stack.pop()
        if n.get("type") == "workspace":
            ws = n.get("num")
        stack += [(c, ws, floating) for c in n.get("nodes", [])]
        stack += [(c, ws, True) for c in n.get("floating_nodes", [])]
        if n.get("pid"):
            found.append(dict(n, ws=ws, floating=floating))
    return of_app(found, app, in_box, with_own=with_own)


def of_app(nodes, app, in_box, mine=None, with_own=False):
    """Of these windows (sway's nodes), the application's: those of its processes, and those that carry its name on
    its side of the fence (window_nodes). in_box: box_processes(); mine: own_processes(), if already read. with_own: OSYR's own windows of
    the program too (app type/key must see them, to refuse them by name)."""
    boxed, ours = {pid for pid, _ in in_box}, set(pids(app, in_box, mine))
    want = {app["id"].lower(), binary(app).lower(), app["id"].lower().split(".")[-1]}
    found = []
    for n in nodes:
        pid = n.get("pid")
        if not pid:
            continue
        name = (n.get("app_id") or (n.get("window_properties") or {}).get("class") or "").lower()
        named = name in want and (pid in boxed) == (app["where"] == "box")
        if (pid in ours or named) and (with_own or not own_window(n)):
            found.append(n)
    return found


def own_window(n):
    """Is this one of OSYR's own windows (the password vault, a question, a browser tab not proven by its engine: osyr/
    front.py classify)? Never a program's: never said, waited for, moved or closed as one."""
    from . import front
    try:
        return front.classify(n)[0] == "own"
    except Exception:  # noqa: BLE001 (not known: not dropped)
        return False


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
    """(what the list says of the browser, whether it is open): "installed" or "not safe to open"; (None, False) when
    the image does not have it or that cannot be known (21 Dec 2026: a model said "Firefox is not installed" of a
    Firefox that was open). Nothing is changed or created."""
    try:
        from . import other_browser as ob
        try:
            program = ob.installed()[1]
        except ob.Refused as e:
            if e.code != "NOT_INSTALLED":
                return "not safe to open (osyr update browser status)", False
            return None, False
        profile = os.path.join(os.path.expanduser("~"), ".local", "share", "falken", "other-browser", "profile")
        return "installed", bool(ob.running(program, profile))
    except Exception:
        return None, False


def placed_fields(places):
    """{"desktops", "screens"} of a running application's windows (data of 'app list'), or {}."""
    places = [p for p in places if p.get("desktop") is not None]
    if not places:
        return {}
    desktops = sorted({p["desktop"] for p in places}, key=lambda d: (len(d), d))
    screens = sorted({p["screen"] for p in places if p.get("screen")})
    return {"desktops": desktops, "screens": screens}


def said_places(e):
    if not e.get("desktops"):
        return ""
    return f" (desktop {', '.join(e['desktops'])}" + (f", {', '.join(e['screens'])}" if e.get("screens") else "") + ")"


def listing(args):
    procs = box_processes()
    mine = own_processes()
    from . import desks
    view = desks.look() if os.environ.get("SWAYSOCK") else None
    apps = []
    for a in all_apps():
        e = {"id": a["id"], "name": a["name"], "where": a["where"], "running": bool(pids(a, procs, mine))}
        if a["id"] == OTHER_BROWSER_ID:
            state, e["running"] = other_browser_state()
            e["also_called"] = "Firefox"
            if state:
                e["state"] = state
        if view is not None and e["running"]:
            e.update(placed_fields([view.where(n) for n in of_app(view.windows, a, procs, mine)]))
        apps.append(e)
    own = builtin()
    if view is not None:
        for e in own:
            if e["id"] == "browser":
                e.update(placed_fields([view.where(n) for n in browser_windows(view)]))
    # (the built-in ones first: after a list of programs without a browser, the 4B answered "no browser is
    # installed; the only one is the built-in Browser" in 6 of 36 pilot 4 runs of browser-which-es, 11 Dec 2026)
    return Result(data={"built_in": own, "applications": apps},
                  text="\n".join([f"{a['name']} (built in, {a['where']}): {a['about']}" for a in own]
                                  + [f"{a['name']} ({a['id']}){' — Firefox' + (', ' + a['state'] if a.get('state') else '') if a.get('also_called') else ''}"
                                     f"{' — running' + said_places(a) if a['running'] else ''}" for a in apps])
                  or "No applications.",
                  hint="To open a program: osyr app run <id>. The built-in ones (Falken applications) are "
                       "asked for in words, with their own tools; the web browser is the built-in Browser (osyr browser). To install another "
                       "program: osyr box install <program>. Where each window is: osyr app where")


def not_found(name, several):
    if several:
        return fail("APP_SEVERAL", "Say which one, by its id.",
                    {"matches": [{"id": a["id"], "name": a["name"]} for a in several[:8]]})
    return fail("APP_NOT_FOUND", f"It is not installed. See what there is: osyr app list. "
                f"To install it: osyr box install {name.lower().split()[0]}", {"name": name})


def subject(said, app):
    """Who an answer is about: the application's name; for one the person called by another name than its own
    ("Firefox" for the browser) it says what that is: "Firefox is OSYR Browser: it"."""
    if app["id"] == OTHER_BROWSER_ID and said.strip().lower() not in (app["name"].lower(), app["id"], "other browser") \
            and said_other_browser(said):
        return f"{'Firefox' if re.search('firefox|mozilla', said, re.I) else said.strip().capitalize()} is {app['name']}: it"
    return app["name"]


def name_in_words(args):
    """`osyr app run Other browser` (a name of two words, not quoted): argparse takes the second word for a file (22 Dec
    2026, the owner's 2019 PC: APP_NO_SUCH_FILE, "find it first"). When the first word is followed by words that are
    neither an address nor a file there is, and the words together are "the browser", the Other browser or an
    application's exact id or name, they are the application and the rest stay its files. Changes args; True when it
    did."""
    files = list(getattr(args, "file", None) or [])
    if not files or "://" in files[0] or os.path.exists(os.path.abspath(os.path.expanduser(files[0]))):
        return False
    apps = None
    for n in range(len(files), 0, -1):
        name = " ".join([args.app, *files[:n]])
        low = name.strip().lower()
        if said_browser(name) or said_other_browser(name) or said_image_browser(name):
            hit = True
        else:
            apps = apps if apps is not None else all_apps()
            hit = any(a["id"].lower() == low or a["name"].lower() == low for a in apps)
        if hit:
            args.app, args.file = name, files[n:]
            return True
    return False


def run(args):
    name_in_words(args)
    if said_browser(args.app):
        # ("the browser": the one the person looked at last, as everywhere in run, move and where: browser_meant)
        from . import desks
        view = desks.look()
        app = next((a for a in all_apps() if a["id"] == OTHER_BROWSER_ID), None)
        if app is None or browser_meant(view) == "own":
            return own_browser(args, view)
    else:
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
            return fail("APP_NO_SUCH_FILE", f"There is no file {f}. If '{args.app} {f}' is the name of one program, "
                        "give its id from osyr app list, or the name in quotes. A file: find it first with osyr files "
                        "find <words>", {"file": f})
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
    from . import desks
    view, tgt = None, None
    if getattr(args, "desktop", None):
        view = desks.look()
        if view is None:
            return fail("APP_NO_SESSION", "Applications open from the graphical session.")
        tgt, why = desks.target(view, args.desktop)
        if tgt is None:
            return no_desktop(args.desktop, why, view)
    elif os.environ.get("SWAYSOCK"):
        view = desks.look()
    other = app["id"] == OTHER_BROWSER_ID
    # (its windows before the start: only a new one is the one this start opened; an old one counts only when the start
    # merely brought it to the front, as the Other browser's launcher does with a copy already running)
    old = {n["id"] for n in of_app(view.windows, app, box_processes())} if view is not None else set()
    before = focused_workspace()   # (where the person is: a failed start brings them back here)
    env = box.podman_env() if app["where"] == "box" else None
    if tgt is not None:
        # (asked for a desktop: the person goes there and the program opens on it; then it is checked, and moved if it
        # opened elsewhere. The Other browser's launcher is told the desktop: it is the one that places its window)
        desks.show(tgt)
        workspace = None
    elif other:
        # (its launcher finds a free desktop itself: choosing one here too made it skip one, the result saying 3 and
        # the window on 4)
        workspace = None
    else:
        workspace = free_workspace()
    moved_view = bool(workspace) or tgt is not None or other
    # (the program's own environment: never the window frozen for `app move` (FRONT_ENV), and the desktop variable only
    # for the Other browser's launcher, the one that reads it)
    env = dict(os.environ if env is None else env)
    env.pop(FRONT_ENV, None)
    env.pop(OTHER_BROWSER_DESKTOP_ENV, None)
    if other and tgt is not None:
        env[OTHER_BROWSER_DESKTOP_ENV] = tgt.label
    try:
        # (podman's settings pinned to the image's, box.podman_env: for the terminal too, which starts podman)
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             start_new_session=True, cwd=box.home(), env=env)
    except OSError as e:
        if moved_view:
            back_to(before)
        return fail("APP_FAILED", None, {"error": str(e)})
    # A program that cannot start says so within a moment; one that opened keeps running. The Other browser's launcher
    # ends once it has placed its window (other_browser.place, up to 20 s): its place is read only after that
    ended = False
    try:
        p.wait(timeout=LAUNCHER_WAIT if other else args.wait)
        ended = True
        err = (p.stderr.read() or b"").decode(errors="replace").strip()[-300:]
        if p.returncode != 0:
            if moved_view:
                back_to(before)
            if NEEDS_X11.search(err):
                return fail("APP_NEEDS_X11", x11_hint(app), {"id": app["id"], "error": err})
            return fail("APP_FAILED", "It closed right after starting. Tell the user what the error says.",
                        {"id": app["id"], "exit": p.returncode, "error": err})
    except subprocess.TimeoutExpired:
        pass
    data = {"id": app["id"], "name": app["name"], "where": app["where"]}
    if other and not ended and tgt is not None:
        # (its launcher is still at work and may yet move the window: a place read now could be stale)
        return not_seen(app, data, subject(args.app, app), tgt)
    if view is None and os.environ.get("SWAYSOCK"):
        # (the windows before the start are not known: an old one would pass for a new one, so no place is said)
        return not_seen(app, data, subject(args.app, app), tgt)
    # Where its window really is, read from sway (22 Dec 2026: a result that said nothing of desktops, and a model that
    # said the place the person had asked for)
    found = await_windows(app, OTHER_BROWSER_LOOK if other else DESKTOP_WAIT if tgt is not None else WINDOW_WAIT, old)
    already = False
    if not found and other and old and ended:
        # (the launcher found it running and only brought it to the front)
        found = await_windows(app, 0, None, only=old)
        already = bool(found)
    said = subject(args.app, app)
    if tgt is not None:
        return run_on_desktop(app, data, found, tgt, said, placed=other and not already, already=already)
    if not found and not os.environ.get("SWAYSOCK"):
        r = Result(data=data, text=f"{said} is open.")     # (no sway to ask: nothing is said of a place)
        r.trace = "desktop=unknown"
        return r
    if not found:
        return not_seen(app, data, said, tgt)
    view, nodes = found
    fields = place_fields(view, nodes)
    data.update(fields)
    if already:
        data["already_open"] = True
    desk = fields.get("desktop")
    if desk is not None:
        data["workspace"] = int(desk) if str(desk).isdigit() else desk
    r = Result(data=data, text=(f"{said} was already open: it is on " if already else f"{said} is open on ")
               + desks.say_place(fields) + ".",
               hint=(f"Super+{desk} shows it, Super+{HOME_WORKSPACE} comes back to the assistant. " if
                     re.fullmatch(rf"[1-{desks.MAX_NUMBER}]", str(desk or "")) else "")
               + f"To put it on another desktop: osyr app move {app['id']} <desktop>; where it is later: "
                 f"osyr app where {app['id']}")
    r.say = f"{said} " + ("was already open, on " if already else "is open on ") + said_desktops(fields) + "."
    r.trace = f"desktop={desk if desk is not None else 'unknown'}" + (" already" if already else "")
    return r


WINDOW_WAIT = 4           # seconds a program's window is waited for, to say where it is
DESKTOP_WAIT = 15         # with --desktop: a slow computer's program (the 2014 laptop takes seconds to open one)
LAUNCHER_WAIT = 25        # the Other browser's launcher: 2 s to see Firefox start, then up to 20 s placing its window
OTHER_BROWSER_LOOK = 3    # its window, once its launcher has ended (it has placed it, or found none)
OTHER_BROWSER_DESKTOP_ENV = "OSYR_OTHER_BROWSER_DESKTOP"   # = other_browser.DESKTOP_ENV


def await_windows(app, wait, old=None, only=None):
    """(View, the application's windows) once it has one that is not in `old` (container ids it had before the start),
    or None (no sway, or none within `wait` seconds). only: the windows to look for are these (an old one, brought to
    the front). Windows in the scratchpad are on no desktop: never counted."""
    if not os.environ.get("SWAYSOCK"):
        return None
    from . import desks
    end = time.monotonic() + wait
    in_box = None
    while True:
        view = desks.look()
        if view is None:
            return None
        if in_box is None or app["where"] == "box":
            in_box = box_processes()
        nodes = [n for n in of_app(view.windows, app, in_box) if n.get("ws") != desks.SCRATCH
                 and n["id"] not in (old or ()) and (only is None or n["id"] in only)]
        if nodes:
            return view, nodes
        if time.monotonic() >= end:
            return None
        desks.SLEEP(0.4)


def first_shown(nodes):
    """The window to say a place of: a tiled one before a dialog."""
    return sorted(nodes, key=lambda n: n.get("floating") is True)[0]


def not_seen(app, data, said, tgt):
    """The start went well, but no window of it has appeared yet (a slow computer): no place is said, since none is
    known, and a second start is never asked for (22 Dec 2026: the review of the desktops work)."""
    data = dict(data, window_seen=False, **({"opened": True, "asked": tgt.label} if tgt is not None else {}))
    r = Result(data=data, text=f"{said} was started, but its window has not appeared yet, so which desktop it is on is "
                               "not known yet.",
               hint=f"Do not open it again: it is still starting. Once its window is there: osyr app where {app['id']}"
                    + (f"; then, if it is not on desktop {tgt.label}: osyr app move {app['id']} {tgt.label}" if tgt is not None else ""))
    r.say = f"{said} is starting; its window has not appeared yet."
    r.trace = "desktop=unknown window=late" + (f" to={tgt.label}" if tgt is not None else "")
    return r


def run_on_desktop(app, data, found, tgt, said, placed=False, already=False):
    """'osyr app run <app> --desktop N' after the start: its windows to that desktop, shown, checked. placed: its
    launcher has put the window there itself (the Other browser): only checked, never moved a second time."""
    from . import desks
    if not found:
        return not_seen(app, data, said, tgt)
    view, nodes = found
    if already:
        data = dict(data, already_open=True)
    if placed:
        missing = [n["id"] for n in nodes if not tgt.holds(view, n)]
        ok, after = not missing, view
    else:
        ok, after, missing = desks.move([n["id"] for n in nodes], tgt, show=True)
    return moved_result(app["id"], app["name"], tgt, nodes, ok, after, missing, opened=not already, data=data,
                        said=said, was=None if not already else {n["id"]: n.get("ws") for n in nodes})


def own_browser(args, view):
    """'osyr app run browser [--desktop N]' when "the browser" is OSYR's own (browser_meant): it lives on desktop 2 and is
    opened with its own tool; when it has a window, that desktop is shown and its place said."""
    from . import desks
    tgt = None
    if getattr(args, "desktop", None):
        if view is None:
            return fail("APP_NO_SESSION", "Applications open from the graphical session.")
        tgt, why = desks.target(view, args.desktop)
        if tgt is None:
            return no_desktop(args.desktop, why, view)
    nodes = browser_windows(view) if view is not None else []
    if tgt is not None and tgt.label != BROWSER_DESKTOP and tgt.desktop_in(view) != BROWSER_DESKTOP:
        return browser_fixed(view, nodes, tgt)
    if not nodes:
        r = fail("APP_BUILT_IN", f"Open it with the browser tool: browser.open (with no address it shows its start "
                 f"page). It opens on desktop {BROWSER_DESKTOP}.", {"id": "browser", "name": "The browser"},
                 text="OSYR's browser is opened with its own tool, not with osyr app run: nothing was opened yet.")
        r.trace = "app=browser built-in"
        return r
    desks.show(desks.Target(number=int(BROWSER_DESKTOP)))
    after = desks.look() or view
    now = [n for n in (after.find(n["id"]) for n in nodes) if n is not None] or nodes
    fields = place_fields(after, now)
    r = Result(data=dict(id="browser", name="The browser", **fields),
               text=f"OSYR's browser is open on {say_places(fields)}.",
               hint="Its pages: the browser tools (browser.open <address or words>).")
    r.say = f"The browser is open on {said_desktops(fields)}."
    r.trace = f"app=browser desktop={fields.get('desktop') if fields.get('desktop') is not None else 'unknown'}"
    return r


def browser_fixed(view, nodes, tgt):
    """OSYR's browser asked onto another desktop than 2: refused, with where it is."""
    from . import desks
    fields = place_fields(view, nodes) if nodes else {}
    r = fail("APP_DESKTOP_FIXED", f"To see it on another screen, move its desktop there: osyr screen move "
             f"{BROWSER_DESKTOP} <laptop|monitor>", dict(id="browser", name="The browser", asked=tgt.label, **fields),
             text=f"OSYR's browser always stays on desktop {BROWSER_DESKTOP} (its tabs and their bar live there)"
                  + (f"; it is on {say_places(fields)}." if fields else "."))
    r.say = f"The browser always stays on desktop {BROWSER_DESKTOP}."
    r.trace = f"app=browser to={tgt.label} fixed"
    return r


# --- where the windows are, and moving them (osyr/desks.py) ----------------------------------------------------------

# (not "terminal": a terminal is not the chat, and the person may have several)
CHAT_WORDS = {"chat", "the chat", "this chat", "assistant", "the assistant", "osyr", "el chat", "asistente",
              "el asistente"}
FRONT_WORDS = {"front", "the front window", "front window", "the window in front"}
# (said inside the chat: the window that was in front when the person asked, or the chat itself when none was)
THIS_WORDS = {"this window", "esta ventana"}
BROWSER_WORDS = {"browser", "the browser", "web browser", "the web browser", "navegador", "el navegador",
                 "navegador web", "o navegador", "navigateur", "le navigateur", "il browser", "der browser",
                 "den browser", "el navegador web"}
# (the name `app list` prints for the image's browser: it means that one whenever the image has it)
NAMED_BROWSER_WORDS = {"osyr browser", "osyr's browser", "the osyr browser"}
OWN_BROWSER_WORDS = NAMED_BROWSER_WORDS | {"falken browser", "the falken browser"}
BROWSER_DESKTOP = "2"      # the Falken browser's tabs and tab bar live there (etc/sway/config, apps/browser)
FRONT_ENV = "OSYR_FRONT_WINDOW"   # set by osyr-chat for each `osyr app` call: the window frozen when the request began


def said_browser(word):
    """Is this "the browser" (BROWSER_WORDS) and not the id of an installed program?"""
    low = " ".join(str(word or "").split()).lower()
    return low in BROWSER_WORDS and not any(a["id"].lower() == low for a in all_apps())


def said_image_browser(word):
    """Is this the browser of the image by its name (NAMED_BROWSER_WORDS), and the image has it?"""
    return " ".join(str(word or "").split()).lower() in NAMED_BROWSER_WORDS and firefox_is_browser()


def firefox_is_browser():
    """other_browser.the_browser, the one decision of which browser "the browser" is."""
    from . import other_browser
    return other_browser.the_browser() == "firefox"


def browser_meant(view):
    """Which browser "the browser" means: "own" (OSYR's) or "other" (the Other browser). The Other browser once it is
    installed (firefox_is_browser: the one `app run browser` opens). Else the one whose window the person looked at
    last, by sway's focus order, as the browser tools decide it (apps/browser browser_app.sway_last
    and in_use, the owner's decision 9.1); OSYR's own when neither has a window on a desktop, or without sway (the
    browser tools' default too). One meaning in run, move and where (22 Dec 2026: "browser" opened the Other browser
    and moved OSYR's)."""
    if firefox_is_browser():
        return "other"
    if view is None:
        return "own"
    from . import desks, front
    by_id = {n["id"]: n for n in view.windows if n.get("ws") not in (None, "", desks.SCRATCH)}
    for cid in desks.focus_order(view.tree):
        n = by_id.get(cid)
        if n is None:
            continue
        try:
            kind = front.classify(n)[0]
        except Exception:  # noqa: BLE001
            continue
        if kind == "browser":
            return "own"
        if kind == "firefox":
            return "other"
    return "own"


def front_window(view):
    """(the window in front, or None; how): "frozen" (from the chat: the window frozen when the request began, still
    the same window: front.still_there), "gone" (it was, and is no longer), "none" (the chat had the focus, or no other
    window was there), "live" (outside the chat: the live focus, the terminal's own windows left out). From the chat
    the live focus is never used: by the time the command runs it may be the chat's own window (agent/core.py
    Session.front)."""
    from . import front
    raw = os.environ.get(FRONT_ENV)
    if raw is None:
        snap = front.query(set(front.ancestors(os.getpid())), tree=view.tree)
        n = view.find(snap.con) if snap else None
        return n, "live" if n is not None else "none"
    snap = front.from_env(raw)
    if snap is None:
        return None, "none"
    live = front.still_there(snap, tree=view.tree)
    n = view.find(live["id"]) if live else None
    return n, "frozen" if n is not None else "gone"


def no_desktop(said, why, view):
    from . import desks
    word = " ".join(str(said or "").split())[:20]
    have = sorted(view.workspaces, key=lambda n: (len(n), n)) if view else []
    if why == "screen_off":
        return fail("APP_NO_DESKTOP", "Turn it on first: osyr screen on <screen>", {"desktop": word},
                    text=f"The screen {word} is off: there is no desktop on show there. Nothing was moved.")
    return fail("APP_NO_DESKTOP", f"Say a desktop's number, 1 to {desks.MAX_NUMBER}, or a screen (laptop, monitor).",
                {"desktop": word, "desktops": [n for n in have if not n.startswith("__")]},
                text=f"There is no desktop {word}. Nothing was moved.")


def browser_windows(view):
    """The Falken browser's windows on a desktop (its tabs in the scratchpad are no desktop's), proven by their
    engine's pid (osyr/front.py classify)."""
    from . import front
    out = []
    for n in view.windows:
        if front.BROWSER_TAB.fullmatch(str(n.get("app_id") or "")) and n.get("ws") not in (None, "", "__i3_scratch"):
            try:
                if front.classify(n)[0] == "browser":
                    out.append(n)
            except Exception:  # noqa: BLE001 (not proven: not the browser's)
                pass
    return out


def chat_windows(view):
    """The windows of the chat (or terminal) this command was given in: those of its own ancestors."""
    from . import front
    mine = set(front.ancestors(os.getpid()))
    return [n for n in view.windows if n.get("pid") in mine]


def who(view, said):
    """(info, windows) of what the person named, or a failed Result. info: {"id", "name", "kind"}; kind is "app",
    "chat", "front", "browser" or "view"."""
    word = " ".join(str(said or "").split())
    low = word.lower()
    if low in CHAT_WORDS:
        nodes = chat_windows(view)
        if not nodes:
            return fail("APP_NOT_RUNNING", "This command was not given in the chat's window.", {"id": "chat"},
                        text="The chat's window was not found.")
        return {"id": "chat", "name": "The chat", "kind": "chat"}, nodes
    if low in FRONT_WORDS or low in THIS_WORDS:
        from . import front
        n, how = front_window(view)
        if how == "none" and low in THIS_WORDS:
            return who(view, "chat")
        if how == "gone":
            return fail("APP_FRONT_GONE", "Nothing was moved. Ask the user which program they mean.", {"id": "front"},
                        text="The window that was in front when the user asked is no longer there (closed, or another "
                             "program now).")
        if n is None:
            return fail("APP_FRONT_NONE", "No other window is on show. Ask the user which program they mean.",
                        {"id": "front"}, text="There is no window in front other than the chat.")
        kind, info = front.classify(n)
        if kind == "own":
            return fail("APP_OWN_WINDOW", "OSYR's own private windows stay where they are.", {"id": "front"},
                        text="The window in front is one of OSYR's own (the password vault, a question): it is not moved.")
        if kind == "browser":
            return {"id": "browser", "name": "The browser", "kind": "browser"}, [n]
        if kind == "firefox":
            name = OTHER_BROWSER_NAME
        elif kind == "terminal":
            name = "The terminal"
        else:
            name = info.get("app") or "The window in front"
        return {"id": "front", "name": name, "kind": "front"}, [n]
    if said_browser(low) and browser_meant(view) == "other" or said_image_browser(low):
        low = word = OTHER_BROWSER_ID
    elif said_browser(low) or low in OWN_BROWSER_WORDS:
        nodes = browser_windows(view)
        if not nodes:
            return fail("APP_NOT_RUNNING", "Open it with the browser's own tools (browser open).", {"id": "browser"},
                        text="OSYR's browser has no tab on show.")
        return {"id": "browser", "name": "The browser", "kind": "browser"}, nodes
    try:
        from . import falkencli
        falken = falkencli.names()
    except Exception:  # noqa: BLE001
        falken = set()
    if low in falken:
        nodes = [n for n in view.windows if n.get("app_id") == "falken-view" and view_of(n) == low]
        if not nodes:
            return fail("APP_NOT_RUNNING", "Its window opens when the user asks to see something of it on the screen.",
                        {"id": low}, text=f"{low.capitalize()} has no window open.")
        return {"id": low, "name": low.capitalize(), "kind": "view"}, nodes
    app, several = find(word)
    if not app:
        return not_found(word, several)
    nodes = of_app(view.windows, app, box_processes())
    if not nodes:
        running = bool(pids(app)) or (app["id"] == OTHER_BROWSER_ID and other_browser_state()[1])
        return fail("APP_NOT_RUNNING", f"Open it first: osyr app run {app['id']}" if not running else
                    "It is running without a window.", {"id": app["id"]},
                    text=f"{app['name']} is not open." if not running else f"{app['name']} has no window.")
    return {"id": app["id"], "name": app["name"], "said": subject(word, app), "kind": "app"}, nodes


OTHER_BROWSER_NAME = "OSYR Browser"


def view_of(n):
    from . import front
    return front.view_app(n["pid"]) if isinstance(n.get("pid"), int) else None


def place_fields(view, nodes):
    """{"desktop", "screen", "desktop_shown", and "windows" when there are several}."""
    places = [view.where(n) for n in sorted(nodes, key=lambda n: n.get("floating") is True)]
    shown = [p for p in places if p.get("desktop") is not None]
    out = {k: v for k, v in (shown[0] if shown else places[0]).items() if k != "hidden"}
    if len({(p.get("desktop"), p.get("screen")) for p in places}) > 1:
        out["windows"] = [{k: v for k, v in p.items() if k != "hidden"} for p in places]
    return out


def said_desktops(fields):
    """"desktop 4", "desktops 3 and 4", or "no desktop (hidden in sway's scratchpad)": every desktop of these places
    (place_fields), for what is said aloud."""
    places = fields.get("windows") or [fields]
    desks_ = []
    for p in places:
        if p.get("desktop") is not None and p["desktop"] not in desks_:
            desks_.append(p["desktop"])
    desks_.sort(key=lambda d: (len(d), d))
    hidden = any(p.get("desktop") is None for p in places)
    if not desks_:
        return "no desktop (hidden in sway's scratchpad)"
    out = ("desktop " + desks_[0]) if len(desks_) == 1 else \
        ("desktops " + ", ".join(desks_[:-1]) + " and " + desks_[-1])
    on = {p.get("screen") for p in places if p.get("desktop") is not None}
    if len(on) == 1 and None not in on:
        out += f", on the {on.pop()}"
    return out + (" (and one hidden in sway's scratchpad)" if hidden else "")


def moved_result(app_id, name, tgt, nodes, ok, after, missing, opened=False, data=None, was=None, said=None):
    """The result of a move (or of an open on a desktop), from what sway's tree says after it. name: the data's;
    said: the text's subject (subject())."""
    from . import desks
    base = dict(data or {}, id=app_id, name=name, **({"opened": True} if opened else {}))
    name = said or name
    already = base.get("already_open") is True
    if after is None:
        return fail("APP_NO_SESSION", "Applications open from the graphical session.", base)
    now = [after.find(n["id"]) for n in nodes]
    now = [n for n in now if n is not None]
    if not now:
        r = fail("APP_WINDOW_GONE", "It may have been closed meanwhile: osyr app where", dict(base, asked=tgt.label),
                 text=f"The window of {base['name']} closed while it was being moved.")
        r.trace = f"to={tgt.label} gone"
        return r
    fields = place_fields(after, now)
    if not ok:
        # (what is said is where the windows that did not go are: one that went is not "still" anywhere)
        away = place_fields(after, [n for n in now if not tgt.holds(after, n)] or now)
        r = fail("APP_MOVE_FAILED", "Tell the user where it is now (desktop and screen above), not where it was asked to "
                 "go. Moving it by hand: Super+Shift+<number> with the window in front.",
                 dict(base, asked=tgt.label, moved=False, **fields),
                 text=(f"{name} opened, but it could not be put on desktop {tgt.label}: it is on {say_places(away)}."
                       if opened else
                       f"{name} could not be moved to desktop {tgt.label}: it is still on {say_places(away)}."))
        r.say = (f"{name} opened on {said_desktops(away)}, not on desktop {tgt.label}." if opened else
                 f"I could not move it. {name} is still on {said_desktops(away)}.")
        r.trace = f"to={tgt.label} verify=failed {len(missing)} of {len(nodes)}"
        return r
    moved = was is None or any(was.get(n["id"]) != n.get("ws") for n in now)
    verb = "is open on" if opened else ("is now on" if moved else "was already on")
    if already:
        name = f"{name} was already open; it"
    r = Result(data=dict(base, moved=bool(moved), **fields), text=f"{name} {verb} {say_places(fields)}.")
    r.say = f"{name} {verb} {said_desktops(fields)}."
    r.trace = f"to={tgt.label} verify=ok windows={len(now)}" + (" shown" if fields.get("desktop_shown") else "") \
        + (" already" if already else "")
    return r


def say_places(fields):
    """desks.say_place of one place, or of each window's when they are on several."""
    from . import desks
    if "windows" not in fields:
        return desks.say_place(fields)
    return "; ".join(desks.say_place(p) for p in fields["windows"])


def where(args):
    """'osyr app where [<app>]': where an application's windows are; without one, every desktop and what is on it."""
    from . import desks
    view = desks.look()
    if view is None:
        return fail("APP_NO_SESSION", "Applications open from the graphical session.")
    if args.app:
        got = who(view, " ".join(args.app))
        if isinstance(got, Result):
            return got
        info, nodes = got
        fields = place_fields(view, nodes)
        said = info.get("said") or info["name"]
        r = Result(data=dict(id=info["id"], name=info["name"], **fields),
                   text=f"{said} is on {desks.say_place(fields)}." if "windows" not in fields else
                   f"{said} has windows on " + "; ".join(desks.say_place(p) for p in fields["windows"]) + ".",
                   hint=f"To move it: osyr app move {info['id']} <desktop>")
        r.say = f"{said} is on {said_desktops(fields)}."
        return r
    return desktops_now(view)


def window_label(n, chat):
    """What a window is, in OSYR's words (never its title)."""
    from . import front
    if n.get("pid") in chat:
        return "the chat"
    try:
        kind, info = front.classify(n)
    except Exception:  # noqa: BLE001
        return "a program"
    if kind == "browser":
        return "the browser"
    if kind == "firefox":
        return OTHER_BROWSER_NAME
    if kind == "view":
        return f"{info.get('app')} (its window)"
    if kind == "own":
        return "an OSYR window"
    if kind == "terminal":
        return "a terminal"
    return info.get("app") or "a program"


def desktops_now(view):
    from . import front
    chat = set(front.ancestors(os.getpid()))
    rows = []
    for name, w in sorted(view.workspaces.items(), key=lambda kv: (len(kv[0]), kv[0])):
        if name.startswith("__"):
            continue
        here = [n for n in view.windows if n.get("ws") == name]
        labels = []
        for n in here:
            lab = window_label(n, chat)
            if lab not in labels:
                labels.append(lab)
        rows.append({"desktop": name, "screen": view.screen_of(w["output"]), "desktop_shown": w["visible"],
                     "programs": labels})
    lines = [f"Desktop {r['desktop']} ({r['screen'] or '?'}{', on show' if r['desktop_shown'] else ''}): "
             + (", ".join(r["programs"]) if r["programs"] else "empty") for r in rows]
    return Result(data={"desktops": rows}, text="\n".join(lines) or "No desktops.",
                  hint="To move a program: osyr app move <id> <desktop>")


SCREEN_WORDS = {"monitor", "screen", "pantalla", "ecran", "écran", "bildschirm", "schermo", "ecra", "ecrã", "tela"}
# (the words a model may put between the program and the desktop: "to desktop number 2", "al escritorio 2", "sur le
# bureau 2", "a l'escriptori 2", "auf Desktop 2", "sul desktop 2", "na área de trabalho 2")
SAID_WORDS = {"to", "on", "onto", "into", "in", "the", "desktop", "workspace", "number", "no", "no.", "nº", "n°",
              "al", "a", "en", "el", "escritorio", "numero", "número", "sur", "le", "bureau", "au", "l'escriptori",
              "escriptori", "l'", "auf", "zu", "nach", "den", "arbeitsfläche", "arbeitsflache", "sul", "su", "il",
              "scrivania", "na", "para", "o", "área", "area", "de", "trabalho"}


def split_move(words):
    """(the application, the desktop) of 'app move' words: the desktop is the last word, or the last two when the one
    before is a screen's word ("gimp monitor 2"); the words before it that only say "to desktop number" (SAID_WORDS,
    in the seven languages) are not the application's ("Other browser to desktop number 3")."""
    words = " ".join(words).split()
    if len(words) < 2:
        return None, None
    cut = len(words) - 2 if len(words) >= 3 and words[-2].lower() in SCREEN_WORDS else len(words) - 1
    app_words, desk = words[:cut], " ".join(words[cut:])
    while app_words and app_words[-1].lower() in SAID_WORDS:
        app_words = app_words[:-1]
    return " ".join(app_words), desk


def move(args):
    """'osyr app move <app|front|chat> <desktop>': the application's windows to that desktop; the view stays where it
    is (the person asked to move it, not to go there), except for the chat's own window, which the view follows so
    that the conversation stays in sight."""
    from . import desks
    view = desks.look()
    if view is None:
        return fail("APP_NO_SESSION", "Applications open from the graphical session.")
    said, desktop = split_move(args.words)
    if not said:
        return fail("BAD_ARGS", "Say the application and the desktop: osyr app move <app> <desktop>")
    tgt, why = desks.target(view, desktop)
    if tgt is None:
        return no_desktop(desktop, why, view)
    got = who(view, said)
    if isinstance(got, Result):
        return got
    info, nodes = got
    if info["kind"] == "browser" and tgt.label != BROWSER_DESKTOP and tgt.desktop_in(view) != BROWSER_DESKTOP:
        return browser_fixed(view, nodes, tgt)
    was = {n["id"]: n.get("ws") for n in nodes}
    ok, after, missing = desks.move([n["id"] for n in nodes], tgt, show=info["kind"] == "chat")
    r = moved_result(info["id"], info["name"], tgt, nodes, ok, after, missing, was=was, said=info.get("said"))
    r.trace = f"app={info['id'] if info['kind'] == 'app' else info['kind']} " + (r.trace or "")
    if r.ok and info["kind"] == "chat":
        r.hint = "The chat's window moved, and the screen went with it."
    return r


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
    # the browser, its windows gone, goes on writing what it brings back next time: waited for, never cut short
    end = time.monotonic() + ENDING_WAIT
    while cons and left and app["id"] == OTHER_BROWSER_ID and not windows(app) and time.monotonic() < end:
        time.sleep(0.5)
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
    r.add_argument("--desktop", metavar="DESKTOP", help="open it on this desktop (1-5, or laptop/monitor: the one shown "
                                                        "there) and show it")
    r.set_defaults(func=run)
    m = a.add_parser("move", help="move an application's windows to a desktop (front: the window in front)",
                     usage="osyr app move APP DESKTOP")
    m.add_argument("words", nargs="+", metavar="APP_DESKTOP", help="APP: its id or name (app list), browser, chat, or "
                   "front; DESKTOP: 1-5, a desktop's name, or laptop/monitor (the desktop shown there)")
    m.set_defaults(func=move)
    w = a.add_parser("where", help="which desktop and screen an application is on; alone, every desktop")
    w.add_argument("app", nargs="*", metavar="APP", help="its id or name (app list), browser, chat, or front")
    w.set_defaults(func=where)
    s = a.add_parser("stop", help="close an application")
    s.add_argument("app")
    s.add_argument("--force", action="store_true", help="close it even if it does not answer")
    s.set_defaults(func=stop)
    from . import drive  # (drive uses this module: imported here to avoid a loop)
    drive.register(a)
