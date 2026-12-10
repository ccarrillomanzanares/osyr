"""The graphical login screen (docs/ARCHITECTURE.md "Login", docs/LOOK-PLAN.md, docs/SECURITY.md "The login screen").

When a password is needed at start (installed without encryption, or any login after the first one on an encrypted
disk), /usr/lib/osyr/osyr-getty runs greetd, which runs /usr/lib/osyr/osyr-greeter as the user osyr-greeter: foot
inside cage, full screen, in the person's look. Any failure ends in today's text login (osyr-getty).

This module holds what both sides share, standard library only:
- the mirror: the few settings of the person the screen needs (look, accent, language, keyboard), copied by the
  person's own session into a system file (/var/lib/osyr/login-look.conf, through osyr-settings-root) so that the
  screen never reads the person's home. Written whole (temporary file + rename), read strictly: anything unknown is
  the default;
- the screen's colours for each look and accent, and its words in seven languages;
- the client of greetd's socket (a 4-byte length in the machine's order + JSON) and the login conversation.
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
    "en": {"password": "Password", "hint": "Type your password and press Enter.",
           "wrong": "Wrong password. Try again.", "caps": "Caps Lock is on.", "checking": "Checking…",
           "wait": "Too many tries: wait {n} s.", "starting": "Starting your desktop…",
           "empty": "Type your password first.", "failed": "Could not log in: {why}", "nonet": "Offline",
           "cable": "Cable",
           "locked": "Too many wrong passwords: this account waits 5 minutes. Try again then."},
    "es": {"password": "Contraseña", "hint": "Escribe tu contraseña y pulsa Intro.",
           "wrong": "Contraseña incorrecta. Inténtalo de nuevo.", "caps": "Bloq Mayús está activado.",
           "checking": "Comprobando…", "wait": "Demasiados intentos: espera {n} s.",
           "starting": "Abriendo tu escritorio…", "empty": "Escribe primero tu contraseña.",
           "failed": "No se pudo entrar: {why}", "nonet": "Sin red", "cable": "Cable",
           "locked": "Demasiadas contraseñas incorrectas: esta cuenta espera 5 minutos. Vuelve a intentarlo después."},
    "fr": {"password": "Mot de passe", "hint": "Tapez votre mot de passe et appuyez sur Entrée.",
           "wrong": "Mot de passe incorrect. Réessayez.", "caps": "Verr. Maj est activé.",
           "checking": "Vérification…", "wait": "Trop d'essais : attendez {n} s.",
           "starting": "Ouverture de votre bureau…", "empty": "Tapez d'abord votre mot de passe.",
           "failed": "Connexion impossible : {why}", "nonet": "Hors ligne", "cable": "Câble",
           "locked": "Trop de mots de passe incorrects : ce compte attend 5 minutes. Réessayez ensuite."},
    "ca": {"password": "Contrasenya", "hint": "Escriu la contrasenya i prem Retorn.",
           "wrong": "Contrasenya incorrecta. Torna-ho a provar.", "caps": "Bloq Maj està activat.",
           "checking": "Comprovant…", "wait": "Massa intents: espera {n} s.",
           "starting": "Obrint el teu escriptori…", "empty": "Escriu primer la contrasenya.",
           "failed": "No s'ha pogut entrar: {why}", "nonet": "Sense xarxa", "cable": "Cable",
           "locked": "Massa contrasenyes incorrectes: aquest compte espera 5 minuts. Torna-ho a provar després."},
    "de": {"password": "Passwort", "hint": "Passwort eingeben und Enter drücken.",
           "wrong": "Falsches Passwort. Bitte erneut versuchen.", "caps": "Feststelltaste ist aktiv.",
           "checking": "Wird geprüft…", "wait": "Zu viele Versuche: {n} s warten.",
           "starting": "Dein Desktop wird gestartet…", "empty": "Zuerst das Passwort eingeben.",
           "failed": "Anmeldung nicht möglich: {why}", "nonet": "Offline", "cable": "Kabel",
           "locked": "Zu viele falsche Passwörter: dieses Konto wartet 5 Minuten. Danach erneut versuchen."},
    "it": {"password": "Password", "hint": "Scrivi la password e premi Invio.",
           "wrong": "Password errata. Riprova.", "caps": "Il Blocco maiuscole è attivo.",
           "checking": "Verifica…", "wait": "Troppi tentativi: attendi {n} s.",
           "starting": "Avvio del desktop…", "empty": "Scrivi prima la password.",
           "failed": "Accesso non riuscito: {why}", "nonet": "Offline", "cable": "Cavo",
           "locked": "Troppe password errate: questo account attende 5 minuti. Riprova dopo."},
    "pt": {"password": "Palavra-passe", "hint": "Escreve a tua palavra-passe e prime Enter.",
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
USER_FILE = "/run/osyr/login-user"     # written by osyr-getty (root) before greetd starts: the one user of the screen
USER_NAME = re.compile(r"[a-z_][a-z0-9_-]{0,31}")


def login_user(path=None):
    path = path or os.environ.get("OSYR_LOGIN_USER_FILE") or USER_FILE
    try:
        with open(path, encoding="ascii") as f:
            name = f.read(64).strip()
        if USER_NAME.fullmatch(name):
            return name
    except (OSError, UnicodeDecodeError):
        pass
    return "osyr"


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
