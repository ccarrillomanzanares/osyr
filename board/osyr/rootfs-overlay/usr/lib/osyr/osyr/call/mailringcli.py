"""osyr call mailring on | off | status | hours HH-HH | hours off | mute <minutes> | mute off | always <contact> |
always remove <contact>: ring mode's watcher of the person's mailbox (docs/CALLS-PLAN.md 5.10, osyr/call/mailring.py).

Who may do what (RING-MODE-PLAN, decision Q12 and its security review):
- `status` and `off` are free (the assistant may run them; neither shows an address, a subject or a link).
- `on` is the person's alone: it shows the consent text and asks at a terminal; the assistant gets USER_ONLY with the
  hint to run it in a terminal (the same pattern as `card save --device`).
- A change that makes the device ring MORE is the person's alone too: quiet hours off or made shorter, a mute
  shortened or lifted, a contact added to the "always ring" list. Making it ring less is free: quiet hours set or
  widened, a mute set or made longer, a contact taken off the list.
"""
import os
import subprocess
import time

from ..result import Result, fail
from . import mailring as mr
from . import private as pv
from . import trust

UNIT = "osyr-mail-ring.service"


def _systemctl(*words):
    """systemctl --user ...: True when it worked."""
    try:
        return subprocess.run(["systemctl", "--user", *words], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _ask_here(question):
    """The person's yes at a terminal: True / False, or None when there is no terminal (the assistant)."""
    from .privatecli import _ask_here as ask
    return ask(question)


def _hours_text(h):
    return f"{h[0]:02d}:00-{h[1] % 24:02d}:00" if h else None


def _quiet_set(h):
    """The hours of the day inside quiet hours [from, to)."""
    if not h:
        return set()
    return {x for x in range(24) if mr.in_hours(h, time.mktime((2026, 1, 1, x, 30, 0, 0, 0, -1)))}


def _trace(event, code, detail=None):
    from .. import trace
    trace.record("call mailring", event, code, None, detail)


def account_there():
    path = os.environ.get("MAIL_ACCOUNT") or os.path.join(os.path.expanduser("~"), ".config", "osyr", "mail",
                                                         "account.json")
    return os.path.isfile(path)


def status_data(s=None, active=None, now=None):
    s = s or mr.load_settings()
    bad = []
    full = mr.load_state(bad)
    st = full.get("status") or {}
    now = time.time() if now is None else now
    pid = st.get("pid")
    alive = False
    if type(pid) is int:
        try:
            os.kill(pid, 0)
            alive = True
        except OSError:
            pass
    mode = st.get("mode") if alive and st.get("mode") in ("watching", "polling", "connecting", "not connected") else None
    if not s["on"]:
        state = "off"
    elif mode:
        state = mode
    else:
        state = "not running"
    data = {"mailring": "on" if s["on"] else "off", "state": state,
            "quiet_hours": _hours_text(s["hours"]),
            "muted_minutes": max(0, int((s["mute_until"] - now + 59) // 60)) if s["mute_until"] > now else 0,
            "always": len(s["always"])}
    if state == "not connected" and st.get("code"):
        data["code"] = st["code"]
    if st.get("peek") in ("unsupported", "unreachable") and s["on"]:
        data["call_server"] = "cannot tell whether a call still waits (it rings all the same)"
    if s["on"] and full.get("clock") and now - full["clock"] < mr.CLOCK_NOTE_S:
        data["clock"] = "this computer's clock may be wrong: invitations do not fit its time (they become missed calls)"
    if s["on"] and (bad or st.get("state")):
        data["state_file"] = ("the watcher's state file cannot be read or written: invitations older than its start "
                              "are taken as already seen")
    elif s["on"] and mode in ("watching", "polling") and type(st.get("t")) is int and now - st["t"] > 2 * mr.IDLE_S:
        data["state_file"] = "the watcher's state has not been updated for a while"
    if active is not None:
        data["service"] = "active" if active else "inactive"
    return data


STATE_TEXT = {"off": "Ringing for mail invitations is off.",
              "watching": "On: watching your mail; a call invitation from a verified contact rings.",
              "polling": "On: your mail server has no instant notice (IDLE), so it checks every minute.",
              "connecting": "On: connecting to your mail server.",
              "not connected": "On, but not connected to your mail server now ({code}).",
              "not running": "On, but the watcher is not running (systemctl --user status " + UNIT + ")."}


def status_cmd(systemctl=_systemctl):
    s = mr.load_settings()
    data = status_data(s, systemctl("-q", "is-active", UNIT) if s["on"] else None)
    lines = [STATE_TEXT[data["state"]].format(code=data.get("code", "?"))]
    if data.get("quiet_hours"):
        lines.append(f"Quiet hours: {data['quiet_hours']}.")
    if data.get("muted_minutes"):
        lines.append(f"Muted for {data['muted_minutes']} more minutes.")
    if data.get("always"):
        lines.append(f"Contacts that always ring: {data['always']}.")
    if data.get("call_server"):
        lines.append("The call server cannot tell whether a call still waits: it rings all the same.")
    if data.get("clock"):
        lines.append("This computer's clock may be wrong: invitations do not fit its time, so they become missed "
                     "calls. Check the date and time settings.")
    if data.get("state_file"):
        lines.append(data["state_file"][0].upper() + data["state_file"][1:] + ".")
    return Result(True, "OK", data, text=" ".join(lines))


def user_only(what, cmd):
    return fail("USER_ONLY", f"Only the user can {what}, at a terminal: osyr call mailring {cmd}. Tell them.",
                {"mailring": cmd.split()[0]}, text=f"Only you can {what}, at a terminal: osyr call mailring {cmd}.")


def on_cmd(args, ask=None, systemctl=_systemctl):
    if getattr(args, "json", True) and ask is None:
        return user_only("turn on ringing for mail invitations", "on")
    ask = ask or _ask_here
    if not account_there():
        return fail("MAILRING_NO_ACCOUNT", "There is no mail account: tell the user to set it up first (osyr mail "
                    "account).", text="Set up your mail account first: osyr mail account.")
    try:
        card = pv.card_load()
    except pv.filekey.Locked:
        card = None
    if card is None:
        return fail("CALL_NO_CARD", "Run osyr call card first.", text="No call card yet: run osyr call card first.")
    question = pv.words("mr_consent_title") + "\n\n" + pv.words("mr_consent_body") + "\n\n" + pv.words("mr_turn_on")
    yes = ask(question)
    if yes is None:
        return user_only("turn on ringing for mail invitations", "on")
    if not yes:
        return fail("USER_DECLINED", None, {"mailring": "off"}, text="Not turned on.")
    s = mr.load_settings()
    if not s["hours"] and ask(pv.words("mr_quiet_offer")):
        s["hours"] = [23, 7]
    s["on"] = True
    mr.save_settings(s)
    _trace("on", "OK")
    started = systemctl("enable", "--now", UNIT)
    if not started:
        _trace("on", "MAILRING_SERVICE")
        return fail("MAILRING_SERVICE", "It is on, but the service did not start. Tell the user.", {"mailring": "on"},
                    text=f"It is on, but the service did not start (systemctl --user status {UNIT}).")
    return Result(True, "OK", {"mailring": "on", "quiet_hours": _hours_text(s["hours"])},
                  text="On: a call invitation from a verified contact now rings this computer."
                  + (f" Quiet hours: {_hours_text(s['hours'])}." if s["hours"] else ""))


def off_cmd(systemctl=_systemctl):
    s = mr.load_settings()
    s["on"] = False
    mr.save_settings(s)
    systemctl("disable", "--now", UNIT)
    _trace("off", "OK")
    return Result(True, "OK", {"mailring": "off"},
                  text="Off: invitations by mail no longer ring; they stay mails with their link.")


def hours_cmd(args, w, ask=None):
    s = mr.load_settings()
    if w[1:] == ["off"]:
        new = None
    else:
        new = pv.parse_hours(" ".join(w[1:]))
        if new is None:
            return fail("USAGE", "osyr call mailring hours HH-HH | hours off (whole hours, e.g. 23-7)")
    if new == s["hours"]:
        return Result(True, "OK", {"quiet_hours": _hours_text(new)}, text="Nothing to change.")
    louder = not _quiet_set(new) >= _quiet_set(s["hours"])
    if louder:
        cmd = "hours " + ("off" if new is None else f"{new[0]}-{new[1]}")
        if getattr(args, "json", True) and ask is None:
            return user_only("make quiet hours shorter or turn them off", cmd)
        yes = (ask or _ask_here)(f"Change quiet hours to {_hours_text(new) or 'none'}? Mail invitations may then ring "
                                 "at more hours.")
        if yes is None:
            return user_only("make quiet hours shorter or turn them off", cmd)
        if not yes:
            return fail("USER_DECLINED", None, text="Not changed.")
    s["hours"] = new
    mr.save_settings(s)
    _trace("hours", "OK")
    return Result(True, "OK", {"quiet_hours": _hours_text(new)},
                  text=f"Quiet hours: {_hours_text(new)}." if new else "No quiet hours.")


def mute_cmd(args, w, ask=None, now=None):
    now = time.time() if now is None else now
    s = mr.load_settings()
    if w[1:] in (["off"], ["0"]):
        until = 0
    elif len(w) == 2 and w[1].isdigit() and 1 <= int(w[1]) <= 24 * 60:
        until = int(now) + int(w[1]) * 60
    else:
        return fail("USAGE", "osyr call mailring mute <minutes, 1 to 1440> | mute off")
    if until < s["mute_until"] and s["mute_until"] > now:
        cmd = "mute " + ("off" if not until else w[1])
        if getattr(args, "json", True) and ask is None:
            return user_only("shorten or lift a mute", cmd)
        yes = (ask or _ask_here)("Lift or shorten the mute? Mail invitations may then ring sooner.")
        if yes is None:
            return user_only("shorten or lift a mute", cmd)
        if not yes:
            return fail("USER_DECLINED", None, text="Not changed.")
    s["mute_until"] = until
    mr.save_settings(s)
    _trace("mute", "OK")
    if not until:
        return Result(True, "OK", {"muted_minutes": 0}, text="Not muted.")
    return Result(True, "OK", {"muted_minutes": int(w[1])},
                  text=f"Mail invitations will not ring for {int(w[1])} minutes (missed calls are kept).")


def always_cmd(args, w, ask=None, lookup=None):
    from .privatecli import pick_person
    remove = len(w) > 1 and w[1] == "remove"
    target = " ".join(args.words[2 + remove:]).strip() if hasattr(args, "words") else ""
    if not target:
        return fail("USAGE", "osyr call mailring always <contact> | always remove <contact>")
    person, failure = pick_person(target, lookup)
    if failure:
        return failure
    name = person["name"]
    s = mr.load_settings()
    key = trust._key(name)
    if remove:
        s["always"] = [a for a in s["always"] if a != key]
        mr.save_settings(s)
        _trace("always", "OK", "removed")
        return Result(True, "OK", {"name": name, "always": False}, text=f"{name} follows quiet hours and mutes again.")
    if not trust.ring_cards(name):
        return fail("MAILRING_NOT_VERIFIED", f"{name} is not a verified contact: only verified contacts ring by mail. "
                    "Tell the user.", {"name": name}, text=f"{name} is not a verified contact, so their mail never rings.")
    if getattr(args, "json", True) and ask is None:
        return user_only(f"let {name} ring in quiet hours", f"always {name}")
    yes = (ask or _ask_here)(f"Let {name}'s mail invitations ring also in quiet hours and while muted?")
    if yes is None:
        return user_only(f"let {name} ring in quiet hours", f"always {name}")
    if not yes:
        return fail("USER_DECLINED", None, text="Not changed.")
    if key not in s["always"]:
        s["always"] = s["always"] + [key]
    mr.save_settings(s)
    _trace("always", "OK", "added")
    return Result(True, "OK", {"name": name, "always": True},
                  text=f"{name}'s invitations ring also in quiet hours and while muted (limits still apply).")


USAGE = ("osyr call mailring on | off | status | hours HH-HH | hours off | mute <minutes> | mute off | always <contact> "
         "| always remove <contact>")


def mailring_cmd(args, ask=None, systemctl=None, lookup=None):
    w = [x.lower() for x in args.words[1:]]
    sub = w[0] if w else "status"
    systemctl = systemctl or _systemctl
    if sub == "status" and len(w) <= 1:
        return status_cmd(systemctl)
    if sub == "on" and len(w) == 1:
        return on_cmd(args, ask, systemctl)
    if sub == "off" and len(w) == 1:
        return off_cmd(systemctl)
    if sub == "hours" and len(w) >= 2:
        return hours_cmd(args, w, ask)
    if sub == "mute" and len(w) == 2:
        return mute_cmd(args, w, ask)
    if sub == "always" and len(w) >= 2:
        return always_cmd(args, w, ask, lookup)
    return fail("USAGE", USAGE)

