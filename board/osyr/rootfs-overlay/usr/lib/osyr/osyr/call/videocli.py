"""Camera and screen sharing in OSYR's private calls (docs/VIDEO-CALLS-PLAN.md 7, 8.3; owner's decisions of 11 Dec 2026).

    osyr call camera on | off       the person's camera in the running private (or group) call
    osyr call share [window|screen] | share stop
    osyr call video                  what is on now, in counts (also part of osyr call status)

Who may do what (plan 7.1, 7.3; SECURITY.md "Calls", video):
- Turning a camera ON or starting a share is the person's own act, at that moment, every time: from the call window
  (keys c and w, read from its terminal: the assistant's keyboard tool refuses terminals) or the call page's
  buttons, or this command typed at a terminal, which asks y/N itself. The assistant cannot: from the osyr tool (no
  terminal) these give USER_ONLY with how the person does it, and the shell guard refuses the call's media programs.
  Nothing is remembered between calls, and no setting turns a camera on by itself.
- Turning OFF and stopping a share are free: anyone, the assistant included, without a question.
- What the assistant learns: on/off and counts (own camera, own share, the other side's camera and share), never a
  picture, a window title, a resolution or a name of a window. While a call shows video or shares a screen, the look
  tool, osyr ai look and osyr ui screenshot refuse (passwords/onscreen.py, reason "video").
Traces (tools.log, tool "call video"): CAMERA_ON, CAMERA_OFF, SHARE_WINDOW, SHARE_SCREEN, SHARE_CANCELLED,
SHARE_STOPPED, CAMERA_NO_INDICATOR, SHARE_NO_BAND, VIDEO_NOT_PRIVATE, VIDEO_BUSY, VIDEO_UNAVAILABLE, USER_ONLY: codes
only. The session's own lines (tool "call private") add SHARE_PAUSED_PRIVATE / SHARE_RESUMED (private.py).
"""
import sys

from .. import yesno
from ..result import Result, fail
from . import private as pv

ASK = {"camera": "Turn your camera on in this call? The other side will see you until you turn it off.",
       "share": "Share a window in this call? The other side will see it until you stop sharing."}
HOW = {"camera": "Only the user turns their camera on, at the moment they want it: key c in the call window "
                 "(osyr call window), or the camera button on the call page. Tell the user how; you cannot turn "
                 "it on. You can turn it off: osyr call camera off.",
       "share": "Only the user starts a screen share and picks what to share: key w in the call window (osyr call "
                "window), or the share button on the call page. Tell the user how; you cannot start it. You can "
                "stop it: osyr call share stop."}
TEXT = {"CALL_NO_CALL": "There is no private call now.",
        "VIDEO_UNAVAILABLE": "Video is not possible in this call (the other side, or this computer's call program, "
                             "cannot do it).",
        "CAMERA_NO_INDICATOR": "The bar did not show that the camera would be on, so it was not turned on.",
        "CALL_NO_CAMERA": "No camera could be used.",
        "SHARE_NO_BAND": "The red band that shows a share did not appear on the screen, so nothing was shared.",
        "SHARE_FAILED": "The share could not start.",
        "VIDEO_BUSY": "Someone else is already sharing: one share at a time.",
        "VIDEO_NOT_PRIVATE": "Video could not be sent privately, so it was turned off. The voice call goes on.",
        "SHARE_CANCELLED": "Nothing is shared.",
        "CALL_VIDEO_NO_YES": "Only the user's own yes turns the camera on or starts a share."}


def trace(event, code):
    from .. import trace as tr
    tr.record("call video", event, code)


def _terminal():
    return sys.stdin.isatty() and sys.stderr.isatty()


def _ask_here(question):
    try:
        print(question, file=sys.stderr)
        return yesno.yes(yesno.typed("OK? [y/N] "))
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
        return False


def summary(v):
    """Counts only: what the assistant may know about the video of a call."""
    v = v or {}
    return {"camera": "on" if v.get("cam") else "off", "sharing": bool(v.get("share")),
            "their_camera": "on" if v.get("peer_cam") else "off", "they_share": bool(v.get("peer_share")),
            "video_tiles": int(v.get("tiles") or 0), "possible": bool(v.get("possible"))}


def describe(s):
    parts = [f"your camera {s['camera']}", "you are sharing" if s["sharing"] else "nothing shared from here"]
    parts.append(f"their camera {s['their_camera']}")
    if s["they_share"]:
        parts.append("they are sharing")
    return ", ".join(parts) + "."


def _send(op, **kw):
    if not pv.private_pid():
        return None
    return pv.request(op, **kw)


def _answer(res, ok_code, ok_text, event):
    if res is None:
        trace(event, "CALL_NO_CALL")
        return fail("CALL_NO_CALL", "Tell the user there is no call.", text=TEXT["CALL_NO_CALL"])
    if not res.get("ok"):
        code = res.get("code") or "CALL_NO_CALL"
        trace(event, code)
        return fail(code, "Tell the user.", {"video": summary((res.get("data") or {}).get("video"))},
                    text=TEXT.get(code, f"It could not be done ({code})."))
    trace(event, ok_code)
    s = summary((res.get("data") or {}).get("video"))
    return Result(True, "OK", {"video": s}, text=ok_text + " " + describe(s))


def camera_cmd(args):
    w = [x.lower() for x in args.words[1:]]
    if w not in (["on"], ["off"]):
        return fail("USAGE", "osyr call camera on | off")
    if w == ["off"]:     # off is always free
        return _answer(_send("camera", on=False), "CAMERA_OFF", "Camera off.", "camera")
    if getattr(args, "json", False) or not _terminal():
        trace("camera", "USER_ONLY")
        return fail("USER_ONLY", HOW["camera"], text="Only you turn your camera on: press c in the call window, or the "
                    "camera button on the call page.")
    if not pv.private_pid():
        return _answer(None, "", "", "camera")
    if not _ask_here(ASK["camera"]):
        trace("camera", "USER_DECLINED")
        return fail("USER_DECLINED", None, text="Camera stays off.")
    return _answer(_send("camera", on=True, token=pv.video_token("camera", pv.private_pid())), "CAMERA_ON",
                   "Camera on.", "camera")


def pick_window(windows, out=sys.stderr, read=input):
    """The person's picker at a terminal (the call window, or osyr call share typed by them): a numbered list of
    windows and the whole screen, Cancel by default (an empty answer). -> 'window:<id>', 'screen' or None."""
    print("Share what? (Enter alone: cancel)", file=out)
    for i, wdw in enumerate(windows, 1):
        print(f"  {i}  {wdw.get('title') or wdw.get('app_id') or 'window'}", file=out)
    print("  0  the whole screen", file=out)
    try:
        a = read("Number: ").strip()
    except (EOFError, KeyboardInterrupt):
        return None
    if a == "0":
        return "screen"
    if a.isdigit() and 1 <= int(a) <= len(windows):
        return "window:" + str(windows[int(a) - 1]["id"])
    return None


def share_cmd(args):
    w = [x.lower() for x in args.words[1:]]
    if w == ["stop"]:
        return _answer(_send("share", on=False), "SHARE_STOPPED", "Sharing stopped.", "share")
    if w not in ([], ["window"], ["screen"]):
        return fail("USAGE", "osyr call share [window|screen] | share stop")
    if getattr(args, "json", False) or not _terminal():
        trace("share", "USER_ONLY")
        return fail("USER_ONLY", HOW["share"], text="Only you start a share: press w in the call window, or the share "
                    "button on the call page.")
    if not pv.private_pid():
        return _answer(None, "", "", "share")
    if w == ["screen"]:
        target = "screen" if _ask_here("Share your WHOLE screen in this call? Everything on it is seen, also "
                                        "notifications.") else None
    else:
        target = pick_window(pv.list_windows())
    if not target:
        trace("share", "SHARE_CANCELLED")
        return fail("SHARE_CANCELLED", None, text=TEXT["SHARE_CANCELLED"])
    return _answer(_send("share", on=True, target=target, token=pv.video_token("share", pv.private_pid())),
                   "SHARE_SCREEN" if target == "screen" else "SHARE_WINDOW", "Sharing.", "share")


def video_cmd(args):
    res = _send("video")
    if res is None:
        return fail("CALL_NO_CALL", "Tell the user there is no call.", text=TEXT["CALL_NO_CALL"])
    s = summary((res.get("data") or {}).get("video"))
    return Result(True, "OK", {"video": s}, text=describe(s) if s["possible"] else
                  "Voice only: " + TEXT["VIDEO_UNAVAILABLE"])
