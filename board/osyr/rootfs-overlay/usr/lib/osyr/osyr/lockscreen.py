"""The locked screen says what to do (9 Dec 2026: "al bloquear la pantalla se queda en negro y no sabe uno
qué hacer"), and since 10 Dec 2026 it looks like the login screen (osyr-greeter, osyr/login.py).

swaylock draws a background picture and its ring, and no text of its own. Just before it starts, osyr-idle has
this module draw the picture (/usr/lib/osyr/osyr-lockimage) in the person's look, laid out as the login screen: the
ccmai logo in the accent with "CCMAI" under it, the user's name, the ring in the middle where the login screen has its
password field (swaylock 1.8 always draws its ring in the middle of the screen: the picture is built around it), what
to do under it, and at the bottom the OSYR version, when it was locked (with the date, in the person's language) and
the network. The colours are the login screen's (login.colours), the ring's the look's swaylock file's.

Why a picture and not a swaylock with a clock (docs/MILESTONE-0.md, "The lock screen says what to do"): no fork with
a clock and a free text is in Buildroot, swaylock-effects is an older fork of the program that guards the session,
and a patch of our own to swaylock is C in that same program: a fault in it leaves the person in front of a red
screen with no way in. Pillow is already in the image. The price: the time shown is when it was locked, not a live
clock, and it says so ("Locked at 14:32"); the network is the one at that moment.

Never anything private: no notification, no window. The login name (shown by the login screen too), fixed words, the
time, the date, the version and the network's name.
"""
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
    be read. The colours are the login screen's."""
    try:
        from . import login, theme
        eff = theme.effective()
        base = theme.lock_colours(eff)[4]
        c = login.colours(eff["theme"], eff["accent"])
    except Exception:  # noqa: BLE001 (the lock never waits on the look)
        return (0, 0, 0), GREEN, GREEN, DIM, FONT
    font = UI_FONT if base in ("dark", "light") and os.path.exists(UI_FONT) else FONT
    return rgb(c["bg"]), rgb(c["fg"]), rgb(c["fg"]), rgb(c["dim"]), font


def look_full():
    """{"theme", "accent", colours...} for the picture; the classic look if it cannot be read."""
    try:
        from . import login, theme
        eff = theme.effective()
        return dict(login.colours(eff["theme"], eff["accent"]), theme=eff["theme"], accent=eff["accent"])
    except Exception:  # noqa: BLE001
        from . import login
        return dict(login.colours("classic", "blue"), theme="classic", accent="blue")


# swaylock's indicator-radius + indicator-thickness (/etc/swaylock/config and /etc/osyr/theme/swaylock-*.conf), in
# logical pixels: small, where the login screen has its password field; classic keeps the ring of before
RING = {"classic": 98}
RING_DEFAULT = 50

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
    """The three lines of the picture: (title, what to do, when it was locked · the date, in the person's language)."""
    from . import login, ui
    lang, (title, line, when, _) = words(lang)
    lt = time.localtime(now)
    return title, line, when.format(t=time.strftime(ui.clock_format(), lt).lstrip("0")) + " · " + \
        login.date_only(lang, lt)


def user_name():
    import pwd
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return ""


def render(path, now=None, lang=None, size=None, network=None):
    """Draws the picture into path (PNG). Raises when it cannot: osyr-idle then locks without it."""
    from PIL import Image, ImageDraw, ImageFont
    from . import login
    width, height, scale = size or screen_size()
    lang_code, _ = words(lang)
    title, line, stamp = lines(now, lang)
    c = look_full()
    col = {k: rgb(v) for k, v in c.items() if k not in ("theme", "accent")}
    font = UI_FONT if c["theme"] in ("dark", "light", "contrast") and os.path.exists(UI_FONT) else FONT
    img = Image.new("RGB", (width, height), col["bg"])
    d = ImageDraw.Draw(img)
    unit = max(14, height // 30)

    def face(size, weight=None):
        f = ImageFont.truetype(font, size)
        if weight and font != FONT:
            try:
                f.set_variation_by_name(weight)
            except (OSError, ValueError, AttributeError):
                pass
        return f

    def text(s, x, y, size, colour, weight=None, anchor="mm", limit=0.9):
        f = face(size, weight)
        while d.textlength(s, font=f) > width * limit and size > 10:
            size -= 2
            f = face(size, weight)
        d.text((x, y), s, font=f, fill=colour, anchor=anchor)

    ring = RING.get(c["theme"], RING_DEFAULT) * scale
    mid = height / 2
    # above the ring: the user's name, then the logo with CCMAI (as on the login screen)
    name_y = mid - ring - unit * 1.4
    if user_name():
        text(user_name(), width / 2, name_y, int(unit * 1.1), col["fg"], "SemiBold")
    room = name_y - unit * 1.2 - unit * 0.8
    logo_h = int(max(0, min(height * 0.30, room)))
    if logo_h >= 40:
        logo = login.logo_image(logo_h, c["theme"], c["accent"], UI_FONT, FONT)
        img.paste(logo, (int((width - logo.size[0]) / 2), int(name_y - unit * 1.2 - logo_h)))
    # under the ring: what to do
    text(f"{title} · {line}", width / 2, mid + ring + unit * 1.6, int(unit * 1.0), col["dim"])
    # the bottom line: version, when it was locked and the date, the network
    small = int(unit * 0.8)
    foot = height - unit * 0.9
    text(login.osyr_version(), unit, foot, small, col["dim"], anchor="lm", limit=0.3)
    text(stamp, width / 2, foot, small, col["fg"], limit=0.45)
    try:
        net = network if network is not None else login.network_label(lang_code)
    except Exception:  # noqa: BLE001 (the network's name is never a reason to lock without the picture)
        net = ""
    if net:
        text(net, width - unit, foot, small, col["dim"], anchor="rm", limit=0.3)
    tmp = path + ".tmp"
    img.save(tmp, "PNG")
    os.replace(tmp, path)
    return path
