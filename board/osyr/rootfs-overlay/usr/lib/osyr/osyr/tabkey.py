"""Super+Left and Super+Right, run by sway (the person's keys; /usr/lib/osyr/osyr-tabkey).

On a window of OSYR Browser, the one its launcher started (app id and process), they show the tab before or after: the
browser is sent its own Ctrl+PageUp or Ctrl+PageDown (it goes round at the first and the last tab). Anywhere else they
do what they did: falken-tabbar --send (the Falken browser's tabs), and where that cannot, `swaymsg focus`.

The assistant has no use for this program: the shell guard refuses it with falken-tabbar (osyr/shellguard.py)."""
import subprocess
import sys

from . import front, trace

KEYS = {"left": "Prior", "right": "Next"}


def focused(tree):
    """The node of the tree that has the keyboard, or None."""
    stack = [tree]
    while stack:
        node = stack.pop()
        if node.get("focused") is True:
            return node
        stack += front.kids(node)
    return None


def browser_window(node):
    """node is a window of the copy of OSYR Browser that the launcher started for this person."""
    from . import other_browser
    if not node or node.get("app_id") != other_browser.APP_ID:
        return False
    try:
        return node.get("pid") == other_browser.running_pid(front.PROC)
    except (OSError, other_browser.Refused):
        return False


def run(argv):
    """True when the program ran and said it did it."""
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def main(argv):
    if len(argv) != 1 or argv[0] not in KEYS:
        print("usage: osyr-tabkey left|right", file=sys.stderr)
        return 2
    way = argv[0]
    tree = front.sway_tree()
    if tree is not None and browser_window(focused(tree)):
        if run(["wtype", "-M", "ctrl", "-k", KEYS[way], "-m", "ctrl"]):
            return 0
        trace.record("tabkey", "fail", "NOT_TYPED")
        return 0            # (0 all the same: sway's "|| swaymsg focus" must not move it, a tab was asked for)
    if run(["falken-tabbar", "--send", way]):
        return 0
    if run([front.SWAYMSG, "focus", way]):
        return 0
    trace.record("tabkey", "fail", "FOCUS_NOT_MOVED")
    return 1
