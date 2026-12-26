"""OSYR — log out of the desktop (osyr-logout: Super+Shift+E, or "osyr-logout" in the launcher, Super+D).

Asks first, in the person's language, listing the open windows (their unsaved work is lost), with "Cancel" as the
first choice; writes the marker MARKER (from then on the windows of the session are not recorded any more);
closes the other browser in order (other_browser.quit_in_order: its windows come back the next time if
the person's setting says so; at most 15 s, nothing when it is not open) and ends sway (swaymsg exit). osyr-session sees the marker and ends the
session instead of leaving a shell on tty1 (that shell is only for a desktop that failed to start or crashed): the
login ends, PAM closes the session (pam_osyr_home: osyr-homekey close ends the person's programs and removes their
home's key) and the login screen comes back. On the USB stick, whose one person is logged in automatically, the
desktop starts again.

    osyr-logout          asks, then logs out
    osyr-logout --now    logs out without asking (the tests; the assistant's shell asks the person first anyway)

Exit codes: 0 logged out (or the question cancelled), 1 sway could not be told, 2 not in the desktop.
"""
import json
import os
import subprocess
import sys

from . import trace

MENU = os.environ.get("OSYR_MENU", "/usr/lib/osyr/osyr-menu")
SWAYMSG = os.environ.get("OSYR_SWAYMSG", "swaymsg")
MAX_LISTED = 8

# (question, cancel, log out, "and N more", not in the desktop)
WORDS = {
    "en": ("Log out? Unsaved work in these windows is lost:", "Cancel", "Log out", "and {n} more",
           "Not in the desktop: type exit to end this session."),
    "es": ("¿Cerrar la sesión? Lo que no esté guardado en estas ventanas se pierde:", "Cancelar", "Cerrar la sesión",
           "y {n} más", "No estás en el escritorio: escribe exit para cerrar esta sesión."),
    "ca": ("Vols tancar la sessió? El que no estigui desat en aquestes finestres es perd:", "Cancel·la",
           "Tanca la sessió", "i {n} més", "No ets a l'escriptori: escriu exit per tancar aquesta sessió."),
    "fr": ("Fermer la session ? Ce qui n'est pas enregistré dans ces fenêtres sera perdu :", "Annuler",
           "Fermer la session", "et {n} de plus", "Pas dans le bureau : tapez exit pour fermer cette session."),
    "de": ("Abmelden? Nicht Gespeichertes in diesen Fenstern geht verloren:", "Abbrechen", "Abmelden",
           "und {n} weitere", "Nicht auf dem Desktop: exit eingeben, um diese Sitzung zu beenden."),
    "it": ("Uscire dalla sessione? Ciò che non è salvato in queste finestre va perso:", "Annulla", "Esci",
           "e altre {n}", "Non sei sul desktop: scrivi exit per chiudere questa sessione."),
    "pt": ("Terminar a sessão? O que não estiver guardado nestas janelas perde-se:", "Cancelar", "Terminar a sessão",
           "e mais {n}", "Não estás no ambiente de trabalho: escreve exit para terminar esta sessão."),
}
# (with no window open, the question alone)
NO_WINDOWS = {"en": "Log out?", "es": "¿Cerrar la sesión?", "ca": "Vols tancar la sessió?",
              "fr": "Fermer la session ?", "de": "Abmelden?", "it": "Uscire dalla sessione?",
              "pt": "Terminar a sessão?"}


def marker():
    """Written just before `swaymsg exit`; osyr-session reads it (and removes it) when sway ends."""
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "osyr", "logout")


def lang():
    try:
        from . import voice
        code = (voice.usual_language() or "en")[:2]
    except Exception:  # noqa: BLE001 (the question is asked whatever happens: in English)
        code = "en"
    return code if code in WORDS else "en"


def windows(tree=None):
    """The titles of the open windows (the app's name when a window has none), in the tree's order."""
    if tree is None:
        try:
            p = subprocess.run([SWAYMSG, "-r", "-t", "get_tree"], capture_output=True, text=True, timeout=5)
            tree = json.loads(p.stdout) if p.returncode == 0 else {}
        except (OSError, ValueError, subprocess.TimeoutExpired):
            tree = {}
    out = []

    def walk(n):
        kids = (n.get("nodes") or []) + (n.get("floating_nodes") or [])
        if n.get("type") in ("con", "floating_con") and n.get("pid") and not kids:
            props = n.get("window_properties") or {}
            name = " ".join(str(n.get("name") or n.get("app_id") or props.get("class") or "?").split())
            out.append(name if len(name) <= 60 else name[:59] + "…")
        for k in kids:
            walk(k)
    if isinstance(tree, dict):
        walk(tree)
    return out


def ask(wins, code):
    """True when the person picks "Log out" in the menu (wmenu in their look); Escape or anything else: False."""
    question, cancel, leave, more, _ = WORDS[code]
    lines = [cancel, leave]
    if wins:
        shown = wins[:MAX_LISTED]
        lines += ["  · " + w for w in shown]
        if len(wins) > len(shown):
            lines.append("  · " + more.format(n=len(wins) - len(shown)))
    else:
        question = NO_WINDOWS[code]
    try:
        p = subprocess.run([MENU, "-l", str(len(lines)), "-p", question], input="\n".join(lines) + "\n",
                           capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return p.returncode == 0 and p.stdout.strip() == leave


def sway_answers(tries=3, pause=1.0):
    """True while sway still answers on its socket (swaymsg -t get_version), asked up to `tries` times."""
    import time
    for i in range(tries):
        try:
            if subprocess.run([SWAYMSG, "-t", "get_version"], capture_output=True, timeout=5).returncode != 0:
                return False
        except (OSError, subprocess.TimeoutExpired):
            return False
        if i + 1 < tries:
            time.sleep(pause)
    return True


def close_browser():
    """The other browser closed in order while its windows still have a screen. Never stops the log-out."""
    try:
        from . import other_browser
        r = other_browser.quit_in_order()
        if r["code"] == "STILL_RUNNING":
            trace.record("logout", "fail", "BROWSER_STILL_RUNNING", r["s"])
    except Exception as e:  # noqa: BLE001
        trace.record("logout", "fail", "BROWSER_QUIT_FAILED", detail=type(e).__name__)


def mark():
    """The marker of a log-out (marker()); its path."""
    m = marker()
    try:
        os.makedirs(os.path.dirname(m), mode=0o700, exist_ok=True)
        fd = os.open(m, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        os.close(fd)
    except OSError:
        pass   # (without it osyr-session still ends a desktop that ran for a while and closed with 0)
    return m


def leave():
    """The marker, then `swaymsg exit`. True when sway took it.

    sway often ends before it sends the answer to `exit` (it stops its loop with the reply still queued), so swaymsg
    fails although sway is going (16 Dec 2026, QEMU: SWAY_NOT_TOLD traced, the session ended 3 s later and the marker
    was gone). A failed `exit` counts as told when sway no longer answers right after it."""
    m = mark()
    try:
        ok = subprocess.run([SWAYMSG, "exit"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if not ok and not sway_answers():
        ok = True
    if not ok:
        try:
            os.unlink(m)
        except OSError:
            pass
    return ok


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    now = "--now" in argv
    code = lang()
    if not (os.environ.get("SWAYSOCK") or os.environ.get("WAYLAND_DISPLAY")):
        print(WORDS[code][4], file=sys.stderr)
        trace.record("logout", "fail", "NOT_IN_DESKTOP")
        return 2
    if not now:
        wins = windows()
        if not ask(wins, code):
            trace.record("logout", "cancelled", "OK", detail=f"{len(wins)} windows")
            return 0
    mark()      # before any window closes: what is kept of the session (restore.py) stays as it is
    close_browser()
    if not leave():
        trace.record("logout", "fail", "SWAY_NOT_TOLD")
        try:
            from . import notify
            notify.send("OSYR", "swaymsg exit failed: the session is still open.")
        except Exception:  # noqa: BLE001
            pass
        return 1
    trace.record("logout", "ok", "OK", detail="asked" if not now else "now")
    return 0
