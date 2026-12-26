"""The commands of private calls: osyr call private | link | card | mylink | listen | window | verify | unverify |
say-code (docs/CALLS-PLAN.md 5.7, 7.5, 7.7).

Who is asked (docs/SECURITY.md, "Calls"):
- `private <contact>` sends something to someone (a link by mail, or a ring): risk 'send'. Asked every time, with the
  contact and the address, CONFIRM_REQUIRED whose token only the chat adds after the person's yes; never "always".
  At a terminal the command asks itself. The question never contains the link.
- The assistant never sees the link, the card, the check code or an address in what these commands return: the link
  and the card are shown only at a terminal (and put in the clipboard, marked sensitive so the clipboard history
  does not keep them).
"""
import codecs
import json
import os
import select
import signal
import subprocess
import sys
import threading
import time

from .. import editkeys, yesno
from ..result import Result, fail
from . import contacts as ct
from . import private as pv
from . import store
from . import trust

try:
    import termios
except ImportError:   # (a test machine without terminals)
    termios = None

NO_ROUTE = ("Ana has no email address and no OSYR call card. Tell the user: they can ask for a link with 'osyr call "
            "link' and send it themself, or add her address in Contacts.")


def _ask_here(question):
    if not (sys.stdin.isatty() and sys.stderr.isatty()):
        return None
    try:
        print(question, file=sys.stderr)
        return yesno.yes(yesno.typed("OK? [y/N] "))
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
        return False


def _trace(event, code=None, detail=None):
    from .. import trace
    trace.record("call private", event, code, None, detail)


def put_secret(text):
    """On the clipboard, marked sensitive (the history does not keep it). False when that cannot be done."""
    env = dict(os.environ)
    env.setdefault("WAYLAND_DISPLAY", "wayland-1")
    try:
        p = subprocess.run(["wl-copy", "--sensitive"], input=text.encode(), capture_output=True, env=env, timeout=10,
                           start_new_session=True)   # (it stays as the clipboard's owner: not in the chat's session)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return p.returncode == 0


def show_secret(text, what):
    """Gives a link or a card to the person only: at a terminal (stderr), and the clipboard. -> where it went."""
    where = []
    if sys.stderr.isatty() and sys.stdin.isatty():
        print(f"{what}: {text}", file=sys.stderr)
        where.append("terminal")
    if put_secret(text):
        where.append("clipboard")
    return where


def _server_failure(e, data=None):
    code = {"limit": "CALL_LIMIT", "network": "CALL_NO_NETWORK"}.get(e.kind, "CALL_SERVER_BAD")
    text = {"CALL_LIMIT": "Too many calls were started from here; try again later.",
            "CALL_NO_NETWORK": "The call server cannot be reached: check the connection.",
            "CALL_SERVER_BAD": "The call server did not accept the request."}[code]
    _trace("fail", code)
    return fail(code, "Tell the user." if code != "CALL_LIMIT" else "Tell the user to wait a while.", data, text=text)


def start_session(side, secret, cap, name, server_url, peer_card=""):
    """The detached process that holds the call (the secret goes through its stdin, never its arguments)."""
    lib = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    cmd = [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {lib!r}); from osyr.call import private; "
                                        "sys.exit(private._main_session())"]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, close_fds=True)
    p.stdin.write(json.dumps({"side": side, "secret": pv.cc.b64url(secret), "cap": cap, "name": name,
                              "server": server_url, "peer_card": peer_card}).encode())
    p.stdin.close()
    return p


def send_link_mail(addr, name, link, mail=None, ttl=None, kind="voice", room=None):
    """The mail with the link, sent by this command through Mail (osyr mail send): Mail's limits and rules apply;
    the person's yes to this recipient was this command's question, so Mail may take that address.
    Plain text (pv.invitation: who sends it, validity, never asks for data). -> (ok, code). The text, the address
    and Mail's own answer stay here.
    Ring mode (CALLS-PLAN 5.10): with `room` (the link's room id, 16 bytes) and a verified contact `name` whose cards
    have pair ring keys, the mail also carries one X-OSYR-Ring header per such card. They go to Mail in the request's
    _meta on the Mail app's stdin (falkencli.run meta), never as an argument: no tool call of the assistant can set a
    header. Only their number is traced."""
    if mail is None:
        mail = _mail_run
    kind = "video" if kind == "video" else "voice"
    subject, body = pv.invitation(link, ttl or min(pv.settings()["ttl"], pv.DEFAULT_TTL), kind=kind)
    tags = pv.ring_tags(name, room, addr, kind) if room is not None else []
    if not tags:
        return mail(addr, subject, body)
    _trace("ring tag", "OK", f"tags {len(tags)}")
    return mail(addr, subject, body, ring=tags)


# Mail's answers that mean the mail server ACCEPTED the mail (Mail only answers ok once it did): the mail went out even
# when its check could not be completed or did not find it (11 Dec 2026: a check that timed out became NOT_VERIFIED,
# the room was closed, the agent said nothing went out, the guest got a dead link)
SENT_UNCONFIRMED = ("NOT_VERIFIED",)
# Mail's answers when the mail may have left: the connection broke after the mail was given (SEND_FAILED), or Mail
# itself did not answer in time or broke during the send (APP_ERROR: e.g. the server took it, then the copy to Sent
# was slow). Never sent again by itself
MAYBE_SENT = ("SEND_FAILED", "APP_ERROR")


def mail_outcome(r):
    """(ok, code) of Mail's answer to a send: (True, "OK") sent and checked; (True, "UNCONFIRMED") accepted by the mail
    server, its check not completed; (None, code) it may have gone out; (False, code) it was not sent."""
    if r.ok:
        return True, ("UNCONFIRMED" if getattr(r, "unconfirmed", False) or "Do NOT send it again" in str(r.hint or "")
                      else "OK")
    if r.code in SENT_UNCONFIRMED:
        return True, "UNCONFIRMED"
    if r.code in MAYBE_SENT:
        return None, r.code
    return False, r.code


RING_META = "osyr/ring"   # the key of Mail's send request that carries the ring tags (falken/apps/mail/mail_app.py)


def _mail_run(addr, subject, body, ring=()):
    from .. import falkencli
    typed = (os.environ.get("FALKEN_TYPED") or "") + " " + addr
    old = os.environ.get("FALKEN_TYPED")
    os.environ["FALKEN_TYPED"] = typed
    try:
        words = ["send", "--to", addr, "--subject", subject, "--text", body]
        meta = {RING_META: list(ring)} if ring else None
        r = falkencli.run("mail", words, True, meta=meta) if meta else falkencli.run("mail", words, True)
        if r.code == "CONFIRM_REQUIRED" and r.confirm:
            words = words + ["--confirm", r.confirm]
            r = falkencli.run("mail", words, True, meta=meta) if meta else falkencli.run("mail", words, True)
        return mail_outcome(r)
    except Exception as e:  # noqa: BLE001 (a broken Mail is an answer, not a crash)
        # (it broke somewhere in the send, perhaps after the server took the mail: maybe sent, never sent again)
        return None, type(e).__name__[:24].upper() or "ERROR"
    finally:
        if old is None:
            os.environ.pop("FALKEN_TYPED", None)
        else:
            os.environ["FALKEN_TYPED"] = old


def pick_person(target, lookup=None):
    """(person, None) or (None, failure)."""
    from . import cli
    people = (lookup or ct.lookup)(" ".join(str(target).split()))
    if not people:
        return None, cli.not_found(target)
    if len(people) > 1:
        return None, cli._ambiguous(target, people)
    return people[0], None


def route(person, mode=None, email=None):
    """('ring', card) | ('mail', address) | (None, failure) for this person."""
    if mode != "mail" and person.get("card") and pv.parse_card(person["card"]):
        return "ring", person["card"]
    emails = person.get("emails") or []
    if email:
        if email.lower() not in emails:
            return None, fail("CALL_BAD_EMAIL", "Use an address of that contact.", text="That is not an address of that contact.")
        return "mail", email.lower()
    if mode != "ring" and emails:
        if len(emails) > 1:
            return None, fail("CALL_AMBIGUOUS", "Ask the user which address (say them), then call again with --email.",
                              {"name": person["name"], "addresses": emails},
                              text=f"{person['name']} has several addresses: " + ", ".join(emails))
        return "mail", emails[0]
    return None, fail("CALL_NO_ROUTE", NO_ROUTE.replace("Ana", person["name"]), {"name": person["name"]},
                      text=f"{person['name']} has no email address or OSYR call card.")


def private_call(args, lookup=None, mail=None, server=None, start=None):
    """osyr call private <contact>. `lookup`, `mail`, `server` and `start` are the tests' way in."""
    target = " ".join(args.words[1:]) if (args.words[:1] and args.words[0].lower() == "private") else " ".join(args.words)
    if not target:
        return fail("USAGE", "osyr call private <contact>")
    if store.in_call():
        return fail("CALL_BUSY", "There is already a call: hang it up first (osyr call hangup).",
                    text="There is already a call: hang it up first (osyr call hangup).")
    person, failure = pick_person(target, lookup)
    if failure:
        return failure
    mode = "mail" if getattr(args, "mail", False) else "ring" if getattr(args, "ring", False) else None
    how, what = route(person, mode, getattr(args, "email", None))
    if how is None:
        return what
    name = person["name"]
    kind = "video" if getattr(args, "video", False) else "voice"
    question = (pv.words("q_ring", who=name) if how == "ring" else
                pv.words("q_mail_video" if kind == "video" else "q_mail", who=name, addr=what))
    data = {"to": name, "via": how}
    # (the yes is for this recipient AND this kind: a yes to a voice invitation is not a yes to --video)
    tok = store.token("send", "private", f"{how}:{what if how == 'mail' else pv.parse_card(what)['box']}:{kind}")
    if getattr(args, "confirm", None) != tok:
        here = None if args.json else _ask_here(question)
        if here is None:
            return Result(False, "CONFIRM_REQUIRED", data, question, confirm=tok, text=question)
        if not here:
            return fail("USER_DECLINED", None, data, text="Not called.")
    if pv.helper_command() is None and start is None and os.environ.get("OSYR_CALL_NO_HELPER_CHECK") != "1":
        _trace("fail", "NO_HELPER")
        return fail("CALL_NO_HELPER", "This build has no voice helper for private calls yet. Tell the user.", data,
                    text=pv.words("no_helper"))
    srv = server or pv.Server()
    try:
        room = pv.make_room(srv)
    except pv.ServerError as e:
        return _server_failure(e, data)
    sent_via = how
    mine = None
    if how == "ring":
        card = pv.parse_card(what)
        mine = pv.card_load()
        try:
            r = srv.call("box.ring", box=card["box"], blob=pv.ring_seal(card, room["s"], pv.card_string(mine) if mine else ""))
        except pv.ServerError as e:
            _end_room(srv, room)
            return _server_failure(e, data)
        if r.get("r") != "ok":
            _end_room(srv, room)
            _trace("fail", "RING_REFUSED")
            return fail("CALL_RING_FAILED", "Tell the user the ring did not go (their device may be off); they can try "
                        "a link by mail: osyr call private <name> --mail.", data, text="The ring did not go.")
    else:
        ok, code = send_link_mail(what, name, room["link"], mail, kind=kind, room=bytes.fromhex(room["room"]))
        if ok is False:
            _end_room(srv, room)
            _trace("fail", "MAIL_" + str(code)[:20])
            return fail("CALL_MAIL_FAILED", "The mail was not sent (code %s); nothing else happened. Tell the user." % code,
                        dict(data, mail_code=code), text=f"The mail with the link could not be sent ({code}).")
        # Accepted by the mail server (or it may have left): the link may reach them, so the room stays and this side
        # waits, exactly as after a checked send. Never a second mail.
        mail_state = "sent" if ok and code == "OK" else "sent_unconfirmed" if ok else "maybe_sent"
        data = dict(data, mail=mail_state)
        if mail_state != "sent":
            _trace("mail", "MAIL_" + ("UNCONFIRMED" if ok else str(code)[:20]))
    if how == "ring" and mine:
        (start or start_session)("a", room["s"], room["cap"], name, srv.url, peer_card=what)
    else:
        (start or start_session)("a", room["s"], room["cap"], name, srv.url)
    _trace("start", "OK", sent_via)
    open_window()
    if how != "mail":
        return Result(True, "OK", dict(data, state="waiting"), "Hang up: osyr call hangup",
                      text=f"Ringing {name}'s OSYR with a private call. The check code appears on your screen when they answer.")
    if data.get("mail") == "maybe_sent":
        hint = ("The connection broke while the mail was being sent: it may or may not have gone out. Do NOT send it "
                "again or call again: tell the user to ask them whether it arrived. Hang up: osyr call hangup")
        text = (f"The mail with the link to {name} may not have gone out (the connection broke while sending); "
                "waiting for them to open it.")
    else:
        hint = ("The mail with the link WENT OUT (the mail server accepted it): do NOT send it again and do NOT call "
                "again. Tell the user it was sent and the call is waiting for them. Hang up: osyr call hangup")
        text = (f"A private call link was sent to {name} by mail; waiting for them to open it. The check code "
                "appears on your screen when they join (not shown here).")
        if data.get("mail") == "sent_unconfirmed":
            text += " (Not yet seen in the Sent folder, but the mail server accepted it.)"
    return Result(True, "OK", dict(data, state="waiting"), hint, text=text)


def _end_room(srv, room):
    try:
        srv.call("room.end", timeout=5, room=room["room"], cap=room["cap"])
    except pv.ServerError:
        pass


def link_cmd(args, server=None, start=None, put=None):
    """osyr call link: a link made now, for the person to send themself. The session waits for a guest."""
    if store.in_call():
        return fail("CALL_BUSY", "There is already a call: hang it up first.", text="There is already a call: hang it up first.")
    if pv.helper_command() is None and start is None and os.environ.get("OSYR_CALL_NO_HELPER_CHECK") != "1":
        _trace("fail", "NO_HELPER")
        return fail("CALL_NO_HELPER", "This build has no voice helper for private calls yet. Tell the user.",
                    text=pv.words("no_helper"))
    srv = server or pv.Server()
    ttl = getattr(args, "ttl", None)
    try:
        room = pv.make_room(srv, ttl)
    except pv.ServerError as e:
        return _server_failure(e)
    where = (put or show_secret)(room["link"], "Link")
    if not where:
        _end_room(srv, room)
        return fail("CALL_NO_PLACE", "The link could not be shown (no terminal and no clipboard): nothing was made. "
                    "Tell the user to run osyr call link in a terminal.", text="The link could not be shown or copied.")
    (start or start_session)("a", room["s"], room["cap"], "", srv.url)
    _trace("start", "OK", "link")
    open_window()
    note = pv.words("link_in_clip") if "clipboard" in where else "The link is above."
    return Result(True, "OK", {"shown": where, "state": "waiting"}, "Hang up: osyr call hangup",
                  text=f"{note} It works for one person and for {int((ttl or pv.settings()['ttl']) / 60)} minutes. "
                       "(The link is not shown to the assistant.)")


def _stored_keys():
    """The folded names that already key something about a contact: main cards, other devices' cards, verified marks
    (each store folds its names as ct.fold does)."""
    keys = set()
    try:
        with open(store.cards_file()) as f:
            d = json.load(f)
        keys |= {ct.fold(k) for k in d} if isinstance(d, dict) else set()
    except (OSError, ValueError):
        pass
    keys |= {ct.fold(k) for k in trust._more_file()}
    try:
        keys |= {ct.fold(k) for k in trust.load()}
    except pv.filekey.Locked:
        pass
    return keys


def contact_name(typed, lookup=None):
    """(name, None) or (None, failure): the name a device command works under.
    1. A name already keying something in the stores (main cards, devices, verified marks) is used as typed: what was
       saved under the name the person typed stays reachable by it.
    2. Otherwise the contact it means, as `private` and `mailring always` find it (a first name is enough when one
       contact matches): its full name; several matches are refused, never guessed (this decides whose device card is
       listed, removed or trusted); a name that is no contact stays as typed.
    Nothing stored is renamed or merged here."""
    typed = " ".join(str(typed).split())
    if not typed or ct.fold(typed) in _stored_keys():
        return typed, None
    people = (lookup or ct.lookup)(typed)
    if len(people) > 1:
        from . import cli
        return None, cli._ambiguous(typed, people)
    return (people[0]["name"] if people else typed), None


def card_cmd(args, server=None, put=None, ask=None, lookup=None):
    """osyr call card [save <name> <card>]: the person's card; `save` keeps a contact's."""
    w = args.words[1:]
    if w[:1] in (["remove"], ["devices"]):
        return device_cmd(args, ask, lookup)
    if w[:1] == ["save"]:
        if len(w) < 3:
            return fail("USAGE", "osyr call card save <name> <card>")
        name, card = " ".join(w[1:-1]), w[-1]
        if not pv.parse_card(card):
            return fail("CALL_BAD_CARD", "That is not a call card.", text="That is not a call card.")
        if getattr(args, "device", False):
            name, failure = contact_name(name, lookup)
            if failure:
                return failure
            return save_more_card(name[:60], card, args, ask)
        try:
            with open(store.cards_file()) as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d = d if isinstance(d, dict) else {}
        d[name[:60]] = card
        store.private_dir(store.conf_dir())
        store.write_private(store.cards_file(), json.dumps(d))
        try:
            saved = trust.card_saved(name[:60], pv.parse_card(card)["pk"])
        except OSError:
            _trace("card", "CALL_TRUST_WRITE_FAILED")
            return fail("CALL_TRUST_WRITE_FAILED", "The card was saved but its verified mark could not be updated. Tell "
                        "the user to compare the 4 emoji in the next call with this person.", {"saved": True},
                        text="Card saved, but the verified contacts could not be updated: compare the emoji in your next "
                             "call with this person.")
        if saved == "promoted":
            return Result(True, "OK", {"saved": True, "verified": "verified"},
                          text="Card saved as the main card: it is a device of this contact you verified in a call "
                               "before. The previous main card is no longer verified.")
        if saved == "changed":
            return Result(True, "OK", {"saved": True, "verified": "changed"},
                          "Tell the user: compare the 4 emoji in the next private call with this person before talking.",
                          text="Card saved. Warning: this contact's security key changed — compare the emoji before "
                               "talking in your next call (it is no longer marked verified).")
        return Result(True, "OK", {"saved": True}, text="Card saved: that person can ring you back by name only when "
                      "you have their card too; their calls show this name.")
    srv = server or pv.Server()
    try:
        c = pv.card_create(srv, " ".join(w) or "")
    except pv.ServerError as e:
        return _server_failure(e)
    where = (put or show_secret)(pv.card_string(c), "Card")
    note = pv.words("card_in_clip") if "clipboard" in where else ("The card is above." if where else "")
    if not where:
        return fail("CALL_NO_PLACE", "The card could not be shown: ask the user to run osyr call card in a terminal.",
                    text="The card could not be shown or copied.")
    return Result(True, "OK", {"shown": where, "mailbox": "open"},
                  "To be rung, turn on the listener: systemctl --user enable --now osyr-call-ring (opt-in).",
                  text=note + " Whoever has it can ring this computer; keep it for people you trust.")


def _devices(name):
    """[(n, fingerprint, verified bool)] of the contact's other devices, numbered from 1 as saved."""
    marks = set(trust.ring_cards(name))
    out = []
    for i, c in enumerate(trust.more_cards(name), 1):
        f = trust._fp_of_card(c)
        if f:
            out.append((i, f, f in marks))
    return out


def device_cmd(args, ask=None, lookup=None):
    """osyr call card devices <name>: the contact's other devices (number, verified or not; the start of each card's
    fingerprint only at a terminal). osyr call card remove <name> <n | fingerprint start> --device: drops one: its card,
    its verified mark and its pair ring keys. Removing is the person's alone (USER_ONLY for the assistant)."""
    w = args.words[1:]
    if w[0] == "devices":
        name = " ".join(w[1:])
        if not name:
            return fail("USAGE", "osyr call card devices <name>")
        name, failure = contact_name(name, lookup)
        if failure:
            return failure
        devs = _devices(name)
        here = not getattr(args, "json", True)
        lines = [f"{n}. {'verified' if v else 'not verified'}" + (f"  {f[:12]}" if here else "") for n, f, v in devs]
        return Result(True, "OK", {"name": name, "devices": [{"n": n, "verified": "verified" if v else "not verified"}
                                                               for n, f, v in devs]},
                      text=(f"{name}'s other devices:\n" + "\n".join(lines)) if devs else f"{name} has no other device saved.")
    if len(w) < 3 or not getattr(args, "device", False):
        return fail("USAGE", "osyr call card remove <name> <n | fingerprint start> --device")
    name, which = " ".join(w[1:-1]), w[-1].lower()
    name, failure = contact_name(name, lookup)
    if failure:
        return failure
    devs = _devices(name)
    hit = [d for d in devs if (which.isdigit() and int(which) == d[0])
           or (len(which) >= 8 and all(ch in "0123456789abcdef" for ch in which) and d[1].startswith(which))]
    if len(hit) != 1:
        return fail("CALL_NO_DEVICE", "No such device: osyr call card devices <name> lists them.", {"name": name},
                    text=f"{name} has no such device (osyr call card devices {name}).")
    question = f"Remove device {hit[0][0]} of {name}? Its calls will no longer show {name}, and mails will not ring it."
    here = None if getattr(args, "json", True) and ask is None else (ask or _ask_here)(question)
    if here is None:
        return fail("USER_ONLY", "Only the user can remove a device's card, at a terminal: osyr call card remove <name> "
                    "<n> --device. Tell them.", {"device": True}, text="Only you can remove a device's card, at a terminal.")
    if not here:
        return fail("USER_DECLINED", None, {"device": True}, text="Not removed.")
    try:
        trust.remove_device(name, hit[0][1])
    except (OSError, pv.filekey.Locked):
        _trace("card", "CALL_TRUST_WRITE_FAILED")
        return fail("CALL_TRUST_WRITE_FAILED", "Nothing was removed. Tell the user.", {"name": name},
                    text="The device could not be removed (the files could not be written).")
    _trace("card", "OK", "device removed")
    return Result(True, "OK", {"name": name, "removed": hit[0][0]}, text=f"Device {hit[0][0]} of {name} removed.")


def save_more_card(name, card, args=None, ask=None):
    """osyr call card save <name> <card> --device: another device of the same contact (ring mode, CALLS-PLAN 5.10).
    Its calls get the contact's name; it is verified only by a verified call from it, and only then can an invitation
    mail carry a ring tag for it. A card ring still goes to the main card. At most trust.MAX_MORE.
    The person's alone, at a terminal (USER_ONLY for the assistant): a card added this way is never "changed" for a
    verified contact, so a card slipped in by someone else must not get the contact's name without the person."""
    question = (f"Save this card as another device of {name}? Calls from it will show {name}, not verified until you "
                "compare the 4 emoji in a call from it.")
    here = None if getattr(args, "json", True) and ask is None else (ask or _ask_here)(question)
    if here is None:
        return fail("USER_ONLY", "Only the user can add another device's card, at a terminal: osyr call card save "
                    "<name> <card> --device. Tell them.", {"device": True},
                    text="Only you can add another device's card, at a terminal.")
    if not here:
        return fail("USER_DECLINED", None, {"device": True}, text="Not saved.")
    pk = pv.parse_card(card)["pk"]
    if trust.is_main(name, pk):
        return fail("CALL_MAIN_CARD", "That card is this contact's main card already.", {"device": True},
                    text="That card is already this contact's main card.")
    have = [c for c in trust.more_cards(name) if pv.parse_card(c)]
    if any(pv.parse_card(c)["pk"] == pk for c in have):
        return Result(True, "OK", {"saved": True, "device": True}, text="That device's card was already saved.")
    if len(have) >= trust.MAX_MORE:
        return fail("CALL_TOO_MANY_CARDS", f"A contact has at most {trust.MAX_MORE} other devices' cards. Tell the user.",
                    {"device": True}, text=f"{name} already has {trust.MAX_MORE} other devices saved.")
    with trust.ringkey.locked():
        trust.set_more_cards(name, have + [card])
    _trace("card", "OK", "device")
    return Result(True, "OK", {"saved": True, "device": True},
                  "Tell the user: it counts as verified only after they compare the 4 emoji in a call from that device.",
                  text=f"Card saved as another device of {name}. Compare the 4 emoji in a call from that device to verify it.")


# --- The personal call link (plan 5.7) ----------------------------------------------------------------------

def show_link_qr(link):
    """The personal link for the person's eyes only: a QR code (and the link) at a terminal, else a window with both;
    the link goes to qrencode on stdin and to the window through a 0600 file it deletes at once (never argv). The
    window's app id (osyr-secret) makes the assistant's screen pictures (look, osyr ui screenshot) refuse while it
    is open, as for the password vault's windows."""
    import shutil
    if not shutil.which("qrencode"):
        return False
    if sys.stderr.isatty() and sys.stdin.isatty():
        subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "2"], input=link.encode(), stdout=sys.stderr)
        return True
    if not (os.environ.get("WAYLAND_DISPLAY") and shutil.which("foot")):
        return False
    import secrets as _s
    from .. import a11y
    run = store.private_dir(store.run_dir())
    path = os.path.join(run, f"mylink-{os.getpid()}-{_s.token_hex(4)}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(link)
    script = 'u=$(cat "$1"); rm -f "$1"; printf %s "$u" | qrencode -t ANSIUTF8 -m 2; printf "\\n%s\\n\\n%s\\n" "$u" "$2"; exec sleep 120'
    try:
        from ..passwords import onscreen
        cmd = a11y.terminal("--app-id=" + onscreen.SECRET_APP_ID, "--title", pv.words("win_title"),
                            "--window-size-chars=60x36")
        subprocess.Popen(cmd + ["-e", "sh", "-c", script, "sh", path, pv.words("mylink_in_clip")],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        os.unlink(path)
        return False
    return True


def mylink_cmd(args, server=None, put=None, qr=None):
    """osyr call mylink [new | off | name <text>|off | hours HH-HH|off]: the person's personal call link, for people
    without OSYR to call them from a browser. The link and its QR code go to the person only (terminal, a window, the
    clipboard marked sensitive); the result says where, never the link."""
    w = [x for x in args.words[1:]]
    sub = w[0].lower() if w else "show"
    srv = server or pv.Server()
    name, hours, new = None, False, False
    if sub == "off":
        try:
            had = pv.mylink_off(srv)
        except pv.ServerError as e:
            return _server_failure(e)
        _trace("mylink", "OFF")
        return Result(True, "OK", {"mylink": "off"},
                      text="Your call link is off: nobody can call you with it any more." if had else
                      "You had no call link.")
    if sub == "name":
        if len(w) < 2:
            return fail("USAGE", "osyr call mylink name <text>|off")
        name = "" if [x.lower() for x in w[1:]] == ["off"] else " ".join(w[1:])[:40]
    elif sub == "hours":
        if len(w) != 2:
            return fail("USAGE", "osyr call mylink hours HH-HH|off (for example 9-21)")
        hours = None if w[1].lower() == "off" else pv.parse_hours(w[1])
        if hours is None and w[1].lower() != "off":
            return fail("USAGE", "Hours as HH-HH, for example 9-21 (or 22-7), or off.", text="Hours as HH-HH, e.g. 9-21.")
    elif sub == "new":
        new = True
    elif sub != "show":
        return fail("USAGE", "osyr call mylink [new | off | name <text>|off | hours HH-HH|off]")
    if sub in ("name", "hours") and pv.mylink_load() is None:
        return fail("CALL_NO_MYLINK", "There is no call link yet: osyr call mylink makes one.",
                    text="You have no call link yet (osyr call mylink makes one).")
    try:
        ml = pv.mylink_make(srv, new=new, name=name, hours=hours)
    except pv.ServerError as e:
        return _server_failure(e)
    _trace("mylink", "OK", sub)
    data = {"mylink": "on", "name": "set" if ml.get("name") else "none",
            "hours": "%02d-%02d" % tuple(ml["hours"]) if ml.get("hours") else "any time"}
    listen = "Rings need the listener on (opt-in): systemctl --user enable --now osyr-call-ring."
    if sub in ("name", "hours"):
        return Result(True, "OK", data, listen, text="Call link updated (the link itself is the same).")
    k = pv.mylink_keys(ml)
    link = pv.mylink_string(srv.url, k["secret"], k["commit"])
    where = (put or show_secret)(pv.share_text(link, ml.get("name") or pv.sender_name()), "Your call link, with a text to send")
    if (qr or show_link_qr)(link):
        where.append("qr")
    if not where:
        return fail("CALL_NO_PLACE", "The link could not be shown: ask the user to run osyr call mylink in a terminal.",
                    text="The call link could not be shown or copied.")
    note = pv.words("mylink_in_clip") if "clipboard" in where else "Your call link is above."
    return Result(True, "OK", dict(data, shown=where, new=new), listen,
                  text=(("A new call link: the old one no longer works. " if new else "") + note +
                        " (The link is not shown to the assistant.)"))


def listen_cmd(args):
    """Runs the listener in this process (the user service does). Never from the assistant (osyr-chat refuses)."""
    c = pv.card_load()
    if c is None:
        return fail("CALL_NO_CARD", "Run osyr call card first.", text="No call card yet: run osyr call card.")
    code = pv._main_listen()
    return Result(code == 0, "OK" if code == 0 else "CALL_NO_CARD", {})


# --- Verified contacts (plan 7.7) ------------------------------------------------------------------------------

def _live_call():
    """The running private call's status data, or None."""
    if not pv.private_pid():
        return None
    res = pv.request("status")
    return ((res or {}).get("data") or {}).get("call") if res and res.get("ok") else None


VERIFY_TEXT = {
    "CALL_VERIFY_NO_KEY": ("This call has no security key to remember (a link call: the other side may be a browser). "
                           "Comparing the 4 emoji is how to check it.", "Tell the user; nothing was saved."),
    "CALL_VERIFY_NOT_YET": ("The other side has not proven its key yet; try again in a moment.", "Try again in a few seconds."),
    "CALL_KEYS_LOCKED": ("The list of verified contacts is there but does not open with this device's key, so "
                         "nothing was saved (it was not replaced).", "Tell the user; nothing was saved."),
    "CALL_TRUST_WRITE_FAILED": ("The list of verified contacts could not be written: nothing was saved.",
                                "Tell the user; nothing was saved."),
    "CALL_VERIFY_UNKNOWN": ("The caller is not in your contacts: save their call card first (osyr call card save).",
                            "Tell the user."),
}


def verify_cmd(args, lookup=None):
    """osyr call verify <contact>: during a private call with that contact, after both people saw the same 4 emoji.
    Asks the person (CONFIRM_REQUIRED: only their yes in the chat, or at a terminal). The model never sees a key."""
    target = " ".join(args.words[1:])
    if not target:
        return fail("USAGE", "osyr call verify <contact>")
    person, failure = pick_person(target, lookup)
    if failure:
        return failure
    name = person["name"]
    call = _live_call()
    if not call or call.get("state") != "active" or ct.fold(call.get("peer") or "") != ct.fold(name):
        return fail("CALL_VERIFY_NEEDS_CALL", f"Verifying is done during a private call with {name}: ring them "
                    f"(osyr call private {name}), compare the 4 emoji out loud, then verify.", {"name": name},
                    text=f"Verify {name} during a private call with them, after you both see the same 4 emoji.")
    question = (f"Do both screens show the same 4 emoji in this call with {name}? Yes remembers {name}'s security key "
                "as verified.")
    tok = pv.verify_token(call.get("peer"), pv.private_pid())   # (a yes for this call only; the session checks it)
    if getattr(args, "confirm", None) != tok:
        here = None if args.json else _ask_here(question)
        if here is None:
            return Result(False, "CONFIRM_REQUIRED", {"name": name}, question, confirm=tok, text=question)
        if not here:
            return fail("USER_DECLINED", "If the emoji differ, tell the user to hang up.", {"name": name}, text="Not verified.")
    res = pv.request("verify", token=tok) or {"ok": False, "code": "CALL_NO_CALL"}
    if not res.get("ok"):
        code = res.get("code") or "CALL_NO_CALL"
        text, hint = VERIFY_TEXT.get(code, ("There is no private call now.", None))
        return fail(code, hint, {"name": name}, text=text)
    return Result(True, "OK", {"name": name, "verified": "verified"},
                  text=f"{name} is now a verified contact: next calls with the same key need no comparing.")


def unverify_cmd(args, lookup=None):
    """osyr call unverify <contact>: drops the verified mark (the next call asks to compare the emoji again)."""
    target = " ".join(args.words[1:])
    if not target:
        return fail("USAGE", "osyr call unverify <contact>")
    person, failure = pick_person(target, lookup)
    if failure:
        return failure
    name = person["name"]
    try:
        had = trust.forget(name)
    except OSError:
        _trace("unverify", "CALL_TRUST_WRITE_FAILED")
        return fail("CALL_TRUST_WRITE_FAILED", "Nothing was changed: the verified contacts could not be written. Tell "
                    "the user.", {"name": name}, text=f"{name} could not be unverified (the file could not be written).")
    call = _live_call()
    if call and ct.fold(call.get("peer") or "") == ct.fold(name):
        pv.request("unverify")
    return Result(True, "OK", {"name": name, "verified": "not verified"},
                  text=f"{name} is no longer marked verified." if had else f"{name} was not marked verified.")


def say_code_cmd(args):
    """osyr call say-code [on|off]: the call window reads the 4 emoji aloud (this computer only)."""
    w = [x.lower() for x in args.words[1:]]
    if w[:1] not in ([], ["on"], ["off"]):
        return fail("USAGE", "osyr call say-code [on|off]")
    if w:
        pv.set_say_code(w[0] == "on")
    on = pv.settings()["say_code"]
    return Result(True, "OK", {"say_code": on},
                  text="The check code is read aloud at the start of a private call (on this computer only)." if on
                  else "The check code is not read aloud; it is still shown in the call window.")


# --- The window -----------------------------------------------------------------------------------------------

def render(state, language=None):
    """The text of the window for a state (private.json): the check code in emoji and in words."""
    language = language or pv.lang()
    save = os.environ.get("LANG")
    os.environ["LANG"] = language
    try:
        c = (state or {}).get("call") or {}
        lines = [pv.words("win_title"), ""]
        code = (state or {}).get("code")
        if code:
            e = pv.emoji_names(code, language)
            lines += [pv.words("win_code"), "", "   ".join(g for g, _ in e), "   ".join(n for _, n in e), ""]
        t = c.get("trust")
        if t == "verified":
            lines += [pv.words("win_verified"), ""]
        elif t == "changed":
            lines += [pv.words("win_changed"), ""]
        if verify_asked(state):
            lines += [pv.words("win_ask"), ""]
        st = c.get("state")
        lines.append(pv.words("win_on") if st == "active" else pv.words("win_reconnecting") if st == "reconnecting" else pv.words("win_wait"))
        v = c.get("video") or {}
        for k, word in (("cam", "win_cam_on"), ("share", "win_share_on"), ("peer_cam", "win_peer_cam"), ("peer_share", "win_peer_share")):
            if v.get(k):
                lines.append(pv.words(word))     # (always visible while on: VIDEO-CALLS-PLAN 7.1 rule 4)
            if k == "share" and v.get(k) and c.get("share_paused"):
                lines.append(pv.words("band_share_paused"))   # (a whole-screen share blacked out: never silent)
        lines += ["", pv.words("win_keys")]
        if v.get("possible"):
            lines.append(pv.words("win_video_keys"))
        return "\n".join(lines)
    finally:
        if save is None:
            os.environ.pop("LANG", None)
        else:
            os.environ["LANG"] = save


def verify_asked(state):
    """Is the window asking "same emoji? y = verify" for this state."""
    c = (state or {}).get("call") or {}
    return bool(c.get("trust") in ("new", "changed") and c.get("peer") not in (None, "", "guest")
                and (state or {}).get("code"))


def window_question(state):
    """What the window asks the person to decide, in the order shown: the verification of this code; in a group, each
    knock of the waiting room and each member ('r N'). Empty when it asks nothing."""
    call = (state or {}).get("call") or {}
    if call.get("kind") == "group":
        g = state.get("group") or {}
        return ([("knock", k.get("knock")) for k in g.get("lobby") or []]
                + [("member", m.get("slot"), m.get("name"), m.get("contact")) for m in g.get("members") or []])
    return [("verify", call.get("peer"), str(state.get("code")))] if verify_asked(state) else []


def typed_before(half, lines, answers):
    """Of what was typed before a question, what is not an answer to it (hang up and mute are never lost):
    (the finished lines, the unfinished one or "")."""
    def other(line):
        words = line.lower().split()
        return bool(words) and words[0] not in answers
    return [ln for ln in lines if other(ln)], half if other(half) else ""


PASTE_ON, PASTE_OFF = "\x1b[?2004h", "\x1b[?2004l"
ESCAPE_WAIT = 0.5   # (an escape sequence left unfinished, as Alt+[ does, is given up after this long)
NOTE_TIME = 4.0     # (the notice of a dropped paste stays this long, also when the window is drawn again)


class Keys:
    """What is typed in the call window. The terminal is asked to mark what is pasted, and a paste is dropped whole:
    it never answers a question and, the window having no text line, never works as a command. Keys are read one by one
    (the line is edited and echoed here). A terminal that marks nothing (TERM dumb, no terminal) is read as before."""

    def __init__(self, fd):
        self.fd = fd
        self.raw = False        # this reads key by key, and the terminal marks pastes
        self.saved = None
        self.line = ""          # begun, not finished with Enter
        self.paste = editkeys.Paste()
        self.pasted = False     # a paste was dropped: the window says so
        self.note_until = 0.0
        self.escape = None      # the escape sequence being read
        self.escape_at = 0.0
        self.tail = ""          # the end of what was pasted, to find its end mark
        self.signals = {}
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")

    @property
    def pasting(self):
        """Between the marks of a paste."""
        return self.paste.open

    def tell_dropped(self):
        self.pasted = True
        self.note_until = time.monotonic() + NOTE_TIME

    def late(self):
        """A paste whose end mark did not come in time is over: what comes now is typed, and the window says so."""
        self.paste.late = False
        self.escape = None
        self.tell_dropped()

    def __enter__(self):
        if termios is None or os.environ.get("TERM", "dumb") in ("dumb", ""):
            return self
        try:
            self.saved = termios.tcgetattr(self.fd)
            attrs = termios.tcgetattr(self.fd)
        except (termios.error, OSError, ValueError):
            return self
        # (ISIG off: a pasted Ctrl+C is pasted text; the typed one is read below)
        attrs[3] &= ~(termios.ICANON | termios.ECHO | termios.ISIG)
        attrs[6][termios.VMIN], attrs[6][termios.VTIME] = 1, 0

        def gone(number, frame):
            raise SystemExit(128 + number)
        if threading.current_thread() is threading.main_thread():
            for number in (signal.SIGTERM, signal.SIGHUP):
                self.signals[number] = signal.signal(number, gone)
        try:
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        except (termios.error, OSError, ValueError):
            return self
        self.raw = True
        self._write(PASTE_ON)
        return self

    def __exit__(self, *exc):
        if self.raw:
            self.raw = False
            self._write(PASTE_OFF)
            try:
                termios.tcsetattr(self.fd, termios.TCSANOW, self.saved)
            except (termios.error, OSError, ValueError):
                pass
        for number, handler in self.signals.items():
            signal.signal(number, handler)
        return False

    def _write(self, text):
        try:
            sys.stdout.write(text)
            sys.stdout.flush()
        except (OSError, ValueError):   # (the window is gone)
            pass

    def echo(self, text):
        if self.raw:
            self._write(text)

    def feed(self, data, timed=True):
        """Bytes of one read in -> the lines finished with Enter. timed=False: bytes read earlier (editkeys.fresh),
        whose time has been watched already."""
        done = []
        now = time.monotonic()
        if timed:
            if self.paste.expired():
                self.late()
            if self.pasting and data == b"\x03":   # (pressed, not pasted: a paste does not come one such byte alone)
                raise KeyboardInterrupt
        self.paste.last = now
        if self.escape is not None and now - self.escape_at > ESCAPE_WAIT:
            self.escape = None
        for ch in self.decoder.decode(data):
            if self.pasting:
                self.tail = (self.tail + ch)[-6:]
                if self.tail == "\x1b[201~":
                    self.paste.end()
                continue
            if ch == "\x1b":   # (it always starts anew: a sequence left unfinished never hides a paste's mark)
                self.escape, self.escape_at = "", now
                continue
            if self.escape is not None:
                # ESC [ ... final (arrows, the marks) or ESC O x; a lone ESC ends at the next key, which counts
                if self.escape == "" and ch not in "[O":
                    self.escape = None
                elif self.escape == "O":
                    self.escape = None
                    continue
                else:
                    self.escape += ch
                    if len(self.escape) > 1 and (ch.isalpha() or ch == "~") or len(self.escape) > 8:
                        if self.escape == "[200~":
                            self.paste.begin()
                            self.tail = ""
                            self.tell_dropped()
                        self.escape = None
                    continue
            if ch in "\r\n":
                done.append(self.line)
                self.line = ""
                self.echo("\n")
            elif ch in "\x03\x1c":
                raise KeyboardInterrupt
            elif ch == "\x04" and not self.line:
                raise EOFError
            elif ch in "\x7f\b\x15\x17":
                kept = self.line[:-1] if ch in "\x7f\b" else ""
                if ch == "\x17":
                    words = self.line.rstrip()
                    kept = words[:words.rfind(" ") + 1]
                self.echo("\b \b" * (len(self.line) - len(kept)))
                self.line = kept
            elif ch >= " " or ch == "\t":
                self.line += ch
                self.echo(ch)
        return done

    def read(self, secs):
        """Waits for keys -> the finished lines ([] when none), or None when nothing came."""
        if not select.select([self.fd], [], [], min(self.paste.left(), secs) if self.pasting else secs)[0]:
            if self.paste.expired():
                self.late()
            return None
        data = os.read(self.fd, 1024)
        return self.feed(data) if data else None

    def say_dropped(self, prompt=""):
        """The notice, on a line of its own; then the question's prompt and what was half typed, as they were."""
        if self.pasted:
            self.pasted = False
            if prompt or (self.raw and self.line):
                self.echo("\n")
            print(pv.words("win_paste"), flush=True)
            self.echo(prompt + self.line)

    def redraw(self, text):
        print("\033[2J\033[H" + text, flush=True)
        if time.monotonic() < self.note_until:
            print(pv.words("win_paste"), flush=True)
            self.pasted = False
        self.echo(self.line)

    def ask(self, prompt):
        """input() for a question in this window (what to share): a paste does not answer it."""
        if not self.raw:
            return yesno.typed(prompt)
        self.line = ""
        self._write(prompt)
        while True:
            lines = self.read(1.0)
            self.say_dropped(prompt)
            if lines:
                return lines[0]


def window_main(run=None):
    """osyr call window: shows the state until the call ends; h hangs up, m mutes."""
    try:
        with Keys(sys.stdin.fileno()) as keys:
            return _window(keys, run)
    except EOFError:   # (Ctrl+D)
        return Result(True, "OK", {})


def _window(keys, run):
    last = None
    asked = []   # the questions on the screen that a key may answer, in the order shown
    while True:
        s = store.read_private(run)
        call = s.get("call") or {}
        if not call:
            return Result(True, "OK", {})
        group = call.get("kind") == "group"
        if group:
            from . import group as grp
            text = grp.render(s)
        else:
            text = render(s)
        # An answer counts only for the question on the screen: when who or what is asked about changes, the answers
        # that wait are dropped (editkeys.fresh) and the rest is kept; while keys keep coming nothing answers it yet.
        answers = ("a", "d", "r", "q") if group else ("y", "s", "o", "j")   # (yes in the 7 languages)
        question = window_question(s)
        changed = question != asked
        early = []
        if changed:
            taken = bytearray()
            paste = editkeys.Paste()   # (one wait for a paste, shared: what fresh waited out is not waited again)
            if keys.pasting:
                paste.open, paste.began, paste.last = True, keys.paste.began, keys.paste.last
            if not question or editkeys.fresh(keys.fd, taken=taken, paste=paste):
                asked = question
            done = keys.feed(bytes(taken), timed=False)
            if paste.late:
                keys.paste.end()
                keys.late()
            early, keys.line = typed_before(keys.line, done, answers)
        if text != last or (changed and question == asked):
            keys.redraw(text)
            last = text
        keys.say_dropped()
        for line in early:
            window_line(line, s, question == asked and bool(question), run, keys.ask)
        lines = keys.read(1.0)
        keys.say_dropped()
        if lines:
            for line in lines:
                window_line(line, s, question == asked and bool(question), run, keys.ask)
        elif lines is None and not pv.private_pid(run):
            return Result(True, "OK", {})
        time.sleep(0.05)


def window_line(line, state, asking, run=None, read=input):
    """One line of the person's in the call window; asking: its question is on the screen."""
    line = line.strip().lower()
    call = state.get("call") or {}
    if call.get("kind") == "group":
        from . import group as grp
        if line.split()[:1] in (["a"], ["d"], ["r"], ["q"]) and not asking:
            return
        grp.window_key(line, state, run)     # (the person's own keys: a, d, r N, l, m, h)
    elif line in ("h", "n"):
        pv.request("hangup", run)
    elif line in ("y", "s", "o", "j") and asking:   # (yes in the 7 languages, only to the question on the screen)
        # (the person's own key press in the call window: its token, which only OSYR's processes can make)
        pv.request("verify", run, token=pv.verify_token(call.get("peer"), state.get("pid")))
    elif line == "m":
        pv.request("mute", run)
    elif line in ("c", "w"):     # camera / share a window: the person's own key (VIDEO-CALLS-PLAN 7.2;
        # not "s": that is yes in Spanish and Portuguese, the verify above)
        video_key(line, call, state.get("pid"), run, read)


def video_key(key, call, pid, run=None, read=input):
    """c turns the camera on or off, w starts a share (with the picker, Cancel by default) or stops it: the key press
    in the call window is the person's yes (the assistant's keyboard tool never types into a terminal)."""
    from . import videocli
    v = call.get("video") or {}
    if key == "c":
        pv.request("camera", run, on=not v.get("cam"), token=pv.video_token("camera", pid))
        return
    if v.get("share"):
        pv.request("share", run, on=False)
        return
    target = videocli.pick_window(pv.list_windows(), out=sys.stdout, read=read)
    if target:
        pv.request("share", run, on=True, target=target, token=pv.video_token("share", pid))


def open_window(title=None):
    """Best effort: a terminal window with the state; the notices work without it. -> True when started."""
    if not os.environ.get("WAYLAND_DISPLAY") or not os.path.exists("/usr/bin/foot"):
        return False
    code = ("import sys; sys.path.insert(0, %r); from osyr.call import privatecli; privatecli.window_main()"
            % os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    try:
        subprocess.Popen(["/usr/bin/foot", "--app-id=osyr-call", "--title", title or pv.words("win_title"),
                          sys.executable, "-I", "-c", code], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return False
    return True
