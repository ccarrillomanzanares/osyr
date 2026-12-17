"""OSYR — the USB stick's first-start answers carried to the disk's first person (osyr-install; docs/MULTIUSER-PLAN.md
5, item 4, and M6).

The installer does not copy the stick's home: the first person on the disk starts with a new, encrypted one. What the
stick's first start asked about the computer (its language, time zone, console keymap, wifi networks, how the local
model runs) is in the system copy already; what it asked about the person lives in the stick's home and would be asked
again. This module carries those answers, and only those, from an explicit list:

  language   ~/.config/osyr/lang                           LANG=xx_YY.UTF-8, one of the first start's languages
  keyboard   ~/.config/sway/config.d/10-osyr-keyboard.conf  the layout, one of the first start's keyboards
  look       ~/.config/osyr/theme.conf                      THEME= and ACCENT=, the look's own names (and the sway file
                                                            made from them, ~/.config/sway/config.d/30-osyr-theme.conf)
  assistant  ~/.config/osyr/ai.json                         the providers of `osyr ai add` / `/pair`, WITH their API
                                                            keys, the active and second one, the temperature

Nothing else: chats, notes, mail, browser data, keys of other programs stay on the stick. The first start's flag
(~/.local/state/osyr/firstboot-done) is set in the new home only when the stick's first start was finished and every
answer it had was carried; the installer also writes the machine's flag (osyr-firstboot's MACHINE_FLAG) then.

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

from . import theme

FIRSTBOOT_FLAG = ".local/state/osyr/firstboot-done"   # osyr-firstboot's FLAG, below a home
MACHINE_FLAG = "/var/lib/osyr/machine-setup-done"      # osyr-firstboot's MACHINE_FLAG

ITEMS = ("language", "keyboard", "look", "assistant")
FILES = {"language": ".config/osyr/lang", "keyboard": ".config/sway/config.d/10-osyr-keyboard.conf",
         "look": ".config/osyr/theme.conf", "assistant": ".config/osyr/ai.json"}
THEME_SWAY = ".config/sway/config.d/30-osyr-theme.conf"
SMALL, AI_MAX = 4096, 256 * 1024
LIMITS = {"language": SMALL, "keyboard": SMALL, "look": SMALL, "assistant": AI_MAX}
FILE_MODE, DIR_MODE = 0o600, 0o700

# osyr-firstboot's LANGUAGES and KEYBOARDS (tests/install_cases.py checks they are the same)
LANGS = ("es_ES.UTF-8", "en_US.UTF-8", "ca_ES.UTF-8", "fr_FR.UTF-8", "de_DE.UTF-8", "it_IT.UTF-8", "pt_PT.UTF-8")
XKB = ("es", "latam", "us", "gb", "fr", "de", "it", "pt")
KEYBOARD_TEXT = "# OSYR — keyboard chosen at first start\ninput type:keyboard xkb_layout {}\n"

# ai.json (osyr/ai.py): what a provider may hold, and its bounds
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,24}$")     # ai.simple_name
HEADER_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
MAX_PROVIDERS = 32
TEMPERATURE_MAX = 2.0                              # ai.TEMPERATURE_MAX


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


def _plain(s, limit, low=0x20):
    return isinstance(s, str) and 0 < len(s) <= limit and all(low <= ord(c) < 0x7f for c in s)


def parse_ai(data):
    """ai.json rebuilt from its known fields only, each checked; anything wrong refuses the whole file (osyr ai
    wrote it: a wrong field means it was changed by hand or by something else)."""
    try:
        cfg = json.loads(_text(data))
    except ValueError:
        raise Refused("not valid JSON")
    if not isinstance(cfg, dict):
        raise Refused("not what osyr ai writes")
    providers = cfg.get("providers", {})
    if not isinstance(providers, dict) or len(providers) > MAX_PROVIDERS:
        raise Refused("its providers are not what osyr ai writes")
    out = {"active": "local", "providers": {}}
    for name, p in providers.items():
        if not (isinstance(name, str) and NAME_RE.match(name)) or name == "local" or not isinstance(p, dict):
            raise Refused("a provider name that osyr ai does not make")
        url = p.get("url")
        if not (_plain(url, 2048, 0x21) and url.lower().startswith(("http://", "https://"))):
            raise Refused(f"provider {name}: its address")
        q = {"url": url}
        model = p.get("model", "")
        if not (model == "" or _plain(model, 256)):
            raise Refused(f"provider {name}: its model")
        q["model"] = model
        if "key_header" in p:
            if not (isinstance(p["key_header"], str) and HEADER_RE.match(p["key_header"])):
                raise Refused(f"provider {name}: its key header")
            q["key_header"] = p["key_header"]
        if p.get("api_key") not in (None, ""):
            if not _plain(p["api_key"], 8192, 0x21):
                raise Refused(f"provider {name}: its key")
            q["api_key"] = p["api_key"]
        ctx = p.get("context")
        if ctx is not None:
            if isinstance(ctx, bool) or not isinstance(ctx, int) or not 1024 <= ctx <= 10_000_000:
                raise Refused(f"provider {name}: its context size")
            q["context"] = ctx
        if "insecure" in p:
            if not isinstance(p["insecure"], bool):
                raise Refused(f"provider {name}: its insecure flag")
            if p["insecure"]:
                q["insecure"] = True
        out["providers"][name] = q
    active = cfg.get("active", "local")
    if active != "local" and active not in out["providers"]:
        raise Refused("its active provider is not one of its providers")
    out["active"] = active
    if "second" in cfg:
        second = cfg["second"]
        if second != "off" and second not in out["providers"]:
            raise Refused("its second model is not one of its providers")
        out["second"] = second
    if "temperature" in cfg:
        t = cfg["temperature"]
        if isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t) \
                or not 0 <= t <= TEMPERATURE_MAX:
            raise Refused("its temperature")
        out["temperature"] = t + 0.0
    return out


PARSERS = {"language": parse_language, "keyboard": parse_keyboard, "look": parse_look, "assistant": parse_ai}


def stick_done(home):
    """Was the stick's first start finished? Its flag, a regular file (no link) in the stick's home."""
    try:
        return read_file(home, FIRSTBOOT_FLAG, SMALL) is not None
    except Refused:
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
