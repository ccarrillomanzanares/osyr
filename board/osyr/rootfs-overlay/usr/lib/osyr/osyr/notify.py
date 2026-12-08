"""Desktop notifications (mako) over standard D-Bus, without libnotify."""
import os
import pwd
import re
import subprocess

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


def send_to_user(title, body="", urgency="normal", user="osyr", timeout_ms=10000):
    """From a system service (root): to the graphical session of 'user'.
    If there is no session (no user bus), it does nothing."""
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
