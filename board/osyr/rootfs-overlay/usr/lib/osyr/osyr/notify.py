"""Desktop notifications (mako) over standard D-Bus, without libnotify."""
import hashlib
import json
import os
import pwd
import re
import subprocess

from . import multiuser as mu
from . import seat

URGENCY = {"low": "0", "normal": "1", "critical": "2"}
# busctl takes options from any place on its line, and the title and the text come from
# outside (a reminder, an error, a device's name): everything after "--" is taken as it is.
BUSCTL = ["busctl", "--user", "--", "call"]


def _env():
    env = dict(os.environ)
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path=/run/user/{os.getuid()}/bus")
    return env


def _tag_file(tag):
    """Where the id of the notice shown under a tag is kept (a tag is a fixed word of OSYR's, never outside text)."""
    state = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(state, "osyr", f"notice-{re.sub(r'[^a-z0-9-]', '', tag)}.id")


def _tag_id(tag):
    try:
        with open(_tag_file(tag)) as f:
            return int(f.read().strip() or 0)
    except (OSError, ValueError):
        return 0


def send(title, body="", urgency="normal", timeout_ms=8000, replace=None, app="OSYR"):
    """replace: a tag; a notice sent with the same tag takes the place of the one before (D-Bus replaces_id).
    app: the sender's name, which mako's settings can single out ("OSYR camera": on the overlay layer)."""
    old = _tag_id(replace) if replace else 0
    p = subprocess.run(
        [*BUSCTL, "org.freedesktop.Notifications",
         "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "Notify",
         "susssasa{sv}i", app, str(old), "", title, body, "0",
         "1", "urgency", "y", URGENCY.get(urgency, "1"), str(timeout_ms)],
        capture_output=True, env=_env(), timeout=10, text=True)
    if replace and p.returncode == 0:
        m = re.search(r"u (\d+)", p.stdout or "")
        if m:
            try:
                os.makedirs(os.path.dirname(_tag_file(replace)), exist_ok=True)
                with open(_tag_file(replace), "w") as f:
                    f.write(m.group(1))
            except OSError:
                pass
    return p.returncode == 0


def close(tag):
    """Closes the notice shown under this tag, if there is one."""
    nid = _tag_id(tag)
    if not nid:
        return False
    try:
        os.unlink(_tag_file(tag))
    except OSError:
        pass
    p = subprocess.run([*BUSCTL, "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                        "org.freedesktop.Notifications", "CloseNotification", "u", str(nid)],
                       capture_output=True, env=_env(), timeout=10)
    return p.returncode == 0


def send_to_user(title, body="", urgency="normal", user=None, timeout_ms=10000):
    """From a system service (root): to the graphical session of 'user'; without one, to the person on screen
    (the active session on seat0). If there is nobody on screen, or the person has no user bus, it does nothing
    and returns False."""
    if user is None:
        who = seat.active_person()
        if who is None:
            return False
        user = who[0]
    try:
        pw = pwd.getpwnam(user)
    except KeyError:
        return False
    uid = pw.pw_uid
    bus = f"/run/user/{uid}/bus"
    if not os.path.exists(bus):
        return False
    p = subprocess.run(
        [*BUSCTL, "org.freedesktop.Notifications",
         "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "Notify",
         "susssasa{sv}i", "OSYR", "0", "", title, body, "0",
         "1", "urgency", "y", URGENCY.get(urgency, "1"), str(timeout_ms)],
        capture_output=True, timeout=15, user=uid, group=pw.pw_gid, extra_groups=[],
        env={"DBUS_SESSION_BUS_ADDRESS": f"unix:path={bus}", "XDG_RUNTIME_DIR": f"/run/user/{uid}",
             "HOME": pw.pw_dir, "PATH": "/usr/bin:/bin"})
    return p.returncode == 0


# --- Notices for administrators (updates, the system's health) --------------------------------------------------
# Shown to the person on screen if that person is an administrator; otherwise they wait in NOTICES (root:wheel,
# 0770, one small JSON file per notice, named by a hash so the same notice is kept once) until an administrator
# logs in and `osyr-notices show` (started by their session) shows and removes them.

NOTICES = mu.NOTICES
MAX_QUEUED = 50
MAX_TITLE, MAX_BODY = 200, 2000


def _wheel_gid():
    try:
        import grp   # (here: osyr-mobile copies this module and Android's Python has no grp)
        return grp.getgrnam(mu.ADMIN_GROUP).gr_gid
    except (ImportError, KeyError):
        return None


def queue(title, body="", urgency="normal", timeout_ms=10000, folder=None):
    """Keeps a notice for the next administrator who logs in. Returns True when it is kept (or already was)."""
    folder = folder or NOTICES
    title, body = str(title)[:MAX_TITLE], str(body)[:MAX_BODY]
    if urgency not in URGENCY:
        urgency = "normal"
    key = hashlib.sha256(json.dumps([title, body]).encode()).hexdigest()[:24]
    path = os.path.join(folder, key + ".json")
    try:
        os.makedirs(folder, mode=0o770, exist_ok=True)
        gid = _wheel_gid()
        as_root = os.geteuid() == 0 and gid is not None
        # (the folder is the administrators' too: owners and modes are set on descriptors, never by a name that one
        # of them could have turned into a link meanwhile)
        dfd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            if as_root:
                os.fchown(dfd, 0, gid)
                os.fchmod(dfd, 0o770)
        finally:
            os.close(dfd)
        if os.path.exists(path):
            return True
        if len([n for n in os.listdir(folder) if n.endswith(".json")]) >= MAX_QUEUED:
            return False
        tmp = os.path.join(folder, "." + key + ".tmp")
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o660)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            if as_root:
                os.fchown(f.fileno(), 0, gid)
            os.fchmod(f.fileno(), 0o660)
            json.dump({"title": title, "body": body, "urgency": urgency, "timeout_ms": int(timeout_ms)}, f)
        os.replace(tmp, path)
    except (OSError, ValueError):
        return False
    return True


def send_to_admin(title, body="", urgency="normal", timeout_ms=10000):
    """An update or system-health notice: to the person on screen if an administrator, otherwise kept for the next
    administrator who logs in. True when it was shown or kept."""
    who = seat.active_person()
    if who is not None and seat.is_admin(who[0]) and send_to_user(title, body, urgency, user=who[0], timeout_ms=timeout_ms):
        return True
    return queue(title, body, urgency, timeout_ms)


def show_pending(folder=None):
    """In an administrator's own session: shows the notices that waited and removes them. Returns how many were
    shown. Does nothing for anybody who is not an administrator (they cannot read the folder anyway)."""
    folder = folder or NOTICES
    try:
        name = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return 0
    if not seat.is_admin(name):
        return 0
    shown = 0
    try:
        names = sorted(n for n in os.listdir(folder) if re.fullmatch(r"[0-9a-f]{24}\.json", n))
    except OSError:
        return 0
    for n in names:
        path = os.path.join(folder, n)
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            ok = send(str(d.get("title", ""))[:MAX_TITLE], str(d.get("body", ""))[:MAX_BODY],
                      d.get("urgency", "normal"), int(d.get("timeout_ms", 10000)))
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
        if ok:
            shown += 1
            try:
                os.unlink(path)
            except OSError:
                pass
    return shown
