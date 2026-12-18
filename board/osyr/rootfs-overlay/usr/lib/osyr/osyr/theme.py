"""osyr ui theme / osyr ui accent — the look of the desktop (docs/LOOK-PLAN.md).

Four looks the person chooses, and an accent colour:
- dark (the default) and light: a thin bar on top, Inter for the bar, titles, notifications and menus, DejaVu Sans
  Mono in the terminals, gaps between windows, the accent on what has the focus;
- contrast: the accessibility's high contrast (osyr a11y contrast on: white and yellow on black, thick borders), over
  the layout of the dark or light look;
- classic: OSYR's look until December 2026, exactly (WarGames green phosphor, bar at the bottom).

Everything here is fixed text from the tables below: no colour, font or name the person types reaches a file. The
settings live in ~/.config/osyr/theme.conf (THEME=, ACCENT=; osyr-idle reads it for the lock screen). What each
program gets:
- sway: ~/.config/sway/config.d/30-osyr-theme.conf (none for the default, whose text is /etc/osyr/theme/sway.conf),
  read before the accessibility's 40-osyr-a11y.conf, so high contrast always wins; then a reload (the bar restarts
  with it) and the gaps and borders of the windows already open;
- foot: -o options for its [colors-dark] palette and padding (osyr-term, through a11y.foot_command), and the open
  terminals recoloured at once by the standard colour sequences (OSC 4/10/11/12) written to their own terminal;
- mako: its modes theme-light / theme-classic (/etc/xdg/mako/config);
- swaylock and the lock picture: osyr-idle and osyr/lockscreen.py read the same file;
- wmenu: /usr/lib/osyr/osyr-menu adds the colours and font.
The high contrast itself stays in osyr/a11y.py ('contrast' here turns it on).
"""
import contextlib
import fcntl
import os
import re
import tempfile

from . import login
from .result import Result, fail

THEMES = ("dark", "light", "contrast", "classic")
BASES = ("dark", "light", "classic")       # what theme.conf may hold; contrast is a11y's switch over one of them
DEFAULT = {"theme": "dark", "accent": "blue"}

UI_FONT = "Inter"                          # the package inter-font (package/inter-font)
MONO_FONT = "DejaVu Sans Mono"             # already in the image (classic everywhere; the terminals' fallback)
TERM_FONT = "JetBrains Mono"               # the terminals in dark, light and high contrast (package/jetbrains-mono-font)
TERM_SIZE = 11                             # foot.ini's size (osyr a11y font changes it)
BAR_SIZE = {"dark": 10, "light": 10, "classic": 9}

# The palettes of docs/LOOK-PLAN.md (the sketch approved on 10 Dec 2026). ground: behind the windows; bar: the bar
# and notifications; panel: a terminal's background; soft/select: a selection; ink: text; dim: secondary text;
# line: separators and the borders of windows without the focus.
PALETTES = {
    "dark": {"ground": "0c0f14", "bar": "151922", "panel": "12161e", "soft": "1b2231", "select": "263352",
             "ink": "e4e8ef", "dim": "9aa3b2", "line": "2c3340", "urgent": "e5534b"},
    # warm ivory (12 Dec 2026): faf9f5 on the surfaces, f0eee6 on the bar and behind the windows, warm greys
    "light": {"ground": "f0eee6", "bar": "f0eee6", "panel": "faf9f5", "soft": "e6e3d8", "select": "e3dcc8",
              "ink": "1f1e1d", "dim": "6b6a64", "line": "d9d6ca", "urgent": "c0392b"},
}
# The lock screen's ring while nobody types: at least 3:1 on the ground (WCAG's non-text contrast), so the
# screen never looks empty (etc/swaylock/config, etc/osyr/theme/swaylock-light.conf)
LOCK_RING = {"dark": "5d6678", "light": "8a877c"}
# The lock's ground: the login screen's (osyr/login.py colours): warm ivory in the light look
LOCK_GROUND = {"dark": PALETTES["dark"]["ground"], "light": PALETTES["light"]["panel"]}

# The 16 colours of the terminals, readable on their panel (tests/theme_cases.py checks every colour 1-6 at 4.5:1)
ANSI = {
    "dark": ["1b2029", "f0605a", "4cbc78", "d9a520", "6b9af2", "c08cf0", "36b5ab", "c9ced8",
             "6b7383", "ff8a80", "74d396", "f0c75e", "93b4ff", "d6b0ff", "5fd4c9", "ffffff"],
    "light": ["1f1e1d", "c0392b", "1f7a4a", "8a6400", "2f5fcf", "8a3fb8", "1a7068", "6b6a64",
              "5a5953", "a32a1f", "17663c", "735300", "2450b0", "72309c", "155e57", "3a3935"],
}

# Accents: (on dark, on light). On dark the bright one with dark text over it; on light the deep one with white text.
ACCENTS = {
    "blue": ("5b8def", "3a68e0"),
    "green": ("3fae6a", "1f7a4a"),
    "teal": ("2aa198", "1f7a6e"),
    "orange": ("e0823d", "a85a1a"),
    "pink": ("e0679f", "b83f7a"),
    "purple": ("9b7bea", "7151c9"),
    "amber": ("d9a520", "8a6400"),
    "phosphor": ("00e060", "00803a"),   # the WarGames green, as an accent
}

# Classic: the files as they were until December 2026 (etc/osyr/theme/sway.conf, foot.ini, mako, swaylock)
CLASSIC_FOOT = {"background": "000000", "foreground": "00ff66", "cursor": "000000 00ff66",
                "selection-foreground": "000000", "selection-background": "00ff66",
                "regular": ["000000", "ff5555", "00ff66", "ccff66", "00b356", "66ffa8", "00e0a0", "a0ffc0"],
                "bright": ["006633", "ff8080", "66ff99", "e0ff99", "33cc77", "99ffc4", "66ffd0", "e0ffe8"]}
CLASSIC_MENU = ["-f", "DejaVu Sans Mono 10", "-N", "000000", "-n", "00ff66", "-S", "00ff66", "-s", "000000"]
FOOT_PAD = {"dark": "12x10", "light": "12x10", "classic": "8x8"}


# --- Colours ----------------------------------------------------------------------------------------

def luminance(hexrgb):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hexrgb[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(a, b):
    """WCAG contrast ratio of two RRGGBB colours (1 to 21)."""
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def accent_hex(base, accent):
    return ACCENTS[accent][0 if base == "dark" else 1]


def on_accent(base, accent):
    """The text over the accent (a focused workspace's number): whichever of white and the dark ground reads better."""
    a = accent_hex(base, accent)
    dark = PALETTES["dark"]["ground"]
    return "ffffff" if contrast("ffffff", a) >= contrast(dark, a) else dark


# --- Settings ----------------------------------------------------------------------------------------

def config_dir():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")


def conf_path():
    return os.path.join(config_dir(), "osyr", "theme.conf")


def sway_conf_path():
    return os.path.join(config_dir(), "sway", "config.d", "30-osyr-theme.conf")


def load():
    """{"theme": dark|light|classic, "accent": name}: read strictly, anything unknown is the default."""
    st = dict(DEFAULT)
    try:
        with open(conf_path(), encoding="utf-8") as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k == "THEME" and v in BASES:
                    st["theme"] = v
                elif k == "ACCENT" and v in ACCENTS:
                    st["accent"] = v
    except (OSError, UnicodeDecodeError):
        pass
    return st


def atomic_write(path, text):
    """The whole file or the old one, never half: a temporary file of its own in the same folder, then renamed."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def changing():
    """One change of the look at a time (a theme and an accent asked at once both stay): a lock on a file of its own."""
    path = conf_path() + ".lock"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def conf_text(st):
    """theme.conf's text for these settings (save; the installer's carry of the USB's look, osyr/carry.py)."""
    return ("# OSYR — the look (written by 'osyr ui theme' and 'osyr ui accent'; changed by them, "
            f"not by hand)\nTHEME={st['theme']}\nACCENT={st['accent']}\n")


def save(st):
    atomic_write(conf_path(), conf_text(st))


def high_contrast():
    from . import a11y
    return bool(a11y.load()["contrast"])


def effective(st=None):
    """The look on screen: {"theme": dark|light|contrast|classic, "base": dark|light|classic, "accent": ...}."""
    st = st or load()
    hc = high_contrast()
    return {"theme": "contrast" if hc else st["theme"], "base": st["theme"], "accent": st["accent"], "contrast": hc}


BAR_HEIGHT = 26     # pixels of the dark and light looks' bar at its font size BAR_SIZE


def bar_height(base, size):
    """The bar's height for a font size (osyr a11y font): it grows with the font; 0 (sway's own, from the font) in
    the classic look."""
    if base == "classic":
        return 0
    return max(BAR_HEIGHT, round(BAR_HEIGHT * size / BAR_SIZE[base]))


def ui_font(base):
    return MONO_FONT if base == "classic" else UI_FONT


def foot_font(base, size=TERM_SIZE):
    """foot's font= for a look: JetBrains Mono with DejaVu Sans Mono after it for what it lacks; classic DejaVu Sans
    Mono alone, as in v0.51. foot.ini holds the dark look's."""
    if base == "classic":
        return f"{MONO_FONT}:size={size}"
    return f"{TERM_FONT}:size={size},{MONO_FONT}:size={size}"


# --- sway --------------------------------------------------------------------------------------------

def sway_text(base, accent, rec=True):
    """The theme's part of sway's configuration: fonts, borders, gaps, window colours, the bar's place and colours.
    /etc/osyr/theme/sway.conf holds sway_text("dark", "blue", rec=False) between its markers (tests/theme_cases.py):
    the recording band's font and height are in its own file (/etc/sway/config.d/60-osyr-screenrec.conf), read after
    the theme; the person's file, read after both, has them (rec=True)."""
    if base == "classic":
        return CLASSIC_SWAY if rec else CLASSIC_SWAY.split("bar osyr-rec {")[0]
    p = PALETTES[base]
    a, on = accent_hex(base, accent), on_accent(base, accent)
    c = {k: "#" + v for k, v in p.items()}
    a, on = "#" + a, "#" + on
    urgent_text = "#ffffff" if contrast("ffffff", p["urgent"]) >= 4.5 else c["ground"]
    return f"""\
font pango:{UI_FONT} SemiBold 10
default_border pixel 2
default_floating_border pixel 2
titlebar_padding 10 5
gaps inner 8
gaps outer 0
smart_gaps on
output * bg {c['ground']} solid_color
#                       border  backgr. text    indicator child_border
client.focused          {a} {a} {on} {a} {a}
client.focused_inactive {c['line']} {c['bar']} {c['ink']} {c['line']} {c['line']}
client.unfocused        {c['line']} {c['panel']} {c['dim']} {c['line']} {c['line']}
client.urgent           {c['urgent']} {c['urgent']} {urgent_text} {c['urgent']} {c['urgent']}
client.placeholder      {c['line']} {c['ground']} {c['dim']} {c['line']} {c['line']}
client.background       {c['ground']}
bar osyr {{
    position top
    font pango:{UI_FONT} 10
    height 26
    workspace_min_width 26
    status_padding 0
    status_edge_padding 12
    colors {{
        background {c['bar']}
        statusline {c['ink']}
        separator  {c['line']}
        focused_workspace  {a} {a} {on}
        active_workspace   {c['soft']} {c['soft']} {c['ink']}
        inactive_workspace {c['bar']} {c['bar']} {c['dim']}
        urgent_workspace   {c['urgent']} {c['urgent']} {urgent_text}
        binding_mode       {a} {a} {on}
    }}
}}
""" + (REC_SWAY if rec else "")


REC_SWAY = f"""\
bar osyr-rec {{
    font pango:{UI_FONT} SemiBold 10
    height 26
}}
"""


CLASSIC_SWAY = """\
font pango:DejaVu Sans Mono 9
default_border pixel 1
default_floating_border pixel 1
titlebar_padding 5 4
gaps inner 0
gaps outer 0
smart_gaps off
output * bg #000000 solid_color
#                       border  backgr. text    indicator
client.focused          #00ff66 #001a10 #00ff66 #00ff66
client.focused_inactive #00b356 #000000 #00ff66 #00ff66
client.unfocused        #00b356 #000000 #00ff66 #00ff66
client.urgent           #ff0000 #220000 #00ff66 #00ff66
client.placeholder      #00b356 #000000 #00ff66 #00ff66
client.background       #000000
bar osyr {
    position bottom
    font pango:DejaVu Sans Mono 9
    height 0
    workspace_min_width 0
    status_padding 1
    status_edge_padding 3
    colors {
        background #000000
        statusline #00ff66
        separator  #66ffa8
        focused_workspace  #000000 #00ff66 #000000
        active_workspace   #000000 #001a10 #00ff66
        inactive_workspace #000000 #000000 #00ff66
        urgent_workspace   #000000 #ff0000 #00ff66
        binding_mode       #000000 #00ff66 #000000
    }
}
bar osyr-rec {
    font pango:DejaVu Sans Mono 10
    height 0
}
"""


def user_sway_text(st):
    """The person's file: '' for the default look (the system's own file is that one)."""
    if st["theme"] == DEFAULT["theme"] and st["accent"] == DEFAULT["accent"]:
        return ""
    return ("# OSYR — the look (written by 'osyr ui theme'/'osyr ui accent'; changed by them, not by hand)\n"
            + sway_text(st["theme"], st["accent"]))


def write_sway(st):
    """Writes (or removes) the person's sway file. True when it changed."""
    path, text = sway_conf_path(), user_sway_text(st)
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
    atomic_write(path, text)
    return True


def border_width(base, hc):
    """The windows' border in pixels: 3 in high contrast, 1 in the classic look, 2 otherwise."""
    return "3" if hc else ("1" if base == "classic" else "2")


def gaps_and_borders(base, hc):
    """What sway's reload does not change on what is already open: the gaps of the workspaces and the borders."""
    from . import display
    inner = "0" if base == "classic" else "8"
    display.swaymsg("gaps", "inner", "all", "set", inner)
    display.swaymsg("gaps", "outer", "all", "set", "0")
    display.swaymsg("[all]", "border", "pixel", border_width(base, hc))


# --- foot --------------------------------------------------------------------------------------------

def foot_palette(base, accent):
    """{key: value} of foot's [colors-dark] for this look (the 16 colours, text, background, cursor, selection)."""
    if base == "classic":
        f = CLASSIC_FOOT
        out = {k: f[k] for k in ("background", "foreground", "cursor", "selection-foreground", "selection-background")}
        out.update({f"regular{i}": v for i, v in enumerate(f["regular"])})
        out.update({f"bright{i}": v for i, v in enumerate(f["bright"])})
        out["dim-blend-towards"] = "black"
        return out
    p, ansi = PALETTES[base], ANSI[base]
    out = {"background": p["panel"], "foreground": p["ink"], "cursor": f"{p['panel']} {accent_hex(base, accent)}",
           "selection-foreground": p["ink"], "selection-background": p["select"]}
    out.update({f"regular{i}": v for i, v in enumerate(ansi[:8])})
    out.update({f"bright{i}": v for i, v in enumerate(ansi[8:])})
    out["dim-blend-towards"] = "white" if base == "light" else "black"
    return out


def foot_overrides(st=None):
    """foot's -o options for the look: only what differs from /etc/xdg/foot/foot.ini (the default look)."""
    st = st or load()
    if st["theme"] == DEFAULT["theme"] and st["accent"] == DEFAULT["accent"]:
        return []
    base = foot_palette(DEFAULT["theme"], DEFAULT["accent"])
    want = foot_palette(st["theme"], st["accent"])
    out = []
    if foot_font(st["theme"]) != foot_font(DEFAULT["theme"]):
        out += ["-o", f"font={foot_font(st['theme'])}"]
    if FOOT_PAD[st["theme"]] != FOOT_PAD[DEFAULT["theme"]]:
        out += ["-o", f"pad={FOOT_PAD[st['theme']]}"]
    for k, v in want.items():
        if base.get(k) != v:
            out += ["-o", f"colors-dark.{k}={v}"]
    return out


def osc_sequences(base, accent):
    """The standard sequences that recolour a running terminal: OSC 4 (the 16 colours), 10 (text), 11 (background),
    12 (cursor). Only fixed colours from the tables."""
    pal = foot_palette(base, accent)
    seq = [f"\x1b]4;{i};#{pal[f'regular{i}']}\x1b\\" for i in range(8)]
    seq += [f"\x1b]4;{i + 8};#{pal[f'bright{i}']}\x1b\\" for i in range(8)]
    seq += [f"\x1b]10;#{pal['foreground']}\x1b\\", f"\x1b]11;#{pal['background']}\x1b\\",
            f"\x1b]12;#{pal['cursor'].split()[1]}\x1b\\"]
    return "".join(seq)


PROC = "/proc"


def foot_ttys():
    """The terminals (/dev/pts/N) of the person's foot windows: what each foot's first child has as its input."""
    from . import a11y
    me, out = os.getuid(), []
    feet = set(a11y.foot_pids())
    if not feet:
        return out
    try:
        names = os.listdir(PROC)
    except OSError:
        return out
    for d in names:
        if not d.isdecimal():
            continue
        try:
            with open(os.path.join(PROC, d, "stat")) as f:
                ppid = int(f.read().rsplit(")", 1)[1].split()[1])
            if ppid not in feet or os.stat(os.path.join(PROC, d)).st_uid != me:
                continue
            tty = os.readlink(os.path.join(PROC, d, "fd", "0"))
        except (OSError, ValueError, IndexError):
            continue
        if re.fullmatch(r"/dev/pts/\d+", tty) and tty not in out:
            out.append(tty)
    return out


def recolour_terminals(base, accent):
    """The open terminals take the look's colours at once (high contrast: foot's own palette switch, osyr a11y).
    Returns how many were recoloured."""
    seq, n = osc_sequences(base, accent).encode(), 0
    for tty in foot_ttys():
        try:
            fd = os.open(tty, os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            if os.fstat(fd).st_uid == os.getuid():
                os.write(fd, seq)
                n += 1
        except OSError:
            pass
        finally:
            os.close(fd)
    return n


# --- mako, wmenu -------------------------------------------------------------------------------------

MAKO_MODES = ("theme-light", "theme-classic")


def mako_mode(base):
    """mako's mode for the look (the dark one is mako's own configuration); the accessibility's mode is left alone."""
    import subprocess
    args = ["makoctl", "mode"]
    for m in MAKO_MODES:
        args += ["-r", m]
    if f"theme-{base}" in MAKO_MODES:
        args += ["-a", f"theme-{base}"]
    try:
        subprocess.run(args, capture_output=True, timeout=5, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass


def menu_args(eff=None):
    """wmenu's font and colours: -f font -N normal-bg -n normal-fg -S selected-bg -s selected-fg."""
    eff = eff or effective()
    if eff["theme"] == "contrast":
        return ["-f", f"{ui_font(eff['base'])} 13", "-N", "000000", "-n", "ffffff", "-S", "ffff00", "-s", "000000"]
    if eff["base"] == "classic":
        return list(CLASSIC_MENU)
    p = PALETTES[eff["base"]]
    return ["-f", f"{UI_FONT} 11", "-N", p["bar"], "-n", p["ink"], "-S", accent_hex(eff["base"], eff["accent"]),
            "-s", on_accent(eff["base"], eff["accent"])]


# --- Lock screen (osyr/lockscreen.py, osyr-idle) ------------------------------------------------------

def lock_colours(eff=None):
    """(background, title, text, small text, font family) of the lock picture."""
    eff = eff or effective()
    if eff["theme"] == "contrast":
        return "000000", "ffff00", "ffffff", "ffffff", eff["base"]
    if eff["base"] == "classic":
        return "000000", "00ff66", "00ff66", "00aa44", "classic"
    p = PALETTES[eff["base"]]
    return LOCK_GROUND[eff["base"]], p["ink"], p["ink"], p["dim"], eff["base"]


# --- The bar's words (osyr-status) --------------------------------------------------------------------

BAR_WORDS = {
    "en": {"ready": "Assistant ready", "ready_out": "Assistant ready (+ server)", "loading": "Assistant starting", "off": "Assistant off",
           "remote": "Assistant: {name}", "down": "not answering", "muted": "muted", "nonet": "Offline",
           "wired": "Cable", "charging": "charging", "context": "chat {n}% full", "hot": "CPU hot", "throttled":
           "CPU slowed by heat", "lowram": "{n} GB free",
           "wifi": "Wi-Fi", "vol": "Vol", "bat": "Bat", "ram": "RAM",
           "cam": "CAM", "photo": "photo", "talk": "TALK",
           "hearing": "hearing", "understanding": "understanding...", "rec": "REC", "call": "call", "share": "SHARE"},
    "es": {"ready": "Asistente listo", "ready_out": "Asistente listo (+ servidor)", "loading": "Asistente arrancando", "off": "Asistente apagado",
           "remote": "Asistente: {name}", "down": "no responde", "muted": "silencio", "nonet": "Sin red",
           "wired": "Cable", "charging": "cargando", "context": "chat al {n} %", "hot": "CPU caliente",
           "throttled": "CPU frenada por calor", "lowram": "{n} GB libres",
           "wifi": "Wi-Fi", "vol": "Vol", "bat": "Bat", "ram": "RAM",
           "cam": "CÁMARA", "photo": "foto", "talk": "VOZ",
           "hearing": "oyendo", "understanding": "entendiendo...", "rec": "GRABANDO", "call": "llamada", "share": "COMPARTIENDO"},
    "ca": {"ready": "Assistent a punt", "ready_out": "Assistent a punt (+ servidor)", "loading": "Assistent arrencant", "off": "Assistent apagat",
           "remote": "Assistent: {name}", "down": "no respon", "muted": "silenci", "nonet": "Sense xarxa",
           "wired": "Cable", "charging": "carregant", "context": "xat al {n} %", "hot": "CPU calenta",
           "throttled": "CPU frenada per la calor", "lowram": "{n} GB lliures",
           "wifi": "Wi-Fi", "vol": "Vol", "bat": "Bat", "ram": "RAM",
           "cam": "CÀMERA", "photo": "foto", "talk": "VEU",
           "hearing": "escoltant", "understanding": "entenent...", "rec": "GRAVANT", "call": "trucada", "share": "COMPARTINT"},
    "fr": {"ready": "Assistant prêt", "ready_out": "Assistant prêt (+ serveur)", "loading": "Assistant en démarrage", "off": "Assistant arrêté",
           "remote": "Assistant : {name}", "down": "ne répond pas", "muted": "muet", "nonet": "Hors ligne",
           "wired": "Câble", "charging": "en charge", "context": "chat plein à {n} %", "hot": "CPU chaud",
           "throttled": "CPU ralenti par la chaleur", "lowram": "{n} Go libres",
           "wifi": "Wi-Fi", "vol": "Vol", "bat": "Batt", "ram": "RAM",
           "cam": "CAMÉRA", "photo": "photo", "talk": "VOIX",
           "hearing": "écoute", "understanding": "compréhension...", "rec": "ENREG", "call": "appel", "share": "PARTAGE"},
    "de": {"ready": "Assistent bereit", "ready_out": "Assistent bereit (+ Server)", "loading": "Assistent startet", "off": "Assistent aus",
           "remote": "Assistent: {name}", "down": "antwortet nicht", "muted": "stumm", "nonet": "Offline",
           "wired": "Kabel", "charging": "lädt", "context": "Chat zu {n} % voll", "hot": "CPU heiß",
           "throttled": "CPU wegen Hitze gedrosselt", "lowram": "{n} GB frei",
           "wifi": "WLAN", "vol": "Lautst.", "bat": "Akku", "ram": "RAM",
           "cam": "KAMERA", "photo": "Foto", "talk": "GESPRÄCH",
           "hearing": "hört zu", "understanding": "versteht...", "rec": "AUFNAHME", "call": "Anruf", "share": "FREIGABE"},
    "it": {"ready": "Assistente pronto", "ready_out": "Assistente pronto (+ server)", "loading": "Assistente in avvio", "off": "Assistente spento",
           "remote": "Assistente: {name}", "down": "non risponde", "muted": "muto", "nonet": "Offline",
           "wired": "Cavo", "charging": "in carica", "context": "chat al {n}%", "hot": "CPU calda",
           "throttled": "CPU rallentata dal calore", "lowram": "{n} GB liberi",
           "wifi": "Wi-Fi", "vol": "Vol", "bat": "Batt", "ram": "RAM",
           "cam": "CAMERA", "photo": "foto", "talk": "VOCE",
           "hearing": "ascolto", "understanding": "capisco...", "rec": "REG", "call": "chiamata", "share": "CONDIVISIONE"},
    "pt": {"ready": "Assistente pronto", "ready_out": "Assistente pronto (+ servidor)", "loading": "Assistente a arrancar", "off": "Assistente desligado",
           "remote": "Assistente: {name}", "down": "não responde", "muted": "sem som", "nonet": "Sem rede",
           "wired": "Cabo", "charging": "a carregar", "context": "chat a {n}%", "hot": "CPU quente",
           "throttled": "CPU abrandada pelo calor", "lowram": "{n} GB livres",
           "wifi": "Wi-Fi", "vol": "Vol", "bat": "Bat", "ram": "RAM",
           "cam": "CÂMARA", "photo": "foto", "talk": "VOZ",
           "hearing": "a ouvir", "understanding": "a perceber...", "rec": "A GRAVAR", "call": "chamada", "share": "A PARTILHAR"},
}


def bar_words(lang=None):
    lang = (lang or os.environ.get("LANG") or "en")[:2]
    return BAR_WORDS.get(lang, BAR_WORDS["en"])


# --- The commands -------------------------------------------------------------------------------------

THEME_NAMES = {"dark": "dark", "light": "light", "contrast": "high contrast", "classic": "classic (green phosphor)"}


def described(eff):
    accent = "" if eff["theme"] in ("contrast", "classic") else f", accent {eff['accent']}"
    return f"Look: {THEME_NAMES[eff['theme']]}{accent}."


def apply_session(st, reload_sway=True):
    """The look in the running session: sway (and the bar with it), the open terminals, notifications. True with
    sway. The accessibility's file is written again too: its bar font follows the look."""
    from . import a11y, display
    a = a11y.load()
    changed = write_sway(st)
    changed = a11y.write_sway(a) or changed
    if not a11y.in_session():
        return False
    if reload_sway and changed:
        display.swaymsg("reload")
    gaps_and_borders(st["theme"], a["contrast"])
    if not a["contrast"]:
        recolour_terminals(st["theme"], st["accent"])
    mako_mode(st["theme"])
    return True


def theme_cmd(args):
    from . import a11y
    st = load()
    v = (args.value or "").strip().lower()
    if not v:
        eff = effective(st)
        return Result(True, "OK", dict(eff, themes=list(THEMES), accents=list(ACCENTS)), text=described(eff))
    if v == "apply":
        applied = apply_session(st)
        r = Result(True, "OK", {"applied": applied}, text=described(effective(st)))
        r.trace = f"theme={st['theme']} accent={st['accent']} applied={str(applied).lower()}"
        return r
    if v not in THEMES:
        return fail("UI_UNKNOWN_THEME", "Use: osyr ui theme dark|light|contrast|classic", {"value": v[:40]})
    if v == "contrast":
        r = a11y.contrast(type("A", (), {"value": "on"})())
        eff = effective(st)
        r.data.update(theme="contrast", base=st["theme"])
        r.text = described(eff) + ("" if r.data.get("applied") else " (from the next login)")
        r.trace = f"theme=contrast base={st['theme']} applied={str(r.data.get('applied')).lower()}"
        return r          # (a11y.contrast copied it to the login screen)
    with changing():
        st = load()
        st["theme"] = v
        save(st)
        if a11y.load()["contrast"]:   # a look chosen by name ends the high contrast (Super+Ctrl+C brings it back)
            r = a11y.contrast(type("A", (), {"value": "off"})())
            if not r.ok:
                return r
        applied = apply_session(st)
    eff = effective(st)
    r = Result(True, "OK", dict(eff, applied=applied), text=described(eff) + ("" if applied else " (from the next login)"))
    r.trace = f"theme={v} accent={st['accent']} applied={str(applied).lower()}"
    login.sync_later("theme")
    return r


def accent_cmd(args):
    st = load()
    v = (args.value or "").strip().lower()
    if not v:
        return Result(True, "OK", {"accent": st["accent"], "accents": list(ACCENTS)},
                      text=f"Accent: {st['accent']}. Others: {', '.join(a for a in ACCENTS if a != st['accent'])}.")
    if v not in ACCENTS:
        return fail("UI_UNKNOWN_ACCENT", f"Use one of: {', '.join(ACCENTS)}", {"value": v[:40], "accents": list(ACCENTS)})
    with changing():
        st = load()
        st["accent"] = v
        save(st)
        applied = apply_session(st)
    eff = effective(st)
    note = ""
    if eff["theme"] in ("contrast", "classic"):
        note = f" It shows with the dark or light look (now {THEME_NAMES[eff['theme']]})."
    r = Result(True, "OK", dict(eff, applied=applied),
               text=f"Accent: {v}." + note + ("" if applied else " (from the next login)"))
    r.trace = f"accent={v} theme={eff['theme']} applied={str(applied).lower()}"
    login.sync_later("accent")
    return r


def register(s):
    t = s.add_parser("theme", help="the look: dark (default), light, contrast (high contrast) or classic (green)")
    t.add_argument("value", nargs="?", help="dark, light, contrast or classic")
    t.set_defaults(func=theme_cmd)
    a = s.add_parser("accent", help="the accent colour of the dark and light looks")
    a.add_argument("value", nargs="?", help=", ".join(ACCENTS))
    a.set_defaults(func=accent_cmd)
