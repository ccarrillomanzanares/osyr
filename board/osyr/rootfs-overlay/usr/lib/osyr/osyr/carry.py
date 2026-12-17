"""OSYR — the USB stick's first-start answers carried to the disk's first person (osyr-install; docs/MULTIUSER-PLAN.md
5, item 4, and M6).

The installer does not copy the stick's home: the first person on the disk starts with a new, encrypted one. What the
stick's first start asked about the computer (its language, time zone, console keymap, wifi networks, how the local
model runs) is in the system copy already; what it asked about the person lives in the stick's home and would be asked
again. This module carries those answers, and only those, from an explicit list:

  language   ~/.config/osyr/lang                           LANG=xx_YY.UTF-8, one of the first start's languages
  keyboard   ~/.config/sway/config.d/10-osyr-keyboard.conf  the layout, one of the first start's keyboards
  look       ~/.config/osyr/theme.conf                      THEME= and ACCENT=, the look's own names (and the sway file
                                                            made from them, ~/.config/sway/config.d/30-osyr-theme.conf),
             ~/.config/osyr/welcome.conf                    and WELCOME=, the chat's start screen (osyr/welcome.py)
  assistant  ~/.config/osyr/ai.json                         the providers of `osyr ai add` / `/pair`, WITH their API
                                                            keys, the active and second one, the temperature

Nothing else: chats, notes, mail, browser data, keys of other programs stay on the stick. The first start's flag
(~/.local/state/osyr/firstboot-done) is set in the new home only when the stick's first start was finished and every
answer it had was carried. The installer writes the machine's flag (osyr-firstboot's MACHINE_FLAG) whenever the
stick's first start was finished: the machine's answers came with the system copy.

A provider that conversations would be sent to (the active one or the second one) is carried as such only when the
person agreed in the installer (consent(), the sentence `osyr ai use` shows); otherwise, and in a scripted install,
the providers are carried but the local model is used (active "local", second "off") and no "insecure" flag goes.

Nothing here may stop an installation (the disk is already erased when it runs): every error becomes a reason.

The stick's home is data that its account could shape: every file is opened from the home folder down, one name at a
time, with no link followed (O_NOFOLLOW on each part), must be a regular file below a size bound, and is parsed; what
is written is made here from the values that passed, never the bytes read. Writing goes into the new home only, while
the installer has it open (its key in the kernel), created 0600 (folders made here 0700), owned by the person, through
a temporary file renamed into place, each folder opened without following links.
"""
import errno
import json
import math
import os
import re
import secrets
import stat

from . import ai, theme

FIRSTBOOT_FLAG = ".local/state/osyr/firstboot-done"   # osyr-firstboot's FLAG, below a home
MACHINE_FLAG = "/var/lib/osyr/machine-setup-done"      # osyr-firstboot's MACHINE_FLAG

ITEMS = ("language", "keyboard", "look", "assistant")
FILES = {"language": ".config/osyr/lang", "keyboard": ".config/sway/config.d/10-osyr-keyboard.conf",
         "look": ".config/osyr/theme.conf", "assistant": ".config/osyr/ai.json"}
THEME_SWAY = ".config/sway/config.d/30-osyr-theme.conf"
WELCOME_FILE = ".config/osyr/welcome.conf"   # (part of the look: carried with it, osyr/welcome.py)
WELCOME_TEXT = "# OSYR — the chat's start screen (written by 'osyr ui welcome')\nWELCOME={}\n"
SMALL, AI_MAX = 4096, 256 * 1024
LIMITS = {"language": SMALL, "keyboard": SMALL, "look": SMALL, "assistant": AI_MAX}
FILE_MODE, DIR_MODE = 0o600, 0o700

# osyr-firstboot's LANGUAGES and KEYBOARDS (tests/install_cases.py checks they are the same)
LANGS = ("es_ES.UTF-8", "en_US.UTF-8", "ca_ES.UTF-8", "fr_FR.UTF-8", "de_DE.UTF-8", "it_IT.UTF-8", "pt_PT.UTF-8")
XKB = ("es", "latam", "us", "gb", "fr", "de", "it", "pt")
KEYBOARD_TEXT = "# OSYR — keyboard chosen at first start\ninput type:keyboard xkb_layout {}\n"

# ai.json (osyr/ai.py). The rule: everything `osyr ai` could have written is carried, anything it could not have
# written is refused. Its names and models are free text (no control character); a key header is an HTTP header name
# (RFC 9110 token: what http.client sends); an address is http(s) (what reachable() can have checked before saving);
# the context is any whole number (`osyr ai add --context`); the temperature is ai.parse_temperature's range.
HEADER_RE = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]{1,128}$")
TEXT_MAX, URL_MAX, KEY_MAX = 1024, 4096, 16384
MAX_PROVIDERS = 32
TEMPERATURE_MAX = ai.TEMPERATURE_MAX


class Refused(Exception):
    """A file of the stick's home that is not carried, and why (in a few words, never its contents)."""


# --- reading the stick's home ----------------------------------------------------------------------------------

def _open_dir(path):
    return os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)


def read_file(home, rel, limit):
    """The bytes of home/rel, or None when it is not there. Refused for a link anywhere on the way, a non-regular
    file, or one over `limit` bytes. The home itself must be a real folder (not a link)."""
    try:
        fd = _open_dir(home)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Refused("the home is not a plain folder" if e.errno in (errno.ELOOP, errno.ENOTDIR) else e.strerror)
    parts = rel.split("/")
    try:
        for part in parts[:-1]:
            try:
                nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            except FileNotFoundError:
                return None
            except OSError as e:
                raise Refused("a link or not a folder on the way" if e.errno in (errno.ELOOP, errno.ENOTDIR)
                              else e.strerror)
            os.close(fd)
            fd = nxt
        try:
            ffd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC,
                          dir_fd=fd)
        except FileNotFoundError:
            return None
        except OSError as e:
            raise Refused("a link" if e.errno == errno.ELOOP else e.strerror)
        try:
            st = os.fstat(ffd)
            if not stat.S_ISREG(st.st_mode):
                raise Refused("not a regular file")
            if st.st_nlink != 1:   # (a hard link to a file the stick's account does not own: never what osyr wrote)
                raise Refused("a hard link")
            if st.st_size > limit:
                raise Refused(f"larger than {limit} bytes")
            data = b""
            while len(data) <= limit:
                chunk = os.read(ffd, limit + 1 - len(data))
                if not chunk:
                    break
                data += chunk
            if len(data) > limit:
                raise Refused(f"larger than {limit} bytes")
            return data
        finally:
            os.close(ffd)
    finally:
        os.close(fd)


def _text(data):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("not text")


def parse_language(data):
    """LANG=<one of LANGS> (quotes allowed, as osyr-session reads it); the last such line counts."""
    found = None
    for line in _text(data).splitlines():
        k, _, v = line.strip().partition("=")
        if k == "LANG":
            v = v.strip('"')
            found = v if v in LANGS else (v + ".UTF-8" if v + ".UTF-8" in LANGS else "")
    if not found:
        raise Refused("no language of the first start in it")
    return found


def parse_keyboard(data):
    m = re.search(r"\bxkb_layout\s+(\S+)", _text(data))
    if not m or m.group(1) not in XKB:
        raise Refused("no keyboard of the first start in it")
    return m.group(1)


def parse_look(data):
    """{"theme", "accent"} read as theme.load reads it: what is unknown is the default."""
    st = dict(theme.DEFAULT)
    for line in _text(data).splitlines():
        k, _, v = line.strip().partition("=")
        if k == "THEME" and v in theme.BASES:
            st["theme"] = v
        elif k == "ACCENT" and v in theme.ACCENTS:
            st["accent"] = v
    return st


def parse_welcome(data):
    """The start screen's name, read as welcome.load reads it (the last known one), or None: the default stays."""
    from . import welcome
    got = None
    for line in _text(data).splitlines():
        k, _, v = line.strip().partition("=")
        if k == "WELCOME" and v in welcome.SCREENS:
            got = v
    return got


def _text_ok(s, limit, spaces=True):
    """A string osyr ai could have stored: not empty, at most `limit` characters, no control character (C0, DEL, C1),
    no space when `spaces` is False. Other characters (accents, other scripts) are fine."""
    return (isinstance(s, str) and 0 < len(s) <= limit
            and all(ord(c) >= 0x20 and not 0x7f <= ord(c) <= 0x9f and (spaces or not c.isspace()) for c in s))


def _parse_ai(cfg):
    if not isinstance(cfg, dict):
        raise Refused("not what osyr ai writes")
    providers = cfg.get("providers", {})
    if not isinstance(providers, dict) or len(providers) > MAX_PROVIDERS:
        raise Refused("its providers are not what osyr ai writes")
    out = {"active": "local", "providers": {}}
    for name, p in providers.items():
        if not _text_ok(name, ai.NAME_MAX * 4) or name == "local" or not isinstance(p, dict):
            raise Refused("a provider name that osyr ai does not make")
        url = p.get("url")
        if not (_text_ok(url, URL_MAX, spaces=False) and url.lower().startswith(("http://", "https://"))):
            raise Refused(f"provider {name}: its address")
        q = {"url": url}
        model = p.get("model", "")
        if not (model == "" or _text_ok(model, TEXT_MAX)):
            raise Refused(f"provider {name}: its model")
        q["model"] = model
        if "key_header" in p:
            if not (isinstance(p["key_header"], str) and HEADER_RE.match(p["key_header"])):
                raise Refused(f"provider {name}: its key header")
            q["key_header"] = p["key_header"]
        if p.get("api_key") not in (None, ""):
            if not _text_ok(p["api_key"], KEY_MAX, spaces=False):
                raise Refused(f"provider {name}: its key")
            q["api_key"] = p["api_key"]
        if "api" in p:
            if p["api"] not in ai.API_KINDS:
                raise Refused(f"provider {name}: its API kind")
            q["api"] = p["api"]
        ctx = p.get("context")
        if ctx is not None:
            if isinstance(ctx, bool) or not isinstance(ctx, int) or abs(ctx) > 10 ** 12:
                raise Refused(f"provider {name}: its context size")
            q["context"] = ctx
        if "insecure" in p:
            if not isinstance(p["insecure"], bool):
                raise Refused(f"provider {name}: its insecure flag")
            if p["insecure"]:
                q["insecure"] = True
        out["providers"][name] = q
    active = cfg.get("active", "local")
    if not isinstance(active, str) or (active != "local" and active not in out["providers"]):
        raise Refused("its active provider is not one of its providers")
    out["active"] = active
    if "second" in cfg:
        second = cfg["second"]
        if not isinstance(second, str) or (second != "off" and second not in out["providers"]):
            raise Refused("its second model is not one of its providers")
        out["second"] = second
    if "temperature" in cfg:
        t = cfg["temperature"]
        if isinstance(t, bool) or not isinstance(t, (int, float)) or ai.parse_temperature(repr(t)) is None:
            raise Refused("its temperature")
        out["temperature"] = t + 0.0
    return out


def parse_ai(data):
    """ai.json rebuilt from its known fields only, each checked; anything wrong refuses the whole file (osyr ai
    wrote it: a wrong field means it was changed by hand or by something else). Any error at all, a nesting too deep
    for the parser included (RecursionError), is a refusal, never an exception out of here."""
    try:
        return _parse_ai(json.loads(_text(data)))
    except Refused:
        raise
    except Exception as e:  # noqa: BLE001  (the stick's file must never stop an installation)
        raise Refused("not valid JSON" if isinstance(e, ValueError) else f"not readable ({type(e).__name__})")


def uses(cfg):
    """The remote providers conversations would go to: [(role, name, provider)], role "active" or "second" (the
    second one as ai.second() finds it: the one named, or the only provider when none is named)."""
    out = []
    if cfg.get("active", "local") != "local" and cfg["active"] in cfg.get("providers", {}):
        out.append(("active", cfg["active"], cfg["providers"][cfg["active"]]))
    sec = ai.second(cfg)
    if sec:
        out.append(("second", sec["name"], cfg["providers"][sec["name"]]))
    return out


def needs_consent(cfg):
    """[(name, url, insecure)] the person must agree to before they are used on the disk: every remote provider in
    use (active or second) and every provider marked insecure. Empty: nothing to ask."""
    seen = {}
    for _role, name, p in uses(cfg):
        seen[name] = p
    for name, p in cfg.get("providers", {}).items():
        if p.get("insecure"):
            seen[name] = p
    return [(n, p["url"], bool(p.get("insecure"))) for n, p in sorted(seen.items())]


def consent(cfg, agreed):
    """The configuration to write. agreed: the [(name, url, insecure)] the person agreed to (needs_consent's list, as
    shown). Anything not in it is not used: active "local", second "off", no "insecure" flag."""
    cfg = json.loads(json.dumps(cfg))
    ok = set(agreed or ())
    for role, name, p in uses(cfg):
        if (name, p["url"], bool(p.get("insecure"))) not in ok:
            if role == "active":
                cfg["active"] = "local"
            else:
                cfg["second"] = "off"
    for name, p in cfg["providers"].items():
        if p.get("insecure") and (name, p["url"], True) not in ok:
            del p["insecure"]
    return cfg


PARSERS = {"language": parse_language, "keyboard": parse_keyboard, "look": parse_look, "assistant": parse_ai}


def stick_done(home):
    """Was the stick's first start finished? Its flag, a regular file (no link) in the stick's home."""
    try:
        return read_file(home, FIRSTBOOT_FLAG, SMALL) is not None
    except Exception:  # noqa: BLE001
        return False


def collect(home):
    """What the stick's home answered: {"done": bool, "values": {item: value}, "refused": {item: reason}}. When the
    first start was never finished, nothing (the disk's first start asks everything, as before)."""
    res = {"done": stick_done(home), "values": {}, "refused": {}}
    if not res["done"]:
        return res
    for item in ITEMS:
        try:
            data = read_file(home, FILES[item], LIMITS[item])
            if data is not None:
                res["values"][item] = PARSERS[item](data)
        except Refused as e:
            res["refused"][item] = str(e)
        except Exception as e:  # noqa: BLE001  (never out of here: the installation goes on)
            res["refused"][item] = f"{type(e).__name__}: {getattr(e, 'strerror', None) or 'could not be read'}"
    if "look" in res["values"]:   # (the start screen goes with the look; one that cannot be read is the default)
        try:
            data = read_file(home, WELCOME_FILE, SMALL)
            name = parse_welcome(data) if data is not None else None
            if name:
                res["values"]["look"]["welcome"] = name
        except Exception:  # noqa: BLE001
            pass
    return res


def files_for(values):
    """[(item, path below the home, text)] to write for the values collected."""
    out = []
    if "language" in values:
        out.append(("language", FILES["language"], f"LANG={values['language']}\n"))
    if "keyboard" in values:
        out.append(("keyboard", FILES["keyboard"], KEYBOARD_TEXT.format(values["keyboard"])))
    if "look" in values:
        st = values["look"]
        out.append(("look", FILES["look"], theme.conf_text(st)))
        sway = theme.user_sway_text(st)
        if sway:
            out.append(("look", THEME_SWAY, sway))
        if st.get("welcome"):
            out.append(("look", WELCOME_FILE, WELCOME_TEXT.format(st["welcome"])))
    if "assistant" in values:
        out.append(("assistant", FILES["assistant"], json.dumps(values["assistant"], indent=1) + "\n"))
    return out


# --- writing into the new home --------------------------------------------------------------------------------

def _chown(fd, uid, gid):
    if os.geteuid() == 0:   # (always in the installer; the native tests run without root and own what they make)
        os.fchown(fd, uid, gid)


def _dir_of(home_fd, parts, uid, gid):
    """The folder home/parts, opened (no link followed), its missing parts made DIR_MODE and the person's."""
    fd = os.dup(home_fd)
    try:
        for part in parts:
            try:
                nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            except FileNotFoundError:
                os.mkdir(part, DIR_MODE, dir_fd=fd)
                nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
                _chown(nxt, uid, gid)
                os.fchmod(nxt, DIR_MODE)
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def write_file(home, rel, text, uid, gid):
    """home/rel = text, FILE_MODE, the person's: a new temporary file in the same folder, then renamed over."""
    parts = rel.split("/")
    top = _open_dir(home)
    try:
        d = _dir_of(top, parts[:-1], uid, gid)
    finally:
        os.close(top)
    try:
        tmp = f".{parts[-1]}.carry-{secrets.token_hex(6)}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, FILE_MODE, dir_fd=d)
        try:
            try:
                _chown(fd, uid, gid)
                os.fchmod(fd, FILE_MODE)
                data = text.encode()
                while data:
                    data = data[os.write(fd, data):]
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, parts[-1], src_dir_fd=d, dst_dir_fd=d)
        except BaseException:
            try:
                os.unlink(tmp, dir_fd=d)
            except OSError:
                pass
            raise
    finally:
        os.close(d)


def write(home, uid, gid, collected):
    """Writes the collected answers into the new home (which must be open). Returns (carried items, {item: reason}
    not carried), the refused ones included. The first start's flag goes in last, and only when the stick's first
    start was finished and nothing it answered was left behind."""
    failed = dict(collected.get("refused") or {})
    carried = []
    for item, rel, text in files_for(collected.get("values") or {}):
        if item in failed:
            continue
        try:
            write_file(home, rel, text, uid, gid)
            if item not in carried:
                carried.append(item)
        except OSError as e:
            failed[item] = e.strerror or type(e).__name__
            if item in carried:
                carried.remove(item)
    if collected.get("done") and not failed:
        try:
            write_file(home, FIRSTBOOT_FLAG, "", uid, gid)
        except OSError as e:
            failed["first-start flag"] = e.strerror or type(e).__name__
    return [i for i in ITEMS if i in carried], failed


def assistant_names(values):
    """The providers carried (names only: never a key), for the installer's one line."""
    return sorted((values.get("assistant") or {}).get("providers", {}))
