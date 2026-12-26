"""osyr update other-browser — the other browser: its state, an update now, the notice at login; and its launcher
(/usr/lib/osyr/osyr-other-browser, Super+Shift+B, `osyr app run "Other browser"`).

What it is (developers' note): Mozilla's Firefox ESR, unchanged, installed and kept up to date by
osyr-firefox-update (osyr/firefox_update.py) in /home/.osyr/firefox, outside the A/B image. People never read
that name in OSYR (decided 20 Dec 2026): menus, help, notices and commands say "Other browser". The program's own
windows still say what it is: they are its maker's, untouched. Once installed it is "the browser" (the_browser).

The launcher, every time:
- refuses an installation it cannot trust: the folder, the version and every file in it must belong to the
  installer's account (osyr-firefox), not be writable by anyone else, and hold no link;
- runs it with the person's own profile in ~/.local/share/falken/other-browser (a folder the assistant's file
  tools and box never see, like the Falken browser's), with --no-remote (no other program can hand it an address
  or a command through the session bus), on Wayland, with a cleaned environment (no debugging or automation
  variables, no preloaded libraries);
- opens it on workspace 2, the browser's (the first free one from 3 while a Falken browser window is there);
- takes an address only from the person: started by the assistant (OSYR_CHAT_SESSION is set) it opens with no
  address (phase A: the assistant may start it, never send it to a page);
- tells the person when an update failed or is late; when it is not installed, asks the installer to fetch it
  and opens it when it is ready.
"""
import contextlib
import fcntl
import json
import os
import pwd
import re
import select
import shlex
import signal
import stat
import subprocess
import sys
import time
import urllib.parse

from . import firefox_update as fu
from .result import Result, fail
from .security import SUDO

NAME = "Other browser"
APP_ID = "osyr-other-browser"          # the window's app id and the .desktop file's name
ACCOUNT = "osyr-firefox"
UNIT = "osyr-firefox-update@person.service"
START = [SUDO, "-n", "/usr/bin/systemctl", "start", "--no-block", UNIT]
SESSION_ENV = "OSYR_CHAT_SESSION"      # set by osyr-chat for its tools (osyr/memory.py)
DESKTOP_ENV = "OSYR_OTHER_BROWSER_DESKTOP"   # `osyr app run Other browser --desktop N`: the desktop its window goes to
                                            # (the launcher is the one placer of its window: app.run reads it after)
LATE_DAYS = 16                         # no good check for this long: more than one release (two weeks) may be missed
# A failed update for want of a network is no desktop notice until the last good check is this old: one bad morning
# (the check ran before the Wi-Fi was up) is not news; two days without any good check is. Only the notice waits.
QUIET_HOURS = 48
QUIET_RUNS = 3                         # ... or this many daily runs in a row ended without a network (a stuck clock)
TAG = "other-browser"                  # the notices' tag; the network failure's has its own, the one ever withdrawn
NET_TAG = "other-browser-network"
WATCH_EVERY, WATCH_FOR = 60, 24 * 3600   # seconds: how a shown notice is looked after, to withdraw it
BROWSER_DESKTOP = 2                    # the desktop of "the browser" (app.BROWSER_DESKTOP)
NOT_HANDED = 4                         # `--open`: the running copy could not be given the address (the person was told)
UNUSABLE = 5                           # `--open`: this copy cannot be used (said): the Falken browser instead
STAY_ENV = "OSYR_OTHER_BROWSER_STAY"   # the quiet mode: the person's screen and focus are not moved
RESTORE_ENV = "OSYR_OTHER_BROWSER_RESTORE"  # started by osyr/restore.py at login: no notice of any kind, no download
HAND_WAIT = 8.0                        # seconds the running copy's host is waited for
PERSON_ASK = 10.0                      # seconds the link is waited for one "person-open"
INSTALL_WAIT = 20 * 60                 # seconds the launcher waits for a first install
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


def base():
    return os.environ.get("OSYR_FIREFOX_BASE", fu.BASE)


def owner_uid():
    if os.environ.get("OSYR_FIREFOX_UID", "").isdigit():   # (the tests)
        return int(os.environ["OSYR_FIREFOX_UID"])
    try:
        return pwd.getpwnam(ACCOUNT).pw_uid
    except KeyError:
        return None


def _trusted(path, uid, kind):
    """lstat of path; Refused unless it is a real folder/file of uid (or of root, for the folder above), not writable
    by the group or others."""
    try:
        st = os.lstat(path)
    except OSError:
        raise Refused("NOT_INSTALLED", f"{NAME} is not installed")
    ok_type = stat.S_ISREG(st.st_mode) if kind == "file" else stat.S_ISDIR(st.st_mode)
    owners = (uid, 0) if kind == "parent" else (uid,)
    if not ok_type or st.st_uid not in owners or st.st_mode & 0o7022:
        raise Refused("UNSAFE_INSTALL", f"{NAME}'s files can be changed by someone else ({path}): it is not started")
    return st


def installed(top=None):
    """(version, path of the program) of the installed copy, after checking every file of it. Refused when there is
    none (NOT_INSTALLED) or it is not safe (UNSAFE_INSTALL)."""
    top = top or base()
    uid = owner_uid()
    if uid is None:
        raise Refused("NOT_INSTALLED", f"{NAME} is not part of this OSYR image")
    _trusted(os.path.dirname(top.rstrip("/")), uid, "parent")
    _trusted(top, uid, "dir")
    version = fu.target(top, "current")
    if not version:
        raise Refused("NOT_INSTALLED", f"{NAME} is not installed")
    _trusted(os.path.join(top, "versions"), uid, "dir")
    root = os.path.join(top, "versions", version)
    _trusted(root, uid, "dir")
    for d, dirs, files in os.walk(root):
        for n in dirs:
            _trusted(os.path.join(d, n), uid, "dir")
        for n in files:
            _trusted(os.path.join(d, n), uid, "file")
    program = os.path.join(root, "firefox", "firefox")
    _trusted(program, uid, "file")
    if not os.access(program, os.X_OK):
        raise Refused("UNSAFE_INSTALL", f"{NAME}'s program cannot be run")
    return version, program


def condition(st, version):
    """What to tell the person: {"state": not-installed|installing|ok|late|failed|held, ...}."""
    out = {"version": version, "checked": st.get("last_ok"), "available": st.get("available")}
    err = st.get("error") if isinstance(st.get("error"), dict) else None
    if err:
        out["error"] = {"code": str(err.get("code"))[:40], "at": err.get("at")}
    if not version:
        busy = st.get("wanted") and not err and isinstance(st.get("last_try"), int) \
            and 0 <= time.time() - st["last_try"] < INSTALL_WAIT
        out["state"] = "failed" if err else "installing" if busy else "not-installed"
        return out
    # Late: no good check for LATE_DAYS; or the release that runs was signed more than STALE_DAYS ago, so checks that
    # keep saying "nothing newer" are not believed (fu.STALE_DAYS); or when it was signed is not known. A clock set
    # in the past hides both by as much as it is wrong, no more (an age below 0 is not late: the clock is behind).
    t = time.time()
    signed = fu.signed_time(st, version)
    out["signed"] = signed
    unchecked = not isinstance(st.get("last_ok"), int) or t - st["last_ok"] > LATE_DAYS * 86400
    why = "unchecked" if unchecked else "unknown-age" if signed is None \
        else "old-release" if t - signed > fu.STALE_DAYS * 86400 else None
    out["state"] = "failed" if err else "late" if why else "held" if st.get("held") else "ok"
    if out["state"] == "late":
        out["why"] = why
    # A failure that is only the network's (never when it is also late or old: those are told as always). Quiet while
    # both say it is recent: the clock (a last check "in the future" is not believed) and the count of daily runs.
    if out["state"] == "failed" and err.get("network") is True and why is None:
        out["network"] = True
        fails = st.get("net_fails")
        if 0 <= t - st["last_ok"] < QUIET_HOURS * 3600 and type(fails) is int and fails < QUIET_RUNS:
            out["quiet"] = True
    if st.get("held"):
        out["held"] = st["held"]
    return out


def day(t):
    return time.strftime("%d %b %Y", time.localtime(t)) if isinstance(t, (int, float)) else "never"


def words(c):
    """The person's sentence for a condition (no maker's name in it)."""
    s = c["state"]
    if s == "not-installed":
        return f"{NAME} is not installed. It is downloaded the first time you open it (Super+Shift+B)."
    if s == "installing":
        return f"{NAME} is being downloaded and checked; it opens by itself when ready."
    if s == "failed" and not c.get("version"):
        return f"{NAME} could not be installed ({c['error']['code']}). Try again later: osyr update other-browser now"
    if s == "failed":
        return (f"{NAME} could not be updated ({c['error']['code']}, last good check {day(c.get('checked'))}). "
                f"It still runs version {c['version']}, which may lack security fixes. Try: osyr update other-browser now")
    if s == "late" and c.get("why") == "old-release":
        return (f"{NAME} runs version {c['version']}, published on {day(c.get('signed'))}. Newer versions with "
                "security fixes should exist by now, yet every check finds none: this network may not be reaching "
                "the maker's site honestly, or the maker stopped this series. Use it only for sites you trust; "
                "on another network run: osyr update other-browser now")
    if s == "late" and c.get("why") == "unknown-age":
        return (f"{NAME} runs version {c['version']}, but its publication date is not known (its record was lost). "
                "Run: osyr update other-browser now")
    if s == "late":
        return (f"{NAME} has not been checked for updates since {day(c.get('checked'))}: version {c['version']} may "
                "lack security fixes. Connect to the Internet, or run: osyr update other-browser now")
    if s == "held":
        return (f"{NAME} runs version {c['version']}: an administrator went back from {c['held']}; "
                "a later version will be installed when it comes")
    return f"{NAME} is up to date (version {c['version']}, checked {day(c.get('checked'))})."


def current_condition():
    try:
        version = installed()[0]
    except Refused as e:
        if e.code == "UNSAFE_INSTALL":
            return {"state": "unsafe", "text": e.text}
        version = None
    c = condition(fu.read_state(base()), version)
    c["text"] = words(c)
    return c


# --- the commands ---------------------------------------------------------------------------------------------

def status(args=None):
    c = current_condition()
    ok = c["state"] in ("ok", "not-installed", "installing", "held")
    return Result(ok, "OK" if ok else "OTHER_BROWSER_" + c["state"].upper().replace("-", "_"),
                  {k: v for k, v in c.items() if k not in ("text", "quiet", "network")}, text=c["text"],
                  hint=None if ok else "The person can run: osyr update other-browser now")


def now(args=None):
    try:
        p = subprocess.run(START, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return fail("OTHER_BROWSER_START_FAILED", None, {"error": str(e)})
    if p.returncode != 0:
        return fail("OTHER_BROWSER_START_FAILED", "Only the people of this computer can ask for it.",
                    {"error": (p.stderr or "")[-200:]})
    return Result(True, "OK", {"started": UNIT}, text=f"{NAME}: looking for a new version now (osyr update "
                  "other-browser status says how it went).")


def warning():
    """One line for `osyr sys status`, or None."""
    try:
        c = current_condition()
    except Exception:
        return None
    return c["text"] if c["state"] in ("failed", "late", "unsafe") else None


def notice(args=None):
    """At login (the sway config): a desktop notice when an update failed or is late."""
    try:
        c = current_condition()
    except Exception:
        c = {"state": "unknown"}
    w = c["text"] if c["state"] in ("failed", "late", "unsafe") and not c.get("quiet") else None
    if w:
        tell(c)
    return Result(True, "OK", {"notice": bool(w)}, text=w or "")


def tell(c):
    """The urgent notice of a failed or late condition. The network failure's goes under its own tag and is watched,
    to be withdrawn after a good check; every other one (signature, hash, files, late, old) stays until the person
    dismisses it."""
    if not c.get("network"):
        say(NAME, c.get("text") or words(c), urgent=True)
        return
    from . import notify
    forget_old_tag()
    if say(NAME, c.get("text") or words(c), urgent=True, tag=NET_TAG) and notify._tag_id(NET_TAG):
        watch_start()


def forget_old_tag():
    """A notice id kept from an earlier session may now be another notice's: it is not replaced."""
    from . import notify
    try:
        path = notify._tag_file(NET_TAG)
        if os.path.getmtime(path) < os.path.getmtime(os.environ["SWAYSOCK"]):
            os.unlink(path)
    except (OSError, KeyError):
        pass


def watch_start():
    """A small process that withdraws the network failure's notice once a check succeeds."""
    program = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "osyr-other-browser")
    try:
        subprocess.Popen([sys.executable, "-I", program, "--watch-notice"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        trace("watch-failed", error=e.errno)


def watch_lock():
    """The one watcher's lock, held while its file is open; None when another holds it (or there is no place)."""
    run = os.environ.get("XDG_RUNTIME_DIR") or ""
    if not run.startswith("/"):
        return None
    try:
        os.makedirs(os.path.join(run, "osyr"), mode=0o700, exist_ok=True)
        f = open(os.path.join(run, "osyr", "other-browser-watch.lock"), "a")
    except OSError:
        return None
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def watch_notice(sleep=time.sleep, clock=time.monotonic):
    """The update runs as another account and cannot reach the desktop: the session looks at its state, and closes
    the network failure's notice (NET_TAG, nothing else) after a good check. Ends then, when that notice is gone,
    with the graphical session, or after WATCH_FOR; only the first of these withdraws anything."""
    from . import notify
    lock = watch_lock()
    if lock is None:
        return 0
    with lock:
        end = clock() + WATCH_FOR
        while clock() < end and notify._tag_id(NET_TAG):
            sleep(WATCH_EVERY)
            sway = os.environ.get("SWAYSOCK")
            if sway and not os.path.exists(sway):
                break
            st = fu.read_state(base())
            if "error" not in st and "last_ok" in st:
                notify.close(NET_TAG)
                trace("notice-withdrawn")
                break
    return 0


def rollback(args=None):
    """The administrator's: back to the version before (its own account does it: sudo asks the password)."""
    try:
        p = subprocess.run([SUDO, "-u", ACCOUNT, "/usr/lib/osyr/osyr-firefox-update", "rollback"],
                           capture_output=True, text=True, timeout=120)
        out = json.loads((p.stdout or "").strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError) as e:
        return fail("OTHER_BROWSER_ROLLBACK_FAILED", "Only an administrator can do this.", {"error": str(e)[:200]})
    if not out.get("ok"):
        return fail("OTHER_BROWSER_" + str(out.get("code"))[:40], None, {"detail": out.get("detail")})
    st = out.get("state") or {}
    return Result(True, "OK", {"version": st.get("version"), "held": st.get("held")},
                  text=f"{NAME} is back to version {st.get('version')}; {st.get('held')} will not be installed again.")


# --- The vault and the other browser: one switch, and a reminder of it (the owner's decision, 22 Dec 2026) ----------
# The vault fills Firefox only while the assistant's use of Firefox (browser.engine.firefox) is on: no second switch.
# So the person is told once, ever: the first time the other browser opens while a vault exists and the switch is
# off, or, if that comes first, when a vault is made or imported while the other browser is installed and the switch is
# off. A marker in ~/.local/state/osyr says it was shown; if it cannot be written (a full or read-only disk), a flag in
# $XDG_RUNTIME_DIR keeps it to once a session, and with neither it is not shown. `osyr passwords status` says it too,
# every time, while the switch is off and the other browser is installed.

VAULT_REMINDER = ("Your password vault fills sign-in pages in Firefox (the other browser) only while the assistant's "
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
    """A cheap look, for `osyr passwords status`: the other browser is part of this image and a version is in place
    (its 'current' link). installed() checks every file of it, which is too slow to run at every status."""
    try:
        return owner_uid() is not None and bool(fu.target(base(), "current"))
    except Exception:  # noqa: BLE001
        return False


def the_browser():
    """THE one decision of which browser "the browser" is (the owner, 25 Dec 2026): "firefox" when a version of it is
    in place, "cog" (the Falken browser, as before) otherwise. A cheap look: the launcher checks every file before it
    starts anything, and refuses a copy it cannot trust."""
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
    p = sub.add_parser("other-browser", help="the other browser: whether it is up to date, update it now")
    s = p.add_subparsers(dest="ob_action", required=True)
    s.add_parser("status", help="its version and whether it is up to date").set_defaults(func=status)
    s.add_parser("now", help="look for a new version now (installs it the first time)").set_defaults(func=now)
    s.add_parser("notice", help="a desktop notice if an update failed or is late (at login)").set_defaults(func=notice)
    s.add_parser("rollback", help="(administrators) back to the version before").set_defaults(func=rollback)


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


def clean_env(environ):
    env = {k: v for k, v in environ.items() if k in KEEP_ENV or (k.startswith("LC_") and k[3:].isalpha())}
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
    top = os.path.dirname(os.path.dirname(os.path.dirname(program)))   # (base/versions)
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
        if exe.startswith(top + "/") and profile.encode() in args and b"-contentproc" not in args:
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
    return running(os.path.join(base(), "versions", "-", "firefox", "firefox"), profile_path(), proc)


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
PREF_REOPEN = re.compile(r'^user_pref\("browser\.startup\.page",\s*3\);', re.M)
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
    """The person's own setting "Open previous windows and tabs" (only read, never written)."""
    return bool(PREF_REOPEN.search(_profile_text(profile, "prefs.js", 4 << 20)))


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
    """(pid, pidfd) of this person's running copy, or None: running() (its program under the browser's own folder,
    this person's process, this profile, the main process), the program file belonging to the installer's account, and
    looked at again with the pidfd open, so that no other process can take the number in between."""
    program = os.path.join(base(), "versions", "-", "firefox", "firefox")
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


def start_install(url):
    """Asks the installer for a first install and leaves a waiter that opens it when it is ready."""
    try:
        p = subprocess.run(START, capture_output=True, text=True, timeout=30)
        ok = p.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    trace("install-asked", ok=ok)
    if not ok:
        say(NAME, f"{NAME} is not installed, and the installer could not be started.", urgent=True)
        return 1
    say(NAME, f"{NAME} is being downloaded from its maker and its signature checked (about 85 MB). "
              "It opens by itself when ready.")
    subprocess.Popen([sys.executable, "-I", os.path.abspath(sys.argv[0]), "--after-install"] + ([url] if url else []),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return 75


def wait_install(url):
    end = time.time() + INSTALL_WAIT
    while time.time() < end:
        time.sleep(3)
        c = condition(fu.read_state(base()), fu.target(base(), "current"))
        if c["state"] == "failed":
            say(NAME, words(c), urgent=True)
            trace("install-failed", code=c["error"]["code"])
            return 1
        if c.get("version"):
            return launch([url] if url else [])
    say(NAME, f"{NAME} is still not installed after 20 minutes: osyr update other-browser status", urgent=True)
    return 1


def memory_place():
    """In the browser's process before it starts: memorder.TAB_SHOWN (osyr/memorder.py). A refusal leaves it as it was."""
    from . import memorder
    memorder.own(memorder.TAB_SHOWN)


def launch(argv):
    """The launcher's work. Exit codes: 0 open (or shown), 75 being installed, 1 refused or failed, NOT_HANDED, UNUSABLE.
    --open ADDRESS: the person's address from the Falken browser's entry points (browser_app.open_): NOT_HANDED when
    the running copy could not be given it. --link ADDRESS: a link of another program (osyr-link.desktop): nothing at
    all when it is not installed (never a download for a link).
    --quit: closes it in order instead (quit_in_order: osyr-session, osyr-other-browser-quit@.service); 0, or 1 when it
    is still running."""
    if argv == ["--quit"]:
        return 1 if quit_in_order()["code"] == "STILL_RUNNING" else 0
    if argv == ["--watch-notice"]:
        return watch_notice()
    if argv[:1] == ["--after-install"]:
        return wait_install(argv[1] if len(argv) > 1 else None)
    mode = argv[0] if len(argv) == 2 and argv[0] in ("--open", "--link") else None
    if mode:
        argv = argv[1:]
    if mode == "--link" and the_browser() != "firefox":
        return 1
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
            if quiet:   # (a restore: nothing is said, nothing downloaded)
                trace("not-installed-quiet")
                return 1
            c = condition(fu.read_state(base()), None)
            if c["state"] == "installing":
                note(NAME, words(c))
                return unusable(mode, url) if mode else 75
            if mode:   # (half-installed: a version's link and no version)
                note(NAME, e.text)
                return unusable(mode, url)
            return start_install(None if os.environ.get(SESSION_ENV) else url)
        c = condition(fu.read_state(base()), version)
        if c["state"] in ("failed", "late") and not c.get("quiet") and not quiet:
            tell(c)   # (the condition's own notice: tagged and watched when it is only the network's)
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
        note(NAME, e.text, urgent=e.code in ("UNSAFE_INSTALL", "OTHER_BROWSER_FOREIGN_FILES"))
        if e.code in ("UNSAFE_INSTALL", "OTHER_BROWSER_FOREIGN_FILES", "OTHER_BROWSER_BAD_FOLDER"):
            return unusable(mode, url)
        return 1
