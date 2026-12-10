"""The locked screen says what to do (9 Dec 2026: "al bloquear la pantalla se queda en negro y no sabe uno
qué hacer").

swaylock draws a background picture and its ring, and no text of its own. Just before it starts, osyr-idle has
this module draw the picture (/usr/lib/osyr/osyr-lockimage) in the person's look (osyr ui theme: the dark or light
ground with Inter, black with the WarGames green in the classic one, white and yellow on black in high contrast): the
word "Locked" above the ring, "Type your password and press Enter." below it and, smaller, when it was locked. All in the
person's language. The ring is always shown (indicator-idle-visible in /etc/swaylock/config).

Why a picture and not a swaylock with a clock (docs/MILESTONE-0.md, "The lock screen says what to do"): no fork with
a clock and a free text is in Buildroot, swaylock-effects is an older fork of the program that guards the session,
and a patch of our own to swaylock is C in that same program: a fault in it leaves the person in front of a red
screen with no way in. Pillow is already in the image. The price: the time shown is when it was locked, not a live
clock, and it says so ("Locked at 14:32").

Never anything private: no notification, no name, no window. Only fixed words, the time and the date.
"""
import locale
import os
import time

from . import voice

FONT = os.environ.get("OSYR_LOCK_FONT", "/usr/share/fonts/dejavu/DejaVuSansMono.ttf")
UI_FONT = os.environ.get("OSYR_LOCK_UI_FONT", "/usr/share/fonts/inter/InterVariable.ttf")
GREEN, DIM = (0x00, 0xff, 0x66), (0x00, 0xaa, 0x44)


def rgb(hexrgb):
    return tuple(int(hexrgb[i:i + 2], 16) for i in (0, 2, 4))


def look():
    """(background, title, text, small text, the font's file) of the person's look; the classic one if it cannot
    be read."""
    try:
        from . import theme
        bg, title, text, small, base = theme.lock_colours()
    except Exception:  # noqa: BLE001 (the lock never waits on the look)
        return (0, 0, 0), GREEN, GREEN, DIM, FONT
    font = UI_FONT if base in ("dark", "light") and os.path.exists(UI_FONT) else FONT
    return rgb(bg), rgb(title), rgb(text), rgb(small), font
RING = 98   # swaylock's indicator-radius + indicator-thickness (/etc/swaylock/config), in logical pixels

WORDS = {
    "en": ("Locked", "Type your password and press Enter.", "Locked at {t}",
           "The screen is locked. Type your password and press Enter."),
    "es": ("Bloqueado", "Escribe tu contraseña y pulsa Intro.", "Bloqueado a las {t}",
           "La pantalla está bloqueada. Escribe tu contraseña y pulsa Intro."),
    "ca": ("Bloquejat", "Escriu la contrasenya i prem Retorn.", "Bloquejat a les {t}",
           "La pantalla està bloquejada. Escriu la contrasenya i prem Retorn."),
    "fr": ("Verrouillé", "Tapez votre mot de passe et appuyez sur Entrée.", "Verrouillé à {t}",
           "L'écran est verrouillé. Tapez votre mot de passe et appuyez sur Entrée."),
    "de": ("Gesperrt", "Passwort eingeben und Enter drücken.", "Gesperrt um {t}",
           "Der Bildschirm ist gesperrt. Passwort eingeben und Enter drücken."),
    "it": ("Bloccato", "Scrivi la password e premi Invio.", "Bloccato alle {t}",
           "Lo schermo è bloccato. Scrivi la password e premi Invio."),
    "pt": ("Bloqueado", "Escreve a tua palavra-passe e prime Enter.", "Bloqueado às {t}",
           "O ecrã está bloqueado. Escreve a tua palavra-passe e prime Enter."),
}


def words(lang=None):
    lang = (lang or voice.usual_language() or "en")[:2]
    return lang, WORDS.get(lang, WORDS["en"])


def spoken(lang=None):
    """What the screen reader says while the screen is locked (osyr a11y read): fixed words only."""
    lang, w = words(lang)
    return w[3], lang


def marker():
    """Written by osyr-idle before swaylock starts, removed only after swaylock ends with 0 (unlocked)."""
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "osyr", "locked")


def is_locked():
    """Is the screen locked? Fails closed: True with the marker, with a swaylock of this person running, and
    whenever it cannot be told (pgrep missing or stuck). A screen reader must never read what is behind the lock."""
    import subprocess
    if os.path.lexists(marker()):
        return True
    try:
        rc = subprocess.run(["pgrep", "-x", "-u", str(os.getuid()), "swaylock"],
                            capture_output=True, timeout=5).returncode
    except (OSError, subprocess.TimeoutExpired):
        return True
    return rc != 1      # 0: running; 1: none; anything else: pgrep could not tell


def screen_size():
    """(width, height, scale) for the picture: the smallest screen on, in its own pixels; 1280x720 without sway."""
    import json
    import subprocess
    try:
        p = subprocess.run(["swaymsg", "-r", "-t", "get_outputs"], capture_output=True, text=True, timeout=3)
        outs = [o for o in json.loads(p.stdout) if o.get("active") and o.get("current_mode")]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        outs = []
    if not outs:
        return 1280, 720, 1.0
    o = min(outs, key=lambda o: o["current_mode"]["height"])
    return o["current_mode"]["width"], o["current_mode"]["height"], float(o.get("scale") or 1)


def lines(now=None, lang=None):
    """The three lines of the picture: (title, what to do, when it was locked)."""
    from . import ui
    lang, (title, line, when, _) = words(lang)
    try:
        locale.setlocale(locale.LC_TIME, "")
    except locale.Error:
        pass
    lt = time.localtime(now)
    date = f'{time.strftime("%A", lt)} {lt.tm_mday} {time.strftime("%B", lt)}'
    return title, line, when.format(t=time.strftime(ui.clock_format(), lt).lstrip("0")) + " · " + date


def render(path, now=None, lang=None, size=None):
    """Draws the picture into path (PNG). Raises when it cannot: osyr-idle then locks without it."""
    from PIL import Image, ImageDraw, ImageFont
    width, height, scale = size or screen_size()
    title, line, stamp = lines(now, lang)
    bg, c_title, c_text, c_small, font = look()
    img = Image.new("RGB", (width, height), bg)
    d = ImageDraw.Draw(img)
    unit = max(14, height // 30)

    def face(size, weight):
        f = ImageFont.truetype(font, size)
        if weight and font != FONT:
            try:
                f.set_variation_by_name(weight)
            except (OSError, ValueError, AttributeError):
                pass
        return f

    def text(s, y, size, colour, weight=None):
        f = face(size, weight)
        while d.textlength(s, font=f) > width * 0.9 and size > 10:
            size -= 2
            f = face(size, weight)
        d.text((width / 2, y), s, font=f, fill=colour, anchor="mm")

    ring = RING * scale
    mid = height / 2
    text(title, mid - ring - unit * 2.2, int(unit * 2.4), c_title, "SemiBold")
    text(line, mid + ring + unit * 1.8, int(unit * 1.3), c_text)
    text(stamp, mid + ring + unit * 3.6, int(unit * 0.9), c_small)
    tmp = path + ".tmp"
    img.save(tmp, "PNG")
    os.replace(tmp, path)
    return path
