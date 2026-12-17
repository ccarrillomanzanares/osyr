"""The graphical login screen (docs/ARCHITECTURE.md "Login", docs/LOOK-PLAN.md, docs/SECURITY.md "The login screen",
docs/MULTIUSER-PLAN.md 2.2).

On an installed disk every login asks a password (the USB stick logs its one person in by itself):
/usr/lib/osyr/osyr-getty runs greetd, which runs /usr/lib/osyr/osyr-greeter as the user osyr-greeter: foot inside
cage, full screen, in the machine's look. It lists the people (members of osyr-people), the person picks their name
and types their password. Any failure ends in today's text login (osyr-getty).

This module holds what both sides share, standard library only:
- the mirror: the few settings of the person the screen needs (look, accent, language, keyboard), copied by the
  person's own session into a system file (/var/lib/osyr/login-look.conf, through osyr-settings-root) so that the
  screen never reads the person's home. Written whole (temporary file + rename), read strictly: anything unknown is
  the default;
- the screen's colours for each look and accent, and its words in seven languages;
- the client of greetd's socket (a 4-byte length in the machine's order + JSON) and the login conversation;
- who the screen lists (login_users: multiuser.people(), from the account files only);
- the text consoles around a login, in the screen's language: the notice of a home that could not be opened
  (osyr-session --locked-home), the forced first password change (osyr-session, through osyr-homekey passwd) and the
  "Forgot your password?" console (osyr-getty, as root, through osyr-homekey recover). Secrets only go to the helper
  on its stdin (multiuser.call_helper), never to a log.
"""
import json
import os
import re
import socket
import stat
import struct

MIRROR = "/var/lib/osyr/login-look.conf"
HELPER = "/usr/lib/osyr/osyr-settings-root"
LANGS = ("es", "en", "fr", "ca", "de", "it", "pt")
THEMES = ("dark", "light", "contrast", "classic")
DEFAULT = {"theme": "dark", "accent": "blue", "lang": "en", "keyboard": ""}
KEYBOARD = re.compile(r"[a-z]{2,8}")
LOCALES = {"es": "es_ES", "en": "en_US", "fr": "fr_FR", "ca": "ca_ES", "de": "de_DE", "it": "it_IT", "pt": "pt_PT"}
MIRROR_MAX = 4096


def accents():
    from . import theme
    return theme.ACCENTS


# --- The mirror ------------------------------------------------------------------------------------------

def mirror_text(theme_name, accent, lang, keyboard):
    """The mirror's whole text. ValueError for anything outside the fixed lists: nothing typed reaches the file."""
    if theme_name not in THEMES:
        raise ValueError("theme")
    if accent not in accents():
        raise ValueError("accent")
    if lang not in LANGS:
        raise ValueError("language")
    if keyboard and not KEYBOARD.fullmatch(keyboard):
        raise ValueError("keyboard")
    return ("# OSYR — the login screen's look, copied from the person's settings at each login and each change of the\n"
            "# look (osyr-settings-root login-look). Read by /usr/lib/osyr/osyr-greeter; not edited by hand.\n"
            f"THEME={theme_name}\nACCENT={accent}\nLANG={lang}\nKEYBOARD={keyboard}\n")


def parse_mirror(text):
    """{"theme", "accent", "lang", "keyboard"}: each value only if it is one of the known ones; else the default."""
    st = dict(DEFAULT)
    for line in text.splitlines():
        k, _, v = line.strip().partition("=")
        if k == "THEME" and v in THEMES:
            st["theme"] = v
        elif k == "ACCENT" and v in accents():
            st["accent"] = v
        elif k == "LANG" and v in LANGS:
            st["lang"] = v
        elif k == "KEYBOARD" and KEYBOARD.fullmatch(v):
            st["keyboard"] = v
    return st


def read_mirror(path=None, need_root=True):
    """(settings, why): the defaults with the reason when the file is missing, not a regular file, too big, writable
    by others than root or unreadable. Opened without following a link."""
    path = path or os.environ.get("OSYR_LOGIN_MIRROR") or MIRROR
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return dict(DEFAULT), "missing"
    except OSError as e:
        return dict(DEFAULT), f"unreadable:{type(e).__name__}"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return dict(DEFAULT), "not-a-file"
        if need_root and (st.st_uid != 0 or st.st_mode & 0o022):
            return dict(DEFAULT), "not-root-owned"
        if st.st_size > MIRROR_MAX:
            return dict(DEFAULT), "too-big"
        data = os.read(fd, MIRROR_MAX)
    except OSError as e:
        return dict(DEFAULT), f"unreadable:{type(e).__name__}"
    finally:
        os.close(fd)
    try:
        return parse_mirror(data.decode("utf-8")), "ok"
    except UnicodeDecodeError:
        return dict(DEFAULT), "not-utf8"


def system_language(locale_conf="/etc/locale.conf"):
    """The language of /etc/locale.conf (LANG=xx_YY...), when the mirror has none; English otherwise."""
    try:
        with open(locale_conf, encoding="utf-8") as f:
            for line in f:
                m = re.fullmatch(r'LANG="?([a-z]{2})_[A-Z]{2}[^"]*"?', line.strip())
                if m and m.group(1) in LANGS:
                    return m.group(1)
    except (OSError, UnicodeDecodeError):
        pass
    return "en"


# The console's keymap (/etc/vconsole.conf, chosen at the first start) as the screen's keyboard layout, when the
# mirror has none yet (the first start of an installed disk, before any login): the same keys as the text login.
CONSOLE_TO_XKB = {"es": "es", "la-latin1": "latam", "us": "us", "uk": "gb", "fr": "fr", "de": "de", "it": "it",
                  "pt-latin1": "pt"}


def console_keyboard(vconsole="/etc/vconsole.conf"):
    try:
        with open(vconsole, encoding="utf-8") as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k == "KEYMAP":
                    return CONSOLE_TO_XKB.get(v.strip().strip('"'), "")
    except (OSError, UnicodeDecodeError):
        pass
    return ""


def screen_look(path=None, locale_conf="/etc/locale.conf", vconsole="/etc/vconsole.conf"):
    """(settings, why) for the screen: the mirror, and where it says nothing (missing, refused, or an old one), the
    system's language and the console's keyboard: on the first start the screen speaks and types as the console."""
    st, why = read_mirror(path)
    if why != "ok":
        st["lang"] = system_language(locale_conf)
    if not st["keyboard"]:
        st["keyboard"] = console_keyboard(vconsole)
    return st, why


# The person's side: copy the settings into the mirror (at each login, from osyr-session, and after each change of
# the look, the accent, the high contrast or the keyboard). Never fails the command that calls it; always traced.

def wanted():
    from . import theme, ui, voice
    eff = theme.effective()
    lang = (voice.usual_language() or "en")[:2]
    kb = ui.keyboard_now()
    return (eff["theme"], eff["accent"], lang if lang in LANGS else "en", kb if KEYBOARD.fullmatch(kb or "") else "")


def sync(why="change"):
    """Writes the mirror if it differs from the person's settings. Returns the result's code; the trace says it."""
    import subprocess
    import time
    from . import security, trace
    t0 = time.monotonic()
    try:
        want = wanted()
        mirror_text(*want)
    except Exception as e:  # noqa: BLE001 (a setting that cannot be read never stops the session)
        trace.record("login-look", "fail", "LOGIN_LOOK_READ", None, f"{why} {type(e).__name__}")
        return "LOGIN_LOOK_READ"
    cur, _ = read_mirror()
    if (cur["theme"], cur["accent"], cur["lang"], cur["keyboard"]) == want:
        trace.record("login-look", "ok", "UNCHANGED", round(time.monotonic() - t0, 2), why)
        return "UNCHANGED"
    try:
        p = subprocess.run([security.SUDO, "-n", HELPER, "login-look", *want[:3], want[3] or "-"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=30)
        res = json.loads(p.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError) as e:
        res = {"ok": False, "code": "ADMIN_FAILED", "error": type(e).__name__}
    code = "OK" if res.get("ok") else str(res.get("code") or "ADMIN_FAILED")
    trace.record("login-look", "ok" if res.get("ok") else "fail", code, round(time.monotonic() - t0, 2),
                 f"{why} theme={want[0]} accent={want[1]} lang={want[2]} keyboard={want[3] or '-'}")
    return code


# --- Colours -------------------------------------------------------------------------------------------

def mix(a, b, t):
    """The colour t of the way from a to b (RRGGBB)."""
    ca = [int(a[i:i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b[i:i + 2], 16) for i in (0, 2, 4)]
    return "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ca, cb))


def colours(theme_name, accent):
    """The screen's colours: bg, fg, dim (secondary text), accent (the logo, the field's line), fill (inside the
    hexagon), error (wrong password) and warn (caps lock). The accent shows in the dark and light looks; high contrast
    is white and yellow on black; classic is the green phosphor of the original logo."""
    from . import theme
    if accent not in theme.ACCENTS:
        accent = DEFAULT["accent"]
    if theme_name == "contrast":
        return {"bg": "000000", "fg": "ffffff", "dim": "ffffff", "accent": "ffff00", "fill": "000000",
                "error": "ff6060", "warn": "ffff00"}
    if theme_name == "classic":
        return {"bg": "000000", "fg": "00ff66", "dim": "00aa44", "accent": "00ff66", "fill": "001100",
                "error": "ff5555", "warn": "ccff66"}
    if theme_name == "light":
        p, a = theme.PALETTES["light"], theme.accent_hex("light", accent)
        return {"bg": p["panel"], "fg": p["ink"], "dim": p["dim"], "accent": a, "fill": mix(p["panel"], a, 0.08),
                "error": p["urgent"], "warn": "8a6400"}
    p, a = theme.PALETTES["dark"], theme.accent_hex("dark", accent)
    return {"bg": p["ground"], "fg": p["ink"], "dim": p["dim"], "accent": a, "fill": mix(p["ground"], a, 0.10),
            "error": p["urgent"], "warn": "d9a520"}


# --- Words ---------------------------------------------------------------------------------------------

WORDS = {
    "en": {"choose": "Choose your name and press Enter.", "forgot": "Forgot your password?",
           "back": "Esc: other choices.", "password": "Password", "hint": "Type your password and press Enter.",
           "wrong": "Wrong password. Try again.", "caps": "Caps Lock is on.", "checking": "Checking…",
           "wait": "Too many tries: wait {n} s.", "starting": "Starting your desktop…",
           "empty": "Type your password first.", "failed": "Could not log in: {why}", "nonet": "Offline",
           "cable": "Cable",
           "locked": "Too many wrong passwords: this account waits 5 minutes. Try again then."},
    "es": {"choose": "Elige tu nombre y pulsa Intro.", "forgot": "¿Has olvidado tu contraseña?",
           "back": "Esc: otras opciones.", "password": "Contraseña", "hint": "Escribe tu contraseña y pulsa Intro.",
           "wrong": "Contraseña incorrecta. Inténtalo de nuevo.", "caps": "Bloq Mayús está activado.",
           "checking": "Comprobando…", "wait": "Demasiados intentos: espera {n} s.",
           "starting": "Abriendo tu escritorio…", "empty": "Escribe primero tu contraseña.",
           "failed": "No se pudo entrar: {why}", "nonet": "Sin red", "cable": "Cable",
           "locked": "Demasiadas contraseñas incorrectas: esta cuenta espera 5 minutos. Vuelve a intentarlo después."},
    "fr": {"choose": "Choisissez votre nom et appuyez sur Entrée.", "forgot": "Mot de passe oublié ?",
           "back": "Échap : autres choix.", "password": "Mot de passe", "hint": "Tapez votre mot de passe et appuyez sur Entrée.",
           "wrong": "Mot de passe incorrect. Réessayez.", "caps": "Verr. Maj est activé.",
           "checking": "Vérification…", "wait": "Trop d'essais : attendez {n} s.",
           "starting": "Ouverture de votre bureau…", "empty": "Tapez d'abord votre mot de passe.",
           "failed": "Connexion impossible : {why}", "nonet": "Hors ligne", "cable": "Câble",
           "locked": "Trop de mots de passe incorrects : ce compte attend 5 minutes. Réessayez ensuite."},
    "ca": {"choose": "Tria el teu nom i prem Retorn.", "forgot": "Has oblidat la contrasenya?",
           "back": "Esc: altres opcions.", "password": "Contrasenya", "hint": "Escriu la contrasenya i prem Retorn.",
           "wrong": "Contrasenya incorrecta. Torna-ho a provar.", "caps": "Bloq Maj està activat.",
           "checking": "Comprovant…", "wait": "Massa intents: espera {n} s.",
           "starting": "Obrint el teu escriptori…", "empty": "Escriu primer la contrasenya.",
           "failed": "No s'ha pogut entrar: {why}", "nonet": "Sense xarxa", "cable": "Cable",
           "locked": "Massa contrasenyes incorrectes: aquest compte espera 5 minuts. Torna-ho a provar després."},
    "de": {"choose": "Namen wählen und Enter drücken.", "forgot": "Passwort vergessen?",
           "back": "Esc: weitere Möglichkeiten.", "password": "Passwort", "hint": "Passwort eingeben und Enter drücken.",
           "wrong": "Falsches Passwort. Bitte erneut versuchen.", "caps": "Feststelltaste ist aktiv.",
           "checking": "Wird geprüft…", "wait": "Zu viele Versuche: {n} s warten.",
           "starting": "Dein Desktop wird gestartet…", "empty": "Zuerst das Passwort eingeben.",
           "failed": "Anmeldung nicht möglich: {why}", "nonet": "Offline", "cable": "Kabel",
           "locked": "Zu viele falsche Passwörter: dieses Konto wartet 5 Minuten. Danach erneut versuchen."},
    "it": {"choose": "Scegli il tuo nome e premi Invio.", "forgot": "Password dimenticata?",
           "back": "Esc: altre scelte.", "password": "Password", "hint": "Scrivi la password e premi Invio.",
           "wrong": "Password errata. Riprova.", "caps": "Il Blocco maiuscole è attivo.",
           "checking": "Verifica…", "wait": "Troppi tentativi: attendi {n} s.",
           "starting": "Avvio del desktop…", "empty": "Scrivi prima la password.",
           "failed": "Accesso non riuscito: {why}", "nonet": "Offline", "cable": "Cavo",
           "locked": "Troppe password errate: questo account attende 5 minuti. Riprova dopo."},
    "pt": {"choose": "Escolhe o teu nome e prime Enter.", "forgot": "Esqueceste a palavra-passe?",
           "back": "Esc: outras opções.", "password": "Palavra-passe", "hint": "Escreve a tua palavra-passe e prime Enter.",
           "wrong": "Palavra-passe errada. Tenta de novo.", "caps": "O Caps Lock está ativo.",
           "checking": "A verificar…", "wait": "Demasiadas tentativas: espera {n} s.",
           "starting": "A abrir o teu ambiente de trabalho…", "empty": "Escreve primeiro a palavra-passe.",
           "failed": "Não foi possível entrar: {why}", "nonet": "Sem rede", "cable": "Cabo",
           "locked": "Demasiadas palavras-passe erradas: esta conta espera 5 minutos. Tenta de novo depois."},
}


def words(lang):
    return WORDS.get(lang, WORDS["en"])


def masked(password, width):
    """What the field shows: one asterisk per character typed; past the field's width, its last width-1 after '…'."""
    n = len(password)
    return "*" * n if n <= width else "…" + "*" * (width - 1)


def backoff(failures):
    """Seconds the screen waits before the next try, on top of PAM's own delay: none for the first three wrong
    passwords, then 5, 10, 15 ... up to 30."""
    return 0 if failures < 3 else min(30, 5 * (failures - 2))


# --- greetd's socket -----------------------------------------------------------------------------------

class IpcError(Exception):
    pass


class Greetd:
    """One connection to greetd ($GREETD_SOCK): requests and answers as 4-byte length (native order) + JSON."""
    MAX = 1 << 20

    def __init__(self, path, timeout=120):
        if not path:
            raise IpcError("no GREETD_SOCK")
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.settimeout(timeout)
        try:
            self.s.connect(path)
        except OSError as e:
            self.s.close()
            raise IpcError(f"connect: {type(e).__name__}") from e

    def _recv(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.s.recv(n - len(buf))
            if not chunk:
                raise IpcError("greetd closed the socket")
            buf += chunk
        return buf

    def request(self, obj):
        data = json.dumps(obj).encode("utf-8")
        try:
            self.s.sendall(struct.pack("=I", len(data)) + data)
            (n,) = struct.unpack("=I", self._recv(4))
            if n > self.MAX:
                raise IpcError("answer too long")
            ans = json.loads(self._recv(n).decode("utf-8"))
        except (OSError, ValueError) as e:
            raise IpcError(type(e).__name__) from e
        if not isinstance(ans, dict) or ans.get("type") not in ("success", "error", "auth_message"):
            raise IpcError("unexpected answer")
        return ans

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


def login(ipc, user, password, cmd, notes=None):
    """The conversation with greetd for one try. Returns (outcome, detail):
    ("ok", None) the session will start when the screen exits; ("wrong", None) PAM refused the password;
    ("error", text) anything else (greetd's own words, never the password). A session left half-made is cancelled.
    notes: a list that gets PAM's info and error messages (shown on the screen)."""
    def cancel():
        try:
            ipc.request({"type": "cancel_session"})
        except IpcError:
            pass

    ans = ipc.request({"type": "create_session", "username": user})
    answered = False
    for _ in range(8):      # PAM asks few questions; a loop that never ends is greetd's fault, not the person's
        t = ans["type"]
        if t == "success":
            break
        if t == "error":
            cancel()
            if ans.get("error_type") == "auth_error":
                return "wrong", None
            return "error", str(ans.get("description") or "error")[:160]
        kind = ans.get("auth_message_type")
        if kind == "secret" and not answered:
            ans = ipc.request({"type": "post_auth_message_response", "response": password})
            answered = True
        elif kind in ("info", "error"):
            if notes is not None:
                notes.append(str(ans.get("auth_message") or "")[:160])
            ans = ipc.request({"type": "post_auth_message_response", "response": None})
        else:   # a visible question, or a second secret (a new password asked): not something this screen does
            cancel()
            return "error", str(ans.get("auth_message") or kind or "question")[:160]
    else:
        cancel()
        return "error", "too many questions"
    ans = ipc.request({"type": "start_session", "cmd": list(cmd), "env": []})
    if ans["type"] != "success":
        cancel()
        return "error", str(ans.get("description") or "start_session")[:160]
    return "ok", None


# --- The screen's sockets ------------------------------------------------------------------------------------------
# The screen and everything it starts (cage, foot) need Unix sockets (greetd, Wayland, logind, the journal) and netlink
# (udev for the keyboard and the card, nl80211 for the network's name), nothing else: a system-call filter (seccomp)
# makes any other socket fail with EAFNOSUPPORT, on top of the slice's IPAddressDeny=any. io_uring (a way around it)
# is refused; another architecture's calls too. Set once, before anything starts; children inherit it.

ARCH_X86_64, SECCOMP_ALLOW, SECCOMP_ERRNO = 0xC000003E, 0x7FFF0000, 0x00050000
SYS_SOCKET, SYS_IO_URING_SETUP = 41, 425
AF_UNIX, AF_NETLINK = 1, 16
ENOSYS, EAFNOSUPPORT = 38, 97
_LD, _JEQ, _JGE, _RET = 0x20, 0x15, 0x35, 0x06


def socket_filter():
    """The classic BPF program (x86_64) described above, as bytes for PR_SET_SECCOMP."""
    prog = [
        (_LD, 0, 0, 4),                                   # 0 architecture
        (_JEQ, 1, 0, ARCH_X86_64),                        # 1
        (_RET, 0, 0, SECCOMP_ERRNO | ENOSYS),             # 2 another architecture
        (_LD, 0, 0, 0),                                   # 3 call number
        (_JGE, 0, 1, 0x40000000),                         # 4 x32 calls
        (_RET, 0, 0, SECCOMP_ERRNO | ENOSYS),             # 5
        (_JEQ, 0, 1, SYS_IO_URING_SETUP),                 # 6
        (_RET, 0, 0, SECCOMP_ERRNO | ENOSYS),             # 7
        (_JEQ, 0, 4, SYS_SOCKET),                         # 8 not socket(): allowed
        (_LD, 0, 0, 16),                                  # 9 socket's family (first argument, low half)
        (_JEQ, 2, 0, AF_UNIX),                            # 10
        (_JEQ, 1, 0, AF_NETLINK),                         # 11
        (_RET, 0, 0, SECCOMP_ERRNO | EAFNOSUPPORT),       # 12
        (_RET, 0, 0, SECCOMP_ALLOW),                      # 13
    ]
    return b"".join(struct.pack("<HBBI", *i) for i in prog)


def restrict_sockets():
    """Applies socket_filter() to this process and its future children. Raises OSError when the kernel refuses."""
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    prog = socket_filter()
    buf = ctypes.create_string_buffer(prog, len(prog))

    class Fprog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]
    fprog = Fprog(len(prog) // 8, ctypes.addressof(buf))
    PR_SET_NO_NEW_PRIVS, PR_SET_SECCOMP, SECCOMP_MODE_FILTER = 38, 22, 2
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        e = ctypes.get_errno()
        raise OSError(e, "no_new_privs: " + os.strerror(e))
    if libc.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.byref(fprog), 0, 0) != 0:
        e = ctypes.get_errno()
        raise OSError(e, "seccomp: " + os.strerror(e))


# --- The network's name (the screen's bottom line) -----------------------------------------------------
# Read without the network itself and without D-Bus: the Wi-Fi network from the kernel's nl80211 (a generic netlink
# question any user may ask: NL80211_CMD_GET_INTERFACE carries the SSID the interface is joined to), the cable from
# /sys/class/net. The screen's user has no IP access at all (its slice: IPAddressDeny=any); netlink is not IP.

NETLINK_GENERIC = 16
GENL_ID_CTRL, CTRL_CMD_GETFAMILY, CTRL_ATTR_FAMILY_ID, CTRL_ATTR_FAMILY_NAME = 0x10, 3, 1, 2
NL80211_CMD_GET_INTERFACE, NL80211_ATTR_IFNAME, NL80211_ATTR_SSID = 5, 4, 52
NLM_F_REQUEST, NLM_F_DUMP, NLMSG_ERROR, NLMSG_DONE = 1, 0x300, 2, 3


def nl_attrs(data):
    """{type: bytes} of a run of netlink attributes (the nested flag dropped); stops at anything malformed."""
    out, i = {}, 0
    while i + 4 <= len(data):
        ln, typ = struct.unpack_from("=HH", data, i)
        if ln < 4 or i + ln > len(data):
            break
        out[typ & 0x3fff] = data[i + 4:i + ln]
        i += (ln + 3) & ~3
    return out


def nl_attr(typ, payload):
    ln = 4 + len(payload)
    return struct.pack("=HH", ln, typ) + payload + b"\0" * (((ln + 3) & ~3) - ln)


def nl_messages(data):
    """(type, payload after the 16-byte header) of each netlink message in one datagram."""
    i = 0
    while i + 16 <= len(data):
        ln, typ = struct.unpack_from("=IH", data, i)
        if ln < 16 or i + ln > len(data):
            break
        yield typ, data[i + 16:i + ln]
        i += (ln + 3) & ~3


def _nl_ask(s, typ, flags, cmd, attrs, seq):
    body = struct.pack("=BBH", cmd, 1, 0) + attrs
    s.send(struct.pack("=IHHII", 16 + len(body), typ, NLM_F_REQUEST | flags, seq, 0) + body)
    msgs = []
    while True:
        data = s.recv(65536)
        done = False
        for t, payload in nl_messages(data):
            if t == NLMSG_DONE:
                done = True
            elif t == NLMSG_ERROR:
                if struct.unpack_from("=i", payload)[0] != 0:
                    raise OSError("netlink error")
                done = True
            else:
                msgs.append(payload[4:])        # after the genl header
        if done or not (flags & NLM_F_DUMP):
            return msgs


def wifi_ssids(timeout=2.0):
    """The SSIDs the Wi-Fi interfaces are joined to (bytes), [] without Wi-Fi or on any error."""
    try:
        s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, NETLINK_GENERIC)
    except (OSError, AttributeError):
        return []
    try:
        s.settimeout(timeout)
        s.bind((0, 0))
        fam = _nl_ask(s, GENL_ID_CTRL, 0, CTRL_CMD_GETFAMILY, nl_attr(CTRL_ATTR_FAMILY_NAME, b"nl80211\0"), 1)
        fid = nl_attrs(fam[0]).get(CTRL_ATTR_FAMILY_ID) if fam else None
        if not fid:
            return []
        (fid,) = struct.unpack("=H", fid[:2])
        return [a[NL80211_ATTR_SSID] for a in map(nl_attrs, _nl_ask(s, fid, NLM_F_DUMP, NL80211_CMD_GET_INTERFACE,
                                                                     b"", 2)) if a.get(NL80211_ATTR_SSID)]
    except (OSError, struct.error, IndexError):
        return []
    finally:
        s.close()


def cable_up(sysnet="/sys/class/net"):
    """An Ethernet interface with its cable in (not loopback, not Wi-Fi, not virtual)."""
    try:
        names = sorted(os.listdir(sysnet))
    except OSError:
        return False
    for n in names:
        d = os.path.join(sysnet, n)
        if n == "lo" or os.path.exists(os.path.join(d, "wireless")) or not os.path.exists(os.path.join(d, "device")):
            continue
        try:
            with open(os.path.join(d, "type")) as f:
                if f.read().strip() != "1":
                    continue
            with open(os.path.join(d, "carrier")) as f:
                if f.read().strip() == "1":
                    return True
        except OSError:
            continue
    return False


def ssid_text(raw):
    """An SSID as shown: printable characters only, at most 32."""
    text = raw.decode("utf-8", "replace")
    return "".join(c for c in text if c.isprintable())[:32]


def network_label(lang, ssids=None, cable=None):
    w = words(lang)
    ssids = wifi_ssids() if ssids is None else ssids
    for raw in ssids:
        name = ssid_text(raw)
        if name:
            return "Wi-Fi: " + name
    if cable_up() if cable is None else cable:
        return w["cable"]
    return w["nonet"]


# --- Who logs in ---------------------------------------------------------------------------------------
# The people the screen lists: multiuser.people() (members of osyr-people with a person's uid, sorted by uid), read
# from /etc/passwd and /etc/group (readable by the screen's user), never from a home. Read at each round of the
# screen and again every few seconds while it is up (osyr-greeter PEOPLE_EVERY), so a person added or removed with
# osyr people shows without a restart; a reading that finds nobody leaves the list as it was. When it finds nobody, the list osyr-getty
# wrote (multiuser.LOGIN_USERS: the same, or the names install.conf gives on a machine whose accounts lost the group).
USER_NAME = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
USERS_MAX = 64


def login_users(path=None, passwd_file="/etc/passwd", group_file="/etc/group"):
    from . import multiuser as mu
    names = [n for n, _ in mu.people(passwd_file, group_file)]
    if names:
        return names[:USERS_MAX]
    path = path or os.environ.get("OSYR_LOGIN_USERS") or mu.LOGIN_USERS
    out = []
    try:
        with open(path, encoding="ascii") as f:
            for line in f.read(64 * USERS_MAX).splitlines():
                name = line.strip()
                if USER_NAME.fullmatch(name) and name not in out:
                    out.append(name)
    except (OSError, UnicodeDecodeError):
        pass
    return out[:USERS_MAX]


# --- The text consoles around a login --------------------------------------------------------------------
# In the screen's language (the machine's look: the mirror, else /etc/locale.conf), plain text on tty1.

CONSOLE_WORDS = {
    "en": {
        "locked_title": "Your home could not be opened",
        "locked_body": "Your files stay locked. If you forgot your password, log out and pick \"Forgot your "
                       "password?\" on the login screen to use your recovery phrase. Otherwise ask an administrator "
                       "of this computer.",
        "logout_enter": "Press Enter to log out.",
        "must_title": "Choose your own password",
        "must_body": "An administrator set your password. Choose a new one that only you know: it also locks your "
                     "files. At least 12 characters. Leave it empty to log out.",
        "current": "Current password: ", "new": "New password: ", "again": "New password again: ",
        "mismatch": "The two new passwords are not the same.",
        "weak": "That password is too easy to guess: use at least 12 characters, not a common word or your name.",
        "bad": "The current password is wrong.", "rate": "Too many tries: wait a minute and try again.",
        "changed": "Password changed.",
        "same": "That is your current password: choose a different one, one that only you know.",
        "phrase_due": 'Your recovery phrase is not finished: type your password to make your own new one (the old '
                      'one stops working). Leave it empty to do it at your next login.',
        "your_password": 'Your password: ',
        "not_changed": "The password could not be changed ({code}). You can change it later with passwd.",
        "rec_title": "Forgot your password",
        "rec_body": "You need your recovery phrase: the 14 groups of letters and numbers shown when your account was "
                    "made. Leave the name empty to go back to the login screen.",
        "name": "Your user name: ", "phrase": "Recovery phrase: ",
        "no_person": "There is no person with that name.",
        "typo": "That is not a whole recovery phrase: check the 14 groups and type it again.",
        "rec_bad": "That recovery phrase does not open this person's home.",
        "no_keyfile": "This person's home cannot be recovered here: ask an administrator.",
        "rec_done": "Your new password is ready.",
        "failed": "Something went wrong ({code}). Ask an administrator.",
        "back_enter": "Press Enter to go back to the login screen.",
    },
    "es": {
        "locked_title": "No se pudo abrir tu carpeta personal",
        "locked_body": "Tus archivos siguen cerrados. Si has olvidado tu contraseña, sal y elige \"¿Has olvidado tu "
                       "contraseña?\" en la pantalla de entrada para usar tu frase de recuperación. Si no, pide ayuda "
                       "a un administrador de este ordenador.",
        "logout_enter": "Pulsa Intro para salir.",
        "must_title": "Elige tu propia contraseña",
        "must_body": "Un administrador puso tu contraseña. Elige una nueva que solo tú sepas: también cierra tus "
                     "archivos. Al menos 12 caracteres. Déjala vacía para salir.",
        "current": "Contraseña actual: ", "new": "Contraseña nueva: ", "again": "Repite la contraseña nueva: ",
        "mismatch": "Las dos contraseñas nuevas no son iguales.",
        "weak": "Esa contraseña es demasiado fácil de adivinar: usa al menos 12 caracteres, que no sea una palabra "
                "corriente ni tu nombre.",
        "bad": "La contraseña actual no es correcta.", "rate": "Demasiados intentos: espera un minuto y vuelve a probar.",
        "changed": "Contraseña cambiada.",
        "same": "Esa es tu contraseña actual: elige otra distinta que solo tú sepas.",
        "phrase_due": 'Tu frase de recuperación no está terminada: escribe tu contraseña para hacer una nueva tuya '
                      '(la anterior deja de funcionar). Déjala vacía para hacerlo en tu próxima entrada.',
        "your_password": 'Tu contraseña: ',
        "not_changed": "No se pudo cambiar la contraseña ({code}). Puedes cambiarla después con passwd.",
        "rec_title": "Has olvidado tu contraseña",
        "rec_body": "Necesitas tu frase de recuperación: los 14 grupos de letras y números que se mostraron al crear "
                    "tu cuenta. Deja el nombre vacío para volver a la pantalla de entrada.",
        "name": "Tu nombre de usuario: ", "phrase": "Frase de recuperación: ",
        "no_person": "No hay ninguna persona con ese nombre.",
        "typo": "Eso no es una frase de recuperación completa: revisa los 14 grupos y escríbela otra vez.",
        "rec_bad": "Esa frase de recuperación no abre la carpeta de esta persona.",
        "no_keyfile": "La carpeta de esta persona no se puede recuperar aquí: pide ayuda a un administrador.",
        "rec_done": "Tu contraseña nueva está lista.",
        "failed": "Algo ha fallado ({code}). Pide ayuda a un administrador.",
        "back_enter": "Pulsa Intro para volver a la pantalla de entrada.",
    },
    "fr": {
        "locked_title": "Votre dossier personnel n'a pas pu être ouvert",
        "locked_body": "Vos fichiers restent verrouillés. Si vous avez oublié votre mot de passe, déconnectez-vous et "
                       "choisissez « Mot de passe oublié ? » sur l'écran de connexion pour utiliser votre phrase de "
                       "récupération. Sinon, demandez à un administrateur de cet ordinateur.",
        "logout_enter": "Appuyez sur Entrée pour vous déconnecter.",
        "must_title": "Choisissez votre propre mot de passe",
        "must_body": "Un administrateur a défini votre mot de passe. Choisissez-en un nouveau que vous seul "
                     "connaissez : il verrouille aussi vos fichiers. Au moins 12 caractères. Laissez vide pour vous "
                     "déconnecter.",
        "current": "Mot de passe actuel : ", "new": "Nouveau mot de passe : ",
        "again": "Nouveau mot de passe, encore : ",
        "mismatch": "Les deux nouveaux mots de passe ne sont pas identiques.",
        "weak": "Ce mot de passe est trop facile à deviner : au moins 12 caractères, ni un mot courant ni votre nom.",
        "bad": "Le mot de passe actuel est incorrect.", "rate": "Trop d'essais : attendez une minute et réessayez.",
        "changed": "Mot de passe changé.",
        "same": "C'est votre mot de passe actuel : choisissez-en un autre que vous seul connaissez.",
        "phrase_due": "Votre phrase de récupération n'est pas terminée : tapez votre mot de passe pour en créer une "
                      "nouvelle à vous (l'ancienne ne marche plus). Laissez-le vide pour le faire à votre prochaine "
                      'connexion.',
        "your_password": 'Votre mot de passe : ',
        "not_changed": "Le mot de passe n'a pas pu être changé ({code}). Vous pourrez le changer plus tard avec passwd.",
        "rec_title": "Mot de passe oublié",
        "rec_body": "Il vous faut votre phrase de récupération : les 14 groupes de lettres et de chiffres affichés à la "
                    "création de votre compte. Laissez le nom vide pour revenir à l'écran de connexion.",
        "name": "Votre nom d'utilisateur : ", "phrase": "Phrase de récupération : ",
        "no_person": "Il n'y a personne de ce nom.",
        "typo": "Ce n'est pas une phrase de récupération complète : vérifiez les 14 groupes et retapez-la.",
        "rec_bad": "Cette phrase de récupération n'ouvre pas le dossier de cette personne.",
        "no_keyfile": "Le dossier de cette personne ne peut pas être récupéré ici : demandez à un administrateur.",
        "rec_done": "Votre nouveau mot de passe est prêt.",
        "failed": "Un problème est survenu ({code}). Demandez à un administrateur.",
        "back_enter": "Appuyez sur Entrée pour revenir à l'écran de connexion.",
    },
    "ca": {
        "locked_title": "No s'ha pogut obrir la teva carpeta personal",
        "locked_body": "Els teus fitxers continuen tancats. Si has oblidat la contrasenya, surt i tria \"Has oblidat "
                       "la contrasenya?\" a la pantalla d'entrada per fer servir la frase de recuperació. Si no, "
                       "demana ajuda a un administrador d'aquest ordinador.",
        "logout_enter": "Prem Retorn per sortir.",
        "must_title": "Tria la teva pròpia contrasenya",
        "must_body": "Un administrador ha posat la teva contrasenya. Tria'n una de nova que només sàpigues tu: també "
                     "tanca els teus fitxers. Com a mínim 12 caràcters. Deixa-la buida per sortir.",
        "current": "Contrasenya actual: ", "new": "Contrasenya nova: ", "again": "Repeteix la contrasenya nova: ",
        "mismatch": "Les dues contrasenyes noves no són iguals.",
        "weak": "Aquesta contrasenya és massa fàcil d'endevinar: fes servir com a mínim 12 caràcters, que no sigui "
                "una paraula corrent ni el teu nom.",
        "bad": "La contrasenya actual no és correcta.", "rate": "Massa intents: espera un minut i torna-ho a provar.",
        "changed": "Contrasenya canviada.",
        "same": "Aquesta és la teva contrasenya actual: tria'n una altra que només sàpigues tu.",
        "phrase_due": 'La teva frase de recuperació no està acabada: escriu la teva contrasenya per fer-ne una de '
                      "nova teva (l'anterior deixa de funcionar). Deixa-la buida per fer-ho a la propera entrada.",
        "your_password": 'La teva contrasenya: ',
        "not_changed": "No s'ha pogut canviar la contrasenya ({code}). La pots canviar després amb passwd.",
        "rec_title": "Has oblidat la contrasenya",
        "rec_body": "Necessites la frase de recuperació: els 14 grups de lletres i números que es van mostrar en crear "
                    "el teu compte. Deixa el nom buit per tornar a la pantalla d'entrada.",
        "name": "El teu nom d'usuari: ", "phrase": "Frase de recuperació: ",
        "no_person": "No hi ha cap persona amb aquest nom.",
        "typo": "Això no és una frase de recuperació completa: revisa els 14 grups i torna-la a escriure.",
        "rec_bad": "Aquesta frase de recuperació no obre la carpeta d'aquesta persona.",
        "no_keyfile": "La carpeta d'aquesta persona no es pot recuperar aquí: demana ajuda a un administrador.",
        "rec_done": "La teva contrasenya nova està a punt.",
        "failed": "Alguna cosa ha fallat ({code}). Demana ajuda a un administrador.",
        "back_enter": "Prem Retorn per tornar a la pantalla d'entrada.",
    },
    "de": {
        "locked_title": "Dein persönlicher Ordner konnte nicht geöffnet werden",
        "locked_body": "Deine Dateien bleiben verschlossen. Wenn du dein Passwort vergessen hast, melde dich ab und "
                       "wähle auf dem Anmeldebildschirm „Passwort vergessen?“, um deinen Wiederherstellungssatz zu "
                       "verwenden. Sonst frag eine Administratorin oder einen Administrator dieses Computers.",
        "logout_enter": "Enter drücken, um dich abzumelden.",
        "must_title": "Wähle dein eigenes Passwort",
        "must_body": "Dein Passwort wurde von der Administration gesetzt. Wähle ein neues, das nur du kennst: es "
                     "verschließt auch deine Dateien. Mindestens 12 Zeichen. Leer lassen, um dich abzumelden.",
        "current": "Aktuelles Passwort: ", "new": "Neues Passwort: ", "again": "Neues Passwort wiederholen: ",
        "mismatch": "Die beiden neuen Passwörter sind nicht gleich.",
        "weak": "Dieses Passwort ist zu leicht zu erraten: mindestens 12 Zeichen, kein gängiges Wort und nicht dein "
                "Name.",
        "bad": "Das aktuelle Passwort ist falsch.", "rate": "Zu viele Versuche: eine Minute warten und erneut versuchen.",
        "changed": "Passwort geändert.",
        "same": "Das ist dein aktuelles Passwort: wähle ein anderes, das nur du kennst.",
        "phrase_due": 'Dein Wiederherstellungssatz ist nicht fertig: gib dein Passwort ein, um einen neuen eigenen '
                      'zu erstellen (der alte gilt dann nicht mehr). Leer lassen, um es bei der nächsten Anmeldung '
                      'zu tun.',
        "your_password": 'Dein Passwort: ',
        "not_changed": "Das Passwort konnte nicht geändert werden ({code}). Du kannst es später mit passwd ändern.",
        "rec_title": "Passwort vergessen",
        "rec_body": "Du brauchst deinen Wiederherstellungssatz: die 14 Gruppen aus Buchstaben und Ziffern, die beim "
                    "Anlegen deines Kontos gezeigt wurden. Lass den Namen leer, um zum Anmeldebildschirm "
                    "zurückzukehren.",
        "name": "Dein Benutzername: ", "phrase": "Wiederherstellungssatz: ",
        "no_person": "Es gibt keine Person mit diesem Namen.",
        "typo": "Das ist kein vollständiger Wiederherstellungssatz: prüfe die 14 Gruppen und gib ihn erneut ein.",
        "rec_bad": "Dieser Wiederherstellungssatz öffnet den Ordner dieser Person nicht.",
        "no_keyfile": "Der Ordner dieser Person kann hier nicht wiederhergestellt werden: frag die Administration.",
        "rec_done": "Dein neues Passwort ist bereit.",
        "failed": "Etwas ist schiefgegangen ({code}). Frag die Administration.",
        "back_enter": "Enter drücken, um zum Anmeldebildschirm zurückzukehren.",
    },
    "it": {
        "locked_title": "Non è stato possibile aprire la tua cartella personale",
        "locked_body": "I tuoi file restano chiusi. Se hai dimenticato la password, esci e scegli \"Password "
                       "dimenticata?\" nella schermata di accesso per usare la tua frase di recupero. Altrimenti "
                       "chiedi a un amministratore di questo computer.",
        "logout_enter": "Premi Invio per uscire.",
        "must_title": "Scegli la tua password",
        "must_body": "Un amministratore ha impostato la tua password. Scegline una nuova che conosci solo tu: chiude "
                     "anche i tuoi file. Almeno 12 caratteri. Lasciala vuota per uscire.",
        "current": "Password attuale: ", "new": "Nuova password: ", "again": "Ripeti la nuova password: ",
        "mismatch": "Le due nuove password non sono uguali.",
        "weak": "Questa password è troppo facile da indovinare: almeno 12 caratteri, non una parola comune né il tuo "
                "nome.",
        "bad": "La password attuale è errata.", "rate": "Troppi tentativi: attendi un minuto e riprova.",
        "changed": "Password cambiata.",
        "same": "Questa è la tua password attuale: scegline un'altra che conosci solo tu.",
        "phrase_due": 'La tua frase di recupero non è finita: scrivi la tua password per crearne una nuova tua (la '
                      'vecchia smette di funzionare). Lasciala vuota per farlo al prossimo accesso.',
        "your_password": 'La tua password: ',
        "not_changed": "Non è stato possibile cambiare la password ({code}). Puoi cambiarla più tardi con passwd.",
        "rec_title": "Password dimenticata",
        "rec_body": "Ti serve la frase di recupero: i 14 gruppi di lettere e numeri mostrati quando è stato creato il "
                    "tuo account. Lascia vuoto il nome per tornare alla schermata di accesso.",
        "name": "Il tuo nome utente: ", "phrase": "Frase di recupero: ",
        "no_person": "Non c'è nessuna persona con questo nome.",
        "typo": "Questa non è una frase di recupero completa: controlla i 14 gruppi e scrivila di nuovo.",
        "rec_bad": "Questa frase di recupero non apre la cartella di questa persona.",
        "no_keyfile": "La cartella di questa persona non si può recuperare qui: chiedi a un amministratore.",
        "rec_done": "La tua nuova password è pronta.",
        "failed": "Qualcosa non ha funzionato ({code}). Chiedi a un amministratore.",
        "back_enter": "Premi Invio per tornare alla schermata di accesso.",
    },
    "pt": {
        "locked_title": "Não foi possível abrir a tua pasta pessoal",
        "locked_body": "Os teus ficheiros continuam fechados. Se esqueceste a palavra-passe, sai e escolhe "
                       "\"Esqueceste a palavra-passe?\" no ecrã de entrada para usar a tua frase de recuperação. Caso "
                       "contrário, pede ajuda a um administrador deste computador.",
        "logout_enter": "Prime Enter para sair.",
        "must_title": "Escolhe a tua própria palavra-passe",
        "must_body": "Um administrador definiu a tua palavra-passe. Escolhe uma nova que só tu conheças: também fecha "
                     "os teus ficheiros. Pelo menos 12 caracteres. Deixa-a vazia para sair.",
        "current": "Palavra-passe atual: ", "new": "Nova palavra-passe: ", "again": "Repete a nova palavra-passe: ",
        "mismatch": "As duas novas palavras-passe não são iguais.",
        "weak": "Essa palavra-passe é demasiado fácil de adivinhar: usa pelo menos 12 caracteres, sem ser uma palavra "
                "comum nem o teu nome.",
        "bad": "A palavra-passe atual está errada.", "rate": "Demasiadas tentativas: espera um minuto e tenta de novo.",
        "changed": "Palavra-passe alterada.",
        "same": "Essa é a tua palavra-passe atual: escolhe outra diferente que só tu conheças.",
        "phrase_due": 'A tua frase de recuperação não está terminada: escreve a tua palavra-passe para criar uma '
                      'nova tua (a antiga deixa de funcionar). Deixa-a vazia para o fazer na próxima entrada.',
        "your_password": 'A tua palavra-passe: ',
        "not_changed": "Não foi possível alterar a palavra-passe ({code}). Podes alterá-la depois com passwd.",
        "rec_title": "Esqueceste a palavra-passe",
        "rec_body": "Precisas da tua frase de recuperação: os 14 grupos de letras e números mostrados quando a tua "
                    "conta foi criada. Deixa o nome vazio para voltar ao ecrã de entrada.",
        "name": "O teu nome de utilizador: ", "phrase": "Frase de recuperação: ",
        "no_person": "Não há nenhuma pessoa com esse nome.",
        "typo": "Isso não é uma frase de recuperação completa: verifica os 14 grupos e escreve-a de novo.",
        "rec_bad": "Essa frase de recuperação não abre a pasta desta pessoa.",
        "no_keyfile": "A pasta desta pessoa não pode ser recuperada aqui: pede ajuda a um administrador.",
        "rec_done": "A tua nova palavra-passe está pronta.",
        "failed": "Algo correu mal ({code}). Pede ajuda a um administrador.",
        "back_enter": "Prime Enter para voltar ao ecrã de entrada.",
    },
}


def console_words(lang=None):
    if lang is None:
        try:
            lang = screen_look()[0]["lang"]
        except Exception:  # noqa: BLE001 (the words never stop a console)
            lang = "en"
    return CONSOLE_WORDS.get(lang, CONSOLE_WORDS["en"])


def console_log(msg, err=False):
    """One line to the journal (tag osyr-login); never a secret."""
    import syslog
    try:
        syslog.openlog("osyr-login", 0, syslog.LOG_AUTH)
        syslog.syslog(syslog.LOG_ERR if err else syslog.LOG_INFO, msg)
    except OSError:
        pass


class Console:
    """A plain text console: questions on `out`, answers from `inp`; secrets typed without echo on a terminal.
    No answer within `timeout` seconds (0: none), or the end of the input, is None."""

    def __init__(self, inp=None, out=None, timeout=0):
        import sys
        self.inp, self.out, self.timeout = inp or sys.stdin, out or sys.stdout, timeout

    def say(self, text=""):
        self.out.write(text + "\n")
        self.out.flush()

    def ask(self, prompt, secret=False):
        import signal
        # Echo off BEFORE the prompt is shown, as getpass does: anything typed once the prompt is on the screen is
        # neither shown nor lost (16 Dec 2026: the prompt first and then TCSAFLUSH dropped what a fast typist or a test
        # typed in between). What was typed before the prompt appeared is discarded (TCSAFLUSH), so it never becomes
        # the password unseen.
        old_attr = fd = None
        try:
            if secret and self.inp.isatty():
                import termios
                fd = self.inp.fileno()
                old_attr = termios.tcgetattr(fd)
                new = termios.tcgetattr(fd)
                new[3] &= ~termios.ECHO
                termios.tcsetattr(fd, termios.TCSAFLUSH, new)
        except (OSError, ValueError, AttributeError):
            old_attr = None
        self.out.write(prompt)
        self.out.flush()

        def late(_sig, _frame):
            raise TimeoutError
        prev = None
        if self.timeout:
            prev = signal.signal(signal.SIGALRM, late)
            signal.alarm(self.timeout)
        try:
            line = self.inp.readline()
        except (TimeoutError, OSError, KeyboardInterrupt):
            line = ""
        finally:
            if self.timeout:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, prev)
            if old_attr is not None:
                import termios
                termios.tcsetattr(fd, termios.TCSAFLUSH, old_attr)
                self.out.write("\n")
                self.out.flush()
        if not line:
            return None
        return line.rstrip("\r\n")


def locked_main(inp=None, out=None, lang=None, timeout=600):
    """osyr-session --locked-home: the person's home did not open (osyr-homekey open refused it, the PAM module set
    OSYR_HOME_LOCKED=1 and the session opened anyway). Says why and what to do, then logs out. Nothing from the
    person's home runs."""
    w = console_words(lang)
    c = Console(inp, out, timeout)
    console_log("session with a locked home: the notice shown, nothing run from the home", err=True)
    c.say("\033[0m\033[H\033[2J")
    c.say(w["locked_title"])
    c.say()
    c.say(w["locked_body"])
    c.say()
    c.ask(w["logout_enter"])
    return 0


def _new_password(c, w):
    """The new password typed twice; None to stop; "" when they differ or it is too short (said)."""
    from . import multiuser as mu
    new = c.ask(w["new"], secret=True)
    if not new:
        return None
    if c.ask(w["again"], secret=True) != new:
        c.say(w["mismatch"])
        return ""
    if len(new) < mu.PASSWORD_MIN_LEN:
        c.say(w["weak"])
        return ""
    return new


class PhraseIO:
    """people.confirm_phrase's questions on a login Console (its timeout kept): no answer is the end of the input."""

    def __init__(self, c):
        self.c = c

    def say(self, text=""):
        self.c.say(text)

    def ask(self, prompt):
        line = self.c.ask(prompt)
        if line is None:
            raise EOFError
        return line

    def clear(self):
        self.c.out.write("\033[H\033[2J\033[3J")
        self.c.out.flush()


def forced_change_main(helper=None, inp=None, out=None, lang=None, timeout=600, tries=5):
    """The first login of a person an administrator made or reset (osyr-homekey's must_change: the PAM module says
    it in OSYR_MUST_CHANGE=1): a new password through `sudo -n osyr-homekey passwd` (old and new on its stdin; it
    re-wraps the home's key, runs chpasswd, replaces the recovery phrase the administrator saw and clears the flag,
    all in one write; the same password again is refused), then the person's own new phrase, shown once and two
    groups typed back (people.own_phrase_step). 0: changed, or the change is not possible here (said: the session
    goes on); 1: the person left it empty or ran out of tries (the session ends)."""
    from . import multiuser as mu
    from . import people
    w = console_words(lang)
    c = Console(inp, out, timeout)
    c.say(w["must_title"])
    c.say()
    c.say(w["must_body"])
    for _ in range(tries):
        c.say()
        old = c.ask(w["current"], secret=True)
        if not old:
            console_log("forced password change: left empty, logging out")
            return 1
        new = _new_password(c, w)
        if new is None:
            console_log("forced password change: left empty, logging out")
            return 1
        if not new:
            continue
        if new == old:
            c.say(w["same"])
            continue
        # (before the helper: a phrase it makes that nobody sees, a power cut or Ctrl+D, is made again next login)
        people.mark_phrase_due()
        res, phrase = mu.call_helper("passwd", (), [old, new], helper=helper, sudo=True)
        code = res.get("code")
        console_log(f"forced password change: {code}", err=code != "OK")
        if code == "OK":
            c.say(w["changed"])
            step = people.own_phrase_step(PhraseIO(c), _me(), phrase=phrase, password=new,
                                          call=lambda pw: mu.call_helper("recovery", (), (pw,), helper=helper,
                                                                         sudo=True))
            phrase = None
            console_log(f"own recovery phrase: {step}", err=step != "OK")
            return 0
        if code in ("BAD_SECRET", "RATE_LIMITED", "WEAK_PASSWORD", "SAME_PASSWORD"):
            c.say(w[{"BAD_SECRET": "bad", "RATE_LIMITED": "rate", "WEAK_PASSWORD": "weak",
                     "SAME_PASSWORD": "same"}[code]])
            continue
        c.say(w["not_changed"].format(code=code))
        return 0
    return 1


def _me():
    import pwd
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return os.environ.get("USER") or "your"


def phrase_due_main(helper=None, inp=None, out=None, lang=None, timeout=600, tries=3):
    """A recovery phrase still owed (people.PHRASE_DUE: a first password change whose new phrase was not typed back,
    a power cut, Ctrl+D): the password, then `osyr-homekey recovery` makes a new one, shown once and two groups typed
    back. Never ends the session: left empty, it is asked again at the next login. Always 0."""
    from . import multiuser as mu
    from . import people
    w = console_words(lang)
    c = Console(inp, out, timeout)
    c.say()
    c.say(w["phrase_due"])
    for _ in range(tries):
        pw = c.ask(w["your_password"], secret=True)
        if not pw:
            console_log("recovery phrase still owed: left for the next login")
            return 0
        step = people.own_phrase_step(PhraseIO(c), _me(), password=pw,
                                      call=lambda p: mu.call_helper("recovery", (), (p,), helper=helper, sudo=True))
        pw = None
        console_log(f"recovery phrase still owed: {step}", err=step != "OK")
        if step in ("BAD_SECRET", "RATE_LIMITED"):
            c.say(w["bad" if step == "BAD_SECRET" else "rate"])
            continue
        if step not in ("OK", "PHRASE_NOT_CONFIRMED"):
            c.say(w["failed"].format(code=step))
        return 0
    return 0


def recover_account_ok(user, service=None):
    """(ok, detail): may this account be recovered? PAM's account stack of the narrow service osyr-recover (a person in
    osyr-people, not locked by faillock, not locked or expired in shadow), asked with pam_acct_mgmt only: nobody
    authenticates through it, the recovery phrase is checked by osyr-homekey recover. Root only (the console runs
    as root). Anything that cannot be asked is a refusal."""
    import ctypes
    import ctypes.util
    from . import multiuser as mu
    service = service or mu.RECOVER_SERVICE

    class Msg(ctypes.Structure):
        _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]

    class Resp(ctypes.Structure):
        _fields_ = [("resp", ctypes.c_char_p), ("resp_retcode", ctypes.c_int)]
    conv_t = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(Msg)),
                              ctypes.POINTER(ctypes.POINTER(Resp)), ctypes.c_void_p)

    class Conv(ctypes.Structure):
        _fields_ = [("conv", conv_t), ("appdata_ptr", ctypes.c_void_p)]
    try:
        pam = ctypes.CDLL(ctypes.util.find_library("pam") or "libpam.so.0")
    except OSError as e:
        return False, f"no libpam: {e}"
    pam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(Conv), ctypes.POINTER(ctypes.c_void_p)]
    pam.pam_acct_mgmt.argtypes = [ctypes.c_void_p, ctypes.c_int]
    pam.pam_end.argtypes = [ctypes.c_void_p, ctypes.c_int]
    pam.pam_strerror.argtypes = [ctypes.c_void_p, ctypes.c_int]
    pam.pam_strerror.restype = ctypes.c_char_p
    conv = Conv(conv_t(lambda n, m, r, d: 19), None)        # PAM_CONV_ERR: this service asks nothing
    handle = ctypes.c_void_p()
    rc = pam.pam_start(service.encode(), user.encode(), ctypes.byref(conv), ctypes.byref(handle))
    if rc != 0:
        return False, f"pam_start {rc}"
    try:
        rc = pam.pam_acct_mgmt(handle, 0)
        detail = (pam.pam_strerror(handle, rc) or b"").decode(errors="replace")
    finally:
        pam.pam_end(handle, rc)
    return rc == 0, detail


FAILLOCK = "/usr/sbin/faillock"


def reset_faillock(name):
    """The person's failed-login count cleared (pam_faillock) once a recovery gave them a new password: the wrong
    tries of the forgotten one must not lock the new one out. A failure is logged, never shown."""
    import subprocess
    try:
        p = subprocess.run([FAILLOCK, "--user", name, "--reset"], capture_output=True, text=True, timeout=10,
                           env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
        if p.returncode != 0:
            console_log(f"recovery console: {name}: faillock --reset said {p.returncode}", err=True)
    except (OSError, subprocess.SubprocessError) as e:
        console_log(f"recovery console: {name}: faillock --reset failed: {type(e).__name__}", err=True)


def recover_console(helper=None, inp=None, out=None, lang=None, timeout=300, tries=3, people=None,
                    account_ok=None):
    """The "Forgot your password?" console (osyr-getty runs it as root on tty1 after the screen asked for it): the
    person's user name, their recovery phrase and a new password go to `osyr-homekey recover` on its stdin (it is
    rate-limited per person) once PAM's osyr-recover account stack accepts the account (recover_account_ok; the
    tests give account_ok). Then back to the login screen. Logs the name and the result, never a secret."""
    from . import multiuser as mu
    w = console_words(lang)
    c = Console(inp, out, timeout)
    names = [n for n, _ in mu.people()] if people is None else list(people)
    c.say(w["rec_title"])
    c.say()
    c.say(w["rec_body"])
    for _ in range(tries):
        c.say()
        name = (c.ask(w["name"]) or "").strip()
        if not name:
            return 0
        if name not in names:
            c.say(w["no_person"])
            continue
        ok, why = (account_ok or recover_account_ok)(name)
        if not ok:
            console_log(f"recovery console: {name}: refused by PAM account ({why})", err=True)
            c.say(w["failed"].format(code="ACCOUNT_LOCKED"))
            continue
        phrase = c.ask(w["phrase"], secret=True)
        if not phrase:
            return 0
        try:
            mu.secret_of(phrase)
        except ValueError:
            c.say(w["typo"])
            continue
        new = _new_password(c, w)
        if new is None:
            return 0
        if not new:
            continue
        res, _ = mu.call_helper("recover", (), [name, phrase, new], helper=helper)
        code = res.get("code")
        console_log(f"recovery console: {name}: {code}", err=code != "OK")
        if code == "OK":
            reset_faillock(name)
            c.say(w["rec_done"])
            c.ask(w["back_enter"])
            return 0
        key = {"BAD_SECRET": "rec_bad", "RATE_LIMITED": "rate", "WEAK_PASSWORD": "weak", "NO_KEYFILE": "no_keyfile",
               "NOT_A_PERSON": "no_keyfile"}.get(code)
        c.say(w[key] if key else w["failed"].format(code=code))
        if code == "RATE_LIMITED":
            break
    c.ask(w["back_enter"])
    return 1


SYNC_PROGRAM = "/usr/lib/osyr/osyr-login-sync"


def sync_later(why):
    """After a change of the look, the accent, the high contrast or the keyboard: the mirror written in the
    background (the command does not wait for sudo). Nothing where the program is not installed (the tests)."""
    import subprocess
    if not os.path.exists(SYNC_PROGRAM) or os.environ.get("OSYR_LOGIN_SYNC") == "0":
        return False
    try:
        subprocess.Popen([SYNC_PROGRAM, why], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


# --- The bottom line: the version and the date ------------------------------------------------------------
VERSION_SHAPE = re.compile(r"\d+\.\d+\.\d+")


def osyr_version(changes=None, build_info=None):
    """"OSYR 0.52.0": the version `osyr version` shows (the newest entry of the changes the system carries, else
    VERSION= of /etc/osyr/build-info, which osyr-version-sync keeps equal at every start); "OSYR" if neither says."""
    changes = changes or os.environ.get("OSYR_CHANGES") or "/usr/share/osyr/changes.md"
    build_info = build_info or os.environ.get("OSYR_BUILD_INFO") or "/etc/osyr/build-info"
    try:
        with open(changes, encoding="utf-8") as f:
            for line in f:
                if line.startswith("## "):
                    m = VERSION_SHAPE.fullmatch(line[3:].split(" — ")[0].strip().lstrip("v"))
                    if m:
                        return "OSYR " + m.group(0)
                    break
    except (OSError, UnicodeDecodeError):
        pass
    try:
        with open(build_info, encoding="utf-8") as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k == "VERSION" and VERSION_SHAPE.fullmatch(v.strip('"')):
                    return "OSYR " + v.strip('"')
    except (OSError, UnicodeDecodeError):
        pass
    return "OSYR"


# The date in the person's language from these tables, not from the C library's locales (which a system may lack)
DAYS = {
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"),
    "fr": ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"),
    "ca": ("dilluns", "dimarts", "dimecres", "dijous", "divendres", "dissabte", "diumenge"),
    "de": ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"),
    "it": ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"),
    "pt": ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"),
}
MONTHS = {
    "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"),
    "es": ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
           "noviembre", "diciembre"),
    "fr": ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
           "novembre", "décembre"),
    "ca": ("gener", "febrer", "març", "abril", "maig", "juny", "juliol", "agost", "setembre", "octubre",
           "novembre", "desembre"),
    "de": ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
           "November", "Dezember"),
    "it": ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
           "novembre", "dicembre"),
    "pt": ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
           "novembro", "dezembro"),
}


def date_text(lang, lt):
    """'14:32 · jueves, 10 de diciembre' (lt: a time.struct_time), in each language's usual order."""
    return f"{lt.tm_hour:02d}:{lt.tm_min:02d} · " + date_only(lang, lt)


def date_only(lang, lt):
    """'jueves, 10 de diciembre'."""
    day, month = DAYS.get(lang, DAYS["en"])[lt.tm_wday], MONTHS.get(lang, MONTHS["en"])[lt.tm_mon - 1]
    d = lt.tm_mday
    forms = {"en": f"{day} {d} {month}", "es": f"{day}, {d} de {month}", "pt": f"{day}, {d} de {month}",
             "fr": f"{day} {d} {month}", "it": f"{day} {d} {month}", "de": f"{day}, {d}. {month}",
             "ca": f"{day}, {d} " + (f"d'{month}" if month[0] in "aeiou" else f"de {month}")}
    return forms.get(lang, forms["en"])


# --- The logo (the login screen's sixel picture and the lock screen's picture) -----------------------------
HEXAGON = [(50, 4), (92, 30), (92, 86), (50, 112), (8, 86), (8, 30)]   # ccmai.org's logo, viewBox 0 0 100 116


def logo_image(height, theme_name, accent, ui_font, mono_font, fill_bg=None):
    """The ccmai logo (the website's hexagon, rounded joins, a dot in the middle) in the accent colour, "CCMAI" under
    it, on the look's background: an RGB Pillow image height pixels tall (Pillow imported here only)."""
    from PIL import Image, ImageDraw, ImageFont
    c = {k: tuple(int(v[i:i + 2], 16) for i in (0, 2, 4)) for k, v in colours(theme_name, accent).items()}
    ss = 4                                         # drawn 4 times bigger, then reduced: smooth edges
    hexh = int(height * 0.70)
    scale = hexh * ss / 116
    width = max(int(hexh * 1.6), 40)
    big = Image.new("RGB", (width * ss, height * ss), c["bg"])
    d = ImageDraw.Draw(big)
    ox = (width * ss - 100 * scale) / 2
    pts = [(ox + x * scale, y * scale) for x, y in HEXAGON]
    d.polygon(pts, fill=c["fill"])
    sw = 8 * scale
    d.line(pts + [pts[0], pts[1]], fill=c["accent"], width=max(1, round(sw)), joint="curve")
    for p in pts:                                  # rounded joins
        d.ellipse([p[0] - sw / 2, p[1] - sw / 2, p[0] + sw / 2, p[1] + sw / 2], fill=c["accent"])
    r, cx, cy = 16 * scale, ox + 50 * scale, 58 * scale
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=c["accent"])
    font_file = mono_font if theme_name == "classic" or not os.path.exists(ui_font) else ui_font
    size = int(height * 0.17 * ss)
    try:
        font = ImageFont.truetype(font_file, size)
        try:
            font.set_variation_by_name("SemiBold")
        except (OSError, ValueError, AttributeError):
            pass
    except OSError:
        font = ImageFont.load_default()
    word, spacing = "CCMAI", size * 0.06
    total = sum(d.textlength(ch, font=font) for ch in word) + spacing * (len(word) - 1)
    x, y = (width * ss - total) / 2, (hexh + height * 0.10) * ss + size * 0.5
    for ch in word:
        d.text((x, y), ch, font=font, fill=c["accent"] if theme_name == "classic" else c["fg"], anchor="lm")
        x += d.textlength(ch, font=font) + spacing
    return big.resize((width, height), Image.LANCZOS)
