"""Where a program's windows are, and moving them to another desktop (22 Dec 2026).

A desktop is one of sway's workspaces (Super+1 ... Super+5); each lives on one screen, said the way `osyr screen list`
says it ("laptop", "monitor", "monitor 2"; sway's own name when it is neither). A desktop is "shown" when it is the one
on view on its screen.

Why (a real failure of 22 Dec 2026, v0.71.0, the fine-tuned 4B, a laptop with a monitor): the person typed "open the
browser on desktop 2"; every program opens on its own desktop by design, the result said nothing about desktops, and
the model said "it is open on desktop 2" (false), and twice more after being corrected. Since then the results of
opening a program carry where its window really is (read from sway's tree, never assumed), and `osyr app move` puts a
program on the desktop the person names.

Sway's answer is never taken for the move itself (on the project's radeon laptop sway has answered "success" for things
that did not happen): after the command, the tree is read again until every window is on the desktop asked for, for
at most VERIFY_WAIT seconds; otherwise the result is APP_MOVE_FAILED with where the windows are now.

What a desktop may be (`target`): a number 1-5 (one that does not exist yet is made, as Super+Shift+N does; the keys
of etc/sway/config stop at 5, so a desktop made here can always be reached by hand), any other
desktop that exists (by its number or name), or a screen's name (laptop, monitor...): the desktop shown on it. Anything
else is APP_NO_DESKTOP. Nothing is remembered: a program moved here stays on that desktop for this session; at the next
start it opens on a desktop of its own again (the remembered screen layout keeps which desktop is on which screen,
never which program is on which desktop).

Only what sway's tree says is read: a window's container id, pid, app id, its workspace and its output; never its title.
"""
import json
import re
import subprocess
import time

from . import display

MAX_NUMBER = 5          # Super+1 ... Super+5 (etc/sway/config binds no more): a desktop by number that does not exist
                        # yet is made only up to here, so that the person can always reach it with the keys
VERIFY_WAIT = 1.5       # seconds the tree is read again until the windows are where they were sent
VERIFY_STEP = 0.1
SCRATCH = "__i3_scratch"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,31}")       # a desktop's name that may go into a sway command
# (what a model may put before the number: "desktop 3", "escritorio 3", "workspace number 3")
SAID = re.compile(r"^(?:the\s+|el\s+)?(?:desktop|workspace|escritorio|bureau|escriptori|arbeitsfl\w*|"
                  r"[aá]rea de trabalho|scrivania)\s*(?:(?:number|n[uú]mero|no\.?|n[º°])\s*)?", re.I)
SLEEP = time.sleep


def sway(*args):
    """(ok, text) of one swaymsg; never raises."""
    try:
        return display.swaymsg(*args)
    except (OSError, subprocess.SubprocessError) as e:
        return False, type(e).__name__


def read(kind):
    ok, out = sway("-t", kind, "-r")
    if not ok:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def is_window(n):
    return isinstance(n, dict) and n.get("type") in ("con", "floating_con") and not n.get("nodes") \
        and isinstance(n.get("id"), int) and bool(n.get("pid") or n.get("app_id") or n.get("window_properties"))


class View:
    """One look at sway: the windows (each with "ws", "ws_num" and "output"), the desktops and the screens' short
    names. Built from one get_tree, one get_workspaces and one get_outputs."""

    def __init__(self, tree, workspaces, outputs):
        self.tree = tree
        self.windows = []
        stack = [(tree, None, None, "", 0)]
        while stack:
            n, ws, num, out, depth = stack.pop()
            if not isinstance(n, dict) or depth > 64:
                continue
            if n.get("type") == "output":
                out = str(n.get("name") or "")
            if n.get("type") == "workspace":
                ws, num = str(n.get("name") or ""), n.get("num")
            if is_window(n):
                self.windows.append(dict(n, ws=ws, ws_num=num if isinstance(num, int) else None, output=out,
                                         floating=n.get("type") == "floating_con"))
            for c in (n.get("nodes") or []) + (n.get("floating_nodes") or []):
                stack.append((c, ws, num, out, depth + 1))
        self.workspaces = {}
        for w in workspaces or []:
            if isinstance(w, dict) and isinstance(w.get("name"), str):
                self.workspaces[w["name"]] = {"num": w.get("num") if isinstance(w.get("num"), int) else None,
                                              "output": str(w.get("output") or ""), "visible": w.get("visible") is True,
                                              "focused": w.get("focused") is True}
        if outputs is None:      # (the outputs of the tree: names only, as a caller that has no get_outputs gives)
            outputs = [{"name": n.get("name")} for n in (tree.get("nodes") or [])
                       if isinstance(n, dict) and n.get("type") == "output" and n.get("name") != "__i3"]
        self.screens = [o for o in outputs or [] if isinstance(o, dict) and isinstance(o.get("name"), str)]
        from . import screencmd
        named = [{"name": o["name"]} for o in self.screens]
        self.names = screencmd.short_names(named) if named else {}

    def screen_of(self, output):
        return self.names.get(output, output) if output else None

    def where(self, n):
        """{"desktop", "screen", "desktop_shown"} of a window of this view; the scratchpad is no desktop."""
        if n.get("ws") in (None, "", SCRATCH):
            return {"desktop": None, "screen": None, "desktop_shown": False, "hidden": True}
        w = self.workspaces.get(n["ws"], {})
        return {"desktop": n["ws"], "screen": self.screen_of(w.get("output") or n.get("output")),
                "desktop_shown": bool(w.get("visible"))}

    def find(self, con):
        return next((w for w in self.windows if w.get("id") == con), None)

    def focused_desktop(self):
        return next((name for name, w in self.workspaces.items() if w["focused"]), None)


def look():
    """A View, or None without sway."""
    tree = read("get_tree")
    if not isinstance(tree, dict):
        return None
    ws = read("get_workspaces")
    outs = read("get_outputs")
    return View(tree, ws if isinstance(ws, list) else [], outs if isinstance(outs, list) else [])


# --- which desktop ---------------------------------------------------------------------------------------------

class Target:
    """A desktop to send windows to: by number (sway's `workspace number N`) or by name."""

    def __init__(self, number=None, name=None, screen=None, new=False):
        self.number, self.name, self.screen, self.new = number, name, screen, new

    @property
    def label(self):
        return str(self.number) if self.number is not None else self.name

    def sway_words(self):
        return ["number", str(self.number)] if self.number is not None else [self.name]

    def holds(self, view, n):
        """Is this window of `view` on this desktop?"""
        if n is None or n.get("ws") in (None, "", SCRATCH):
            return False
        if self.number is not None:
            return n.get("ws_num") == self.number
        return n.get("ws") == self.name

    def desktop_in(self, view):
        """The desktop's name in `view` (it may have been made by the move)."""
        if self.number is None:
            return self.name if self.name in view.workspaces else None
        return next((name for name, w in view.workspaces.items() if w["num"] == self.number), None)


def target(view, said):
    """(Target, None) or (None, why): why is "bad" (not a desktop's number or name), "range" (a number past
    MAX_NUMBER that does not exist), "screen_off" (a screen that is off), with the word."""
    word = " ".join(str(said or "").split())
    word = SAID.sub("", word).strip().rstrip(".")
    if not word:
        return None, "bad"
    if re.fullmatch(r"\d{1,3}", word):
        n = int(word)
        if any(w["num"] == n for w in view.workspaces.values()):
            return Target(number=n), None
        if 1 <= n <= MAX_NUMBER:
            return Target(number=n, new=True), None
        return None, "range"
    if word in view.workspaces and NAME.fullmatch(word) and not word.startswith("__"):
        w = view.workspaces[word]
        return (Target(number=w["num"]) if w["num"] is not None and str(w["num"]) == word else Target(name=word)), None
    from . import screencmd
    screens = [{"name": o["name"]} for o in view.screens]
    s = screencmd.resolve(word, screens, view.names) if screens else None
    if s is not None:
        o = next(o for o in view.screens if o["name"] == s["name"])
        if o.get("active") is False:
            return None, "screen_off"
        shown = next((name for name, w in view.workspaces.items() if w["output"] == s["name"] and w["visible"]), None)
        if shown is None:
            return None, "screen_off"
        if NAME.fullmatch(shown):
            w = view.workspaces[shown]
            return (Target(number=w["num"], screen=view.names.get(s["name"])) if w["num"] is not None
                    and str(w["num"]) == shown else Target(name=shown, screen=view.names.get(s["name"]))), None
        return None, "bad"      # (a desktop on show whose name no sway command here may carry: not "off")
    return None, "bad"


# --- moving ----------------------------------------------------------------------------------------------------

def move(cons, tgt, show=False):
    """Sends these windows (container ids) to the desktop, then reads sway again until they are all there.
    (ok, view after, cons not there). show: the view goes to that desktop too. Sway's "success" is not looked at."""
    for con in cons:
        sway(f"[con_id={int(con)}]", "move", "container", "to", "workspace", *tgt.sway_words())
    if show:
        sway("workspace", *tgt.sway_words())
    end = time.monotonic() + VERIFY_WAIT
    while True:
        after = look()
        missing = [c for c in cons if after is None or not tgt.holds(after, after.find(c))]
        if not missing or time.monotonic() >= end:
            return not missing, after, missing
        SLEEP(VERIFY_STEP)


def show(tgt):
    sway("workspace", *tgt.sway_words())


def focus_order(tree):
    """The windows' container ids in sway's focus order (the one looked at last first): each node's "focus" list, from
    the root down."""
    out = []

    def walk(n, depth=0):
        if not isinstance(n, dict) or depth > 64:
            return
        if is_window(n):
            out.append(n["id"])
            return
        kids = {c.get("id"): c for c in (n.get("nodes") or []) + (n.get("floating_nodes") or []) if isinstance(c, dict)}
        for cid in [c for c in (n.get("focus") or []) if c in kids] + [c for c in kids if c not in (n.get("focus") or [])]:
            walk(kids[cid], depth + 1)
    walk(tree)
    return out


def where_pid(pid, view=None, tree=None, workspaces=None, outputs=None):
    """Where the window of this process is, or {} (no sway, no window, or not known which): of its windows that are
    not in the scratchpad, the focused one, else the one sway's focus order names first (the one looked at last; never
    simply the first in the tree: Firefox has several windows under one process). For the
    results of opening a program: data fields only. tree, workspaces and outputs: sway's answers, when the caller has
    them already (the browser asks sway itself)."""
    if view is None and isinstance(tree, dict) and isinstance(workspaces, list):
        view = View(tree, workspaces, outputs if isinstance(outputs, list) and outputs else None)
    view = view or look()
    if view is None or not pid:
        return {}
    mine = [w for w in view.windows if w.get("pid") == pid and w.get("ws") not in (None, "", SCRATCH)]
    if not mine:
        return {}
    if len({w["ws"] for w in mine}) > 1:
        rank = {c: i for i, c in enumerate(focus_order(view.tree))}
        focused = [w for w in mine if w.get("focused")]
        mine = focused or sorted(mine, key=lambda w: rank.get(w["id"], len(rank)))
    p = view.where(mine[0])
    return {} if p.get("hidden") else p


def where_view(app_name, view=None):
    """Where a Falken application's view window is ("falken-view", known by its process), or {}."""
    view = view or look()
    if view is None:
        return {}
    from . import front
    for w in view.windows:
        if w.get("app_id") == front.VIEW_APP_ID and isinstance(w.get("pid"), int) and front.view_app(w["pid"]) == app_name:
            p = view.where(w)
            return {} if p.get("hidden") else p
    return {}


def say_place(p):
    """"desktop 3, on the laptop (on show)" for a {"desktop", "screen", "desktop_shown"}."""
    if not p or p.get("desktop") is None:
        return "hidden (in sway's scratchpad, on no desktop)"
    screen = p.get("screen") or ""
    if screen == "laptop" or screen.startswith("monitor"):
        on = f", on the {screen}"
    else:
        on = f", on screen {screen}" if screen else ""
    if p.get("desktop_shown"):
        state = "on show"
    elif re.fullmatch(rf"[1-{MAX_NUMBER}]", str(p["desktop"])):
        state = f"not on show: Super+{p['desktop']} shows it"
    else:
        state = "not on show"
    return f"desktop {p['desktop']}{on} ({state})"
