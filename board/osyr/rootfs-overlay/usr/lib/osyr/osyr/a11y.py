"""osyr a11y — accessibility: the screen read aloud, zoom, high contrast and the font size
(docs/ACCESSIBILITY-PLAN.md).

What is read aloud goes from the screen to the voice and never to the model: the command answers with
counts (how many characters, from where), never the text, and its trace (tools.log) holds the same counts.

- read: the focused window (asked by the chat, the window beside the chat). A terminal or a Falken view
  (foot) hands its visible text to /usr/lib/osyr/osyr-a11y-take on a key no keyboard has (KEY, bound in
  /etc/xdg/foot/foot.ini to pipe-visible), the Falken browser gives its page's text, anything else is
  written out by the local vision model in the background. --selection: the primary selection.
- zoom: every screen's own scale (its base in this session, a11y-base.json) times the factor.
- contrast, font: ~/.config/sway/config.d/40-osyr-a11y.conf (fixed text and numbers only) and a sway
  reload; the terminals by foot's -o options (foot_command) and, for contrast, SIGUSR2/SIGUSR1 to the
  open ones; notifications by mako's mode a11y-contrast.
The settings live in ~/.config/osyr/a11y.json; 'apply' (sway's exec_always) puts them back at every
start and reload of the session.
"""
import json
import os
import re
import signal
import subprocess
import time

from . import display, voice
from .result import Result, fail

DEFAULTS = {"zoom": 1.0, "contrast": False, "font": 11}
ZOOMS = (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)
ZOOM_MIN, ZOOM_MAX = 1.0, 3.0
FONT_MIN, FONT_MAX, FONT_STEP = 8, 32, 2
BAR_FONT = 9                    # the bar's and titles' size in the theme, for the default terminal font
FOOT_INI = "/etc/xdg/foot/foot.ini"
FOOT_FONT = "DejaVu Sans Mono"  # only if the look cannot be read (theme.foot_font gives the look's)
KEY = "XF86Launch9"             # foot.ini: pipe-visible=[/usr/lib/osyr/osyr-a11y-take] XF86Launch9
READ_MAX = 8000                 # characters said at most (about seven minutes)
TAKE_MAX = 65536
TAKE_WAIT = 2.5                 # seconds foot has to hand the text over
MAKO_MODE = "a11y-contrast"
GEOMETRY = re.compile(r"-?\d{1,5},-?\d{1,5} \d{1,5}x\d{1,5}")
OCR_QUESTION = ("Write out all the text in this image, in reading order, as plain text. Only the text: "
                "no description, no comments.")


def config_dir():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")


def conf_path():
    return os.path.join(config_dir(), "osyr", "a11y.json")


def sway_conf_path():
    return os.path.join(config_dir(), "sway", "config.d", "40-osyr-a11y.conf")


def run_dir():
    return os.path.join(voice.runtime_dir(), "osyr")


def take_path(nonce):
    """Where foot's text lands for one reading: osyr-a11y-take names it after the nonce in want_path(), so a
    late file of an earlier reading is never taken for this window's."""
    return os.path.join(run_dir(), f"a11y-take.{nonce}")


def want_path():
    return os.path.join(run_dir(), "a11y-want")


def clear_takes():
    """Removes the nonce and every text file left behind (a foot that answered late)."""
    try:
        names = os.listdir(run_dir())
    except OSError:
        return
    for n in names:
        if n == "a11y-want" or n.startswith("a11y-take."):
            try:
                os.unlink(os.path.join(run_dir(), n))
            except OSError:
                pass


def base_path():
    return os.path.join(run_dir(), "a11y-base.json")


# --- The settings ------------------------------------------------------------------------------

def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def load():
    """The settings, each checked: a value of the wrong kind or out of range is the default."""
    st = dict(DEFAULTS)
    try:
        with open(conf_path()) as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    if number(raw.get("zoom")) and ZOOM_MIN <= raw["zoom"] <= ZOOM_MAX:
        st["zoom"] = round(float(raw["zoom"]), 2)
    if isinstance(raw.get("contrast"), bool):
        st["contrast"] = raw["contrast"]
    if isinstance(raw.get("font"), int) and not isinstance(raw.get("font"), bool) and FONT_MIN <= raw["font"] <= FONT_MAX:
        st["font"] = raw["font"]
    return st


def save(st):
    path = conf_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump({k: st[k] for k in DEFAULTS}, f, indent=1)
        f.write("\n")
    os.replace(path + ".tmp", path)


def in_session():
    """Is there a sway to apply things to? (SWAYSOCK set or found, and it answers)"""
    env = display.env()
    if not env.get("SWAYSOCK"):
        return False
    ok, _ = display.swaymsg("-t", "get_version")
    return ok


def session_env():
    """os.environ with sway's socket and the Wayland display (from a key, a tty or ssh)."""
    env = display.env()
    for k in ("SWAYSOCK", "XDG_RUNTIME_DIR"):
        if env.get(k):
            os.environ.setdefault(k, env[k])
    os.environ.setdefault("WAYLAND_DISPLAY", "wayland-1")


# --- Zoom: sway's output scale ------------------------------------------------------------------

def load_bases():
    try:
        with open(base_path()) as f:
            b = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: float(v) for k, v in b.items() if isinstance(k, str) and number(v) and 0.25 <= v <= 4} \
        if isinstance(b, dict) else {}


def save_bases(bases):
    os.makedirs(run_dir(), mode=0o700, exist_ok=True)
    with open(base_path() + ".tmp", "w") as f:
        json.dump(bases, f)
    os.replace(base_path() + ".tmp", base_path())


def apply_zoom(z, only=None):
    """Every screen (or only that one) at its base scale times z. The base is the scale sway gave it in
    this session before any zoom (recorded the first time). True when the screens show it, False without sway,
    "NOT_CHANGED" when sway said yes and a screen did not change, "BUSY" when another change of the screens was
    running (osyr/outputset.py: each scale is looked at again and retried once)."""
    outs = display.outputs()
    if outs is None:
        return False
    bases = load_bases()
    commands = []
    for o in outs:
        name = o["name"]
        if not o["enabled"] or not display.OUTPUT.fullmatch(name) or (only and name != only):
            continue
        base = bases.get(name)
        if base is None:
            base = float(o.get("scale") or 1.0)
            bases[name] = base
        target = round(min(4.0, max(0.5, base * z)), 3)
        if abs(float(o.get("scale") or 0) - target) > 0.001:
            commands.append(["output", name, "scale", f"{target:g}"])
    try:
        save_bases(bases)
    except OSError:
        pass
    if not commands:
        return True
    from . import outputset
    got = outputset.change(commands, prefix="ZOOM_", who="zoom")
    if got.word == "BUSY":
        return "BUSY"
    return "NOT_CHANGED" if got.word == "FAILED" or got.refused else True


def base_changed(name, scale):
    """'osyr ui display scale' set a screen's own scale: it is the base from now on, the zoom on top."""
    try:
        bases = load_bases()
        bases[name] = float(scale)
        save_bases(bases)
    except (OSError, ValueError):
        return
    z = load()["zoom"]
    if z != 1.0:
        apply_zoom(z, only=name)


def next_zoom(cur, how):
    if how == "in":
        return next((z for z in ZOOMS if z > cur + 0.001), ZOOMS[-1])
    if how == "out":
        return next((z for z in reversed(ZOOMS) if z < cur - 0.001), ZOOMS[0])
    if how in ("reset", "off", "normal"):
        return 1.0
    v = how.rstrip("%")
    z = float(v) / (100 if how.endswith("%") or float(v) > ZOOM_MAX else 1)
    if not ZOOM_MIN <= z <= ZOOM_MAX:
        raise ValueError(how)
    return round(z, 2)


# --- Contrast and font: sway's file, foot, mako --------------------------------------------------

CONTRAST_SWAY = """\
client.focused          #ffff00 #000000 #ffffff #ffff00 #ffff00
client.focused_inactive #ffffff #000000 #ffffff #ffffff #ffffff
client.unfocused        #ffffff #000000 #ffffff #ffffff #ffffff
client.urgent           #ff0000 #000000 #ffffff #ff0000 #ff0000
client.placeholder      #ffffff #000000 #ffffff #ffffff #ffffff
client.background       #000000
default_border pixel 3
default_floating_border pixel 3
bar osyr {
    colors {
        background #000000
        statusline #ffffff
        separator  #ffffff
        focused_workspace  #ffff00 #ffff00 #000000
        active_workspace   #ffffff #000000 #ffffff
        inactive_workspace #000000 #000000 #ffffff
        urgent_workspace   #ff0000 #ff0000 #ffffff
        binding_mode       #ffff00 #ffff00 #000000
    }
}
"""


def bar_font(font, base=None):
    """The bar's and titles' size for a terminal font size: the look's own size (theme.BAR_SIZE) scaled alike."""
    from . import theme
    size = theme.BAR_SIZE.get(base or theme.load()["theme"], BAR_FONT)
    return max(size, round(size * font / DEFAULTS["font"]))


def sway_text(st):
    """The file sway reads after its theme: only this fixed text and whole numbers. '' when nothing differs."""
    parts = []
    if st["contrast"]:
        parts.append(CONTRAST_SWAY)
    if st["font"] != DEFAULTS["font"]:
        from . import theme
        base = theme.load()["theme"]
        size, family = bar_font(int(st["font"]), base), theme.ui_font(base)
        parts.append(f"font pango:{family} {size}\nbar osyr font pango:{family} {size}\n"
                     f"bar osyr height {theme.bar_height(base, size)}\n")
    if not parts:
        return ""
    return "# OSYR — accessibility (written by 'osyr a11y'; changed by it, not by hand)\n" + "".join(parts)


def write_sway(st):
    """Writes (or removes) sway's file. True when it changed."""
    path, text = sway_conf_path(), sway_text(st)
    try:
        old = open(path).read()
    except OSError:
        old = ""
    if old == text:
        return False
    if not text:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        return True
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f:
        f.write(text)
    os.replace(path + ".tmp", path)
    return True


def foot_overrides(st=None):
    """foot's -o options: the look's palette and padding (osyr ui theme), then high contrast and the font size."""
    st = st or load()
    try:
        from . import theme
        out = theme.foot_overrides()
    except Exception:  # noqa: BLE001 (the look never costs the person their terminal)
        out = []
    if st["contrast"]:
        out += ["-o", "initial-color-theme=light"]
    if st["font"] != DEFAULTS["font"]:
        try:
            from . import theme
            spec = theme.foot_font(theme.load()["theme"], int(st["font"]))
        except Exception:  # noqa: BLE001
            spec = f"{FOOT_FONT}:size={int(st['font'])}"
        out += ["-o", f"font={spec}"]
    return out


_CHECKED = {}


def terminal(*args):
    """A window of OSYR's own (the QR code, a question, the vault, a translation): foot with the system's settings,
    the look and the accessibility options, as osyr-term opens them, then args."""
    try:
        return [*foot_command(), *args]
    except Exception:  # noqa: BLE001 (the window opens whatever happens)
        return ["foot", "-c", FOOT_INI, *args]


def foot_command(st=None):
    """foot with the system's settings and the person's accessibility options, those only when foot itself
    accepts them (foot --check-config): a refused option must never leave the person without a terminal."""
    ov = foot_overrides(st)
    if ov:
        key = tuple(ov)
        if key not in _CHECKED:
            try:
                _CHECKED[key] = subprocess.run(["foot", "-C", "-c", FOOT_INI, *ov], capture_output=True,
                                               timeout=5).returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                _CHECKED[key] = False
            if not _CHECKED[key]:
                from . import trace
                trace.record("a11y term", "fail", "FOOT_REFUSED", None, "foot refused the accessibility options")
        if not _CHECKED[key]:
            ov = []
    return ["foot", "-c", FOOT_INI, *ov]


PROC = "/proc"
SIGUSR2_BIT = 1 << (signal.SIGUSR2 - 1)


def foot_pids():
    """The person's foot processes that already handle SIGUSR2 (its bit in SigCgt of /proc/<pid>/status). A
    foot that is still starting has no handler yet, and SIGUSR2's default is to end it; its age says nothing,
    since osyr-term execs foot and the process keeps the start time of the Python before it."""
    out = []
    me = os.getuid()
    try:
        names = os.listdir(PROC)
    except OSError:
        return out
    for d in names:
        if not d.isdecimal():
            continue
        try:
            with open(os.path.join(PROC, d, "status")) as f:
                fields = dict(line.rstrip("\n").split(":\t", 1) for line in f if ":\t" in line)
            if fields.get("Name", "").strip() != "foot" or int(fields.get("Uid", "-1").split()[0]) != me:
                continue
            if int(fields.get("SigCgt", "0").strip(), 16) & SIGUSR2_BIT:
                out.append(int(d))
        except (OSError, ValueError, IndexError):
            continue
    return out


def foot_theme(contrast):
    """Every open terminal to the high-contrast palette ([colors-light], SIGUSR2) or back (SIGUSR1)."""
    n = 0
    for pid in foot_pids():
        try:
            os.kill(pid, signal.SIGUSR2 if contrast else signal.SIGUSR1)
            n += 1
        except OSError:
            pass
    return n


def mako_mode(contrast):
    try:
        subprocess.run(["makoctl", "mode", "-a" if contrast else "-r", MAKO_MODE], capture_output=True, timeout=5,
                       stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass


def apply_look(st, reload_sway, borders):
    """Contrast and font in the running session. True with sway."""
    if not in_session():
        return False
    if reload_sway:
        display.swaymsg("reload")
    if borders:   # (the look's own width when high contrast goes off: osyr ui theme)
        from . import theme
        display.swaymsg("[all]", "border", "pixel", theme.border_width(theme.load()["theme"], st["contrast"]))
    return True


# --- Which window ----------------------------------------------------------------------------------

def is_window(n):
    return (n.get("type") in ("con", "floating_con") and not n.get("nodes") and not n.get("floating_nodes")
            and bool(n.get("pid") or n.get("app_id") or n.get("window_properties")))


def focus_order(n):
    """The windows under a node, the one focused last first (sway's 'focus' lists)."""
    kids = {c["id"]: c for c in n.get("nodes", []) + n.get("floating_nodes", []) if isinstance(c, dict) and "id" in c}
    order = [i for i in n.get("focus", []) if i in kids] + [i for i in kids if i not in n.get("focus", [])]
    for i in order:
        c = kids[i]
        if is_window(c):
            yield c
        else:
            yield from focus_order(c)


def walk(n):
    yield n
    for c in n.get("nodes", []) + n.get("floating_nodes", []):
        yield from walk(c)


def visible_workspaces(tree):
    """The workspace shown on each screen, the focused screen's first."""
    out = []
    for o in tree.get("nodes", []):
        if o.get("type") != "output" or o.get("name") == "__i3":
            continue
        wss = {w["id"]: w for w in o.get("nodes", []) if w.get("type") == "workspace"}
        shown = next((wss[i] for i in o.get("focus", []) if i in wss), None)
        if shown:
            out.append(shown)
    focused_ws = next((w for w in out if any(x.get("focused") for x in walk(w))), None)
    return ([focused_ws] if focused_ws else []) + [w for w in out if w is not focused_ws]


def ancestors(pid):
    """The process and its parents."""
    out = set()
    while pid and pid > 1 and pid not in out:
        out.add(pid)
        try:
            stat = open(f"/proc/{pid}/stat").read()
            pid = int(stat[stat.rindex(")") + 2:].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return out


def chat_pids():
    pid = voice.alive(voice.paths()["chat"], "osyr-chat")
    return ancestors(pid) if pid else set()


def choose(tree, from_chat, chat=None):
    """(window to read, the focused window). From the chat: the chat's own window is passed over for the
    other window focused last on a visible workspace; the chat only when it is alone."""
    focused = next((n for n in walk(tree) if n.get("focused") and is_window(n)), None)
    if not from_chat:
        return focused, focused
    chat = chat_pids() if chat is None else chat
    if focused is None or focused.get("pid") not in chat:
        if focused is not None:
            return focused, focused
    for ws in visible_workspaces(tree):
        for w in focus_order(ws):
            if w.get("pid") not in chat:
                return w, focused
    return focused, focused


def kind(win):
    """terminal (foot: the chat, a terminal, a Falken view), browser (the Falken browser) or picture."""
    app_id = win.get("app_id") or ""
    try:
        comm = open(f"/proc/{int(win.get('pid') or 0)}/comm").read().strip()
    except (OSError, ValueError):
        comm = ""
    if comm == "foot" or app_id in ("foot", "falken-view"):
        return "terminal"
    if app_id.startswith("falken-browser."):
        return "browser"
    return "picture"


# --- Taking the text ------------------------------------------------------------------------------

BOX = re.compile(r"[─-▟■-◿⠀-⣿]")
SYMBOLS = re.compile(r"[^\w\s]{3,}")
ESCAPE = re.compile(r"\x1b(\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)?|.)")


def clean(text):
    """What is worth saying: box drawing and runs of symbols out, lines with no letter or digit out."""
    lines = []
    for line in str(text).splitlines():
        line = SYMBOLS.sub(" ", BOX.sub(" ", ESCAPE.sub("", line)))
        line = " ".join("".join(c if c.isprintable() else " " for c in line).split())
        if re.search(r"[^\W_]", line):
            lines.append(line)
    return "\n".join(lines)[:READ_MAX]


class Failed(Exception):
    def __init__(self, code, hint, text):
        super().__init__(code)
        self.code, self.hint, self.text = code, hint, text


def take_terminal(win, focused):
    """foot's visible text, by its pipe-visible key."""
    import secrets
    from . import drive
    clear_takes()
    nonce = secrets.token_hex(8)
    os.makedirs(run_dir(), mode=0o700, exist_ok=True)
    with open(want_path() + ".tmp", "w") as f:
        f.write(nonce)
    os.replace(want_path() + ".tmp", want_path())
    path = take_path(nonce)
    moved = focused is not None and win["id"] != focused.get("id")
    try:
        if moved and not drive.focus(win["id"]):
            raise Failed("A11Y_NO_FOCUS", "The window did not take the focus; try again.",
                         "The window could not be read.")
        try:
            err = drive.wtype(["-k", KEY])
        finally:
            if moved:  # (the focus goes back as soon as the key is pressed: foot already has it)
                drive.apps.sway(f"[con_id={focused['id']}]", "focus")
        end = time.monotonic() + TAKE_WAIT
        while err is None and not os.path.exists(path) and time.monotonic() < end:
            time.sleep(0.05)
        if err:
            raise Failed("A11Y_NO_KEYBOARD", "The virtual keyboard (wtype) failed.", "The window could not be read.")
        try:
            with open(path, "rb") as f:
                data = f.read(TAKE_MAX)
        except OSError:
            raise Failed("A11Y_NO_TEXT", "The terminal did not hand its text over (foot's pipe-visible key).",
                         "The window could not be read.") from None
    finally:
        clear_takes()
    return data.decode("utf-8", "replace")


def take_browser():
    from . import falkencli
    r = falkencli.run("browser", ["read", "--more"], True)
    if not r.ok or not isinstance(r.data, dict):
        raise Failed("A11Y_NO_TEXT", "The browser did not give the page's text.", "The page could not be read.")
    return "\n".join(x for x in (str(r.data.get("title") or ""), str(r.data.get("text") or "")) if x)


def take_selection():
    try:
        p = subprocess.run(["wl-paste", "--primary", "--no-newline"], capture_output=True, timeout=3,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        p = None
    text = p.stdout[:TAKE_MAX].decode("utf-8", "replace") if p is not None and p.returncode == 0 else ""
    if not text.strip():
        raise Failed("A11Y_NO_SELECTION", "Nothing is selected: select some text first.", "Nothing is selected.")
    return text


def geometry(win):
    r = win.get("rect") or {}
    g = f'{r.get("x")},{r.get("y")} {r.get("width")}x{r.get("height")}'
    return g if GEOMETRY.fullmatch(g) else None


def vision_ready():
    from . import ai as aiconf, look
    return look.can_look(aiconf.provider("local"))


def not_hidden():
    """Refuses (Failed A11Y_HIDDEN) while the screen is not to be pictured: the vault's window, a password shown, a
    page of a site the vault filled (passwords/onscreen.py, the rule of every picture of the screen). This picture
    stays on the computer and its text is said aloud, not given to the assistant, but the rule has no exception: a
    page can draw the password it was given, and the reading would say it (review of 30 Dec 2026: this path had no
    guard, and since OSYR Browser is the only browser every web page comes through it)."""
    from . import look
    try:
        look.guard()
    except look.PasswordOnScreen as e:
        raise Failed("A11Y_HIDDEN", f"The window was not read: {e}. Tell the user; do not look at the screen another "
                     "way.", f"The window is not read now: {e}.") from None


def take_picture(g):
    """The text of a part of the screen, written out by the local vision model (never a remote one)."""
    from . import ai as aiconf, look
    not_hidden()
    p = subprocess.run(["grim", "-g", g, "-"], capture_output=True, timeout=20, env=look.wayland_env())
    if p.returncode != 0 or not p.stdout:
        raise Failed("A11Y_NO_SCREEN", "The window could not be captured.", "The window could not be read.")
    try:
        return look.describe(OCR_QUESTION, p.stdout, provider=aiconf.provider("local"))
    except Exception as e:  # noqa: BLE001 (the model's own failure, said in short)
        raise Failed("A11Y_NO_VISION", f"The local vision model failed ({type(e).__name__}).",
                     "The window could not be read.") from None


# --- Saying it ---------------------------------------------------------------------------------------

SPOKEN = {  # what a key press says when it fails (nobody sees a terminal)
    "es": {"A11Y_NO_SELECTION": "No hay texto seleccionado.", "A11Y_NO_SESSION": "No hay escritorio.",
           "A11Y_EMPTY": "No hay texto que leer.",
           "A11Y_HIDDEN": "No leo la ventana: puede haber una contraseña en pantalla.", "default": "No he podido leer la ventana."},
    "en": {"A11Y_NO_SELECTION": "Nothing is selected.", "A11Y_NO_SESSION": "There is no desktop.",
           "A11Y_EMPTY": "There is no text to read.",
           "A11Y_HIDDEN": "The window is not read: a password may be on the screen.", "default": "The window could not be read."},
    "fr": {"A11Y_NO_SELECTION": "Aucun texte n'est sélectionné.", "A11Y_NO_SESSION": "Il n'y a pas de bureau.",
           "A11Y_EMPTY": "Il n'y a pas de texte à lire.",
           "A11Y_HIDDEN": "Je ne lis pas la fenêtre : un mot de passe est peut-être à l'écran.", "default": "Je n'ai pas pu lire la fenêtre."},
    "ca": {"A11Y_NO_SELECTION": "No hi ha text seleccionat.", "A11Y_NO_SESSION": "No hi ha escriptori.",
           "A11Y_EMPTY": "No hi ha text per llegir.",
           "A11Y_HIDDEN": "No llegeixo la finestra: hi pot haver una contrasenya en pantalla.", "default": "No he pogut llegir la finestra."},
    "de": {"A11Y_NO_SELECTION": "Es ist nichts markiert.", "A11Y_NO_SESSION": "Es gibt keinen Desktop.",
           "A11Y_EMPTY": "Es gibt keinen Text zum Vorlesen.",
           "A11Y_HIDDEN": "Das Fenster wird nicht vorgelesen: Auf dem Bildschirm kann ein Passwort stehen.", "default": "Das Fenster konnte nicht gelesen werden."},
    "it": {"A11Y_NO_SELECTION": "Non c'è testo selezionato.", "A11Y_NO_SESSION": "Non c'è un desktop.",
           "A11Y_EMPTY": "Non c'è testo da leggere.",
           "A11Y_HIDDEN": "Non leggo la finestra: sullo schermo può esserci una password.", "default": "Non sono riuscito a leggere la finestra."},
    "pt": {"A11Y_NO_SELECTION": "Não há texto selecionado.", "A11Y_NO_SESSION": "Não há ambiente de trabalho.",
           "A11Y_EMPTY": "Não há texto para ler.",
           "A11Y_HIDDEN": "Não leio a janela: pode haver uma palavra-passe no ecrã.", "default": "Não consegui ler a janela."},
}


def told(code):
    lang = voice.usual_language()
    words = SPOKEN.get(lang, SPOKEN["en"])
    return words.get(code, words["default"]), lang


def say(text, source):
    """Reads the cleaned text aloud as a screen reading. The Result: counts only, never the text."""
    said = clean(text)
    if not said:
        raise Failed("A11Y_EMPTY", "There is no text to read in it.", "There is no text to read.")
    code = voice.speak(said, voice.usual_language(), limit=READ_MAX, reader=True)
    if code:
        raise Failed("A11Y_NO_VOICE", "The voice could not start (osyr audio voice status).", "The voice could not start.")
    voice.mark_reading()
    lines = said.count("\n") + 1
    r = Result(True, "OK", {"source": source, "chars": len(said), "lines": lines, "reading": True},
               hint="It is being read aloud now and its text is not given to you: answer in a few words.",
               text=f"Reading {len(said)} characters aloud (Super+Escape stops).")
    r.trace = f"source={source} chars={len(said)} lines={lines}"
    return r


def read(args):
    from_key = getattr(args, "from_key", False)
    from . import lockscreen
    if lockscreen.is_locked():
        # The locked screen: only that it is locked and how to unlock, in fixed words; never a window, the
        # selection or a picture of what is behind the lock (Super+R works on the lock screen for this)
        words, lang = lockscreen.spoken()
        code = voice.speak(words, lang)
        r = Result(not code, "OK" if not code else "A11Y_NO_VOICE", {"source": "lock", "reading": not code},
                   text=words)
        r.trace = "source=lock"
        return r
    try:
        if getattr(args, "ocr", None):
            if not GEOMETRY.fullmatch(args.ocr):
                return fail("USAGE", "A window's place: X,Y WxH")
            return say(take_picture(args.ocr), "vision")
        session_env()
        if args.selection:
            return say(take_selection(), "selection")
        if not in_session():
            raise Failed("A11Y_NO_SESSION", "Run it inside the graphical session.", "The desktop is not running.")
        ok, out = display.swaymsg("-t", "get_tree")
        try:
            tree = json.loads(out) if ok else None
        except ValueError:
            tree = None
        win, focused = choose(tree, bool(os.environ.get("OSYR_CHAT_SESSION"))) if tree else (None, None)
        if win is None:
            raise Failed("A11Y_NO_WINDOW", "There is no window to read.", "There is no window.")
        how = kind(win)
        if how == "terminal":
            return say(take_terminal(win, focused), "terminal")
        if how == "browser":
            return say(take_browser(), "browser")
        g = geometry(win)
        not_hidden()   # (said now, to who asked: the reading itself runs later, in the background)
        if not g or not vision_ready():
            raise Failed("A11Y_NO_TEXT", "This window gives no text and the local vision model cannot read it. "
                         "Select its text (Super+Shift+R reads the selection).", "This window cannot be read.")
        from . import notify
        # (in the background: the vision model takes tens of seconds on a laptop; its own run of osyr is traced)
        subprocess.Popen(["osyr", "a11y", "read", "--ocr", g] + (["--from-key"] if from_key else []), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        notify.send("Reading", "The vision model is reading the window: it takes a while.", "low", timeout_ms=6000)
        r = Result(True, "OK", {"source": "vision", "reading": "soon"},
                   hint="The local vision model reads the window in the background and it will be said aloud; "
                        "its text is not given to you: answer in a few words.",
                   text="The vision model is reading the window; it will be said aloud.")
        r.trace = "source=vision started"
        return r
    except Failed as e:
        if from_key:
            words, lang = told(e.code)
            from . import notify
            notify.send("Reading", e.text, timeout_ms=5000)
            voice.speak(words, lang)
        r = fail(e.code, e.hint, text=e.text)
        r.trace = f"source={'selection' if getattr(args, 'selection', False) else 'window'}"
        return r


def stop(args):
    was = voice.reading()
    voice.stop_speaking()
    r = Result(True, "OK", {"was_reading": was}, text="Stopped." if was else "Nothing was being read.")
    r.trace = f"was_reading={str(was).lower()}"
    return r


# --- The commands -----------------------------------------------------------------------------------

def described(st):
    return (f"Zoom {round(st['zoom'] * 100)}%, high contrast {'on' if st['contrast'] else 'off'}, "
            f"terminal font {st['font']}.")


def status(args):
    st = load()
    return Result(True, "OK", dict(st, reading=voice.reading()), text=described(st))


def zoom(args):
    st = load()
    if args.value is None:
        return Result(True, "OK", {"zoom": st["zoom"]}, text=f"Zoom {round(st['zoom'] * 100)}%.")
    try:
        z = next_zoom(st["zoom"], args.value.strip().lower())
    except ValueError:
        return fail("A11Y_BAD_ZOOM", "Use: osyr a11y zoom in|out|reset|<1-3>, e.g. 1.5", {"value": args.value})
    st["zoom"] = z
    save(st)
    applied = apply_zoom(z) if in_session() else False
    if applied in ("NOT_CHANGED", "BUSY"):
        busy = applied == "BUSY"
        r = fail("SCREENS_BUSY" if busy else "SCREEN_NOT_CHANGED",
                 "Try again in a moment." if busy else "Ask for the zoom again; if the screens still do not change, "
                 "restart the computer.", {"zoom": z, "applied": False},
                 text=f"Zoom {round(z * 100)}% is saved, but the screens did not change"
                      + (": another change of the screens was running." if busy else
                         ": the graphics driver did not carry it out, even after a second try. It comes with the next login."))
        r.trace = f"zoom={z:g} applied=false"
        return r
    r = Result(True, "OK", {"zoom": z, "applied": applied},
               text=f"Zoom {round(z * 100)}%." + ("" if applied else " (from the next login)"))
    r.trace = f"zoom={z:g} applied={str(applied).lower()}"
    return r


def contrast(args):
    st = load()
    v = (args.value or "").strip().lower()
    if not v:
        return Result(True, "OK", {"contrast": st["contrast"]},
                      text=f"High contrast is {'on' if st['contrast'] else 'off'}.")
    if v not in ("on", "off", "toggle"):
        return fail("A11Y_BAD_VALUE", "Use: osyr a11y contrast on|off|toggle", {"value": args.value})
    st["contrast"] = (not st["contrast"]) if v == "toggle" else v == "on"
    save(st)
    write_sway(st)
    applied = apply_look(st, True, True)
    if applied:
        n = foot_theme(st["contrast"])
        mako_mode(st["contrast"])
        if n and not st["contrast"]:
            # back to the palette each terminal started with: the look chosen since (osyr ui theme) on top of it
            from . import theme
            time.sleep(0.3)
            look = theme.load()
            theme.recolour_terminals(look["theme"], look["accent"])
    r = Result(True, "OK", {"contrast": st["contrast"], "applied": applied},
               text=f"High contrast {'on' if st['contrast'] else 'off'}." + ("" if applied else " (from the next login)"))
    r.trace = f"contrast={'on' if st['contrast'] else 'off'} applied={str(applied).lower()}"
    from . import login
    login.sync_later("contrast")
    return r


def font(args):
    st = load()
    v = (args.value or "").strip().lower()
    if not v:
        return Result(True, "OK", {"font": st["font"]}, text=f"Terminal font size {st['font']}.")
    if v in ("bigger", "up", "+"):
        size = min(FONT_MAX, st["font"] + FONT_STEP)
    elif v in ("smaller", "down", "-"):
        size = max(FONT_MIN, st["font"] - FONT_STEP)
    elif v in ("reset", "normal"):
        size = DEFAULTS["font"]
    elif v.isdecimal() and FONT_MIN <= int(v) <= FONT_MAX:
        size = int(v)
    else:
        return fail("A11Y_BAD_FONT", f"Use: osyr a11y font bigger|smaller|reset|<{FONT_MIN}-{FONT_MAX}>",
                    {"value": args.value})
    st["font"] = size
    save(st)
    write_sway(st)
    applied = apply_look(st, True, False)
    r = Result(True, "OK", {"font": size, "applied": applied},
               text=f"Font size {size}: the terminals that open from now on, and the bar"
                    + ("." if applied else " (from the next login).") + " For everything at once: osyr a11y zoom in.")
    r.trace = f"font={size} applied={str(applied).lower()}"
    return r


def apply(args):
    """At every start and reload of sway (exec_always): the settings back in place. Never reloads sway
    unless its file was out of date (then once: the reload runs this again, and finds it in date)."""
    from . import theme
    st, look = load(), theme.load()
    changed = theme.write_sway(look)    # (the look's file too: osyr ui theme; one reload for both)
    if write_sway(st) | changed and in_session():
        display.swaymsg("reload")
        return Result(True, "OK", {"reloaded": True}, text="Reloaded.")
    if not in_session():
        return Result(True, "OK", {"applied": False}, text="No graphical session.")
    apply_zoom(st["zoom"])
    if st["contrast"]:  # (terminals start in high contrast through osyr-term: none is signalled here)
        display.swaymsg("[all]", "border", "pixel", "3")
    mako_mode(st["contrast"])
    theme.mako_mode(look["theme"])
    r = Result(True, "OK", {"applied": True}, text=described(st))
    r.trace = (f"zoom={st['zoom']:g} contrast={'on' if st['contrast'] else 'off'} font={st['font']} "
               f"theme={look['theme']} accent={look['accent']}")
    return r


def register(sub):
    p = sub.add_parser("a11y", help="accessibility: read the screen aloud, zoom, high contrast, font size")
    s = p.add_subparsers(dest="action")
    p.set_defaults(func=status)
    s.add_parser("status", help="the accessibility settings").set_defaults(func=status)
    r = s.add_parser("read", help="read aloud the window being looked at (or the selected text)")
    r.add_argument("--selection", action="store_true", help="the text selected in any program")
    r.add_argument("--from-key", action="store_true", help=argparse_suppress())
    r.add_argument("--ocr", metavar="GEOMETRY", help=argparse_suppress())
    r.set_defaults(func=read)
    s.add_parser("stop", help="stop reading aloud").set_defaults(func=stop)
    z = s.add_parser("zoom", help="make everything on the screen bigger or smaller")
    z.add_argument("value", nargs="?", help="in, out, reset or a factor 1-3 (1.5, 150%%)")
    z.set_defaults(func=zoom)
    c = s.add_parser("contrast", help="high contrast: white and yellow on black")
    c.add_argument("value", nargs="?", help="on, off or toggle")
    c.set_defaults(func=contrast)
    f = s.add_parser("font", help="the terminals' and the bar's font size")
    f.add_argument("value", nargs="?", help=f"bigger, smaller, reset or {FONT_MIN}-{FONT_MAX}")
    f.set_defaults(func=font)
    s.add_parser("apply", help="put the settings back in place (the session does it at start)").set_defaults(func=apply)


def argparse_suppress():
    import argparse
    return argparse.SUPPRESS
