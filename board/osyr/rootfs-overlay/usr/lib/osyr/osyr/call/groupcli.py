"""osyr call group: private group calls (docs/GROUP-CALLS-PLAN.md, pieces G5-G6; up to 8 people through the
forwarder, 4 when the call server has none).

    osyr call group <contact> [<contact> ...]   ring up to 7 contacts' OSYR (their call cards): one question for the
                                                whole list; each gets a ticket that lets them in without the lobby
    osyr call group link                        start a group call and show its link to the person only (terminal,
                                                a QR window that screen pictures refuse, the clipboard)
    osyr call group join                        join the group link the person copied (or typed at a terminal)
    osyr call group admit [N] | deny [N]        the host lets in / refuses the Nth person waiting (default 1)
    osyr call group remove N                    the host removes member N of the call window
    osyr call group lock | unlock               the host stops (or allows) new knocks
    osyr call group [status] | leave

Who is asked (docs/SECURITY.md, "Calls"): ringing sends something to people (risk 'send'): asked every time with the
names, CONFIRM_REQUIRED whose token only the chat adds after the person's yes. admit, deny, remove, lock and unlock
are the host's decisions about who hears the call: each asks the person (CONFIRM_REQUIRED, a token for this call
only), or the person presses the key in the call window. 'link' and 'join' take the chat's own question. The
assistant never sees the link, a ticket, the group code or what anyone says their name is (members and people
waiting are numbers here; their names are in the call window).
"""
import os
import subprocess
import sys

from ..result import Result, fail
from . import contacts as ct
from . import group as grp
from . import groupcrypto as gc
from . import grouppeer as gp
from . import private as pv
from . import privatecli as pc
from . import store

SUBS = ("status", "link", "join", "admit", "deny", "remove", "lock", "unlock", "leave")
JOINERS = {"and", "y", "e", "i", "et", "und", "&"}


def _trace(event, code=None, detail=None):
    from .. import trace
    trace.record("call group", event, code, None, detail)


def _no_helper(start):
    if pv.helper_command() is None and start is None and os.environ.get("OSYR_CALL_NO_HELPER_CHECK") != "1":
        _trace("fail", "NO_HELPER")
        return fail("CALL_NO_HELPER", "This build has no voice helper for private calls yet. Tell the user.",
                    text=pv.words("no_helper"))
    return None


def _busy():
    if store.in_call():
        return fail("CALL_BUSY", "There is already a call: hang it up first (osyr call hangup).",
                    text="There is already a call: hang it up first (osyr call hangup).")
    return None


def _confirm(args, question, tok, data):
    """None when the person said yes (the chat's token, or here at a terminal); else the Result to return."""
    if getattr(args, "confirm", None) == tok:
        return None
    here = None if args.json else pc._ask_here(question)
    if here is None:
        return Result(False, "CONFIRM_REQUIRED", data, question, confirm=tok, text=question)
    if not here:
        return fail("USER_DECLINED", None, data, text="Not done.")
    return None


def group_cmd(args, lookup=None, server=None, start=None, put=None, qr=None, paste=None, window=None):
    """osyr call group ... (the tests pass lookup, server, start, put, qr, paste and window)."""
    w = list(args.words[1:])
    sub = w[0].lower() if w and w[0].lower() in SUBS else ("status" if not w else "ring")
    window = window or (lambda: pc.open_window(grp.words("win_title")))
    if sub == "status":
        return status()
    if sub == "leave":
        if not _group_pid():
            return fail("CALL_NO_CALL", None, text="There is no group call now.")
        pv.request("hangup")
        return Result(True, "OK", {}, text="You left the group call.")
    if sub in ("admit", "deny", "remove", "lock", "unlock"):
        return host_op(args, sub, w[1:])
    if sub == "link":
        return link(args, server, start, put, qr, window)
    if sub == "join":
        return join(args, w[1:], start, paste, window)
    return ring(args, w, lookup, server, start, window)


def _group_pid():
    s = store.read_private()
    return pv.private_pid() if (s.get("call") or {}).get("kind") == "group" else None


def status():
    if not _group_pid():
        return Result(True, "OK", {"call": None}, text="There is no group call now.")
    res = pv.request("status") or {}
    c = ((res.get("data") or {}).get("call") or {}) if res.get("ok") else {}
    if not c:
        return Result(True, "OK", {"call": None}, text="There is no group call now.")
    return status_result(c)


def status_result(c):
    """Counts only (never a name, the code or the link)."""
    call = {k: c.get(k) for k in ("state", "kind", "muted", "host", "members", "waiting", "locked") if k in c}
    parts = [("In a private group call" if c.get("state") == "active" else "Private group call, connecting"),
             f"{c.get('members', 0)} in the call"]
    if c.get("host"):
        parts.append("you are the host")
        if c.get("waiting"):
            parts.append(f"{c['waiting']} waiting to come in (their names are in the call window; let in: osyr call "
                         "group admit N)")
    if c.get("muted"):
        parts.append("microphone muted")
    return Result(True, "OK", {"service": "on", "call": call}, "Hang up: osyr call hangup", text=", ".join(parts) + ".")


def _names(words):
    out = []
    for x in words:
        for part in x.split(","):
            part = " ".join(part.split())
            if part and part.lower() not in JOINERS:
                out.append(part)
    return out


def _too_many(n, mx):
    return fail("CALL_GROUP_TOO_MANY", f"A group call here has at most {mx} people (you and {mx - 1} more). Ask the "
                "user who to ring.", {"asked": n, "max": mx}, text=f"At most {mx - 1} people can be rung into this group call.")


def ring(args, words, lookup=None, server=None, start=None, window=None):
    targets = _names(words)
    if not targets:
        return fail("USAGE", "osyr call group <contact> [<contact> ...] | link | join | admit [N] | deny [N] | "
                    "remove N | lock | unlock | status | leave")
    b = _busy()
    if b:
        return b
    people = []
    for t in targets:
        person, failure = pc.pick_person(t, lookup)
        if failure:
            return failure
        if all(ct.fold(p["name"]) != ct.fold(person["name"]) for p in people):
            people.append(person)
    if len(people) > grp.RING_MAX:
        return _too_many(len(people), grp.SFU_MAX)
    no_card = [p["name"] for p in people if not (p.get("card") and pv.parse_card(p["card"]))]
    if no_card:
        return fail("CALL_NO_ROUTE", "Only OSYR users whose call card is saved can be rung into a group call. Tell "
                    "the user; for the others they can make a group link (osyr call group link) and send it.",
                    {"no_card": no_card}, text="No OSYR call card for: " + ", ".join(no_card) + ".")
    names = [p["name"] for p in people]
    cards = [pv.parse_card(p["card"]) for p in people]
    data = {"to": names, "via": "ring"}
    tok = store.token("send", "group", "ring:" + ",".join(sorted(c["box"] for c in cards)))
    asked = _confirm(args, grp.words("q_ring", who=", ".join(names)), tok, data)
    if asked:
        return asked
    nh = _no_helper(start)
    if nh:
        return nh
    srv = server or pv.Server()
    try:
        g = grp.make_group(srv)
    except pv.ServerError as e:
        return pc._server_failure(e, data)
    if len(people) > g["max"] - 1:              # this call server has no forwarder: the mesh takes 4
        grp.end_group(srv, g)
        return _too_many(len(people), g["max"])
    mine = pv.card_load()
    tickets, rung, failed = {}, [], []
    for p, card in zip(people, cards):
        try:
            t = grp.invite(srv, g)
            blob = pv.ring_seal(card, g["s"], pv.card_string(mine) if mine else "", group={"ticket": t, "n": len(people)})
            r = srv.call("box.ring", box=card["box"], blob=blob)
        except pv.ServerError:
            r = {}
        if r.get("r") == "ok":
            tickets[gp.ticket_hashes(t)[1]] = p["name"]     # (the end-to-end proof's hash: the host's alone)
            rung.append(p["name"])
        else:
            failed.append(p["name"])
    if not rung:
        grp.end_group(srv, g)
        _trace("fail", "RING_REFUSED")
        return fail("CALL_RING_FAILED", "Tell the user no ring went out (their devices may be off); they can make a "
                    "group link instead: osyr call group link.", data, text="The rings did not go out.")
    (start or grp.start_session)({"host": True, "secret": g["s"], "cap": g["cap"], "tickets": tickets,
                                  "name": grp.own_name(mine), "server": srv.url, "max": g["max"], "topology": g.get("topology", "mesh")})
    _trace("start", "OK", f"ring {len(rung)}")
    window()
    text = (f"Ringing {', '.join(rung)} into a private group call." +
            (f" The ring to {', '.join(failed)} did not go out." if failed else "") +
            " The group code appears in the call window when they answer (not shown here).")
    return Result(True, "OK", dict(data, rung=rung, not_rung=failed, state="waiting"), "Hang up: osyr call hangup", text=text)


def link(args, server=None, start=None, put=None, qr=None, window=None):
    b = _busy()
    if b:
        return b
    nh = _no_helper(start)
    if nh:
        return nh
    srv = server or pv.Server()
    try:
        g = grp.make_group(srv)
    except pv.ServerError as e:
        return pc._server_failure(e)
    where = (put or pc.show_secret)(g["link"], "Group call link")
    if (qr or pc.show_link_qr)(g["link"]):
        where.append("qr")
    if not where:
        grp.end_group(srv, g)
        return fail("CALL_NO_PLACE", "The link could not be shown (no terminal and no clipboard): nothing was made. "
                    "Tell the user to run osyr call group link in a terminal.", text="The link could not be shown or copied.")
    (start or grp.start_session)({"host": True, "secret": g["s"], "cap": g["cap"], "name": grp.own_name(),
                                  "server": srv.url, "max": g["max"], "topology": g.get("topology", "mesh")})
    _trace("start", "OK", "link")
    window()
    note = grp.words("link_in_clip") if "clipboard" in where else "The group link is above."
    return Result(True, "OK", {"shown": where, "state": "waiting", "max": g["max"]}, "Hang up: osyr call hangup",
                  text=f"{note} Up to {g['max']} people. (The link is not shown to the assistant.)")


def _paste():
    env = dict(os.environ)
    env.setdefault("WAYLAND_DISPLAY", "wayland-1")
    try:
        p = subprocess.run(["wl-paste", "--no-newline"], capture_output=True, env=env, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return p.stdout.decode(errors="replace") if p.returncode == 0 else ""


def join(args, words, start=None, paste=None, window=None, agent_copied=None):
    """Joins the group link the person copied. Its own question says the link comes from the clipboard (review G5.4);
    a copy the assistant made (the chat's clipboard tool) is refused, so the assistant cannot steer the person into a
    call; the call starts muted until the person unmutes in the call window."""
    b = _busy()
    if b:
        return b
    typed = " ".join(words).strip()
    if typed and not (sys.stdin.isatty() and sys.stderr.isatty()):
        # a link handed through the chat would be the assistant's to see: only the person's copy or typing counts
        return fail("CALL_GROUP_LINK_HERE", "Never pass the link: tell the user to copy the group link and ask again "
                    "(osyr call group join takes it from the clipboard).", text="Copy the group link, then join.")
    text = typed or (paste or _paste)()
    if not typed:
        from .. import clipboard
        if (agent_copied or clipboard.copied_by_agent)(text):
            _trace("join", "AGENT_COPY")
            return fail("CALL_GROUP_LINK_FROM_ASSISTANT", "The clipboard holds a copy you made: only a link the user "
                        "copied themselves can be joined. Tell the user to copy the link they were sent.",
                        text="The clipboard holds the assistant's copy, not yours: copy the group link yourself.")
    try:
        s = gc.parse_group_link(text.strip().split()[0] if text.strip() else "")
    except ValueError:
        return fail("CALL_GROUP_NO_LINK", "Tell the user to copy the whole group call link (it has #g1.) and ask again.",
                    text="The clipboard has no group call link.")
    q = grp.words("q_join")
    tok = store.token("send", "group", "join:" + gc.group_link_string(s))
    asked = _confirm(args, q, tok, {"via": "clipboard" if not typed else "typed"})
    if asked:
        return asked
    nh = _no_helper(start)
    if nh:
        return nh
    srv = pv.Server()
    (start or grp.start_session)({"host": False, "secret": s, "name": grp.own_name(), "server": srv.url, "muted": True})
    _trace("start", "OK", "join")
    window()
    return Result(True, "OK", {"state": "knocking", "muted": True}, "Hang up: osyr call hangup",
                  text="Knocking on the group call: the host lets you in. The microphone is off until you press m in "
                       "the call window. The group code appears there.")


HOST_TEXT = {"admit": "Let in.", "deny": "Refused.", "remove": "Removed from the call: they no longer hear it.",
             "lock": "Locked: nobody else can knock.", "unlock": "Unlocked: people with the link can knock again."}
HOST_FAIL = {"CALL_GROUP_NOT_HOST": "Only the host can do that.", "CALL_GROUP_NOBODY_WAITING": "Nobody is waiting with that number.",
             "CALL_GROUP_NO_SUCH_MEMBER": "No member with that number (see the call window; you cannot remove yourself).",
             "CALL_GROUP_FULL": "The call is full.", "CALL_GROUP_REFUSED": "The call server did not accept it.",
             "CALL_GROUP_NO_YES": "Not confirmed."}


def host_op(args, op, rest):
    """The host's admit, deny, remove, lock and unlock. The question names the person (their own words, shown to the
    person only: the chat asks it itself and never hands it to the assistant) and its token is bound to that person
    (knock id or slot), to this call and to this one question (a fresh nonce: review G5.3 and G5.7)."""
    pid = _group_pid()
    if not pid:
        return fail("CALL_NO_CALL", None, text="There is no group call now.")
    n = ""
    if op in ("admit", "deny", "remove"):
        if rest and not rest[0].isdigit():
            return fail("USAGE", f"osyr call group {op} {'N' if op == 'remove' else '[N]'} (the number in the call window)")
        if op == "remove" and not rest:
            return fail("USAGE", "osyr call group remove N (the member's number in the call window)")
        n = int(rest[0]) if rest else 1
    st = store.read_private()
    g = st.get("group") or {}
    if not g.get("i_host"):
        return fail("CALL_GROUP_NOT_HOST", "Only the host decides who comes in. Tell the user.", text=HOST_FAIL["CALL_GROUP_NOT_HOST"])
    given = getattr(args, "confirm", None)
    if op in ("admit", "deny"):
        targets = [(k["knock"], grp.who_waits(k)) for k in g.get("lobby") or []]
        key, missing = "knock", "CALL_GROUP_NOBODY_WAITING"
    elif op == "remove":
        # (numbered as in the call window, where you are a number too and cannot be removed)
        targets = [(m["slot"], grp._who(m)) if not m.get("you") else (None, "") for m in g.get("members") or []]
        key, missing = "slot", "CALL_GROUP_NO_SUCH_MEMBER"
    else:
        targets, key, missing = [("", "")], None, None
    # the person's yes, given in the first round: whichever person it names, wherever they are in the list now
    hit = next((a for a, _ in targets if a is not None and given and grp.token_ok(op, a, pid, given)), None) \
        if given else None
    tok = given if hit is not None else None
    if tok is None:
        idx = (n - 1) if n != "" else 0
        if not 0 <= idx < len(targets) or targets[idx][0] is None:
            return fail(missing, None, text=HOST_FAIL[missing])
        hit, who = targets[idx]
        tok = grp.op_token(op, hit, pid)
        q = grp.words("q_" + op, who=who) if key else grp.words("q_" + op)
        here = None if args.json else pc._ask_here(q)
        if here is None:
            return Result(False, "CONFIRM_REQUIRED", {"op": op, "n": n} if n != "" else {"op": op}, q, confirm=tok, text=q)
        if not here:
            return fail("USER_DECLINED", None, {"op": op}, text="Not done.")
    res = pv.request(op, **({key: hit} if key else {}), token=tok) or {"ok": False, "code": "CALL_NO_CALL"}
    if not res.get("ok"):
        code = res.get("code") or "CALL_NO_CALL"
        return fail(code, None, res.get("data"), text=HOST_FAIL.get(code, "There is no group call now."))
    _trace(op, "OK")
    return Result(True, "OK", {"done": op}, text=HOST_TEXT[op])
