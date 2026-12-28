"""The browser, OSYR Browser: its launcher (/usr/lib/osyr/osyr-other-browser, Super+Shift+B, `osyr app run "Other
browser"`), whether it is old (osyr update browser status|notice) and its closing at the end of a session.

What it is (developers' note): our own build of Mozilla's Firefox ESR source (browser-build/), shipped inside the
image in /usr/lib/osyr-browser, root's and read-only, and updated only by an OSYR image update
(docs/FIREFOX-MAIN-PLAN.md). Nothing is downloaded and no network is used here. Where it is in place it is "the
browser" (the_browser).

The launcher, every time:
- refuses a program it cannot trust: /usr/lib/osyr-browser, every folder above it and its two programs must be
  root's, real (no links) and writable by nobody else;
- runs it with the person's own profile in ~/.local/share/falken/other-browser (a folder the assistant's file
  tools and box never see, like the Falken browser's), with --no-remote (no other program can hand it an address
  or a command through the session bus), on Wayland, with a cleaned environment (no debugging or automation
  variables, no preloaded libraries);
- before it starts one: takes out of the profile the copy of OSYR's extension that the policy of v0.69.0 to
  v0.76.0 put there, and does not start on a profile last used by a newer major version (never --allow-downgrade);
- opens it on workspace 2, the browser's (the first free one from 3 while a Falken browser window is there);
- takes an address only from the person: started by the assistant (OSYR_CHAT_SESSION is set) it opens with no
  address (phase A: the assistant may start it, never send it to a page);
- says when the version that runs is old (condition).
"""
import calendar
import contextlib
import fcntl
import json
import os
import re
import select
import shlex
import signal
import stat
import subprocess
import sys
import time
import urllib.parse

from .result import Result

NAME = "OSYR Browser"
APP_ID = "osyr-browser"                # the window's app id and the .desktop file's name
BROWSER_DIR = "/usr/lib/osyr-browser"  # the one place of the program: inside the image, root's
PROGRAM, PROGRAM_BIN = "osyr-browser", "osyr-browser-bin"   # the stub, and what it becomes
RELEASE_FILE = "/usr/share/osyr/browser/release.json"   # version, source hash, recipe commit, Mozilla's signature date
SESSION_ENV = "OSYR_CHAT_SESSION"      # set by osyr-chat for its tools (osyr/memory.py)
DESKTOP_ENV = "OSYR_OTHER_BROWSER_DESKTOP"   # `osyr app run Other browser --desktop N`: the desktop its window goes to
                                            # (the launcher is the one placer of its window: app.run reads it after)
STALE_DAYS = 35                        # signed by Mozilla longer ago than this: newer ESR releases should exist
EXT_COPY = "falken-browser@osyr.org.xpi"   # (the copy the policy of v0.69.0 to v0.76.0 left in the profile)
TAG = "other-browser"                  # the notices' tag
BROWSER_DESKTOP = 2                    # the desktop of "the browser" (app.BROWSER_DESKTOP)
NOT_HANDED = 4                         # `--open`: the running copy could not be given the address (the person was told)
UNUSABLE = 5                           # `--open`: this copy cannot be used (said): the Falken browser instead
STAY_ENV = "OSYR_OTHER_BROWSER_STAY"   # the quiet mode: the person's screen and focus are not moved
RESTORE_ENV = "OSYR_OTHER_BROWSER_RESTORE"  # started by osyr/restore.py at login: no notice of any kind
HAND_WAIT = 8.0                        # seconds the running copy's host is waited for
PERSON_ASK = 10.0                      # seconds the link is waited for one "person-open"
SITE = re.compile(r"https?://(\[[0-9a-fA-F:.]+\]|[A-Za-z0-9._-]+)(:\d{1,5})?([/?#][\x21-\x7e]*)?")   # (_: names on a home network)

# What is kept of the environment; every other variable is dropped (MOZ_*, LD_*, GTK_*, DISPLAY...)
KEEP_ENV = {"HOME", "USER", "LOGNAME", "LANG", "LANGUAGE", "TZ", "PATH", "SHELL", "WAYLAND_DISPLAY",
            "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "XDG_SESSION_ID", "XDG_SEAT", "XDG_VTNR",
            "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "DBUS_SESSION_BUS_ADDRESS",
            "XCURSOR_THEME", "XCURSOR_SIZE", "XKB_DEFAULT_LAYOUT", "XKB_DEFAULT_VARIANT", "SWAYSOCK"}
SET_ENV = {"MOZ_ENABLE_WAYLAND": "1", "GDK_BACKEND": "wayland", "MOZ_CRASHREPORTER_DISABLE": "1"}


CODE_DIRS = ("native-messaging-hosts", "pkcs11-modules", "managed-storage", "extensions")


def foreign_files(env=None):
    """What lies in the folders where the browser would find programs to start or load for an extension (and
    extensions to side-load): in ~/.mozilla and in $XDG_CONFIG_HOME/mozilla (zones.BROWSER_CODE_DIRS). The other
    browser ships none, so anything there was put by someone else. Returns their paths (at most 5)."""
    env = os.environ if env is None else env
    home = env.get("HOME") or os.path.expanduser("~")
    xdg = env.get("XDG_CONFIG_HOME") or ""
    roots = [os.path.join(home, ".mozilla"), os.path.join(xdg if xdg.startswith("/") else os.path.join(home, ".config"),
                                                         "mozilla")]
    found = []
    for root in roots:
        for d in CODE_DIRS:
            path = os.path.join(root, d)
            try:
                st = os.lstat(path)
            except FileNotFoundError:
                continue
            except OSError:
                found.append(path)
                continue
            if not stat.S_ISDIR(st.st_mode):
                found.append(path)            # (a link or a file where a folder goes)
                continue
            try:
                if os.listdir(path):
                    found.append(path)
            except OSError:
                found.append(path)
    return found[:5]


class Refused(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code, self.text = code, text


def test_setting(name):
    """The tests' and the bench's stand-ins for the fixed program: read only when this module runs from a source tree,
    never by the installed system (/usr), where no variable can point the launcher anywhere else."""
    if os.path.realpath(__file__).startswith("/usr/"):
        return None
    return os.environ.get(name) or None


def base():
    """The browser's folder."""
    return test_setting("OSYR_BROWSER_DIR") or BROWSER_DIR


def owner_uid():
    """Whose the program must be: root's."""
    uid = test_setting("OSYR_BROWSER_UID")
    return int(uid) if uid and uid.isdigit() else 0


def folders(top=None):
    """The browser's folder and every folder above it, from / down (the tests: from a folder of theirs)."""
    top = top or base()
    start = test_setting("OSYR_BROWSER_TOP") or "/"
    if not top.startswith("/") or os.path.normpath(top) != top or os.path.commonpath([start, top]) != start:
        raise Refused("UNSAFE_INSTALL", f"{NAME}'s folder is not where it belongs ({top}): it is not started")
    out = [start]
    for part in os.path.relpath(top, start).split(os.sep):
        if part != ".":
            out.append(os.path.join(out[-1], part))
    return out


def _trusted(path, uid, kind):
    """lstat of path; Refused unless it is a real folder/file of uid, not writable by the group or others."""
    try:
        st = os.lstat(path)
    except OSError:
        raise Refused("NOT_INSTALLED", f"{NAME} is not part of this OSYR image: it comes with the new one (/update "
                      "in the chat)")
    ok_type = stat.S_ISREG(st.st_mode) if kind == "file" else stat.S_ISDIR(st.st_mode)
    if not ok_type or st.st_uid != uid or st.st_mode & 0o7022:
        raise Refused("UNSAFE_INSTALL", f"{NAME}'s files can be changed by someone else ({path}): it is not started")
    return st


def installed(top=None):
    """(version, path of the program) of the browser in the image, after checking its folder, every folder above it,
    its two programs and application.ini (not every file: the folder is in the read-only system). Refused when there
    is none (NOT_INSTALLED) or it is not safe (UNSAFE_INSTALL)."""
    top = top or base()
    uid = owner_uid()
    for d in folders(top):
        _trusted(d, uid, "dir")
    program = os.path.join(top, PROGRAM)
    _trusted(program, uid, "file")
    version = None
    try:
        for name in (PROGRAM_BIN, "application.ini"):
            _trusted(os.path.join(top, name), uid, "file")
        with open(os.path.join(top, "application.ini"), encoding="utf-8", errors="replace") as f:
            found = re.search(r"^\[App\][^\[]*?^Version=(\d{1,5}(?:\.\d{1,5}){0,3}[a-z]{0,8})\s*$", f.read(1 << 16), re.M)
        version = found.group(1) if found else None
    except (Refused, OSError) as e:
        if getattr(e, "code", "") == "UNSAFE_INSTALL":
            raise
    if version is None:
        raise Refused("UNSAFE_INSTALL", f"{NAME}'s files are not complete: it is not started")
    for name in (PROGRAM, PROGRAM_BIN):
        if not os.access(os.path.join(top, name), os.X_OK):
            raise Refused("UNSAFE_INSTALL", f"{NAME}'s program cannot be run")
    return version, program


def release():
    """What the image says of the browser it carries (release.json), or {}."""
    try:
        with open(test_setting("OSYR_BROWSER_RELEASE") or RELEASE_FILE, "rb") as f:
            data = json.loads(f.read(1 << 16))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def signed_time(info):
    """When Mozilla signed the release (release.json "mozilla_signature_date", UTC), in seconds, or None."""
    try:
        return calendar.timegm(time.strptime(info.get("mozilla_signature_date"), "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError, OverflowError):
        return None


def numbers(version):
    """"153.9.0" of "153.9.0esr", or None."""
    found = re.match(r"\d{1,5}(\.\d{1,5}){0,3}", version) if isinstance(version, str) else None
    return found.group(0) if found else None


def today():
    """The time, never earlier than the image's own build (image.today)."""
    try:
        from . import image
        return image.today()
    except Exception:  # noqa: BLE001 (the clock alone)
        return time.time()


def condition(version, info=None):
    """What to tell the person of the version that runs: {"state": "ok" | "late", "why": "old-release" |
    "unknown-age", ...}. Late: Mozilla signed it more than STALE_DAYS ago, or when it did is not known (no
    release.json, or one of another version). A clock set in the past hides it by as much as it is wrong, and never
    further back than the image's build."""
    info = release() if info is None else info
    same = numbers(info.get("version")) is not None and numbers(info.get("version")) == numbers(version)
    signed = signed_time(info) if same else None
    if signed is not None and signed - today() > 86400:   # (signed after today: the clock or the file is wrong)
        signed = None
    why = "unknown-age" if signed is None else "old-release" if today() - signed > STALE_DAYS * 86400 else None
    out = {"version": version, "signed": signed, "state": "late" if why else "ok"}
    if why:
        out["why"] = why
    return out


def day(t):
    return time.strftime("%d %b %Y", time.localtime(t)) if isinstance(t, (int, float)) else "an unknown date"


# (what to do about an old one: the device never asks anyone about the browser, it comes with OSYR)
WHAT_TO_DO = ("If OSYR offers a new version, install it (/update in the chat); if not, the next OSYR version brings a "
              "newer browser, and until then be careful with sites you do not trust.")


def words(c):
    """The person's sentence for a condition (no maker's name in it)."""
    if c["state"] == "not-installed":
        return f"{NAME} is not part of this OSYR image."
    if c["state"] == "late" and c.get("why") == "old-release":
        return (f"{NAME} runs version {c['version']}, published on {day(c.get('signed'))}: newer versions with "
                f"security fixes should exist by now. {WHAT_TO_DO}")
    if c["state"] == "late":
        return (f"{NAME} runs version {c['version']}, but when it was published cannot be read, so it may lack "
                f"security fixes. {WHAT_TO_DO}")
    return f"{NAME} is version {c['version']}, published on {day(c.get('signed'))}."


def current_condition():
    try:
        version = installed()[0]
    except Refused as e:
        if e.code == "UNSAFE_INSTALL":
            return {"state": "unsafe", "text": e.text}
        c = {"state": "not-installed", "version": None}
    else:
        c = condition(version)
    c["text"] = words(c)
    return c


# --- the commands ---------------------------------------------------------------------------------------------

def status(args=None):
    c = current_condition()
    ok = c["state"] in ("ok", "not-installed")
    return Result(ok, "OK" if ok else "OTHER_BROWSER_" + c["state"].upper().replace("-", "_"),
                  {k: v for k, v in c.items() if k != "text"}, text=c["text"])


def warning():
    """One line for `osyr sys status`, or None."""
    try:
        c = current_condition()
    except Exception:
        return None
    return c["text"] if c["state"] in ("late", "unsafe") else None


def notice(args=None):
    """At login (the sway config): a desktop notice when the browser is old or unsafe."""
    w = warning()
    if w:
        say(NAME, w, urgent=True)
    return Result(True, "OK", {"notice": bool(w)}, text=w or "")


MOVED = ("osyr update other-browser is gone: the browser now comes with OSYR and is updated with it (/update in the "
         "chat); its version: osyr update browser status")


def moved(args=None):
    """The words of v0.69.0 to v0.76.0, kept for one version."""
    return Result(False, "COMMAND_MOVED", text=MOVED)


# --- The vault and the other browser: one switch, and a reminder of it (the owner's decision, 22 Dec 2026) ----------
# The vault fills Firefox only while the assistant's use of Firefox (browser.engine.firefox) is on: no second switch.
# So the person is told once, ever: the first time the other browser opens while a vault exists and the switch is
# off, or, if that comes first, when a vault is made or imported while the other browser is installed and the switch is
# off. A marker in ~/.local/state/osyr says it was shown; if it cannot be written (a full or read-only disk), a flag in
# $XDG_RUNTIME_DIR keeps it to once a session, and with neither it is not shown. `osyr passwords status` says it too,
# every time, while the switch is off and the other browser is installed.

VAULT_REMINDER = ("Your password vault fills sign-in pages in OSYR Browser only while the assistant's "
                  "use of Firefox is on; turning it on also lets the assistant read and act in Firefox's pages when "
                  "you ask it. To turn it on, run in a terminal: osyr browser engine firefox on (to turn it off: osyr "
                  "browser engine firefox off). Without it, copy a password with: osyr passwords copy NAME.")
VAULT_REMINDER_TAG = "vault-firefox"


def reminder_marker():
    d = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "osyr")
    return os.path.join(d, "vault-firefox-reminded")


def reminder_session_flag():
    """The once-a-session flag, for when the marker cannot be written: in $XDG_RUNTIME_DIR (gone at logout), or None."""
    run = os.environ.get("XDG_RUNTIME_DIR") or ""
    return os.path.join(run, "osyr", "vault-firefox-reminded") if run.startswith("/") else None


def reminded():
    """The reminder was shown already: the marker (ever) or the session's flag."""
    flag = reminder_session_flag()
    return os.path.lexists(reminder_marker()) or bool(flag and os.path.lexists(flag))


def firefox_setting_on():
    """The person's switch browser.engine.firefox, read as the browser's link reads it (off when anything is wrong)."""
    from . import falkencli
    return falkencli.engine_firefox_on()


def vault_exists():
    try:
        from .passwords import vault
        return vault.exists()
    except Exception:  # noqa: BLE001 (no vault that can be told: no reminder)
        return False


def is_installed():
    try:
        installed()
        return True
    except Exception:  # noqa: BLE001 (NOT_INSTALLED, an unsafe install: not one the vault could fill)
        return False


def looks_installed():
    """A cheap look, for `osyr passwords status`: the browser's program is in the image (installed() checks more)."""
    try:
        st = os.lstat(os.path.join(base(), PROGRAM))
        return stat.S_ISREG(st.st_mode) and st.st_uid == owner_uid()
    except Exception:  # noqa: BLE001
        return False


def the_browser():
    """THE one decision of which browser "the browser" is (the owner, 25 Dec 2026): "firefox" when the image has it,
    "cog" (the Falken browser, as before) otherwise. A cheap look: the launcher checks it before it starts anything,
    and refuses a copy it cannot trust."""
    return "firefox" if looks_installed() else "cog"


def vault_reminder_line():
    """The reminder for `osyr passwords status`, or None: the switch off (looked at first) and the other browser
    installed (a cheap look)."""
    if firefox_setting_on():
        return None
    return VAULT_REMINDER if looks_installed() else None


def _mark(path):
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%S") + "\n")
        return True
    except OSError:
        return False


def show_vault_reminder():
    """The reminder as a desktop notice (not a question), once: never when it was shown already (reminded), and only
    after the marker, or failing that the session's flag, is written. True if shown."""
    if reminded():
        return False
    flag = reminder_session_flag()
    if not _mark(reminder_marker()) and not (flag and _mark(flag)):
        trace("vault-reminder-unmarked")   # (neither could be written: not shown, or it would come every time)
        return False
    trace("vault-reminder")
    try:
        from . import notify
        return bool(notify.send("OSYR passwords", VAULT_REMINDER, timeout_ms=0, replace=VAULT_REMINDER_TAG,
                                app="OSYR passwords"))
    except Exception:  # noqa: BLE001 (a notice is a help)
        return False


def remind_at_launch():
    """The launcher, after the other browser opened: the reminder once, when a vault exists and the switch is off."""
    if reminded() or not vault_exists() or firefox_setting_on():
        return False
    return show_vault_reminder()


def vault_made():
    """A vault was just made or filled by an import: the reminder now, once, when the other browser is installed and
    the switch is off; otherwise it is left for the other browser's first opening."""
    try:
        if not reminded() and not firefox_setting_on() and is_installed():
            return show_vault_reminder()
    except OSError:
        pass
    return False


def register(sub):
    p = sub.add_parser("browser", help="the browser: its version, and whether it is old")
    s = p.add_subparsers(dest="ob_action", required=True)
    s.add_parser("status", help="its version and whether it is old").set_defaults(func=status)
    s.add_parser("notice", help="a desktop notice if it is old (at login)").set_defaults(func=notice)
    old = sub.add_parser("other-browser", help="gone: see osyr update browser")
    old.add_argument("words", nargs="*", help="(ignored)")
    old.set_defaults(func=moved)


# --- the launcher ---------------------------------------------------------------------------------------------

def check_address(url, environ):
    """None, or Refused. An address must be a plain http(s) one; never from the assistant in phase A."""
    if url is None:
        return None
    if environ.get(SESSION_ENV):
        raise Refused("OTHER_BROWSER_NO_ADDRESS", f"{NAME} opens without an address when the assistant starts it: "
                      "the person types the address in its window")
    if len(url) > 2000 or not SITE.fullmatch(url) or "@" in re.split("[/?#]", url.partition("//")[2], maxsplit=1)[0]:
        raise Refused("OTHER_BROWSER_BAD_ADDRESS", f"{NAME} opens only a plain web address (http or https)")
    return None


def ascii_url(url):
    """An address as the launcher takes it (printable ASCII): the scheme in small letters, the host's name in its
    IDNA form, the rest percent-encoded. Anything this cannot do is left for check_address to refuse."""
    try:
        parts = urllib.parse.urlsplit(url)
        net = parts.netloc
        if not net.isascii():
            host, colon, port = net.rpartition(":") if re.search(r":\d*$", net) else (net, "", "")
            net = host.encode("idna").decode("ascii") + colon + port
        keep = "!#$%&'()*+,-./:;=?@[]_~"
        return urllib.parse.urlunsplit((parts.scheme.lower(), net, urllib.parse.quote(parts.path, safe=keep),
                                        urllib.parse.quote(parts.query, safe=keep),
                                        urllib.parse.quote(parts.fragment, safe=keep)))
    except (ValueError, UnicodeError):
        return url


def hand_over(url):
    """The address to the copy that runs, as a new tab, through the extension and its host (the only way in: it is
    started with --no-remote), whatever the person's setting browser.engine.firefox says: the link's "person-open",
    which serves only this launcher started with that address, with --open, --link or neither. True when the browser
    made the tab."""
    try:
        from . import falkencli
        b = falkencli.browser_module("browser_app")
        b.ensure_link()
        end = time.monotonic() + HAND_WAIT
        while True:
            out = b.control({"op": "firefox", "tabs": "person-open", "url": url}, timeout=PERSON_ASK)
            if out.get("ok") is True:
                return True
            if out.get("error") != "HOST_GONE" or time.monotonic() >= end:   # (no host yet: a copy just starting)
                trace("hand-over-failed", code=str(out.get("error"))[:40])
                return False
            time.sleep(0.3)
    except Exception as e:  # noqa: BLE001 (whatever it is, the person is told the address did not get there)
        trace("hand-over-failed", error=type(e).__name__, code=str(getattr(e, "code", ""))[:40])
        return False


def not_handed():
    """The address did not reach the running copy: said, nothing else (never the person's clipboard: any program's
    link would replace what they copied)."""
    say(NAME, f"{NAME} is already open: type the address in its window.")


def open_in_falken(url):
    """Another program's link when this copy cannot be used: a tab of the Falken browser."""
    try:
        return subprocess.run(["osyr", "browser", "open", f"--target={url}", "--new-tab"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
                              env=dict(os.environ, OSYR_BROWSER_KEEP="cog")).returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        trace("falken-failed", error=type(e).__name__)
        return 1


def unusable(mode, url):
    """The launcher's answer when the copy cannot be used (the person was told why): 1; for `--open` UNUSABLE, so
    that its caller opens the Falken browser; for `--link` that is done here."""
    if mode == "--open":
        return UNUSABLE
    if mode == "--link" and url:
        return open_in_falken(url)
    return 1


@contextlib.contextmanager
def start_lock():
    """One launcher at a time looks for a running copy and starts one: two links at once would start two copies on
    one profile (--no-remote). Without a runtime folder, no lock."""
    run = os.environ.get("XDG_RUNTIME_DIR") or ""
    fd = None
    if run.startswith("/"):
        try:
            fd = os.open(os.path.join(run, "osyr-other-browser.lock"),
                         os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        except OSError:
            pass
    try:
        if fd is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        if fd is not None:
            os.close(fd)


def browser_desktop(app):
    """The browser's desktop, or a free one while a window of the Falken browser is on it."""
    try:
        stack = [(json.loads(app.sway("-t", "get_tree") or ""), None)]
    except (ValueError, TypeError):
        return BROWSER_DESKTOP
    while stack:
        node, num = stack.pop()
        if node.get("type") == "workspace":
            num = node.get("num")
        if num == BROWSER_DESKTOP and str(node.get("app_id") or "").startswith("falken-browser."):
            return app.free_workspace()
        stack += [(c, num) for c in (node.get("nodes") or []) + (node.get("floating_nodes") or [])]
    return BROWSER_DESKTOP


def kept_name(name):
    """A variable clean_env keeps."""
    return name in KEEP_ENV or (name.startswith("LC_") and name[3:].isalpha())


def launched_name(name):
    """A variable the browser can have been started with by this launcher: one clean_env produces. (The browser link
    and the vault ask it of a running browser: browser_link.browser_process.)"""
    return kept_name(name) or name in SET_ENV


def clean_env(environ):
    env = {k: v for k, v in environ.items() if kept_name(k)}
    env.update(SET_ENV)
    # Its cache in the hidden place, beside the profile: Firefox keeps a folder of it in $XDG_CACHE_HOME/mozilla
    # (~/.cache/mozilla, seen in the VM on 21 Dec 2026 right after the launcher's start), where the assistant's file
    # tools and the box could read it. (cache_dir() makes it.)
    env["XDG_CACHE_HOME"] = cache_dir(environ.get("HOME") or os.path.expanduser("~"), make=False)
    return env


def cache_dir(home, make=True):
    """~/.local/share/falken/other-browser/cache (made 0700 inside the profile's private folder, by profile_dir's
    rules: a real folder of this person's, never a link)."""
    path = os.path.join(home, ".local", "share", "falken", "other-browser", "cache")
    if make:
        os.makedirs(os.path.dirname(path), 0o700, exist_ok=True)   # (profile_dir has made and checked them already)
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
        st = os.lstat(path)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
            raise Refused("OTHER_BROWSER_BAD_FOLDER", f"{path} is not a folder of yours: {NAME} is not started")
        if st.st_mode & 0o077:
            os.chmod(path, 0o700)
    return path


def command(program, profile, url=None):
    return [program, "--no-remote", "--profile", profile, "--name", APP_ID, "--class", APP_ID] + ([url] if url else [])


def profile_dir(home=None):
    """~/.local/share/falken/other-browser/profile, made 0700; every folder on the way must be a real folder of
    this person's (a link would let something else choose where the profile goes)."""
    home = home or os.path.expanduser("~")
    path = home
    for part in (".local", "share", "falken", "other-browser", "profile"):
        path = os.path.join(path, part)
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
        st = os.lstat(path)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
            raise Refused("OTHER_BROWSER_BAD_FOLDER", f"{path} is not a folder of yours: {NAME} is not started")
    for part in ("falken", "falken/other-browser", "falken/other-browser/profile"):
        p = os.path.join(home, ".local/share", part)
        if os.lstat(p).st_mode & 0o077:
            os.chmod(p, 0o700)
    return path


def running(program, profile, proc="/proc"):
    """The pid of this person's running copy (the main process with this profile), or None."""
    folder = os.path.dirname(program)
    programs = (os.path.join(folder, PROGRAM), os.path.join(folder, PROGRAM_BIN))
    for n in os.listdir(proc):
        if not n.isdigit():
            continue
        try:
            if os.stat(os.path.join(proc, n)).st_uid != os.getuid():
                continue
            exe = os.readlink(os.path.join(proc, n, "exe"))
            with open(os.path.join(proc, n, "cmdline"), "rb") as f:
                args = f.read(1 << 16).split(b"\0")
        except OSError:
            continue
        if exe in programs and profile.encode() in args and b"-contentproc" not in args:
            return int(n)
    return None


def say(title, text, urgent=False, tag=TAG):
    """A notice (and the same on stderr). True when the desktop took it."""
    print(text, file=sys.stderr)
    try:
        from . import notify
        return bool(notify.send(title, text, urgency="critical" if urgent else "normal",
                                timeout_ms=0 if urgent else 8000, replace=tag))
    except Exception:
        return False


SETTLE = 4.0     # seconds with no new window: the browser has opened every window it restores


def running_pid(proc="/proc"):
    """running() for the installed copy and the person's profile, without looking at the installation: the pid or None
    (osyr/restore.py)."""
    return running(os.path.join(base(), PROGRAM), profile_path(), proc)


def place(pid, ws, wait=20.0, restoring=False, stay=False):
    """Moves every window of the program to workspace ws (a number, or a desktop's name: asked_desktop) if it opened
    elsewhere, and shows it (stay: never shown, the quiet mode). restoring: more windows may follow the first (the ones of last time), and each opens on
    the workspace the person is on at that moment: they are waited for until none came for SETTLE seconds, never
    longer than `wait` in all (`osyr app run` waits for this launcher: app.LAUNCHER_WAIT). Each window is moved once,
    so one the person takes elsewhere stays there; the later ones move without changing what is on the screen. (One the
    person opens on another workspace in those seconds is moved too, once: it cannot be told from a restored one.)"""
    from . import app
    end = time.monotonic() + wait
    words = ["number", str(ws)] if isinstance(ws, int) else [str(ws)]
    seen, last = set(), 0.0
    while time.monotonic() < end:
        wins = app.sway_windows() or {}
        mine = [(cid, w) for cid, w in wins.items() if w["pid"] == pid and cid not in seen]
        if mine:
            first = not seen
            for cid, w in mine:
                if ws and w["ws"] != ws and w.get("name") != ws:
                    app.sway(f"[con_id={cid}]", "move", "container", "to", "workspace", *words)
                    if first and not stay:
                        app.sway("workspace", *words)
                # (where it really is, read again: sway's word is not taken; `osyr app run` says it the same way)
                now = (app.sway_windows() or {}).get(cid)
                trace("placed", workspace=now["ws"] if now else None, wanted=ws, moved=bool(ws and w["ws"] != ws))
                seen.add(cid)
            last = time.monotonic()
            if not restoring:
                return True
        elif seen and time.monotonic() - last >= SETTLE:
            break
        time.sleep(0.25 if seen else 0.5)
    if len(seen) > 1:
        trace("placed-all", windows=len(seen))
    return bool(seen)


# --- closing it in order, at the end of a session ---------------------------------------------------------------
#
# What Firefox ESR 153 does (its source, and the real 153.9.0esr under a headless sway, 25 Dec 2026):
# - SIGTERM is NOT a clean quit. Its handler is never installed (Mozilla bug 2086801, fixed in Firefox 163, not in
#   ESR 153): it dies in about 60 ms, without writing sessionstore.jsonlz4, and the next start takes it for a crash.
# - All its windows closed one after another is, also slowly (3 s between them): it ends by itself in about 0.5 s, the
#   final state written, and every window of the series comes back when the person's setting says so.
# - A page that asks "leave this page?" keeps its window open, and about 3 s later the windows already closed no
#   longer count as open: only that one would come back.
# - It saves the open windows while it runs too (sessionstore-backups/recovery.jsonlz4, at most every 15 s, 2 s after a
#   change), and starts from that file after an unclean end. A save made while the windows close has only the ones left.
# So: that file is kept in memory, then every window is asked to close. While they go on closing it is let work, however
# slow. If STUCK seconds pass with no window fewer: for a person who reopens the last windows, SIGTERM, and the file as
# it was before the closing is put back (all the windows; what changed after that save is missing); for one who does
# not, a second request to close (Firefox takes it as "leave"), because after an unclean end Firefox would reopen the
# windows this person chose not to see again, and SIGTERM only STUCK seconds later. Never SIGKILL.

QUIT_WAIT = 15.0        # seconds, the most the end of a session waits for it
STUCK = 3.0             # no window closed for this long
NO_SCREEN = 5.0         # sway already gone: Firefox is ending by itself (about 1.5 s); SIGTERM after this
PREF_STARTUP = re.compile(r'^user_pref\("browser\.startup\.page",\s*([^)\n]*)\);', re.M)
SAVED = os.path.join("sessionstore-backups", "recovery.jsonlz4")
SAVED_MAX = 256 << 20


def profile_path():
    """Where profile_dir() puts the profile; nothing is made or checked."""
    return os.path.join(os.path.expanduser("~"), ".local", "share", "falken", "other-browser", "profile")


def _profile_text(profile, name, limit):
    try:
        with open(os.path.join(profile, name), encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except OSError:
        return ""


def reopens(profile):
    """Does it open the previous windows and tabs? Yes, the build's default (browser.startup.page 3, which is then not
    written in prefs.js), unless the person set another value (only read, never written)."""
    said = PREF_STARTUP.findall(_profile_text(profile, "prefs.js", 4 << 20))
    return not said or said[-1].strip() == "3"


def restores(profile):
    """Will this start bring windows back? The person's setting, or an unclean end the last time (read before it
    starts: Firefox writes its checkpoints again at once)."""
    marks = _profile_text(profile, "sessionCheckpoints.json", 1 << 16)
    return reopens(profile) or bool(marks and "sessionstore-final-state-write-complete" not in marks)


def saved_windows(profile):
    """(bytes, age in seconds) of the browser's own last save of its open windows, or (None, None)."""
    path = os.path.join(profile, SAVED)
    try:
        with open(path, "rb") as f:
            data = f.read(SAVED_MAX + 1)
            age = max(0, int(time.time() - os.fstat(f.fileno()).st_mtime))
    except OSError:
        return None, None
    return (data, age) if data.startswith(b"mozLz40\0") and len(data) <= SAVED_MAX else (None, None)


def put_back(profile, data):
    """After SIGTERM: the save from before the closing in the place of a later one. True if it was needed and done.
    Nothing when the browser did write its final state (sessionstore.jsonlz4), which it starts from first."""
    path = os.path.join(profile, SAVED)
    if data is None or os.path.lexists(os.path.join(profile, "sessionstore.jsonlz4")) \
            or saved_windows(profile)[0] == data:
        return False
    tmp = path + ".osyr"
    try:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return True
    except OSError as e:
        trace("put-back-failed", error=e.errno)
        return False


def _sway(*args, timeout=2.0):
    """swaymsg's output, or None (no sway, or no answer in `timeout`). Outside the desktop (the unit that runs at a
    power-off) the socket is looked for in the person's own runtime folder."""
    env = dict(os.environ)
    if not env.get("SWAYSOCK"):
        run = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        try:
            socks = sorted(n for n in os.listdir(run) if re.fullmatch(rf"sway-ipc\.{os.getuid()}\.\d+\.sock", n)
                           and os.path.isdir(f"/proc/{n.split('.')[2]}"))
        except OSError:
            socks = []
        if not socks:
            return None
        env["SWAYSOCK"] = os.path.join(run, socks[-1])
    try:
        p = subprocess.run(["swaymsg", *args], capture_output=True, text=True, timeout=max(0.1, timeout), env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout if p.returncode == 0 else None


def _windows(pid, timeout=2.0):
    """How many windows sway shows of this process; None when sway does not answer."""
    try:
        stack, n = [json.loads(_sway("-r", "-t", "get_tree", timeout=timeout) or "")], 0
    except ValueError:
        return None
    while stack:
        node = stack.pop()
        stack += (node.get("nodes") or []) + (node.get("floating_nodes") or [])
        n += node.get("pid") == pid
    return n


def _ours(proc="/proc"):
    """(pid, pidfd) of this person's running copy, or None: running() (the program of the browser's own folder,
    this person's process, this profile, the main process), the program file being root's, and looked at again with
    the pidfd open, so that no other process can take the number in between."""
    program = os.path.join(base(), PROGRAM)
    pid = running(program, profile_path(), proc)
    if pid is None:
        return None
    try:
        fd = os.pidfd_open(pid)
    except OSError:
        return None
    try:
        if running(program, profile_path(), proc) == pid \
                and os.stat(os.path.join(proc, str(pid), "exe")).st_uid == owner_uid():
            return pid, fd
    except OSError:
        pass
    os.close(fd)
    return None


def quit_in_order(wait=QUIT_WAIT):
    """The person's Firefox closed in an orderly way before their screen goes, so that its windows come back (see
    above). Waits at most `wait` seconds. {"code": NOT_RUNNING | OK (it closed by itself) | TERMINATED (after SIGTERM)
    | STILL_RUNNING, "s": seconds}; traced (codes and counts) unless it was not running."""
    t0 = time.monotonic()
    found = _ours()
    if found is None:
        return {"code": "NOT_RUNNING", "s": 0.0}
    pid, fd = found

    def spent():
        return time.monotonic() - t0

    def time_left():      # (a sway that does not answer never makes it longer)
        return min(2.0, wait - spent())
    try:
        profile = profile_path()
        keep = reopens(profile)
        saved, age = saved_windows(profile) if keep else (None, None)
        had = left = _windows(pid, time_left())
        if had:
            _sway(f"[pid={pid}]", "kill", timeout=time_left())
        asked, termed, code, still = 1 if had else 0, False, "STILL_RUNNING", spent()
        while True:
            if select.select([fd], [], [], 0.1)[0]:
                code = "TERMINATED" if termed else "OK"
                break
            t = spent()
            if t >= wait:
                break
            if termed:
                continue
            if had is None:
                term = t >= NO_SCREEN
            else:
                now = _windows(pid, time_left())
                if now is not None and left is not None and now < left:
                    still = t                 # (one fewer: it is closing them)
                left = now if now is not None else left
                if had and not left:
                    continue                  # (all closed: it is writing its final state)
                term = t - still >= STUCK
                if term and had and not keep and asked == 1:
                    _sway(f"[pid={pid}]", "kill", timeout=time_left())
                    asked, still, term = 2, t, False
            if term:
                termed = True
                try:
                    signal.pidfd_send_signal(fd, signal.SIGTERM)
                except OSError:
                    pass    # (it ended just now: the next turn sees it)
        back = put_back(profile, saved) if code == "TERMINATED" else False
    finally:
        os.close(fd)
    s = round(spent(), 1)
    trace("quit", code=code, s=s, windows=had, left=left, asked=asked, sigterm=termed, reopens=keep, saved_age=age,
          put_back=back)
    return {"code": code, "s": s}


def asked_desktop(environ):
    """The desktop `osyr app run Other browser --desktop N` asked for (DESKTOP_ENV): its number, or its name when it
    is one a sway command may carry (osyr/desks.py NAME); None when not asked or not a desktop."""
    from . import desks
    said = str(environ.get(DESKTOP_ENV) or "").strip()
    if re.fullmatch(r"[1-9]\d{0,2}", said):
        return int(said)
    return said if desks.NAME.fullmatch(said) and not said.isdigit() else None


def log_path():
    d = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "osyr")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return os.path.join(d, "other-browser.log")


LOG_MAX = 256 * 1024     # then the log becomes other-browser.log.old (both go into the problem report: codes only)


def trace(event, **kw):
    """One line of codes, versions and numbers (never an address: only whether there was one)."""
    try:
        path = log_path()
        if os.path.exists(path) and os.path.getsize(path) > LOG_MAX:
            os.replace(path, path + ".old")
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "ev": event, **kw}) + "\n")
    except OSError:
        pass


def remove_old_extension(profile):
    """Takes <profile>/extensions/falken-browser@osyr.org.xpi out, and nothing else: the unsigned copy the policy of
    Mozilla's build put there would hide the browser's own and be disabled. Only a plain file of this person's, in
    a real folder of the profile: no link is followed or removed. True when it was taken out."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fds = []
    try:
        fds.append(os.open(profile, flags))
        fds.append(os.open("extensions", flags, dir_fd=fds[0]))
        st = os.stat(EXT_COPY, dir_fd=fds[1], follow_symlinks=False)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            trace("old-extension-kept")
            return False
        os.unlink(EXT_COPY, dir_fd=fds[1])
        trace("old-extension-removed")
        return True
    except FileNotFoundError:
        return False
    except OSError as e:
        trace("old-extension-kept", error=e.errno)
        return False
    finally:
        for fd in fds:
            os.close(fd)


def check_profile_version(profile, version):
    """Refused when the profile was last used by a newer major version (compatibility.ini, LastVersion): the browser
    would not read it, and --allow-downgrade (never passed) could lose what is in it."""
    said = re.search(r"^LastVersion=(\d{1,5})\.", _profile_text(profile, "compatibility.ini", 1 << 16), re.M)
    mine = int(numbers(version).split(".")[0])
    if said and int(said.group(1)) > mine:
        raise Refused("OTHER_BROWSER_NEWER_PROFILE",
                      f"{NAME} was not opened: your bookmarks, tabs and sign-ins were last used by a newer version of "
                      f"the browser (version {int(said.group(1))}; this one is {mine}), and opening them with an older "
                      "one could damage them. They are untouched. Go back to the newer OSYR version (install its "
                      "update again) and open the browser there.")


def memory_place():
    """In the browser's process before it starts: memorder.TAB_SHOWN (osyr/memorder.py). A refusal leaves it as it was."""
    from . import memorder
    memorder.own(memorder.TAB_SHOWN)


def launch(argv):
    """The launcher's work. Exit codes: 0 open (or shown), 1 refused or failed, NOT_HANDED, UNUSABLE.
    --open ADDRESS: the person's address from the Falken browser's entry points (browser_app.open_): NOT_HANDED when
    the running copy could not be given it. --link ADDRESS: a link of another program (osyr-link.desktop): a tab of
    the Falken browser when the image does not have the browser.
    --quit: closes it in order instead (quit_in_order: osyr-session, osyr-other-browser-quit@.service); 0, or 1 when it
    is still running."""
    if argv == ["--quit"]:
        return 1 if quit_in_order()["code"] == "STILL_RUNNING" else 0
    mode = argv[0] if len(argv) == 2 and argv[0] in ("--open", "--link") else None
    if mode:
        argv = argv[1:]
    if len(argv) > 1:
        print("usage: osyr-other-browser [address]", file=sys.stderr)
        return 1
    url = argv[0] if argv else None
    if url:
        url = ascii_url(url)   # (every form: the link compares the same string, browser_link.launcher_peer)
    stay = os.environ.get(STAY_ENV) == "1"
    # A restore's start says nothing: what there is to say is said when the person opens it themselves
    quiet = os.environ.get(RESTORE_ENV) == "1" and url is None and not mode
    note = (lambda *a, **k: None) if quiet else say
    try:
        check_address(url, os.environ)
        if not os.environ.get("WAYLAND_DISPLAY"):
            raise Refused("APP_NO_SESSION", f"{NAME} opens from the graphical session")
        try:
            version, program = installed()
        except Refused as e:
            if e.code != "NOT_INSTALLED":
                raise
            if quiet:   # (a restore: nothing is said)
                trace("not-installed-quiet")
                return 1
            if mode != "--link":   # (a link goes to the Falken browser with nothing said)
                note(NAME, e.text)
            return unusable(mode, url) if mode else 1
        c = condition(version)
        if c["state"] == "late" and not quiet:
            say(NAME, words(c), urgent=True)
        profile = profile_dir()
        cache_dir(os.path.expanduser("~"))
        foreign = foreign_files(clean_env(os.environ))
        if foreign:
            raise Refused("OTHER_BROWSER_FOREIGN_FILES",
                          f"{NAME} was not opened: {foreign[0]} holds something a browser would start or load as a "
                          f"program, and {NAME} uses nothing there. OSYR did not put it there. If you did not either, "
                          f"remove it (rm -r {shlex.quote(foreign[0])}) and open it again.")
        from . import app
        with start_lock():
            pid = running(program, profile)
            if not pid:
                check_profile_version(profile, version)
                remove_old_extension(profile)
                restoring = restores(profile)     # (before it starts: see restores)
                # (asked for a desktop: `osyr app run` has shown it already, and the window goes there; else the
                # browser's)
                ws = asked_desktop(os.environ) or browser_desktop(app)
                with open(log_path(), "a", encoding="utf-8") as log:
                    # (its place when memory runs out: a web browser's, like the Falken browser's tab on show, never
                    # the session's -100 that Super+Shift+B's sway exec would give it; its processes inherit it)
                    child = subprocess.Popen(command(program, profile, url), env=clean_env(os.environ),
                                             cwd=os.path.expanduser("~"), stdin=subprocess.DEVNULL, stdout=log,
                                             stderr=log, start_new_session=True, preexec_fn=memory_place)
        if pid:
            if not stay:
                app.sway(f"[pid={pid}]", "focus")
            trace("focus", version=version, address=bool(url))
            if url and not hand_over(url):
                not_handed()
                return NOT_HANDED if mode == "--open" else 0
            return 0
        trace("start", version=version, pid=child.pid, workspace=ws, address=bool(url))
        try:
            child.wait(timeout=2)
            trace("ended-at-once", code=child.returncode)
            note(NAME, f"{NAME} closed right after starting (exit {child.returncode}); the log is "
                      "~/.local/state/osyr/other-browser.log", urgent=True)
            return unusable(mode, url)
        except subprocess.TimeoutExpired:
            pass
        if not place(child.pid, ws, restoring=restoring, stay=stay):
            trace("no-window", pid=child.pid)
        if not quiet:
            remind_at_launch()
        return 0
    except Refused as e:
        trace("refused", code=e.code)
        note(NAME, e.text, urgent=e.code in ("UNSAFE_INSTALL", "OTHER_BROWSER_FOREIGN_FILES",
                                             "OTHER_BROWSER_NEWER_PROFILE"))
        if e.code in ("UNSAFE_INSTALL", "OTHER_BROWSER_FOREIGN_FILES", "OTHER_BROWSER_BAD_FOLDER",
                      "OTHER_BROWSER_NEWER_PROFILE"):
            return unusable(mode, url)
        return 1
