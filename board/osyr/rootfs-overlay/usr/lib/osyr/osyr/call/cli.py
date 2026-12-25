"""osyr call — phone and SIP calls (baresip, run by osyr-calld).

    osyr call account add <name> --server <host> --user <user> [--port N] [--plain] [--display "Name"]
    osyr call account list | account remove <name>
    osyr call <number | sip:address | contact> [--account <name>] [--phone]
    osyr call answer | hangup | mute [on|off] | hold [on|off] | dtmf <digits> | status | history [n]
    osyr call private <contact> [--mail | --ring] [--video] | link [--ttl N] | card [save <name> <card> [--device] | devices <name> | remove <name> <n> --device] | mylink [new|off|name <t>|hours HH-HH] | listen | window
    osyr call verify <contact> | unverify <contact> | say-code [on|off]     (verified contacts, the code read aloud)
    osyr call mailring on | off | status | hours HH-HH|off | mute <min>|off | always [remove] <contact>
        (ring for call invitations in the mail, ring mode: mailringcli.py, docs/CALLS-PLAN.md 5.10)
    osyr call camera on|off | share [window|screen] | share stop | video   (videocli.py: ON is the person's own act)
    osyr call group <contacts...> | link | join | admit [N] | deny [N] | remove N | lock | unlock | status | leave
        (private group calls, up to 8 people through the forwarder: groupcli.py, docs/GROUP-CALLS-PLAN.md)
        (private calls, no phone number and no account: privatecli.py, docs/CALLS-PLAN.md)

Who is asked (docs/SECURITY.md, "Calls"):
- Calling a phone number costs money (the person's provider charges it): risk 'spend'. Asked every time,
  with the number and the account: CONFIRM_REQUIRED, whose token only the chat adds after the person's
  yes; never "always". At a terminal the command asks itself.
- Calling a sip: address is free between SIP accounts: risk 'send'. Asked every time too, with the
  address and the account, without the warning about cost.
- The password of an account is typed by the person at a terminal prompt, never given as an argument and
  never through the chat: `account add` refuses to run without a terminal.
"""
import getpass
import os
import re
import subprocess
import sys
import time

from .. import trace, yesno
from ..result import Result, fail
from . import contacts as ct
from . import daemon, groupcli, private, privatecli, store

ACTIONS = ("account", "answer", "hangup", "mute", "hold", "dtmf", "status", "history", "private", "link", "card", "mylink",
           "listen", "window", "verify", "unverify", "say-code", "group", "camera", "share", "video", "mailring")
SERVICE = "osyr-call.service"
# 12 Dec 2026 (pilot 5, call-answer): the hint said "start it with: systemctl --user restart osyr-call" and the models
# followed it into the shell, where it cannot be fixed. It is for the person to hear, not for the model to run.
NO_SERVICE_HINT = ("The call service is not running, so nothing was called. Tell the user (if there is an account, "
                   "osyr call account list, the service starts again with systemctl --user restart osyr-call): "
                   "do not run that yourself.")
NO_CALL_TEXT = {"answer": "No call is ringing.", "hangup": "There is no call to end."}
IN_CALL_OPS = ("answer", "hangup", "mute", "hold", "dtmf")
# 12 Dec 2026 (review): a call service that is there and does not answer (it hangs, it closes without a word), or one
# that is gone while the saved state still says a call, is not "no call": the microphone may still be open. The person
# can end it for sure; the model must not try (the same reason as NO_SERVICE_HINT).
NO_ANSWER_TEXT = "The call service did not answer: a call may still be going on."
NO_ANSWER_HINT = ("The call service did not answer, so a call may still be going on (the microphone may be open). "
                  "Tell the user exactly that: they can end it for sure with systemctl --user restart osyr-call in a "
                  "terminal. Do not run that yourself.")


def _ask_here(question):
    """At a terminal (a person typing osyr call themselves), the command asks; elsewhere it cannot."""
    if not (sys.stdin.isatty() and sys.stderr.isatty()):
        return None
    try:
        print(question, file=sys.stderr)
        return yesno.yes(yesno.typed("Call? [y/N] "))
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
        return False


def _restart_service():
    """After an account changes: baresip is started again with the new list (not during a call)."""
    if store.in_call():
        return "after the current call ends: systemctl --user restart osyr-call"
    try:
        subprocess.run(["systemctl", "--user", "restart", SERVICE], capture_output=True, timeout=20,
                       stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return "systemctl --user restart osyr-call"
    return None


# --- Accounts ---------------------------------------------------------------------------------------

def account_add(args):
    name = (args.name or "").lower()
    if not store.NAME.fullmatch(name):
        return fail("CALL_BAD_NAME", "A short name: letters, digits, - or _ (e.g. home, work).", {"name": args.name})
    server, user = (args.server or "").strip(), (args.user or "").strip()
    if not server or not store.HOST.fullmatch(server):
        return fail("CALL_BAD_SERVER", "--server: the provider's SIP server, e.g. sip.example.com", {"server": server})
    if not user or not store.USER.fullmatch(user):
        return fail("CALL_BAD_USER", "--user: the SIP user name the provider gave you", {"user": user})
    if args.port is not None and not 1 <= args.port <= 65535:
        return fail("CALL_BAD_PORT", "--port: 1 to 65535")
    if not sys.stdin.isatty():
        # The password is the person's: never an argument, never the chat, never a pipe
        return fail("CALL_NEEDS_TERMINAL", "The person types this command themselves in a terminal (Super+Return): "
                    f"osyr call account add {name} --server {server} --user {user}; it asks for the password there.",
                    text="The SIP password is typed at a terminal prompt: run this in a terminal yourself.")
    if args.plain:
        print("WARNING: --plain sends the password's proof, who you call and the call itself over plain UDP: "
              "anyone on the network can see who you call and listen to it. Use it only if the provider has "
              "no TLS.", file=sys.stderr)
        if not yesno.yes(yesno.typed("Store this account without encryption? [y/N] ")):
            return fail("USER_DECLINED", None, text="Not added.")
    try:
        password = getpass.getpass(f"Password for {user}@{server} (not shown): ")
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
        return fail("USER_DECLINED", None, text="Not added.")
    if not password:
        return fail("CALL_NO_PASSWORD", "Run it again and type the password.", text="No password typed: not added.")
    if store.PASSWORD_BAD.search(password):
        return fail("CALL_BAD_PASSWORD", "Spaces, quotes, ; < > and \\ cannot be passed to the SIP program: change "
                    "the password at the provider, or ask it for one without them.", text="That password cannot be used.")
    items = [a for a in store.load_accounts() if a["name"] != name]
    acc = {"name": name, "server": server.lower(), "user": user, "transport": "udp" if args.plain else "tls",
           "port": args.port, "display": (args.display or "")[:40], "default": bool(args.default) or not items}
    if acc["default"]:
        for a in items:
            a["default"] = False
    if args.stun:
        if not store.STUN.fullmatch(args.stun):
            return fail("CALL_BAD_SERVER", "--stun: a STUN server's name and maybe its port, e.g. stun.example.com:3478")
        acc["stun"] = args.stun
    items.append(acc)
    store.save_password(name, password)
    store.save_accounts(items)
    later = _restart_service()
    return Result(True, "OK", {"account": name, "server": acc["server"], "tls": not args.plain},
                  f"Restart the call service {later}" if later else "See if it registered: osyr call status",
                  text=f"Account '{name}' added ({'TLS + SRTP' if not args.plain else 'PLAIN UDP, no encryption'}).")


def account_list(args):
    state = store.read_state()
    reg = state.get("accounts") or {}
    items = [{"name": a["name"], "server": a["server"], "user": a["user"],
              "security": "tls+srtp" if a.get("transport", "tls") == "tls" else "plain-udp",
              "default": bool(a.get("default")), "registered": reg.get(a["name"], "service off" if not state else "?")}
             for a in store.load_accounts()]
    if not items:
        return Result(True, "OK", {"accounts": []}, "The person adds one in a terminal: osyr call account add "
                      "<name> --server <host> --user <user>", text="No call accounts.")
    lines = [f"{'*' if a['default'] else ' '} {a['name']}: {a['user']}@{a['server']} ({a['security']}, {a['registered']})"
             for a in items]
    return Result(True, "OK", {"accounts": items}, text="\n".join(lines))


def account_remove(args):
    name = (args.name or "").lower()
    items = store.load_accounts()
    if not any(a["name"] == name for a in items):
        return fail("CALL_NO_ACCOUNT", "Run: osyr call account list", {"name": name})
    rest = [a for a in items if a["name"] != name]
    if rest and not any(a.get("default") for a in rest):
        rest[0]["default"] = True
    store.save_accounts(rest)
    store.forget_password(name)
    later = _restart_service() if rest else None
    if not rest:
        subprocess.run(["systemctl", "--user", "stop", SERVICE], capture_output=True, stdin=subprocess.DEVNULL)
    return Result(True, "OK", {"removed": name}, text=f"Account '{name}' and its password removed.")


# --- Calling -----------------------------------------------------------------------------------------

def _ambiguous(name, people):
    names = [p["name"] for p in people]
    return fail("CALL_AMBIGUOUS", "Ask the user which one they mean (say the names); then call again with the "
                "whole name. Do not choose one yourself.", {"asked": name, "people": names},
                text=f"Several contacts match '{name}': " + ", ".join(names) + ".")


def not_found(target):
    """CALL_CONTACT_NOT_FOUND. For an email address (13 Dec 2026, the owner's laptop: asked to call an address that was
    no contact, the model had no way on) the hint says what the way is: the address cannot be called as it is."""
    t = " ".join(str(target).split())
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", t):
        return fail("CALL_CONTACT_NOT_FOUND", "That email address is not one of the user's contacts, and an address "
                    "cannot be called as it is. Ask the user what name to save it under, add the contact "
                    "(contacts_add with the name and this email), then call that name: osyr call NAME.",
                    {"asked": t}, text=f"No contact has the address '{t}'.")
    return fail("CALL_CONTACT_NOT_FOUND", "Check the name with the user, or call a number or a sip: address.",
                {"asked": t}, text=f"No contact called '{t}'.")


def resolve(target, phone=False, lookup=None):
    """(target to dial, the contact's name or '', None) or (None, None, the failure)."""
    t = " ".join(str(target).split())
    if store.is_sip(t) or store.clean_number(t):
        return t, "", None
    people = (lookup or ct.lookup)(t)
    if not people:
        return None, None, not_found(t)
    if len(people) > 1:
        return None, None, _ambiguous(t, people)
    p = people[0]
    if p["sip"] and not phone:
        if len(p["sip"]) > 1:
            return None, None, fail("CALL_AMBIGUOUS", "Ask the user which address.", {"asked": t, "addresses": p["sip"]},
                                    text=f"{p['name']} has several SIP addresses: " + ", ".join(p["sip"]))
        return p["sip"][0], p["name"], None
    if not p["phones"]:
        return None, None, fail("CALL_NO_NUMBER", "Tell the user the contact has no number or SIP address.",
                                {"name": p["name"]}, text=f"{p['name']} has no phone number or SIP address.")
    if len(p["phones"]) > 1:
        opts = [f"{x['label'] or '?'} {x['number']}" for x in p["phones"]]
        return None, None, fail("CALL_AMBIGUOUS", "Ask the user which number (say the labels); then call that number.",
                                {"asked": t, "name": p["name"], "numbers": opts},
                                text=f"{p['name']} has several numbers: " + ", ".join(opts))
    return p["phones"][0]["number"], p["name"], None


def private_first(target, phone, lookup=None):
    """D8a (docs/CALLS-PLAN.md): "call Ana" is a private call first when Ana is a contact with no SIP address but with
    an email address or an OSYR call card; the phone only when asked (--phone). True when it applies."""
    if phone or store.is_sip(target) or store.clean_number(target):
        return False
    people = (lookup or ct.lookup)(target)
    if len(people) != 1:
        return False   # (none, or several: the SIP route asks or fails as before)
    p = people[0]
    return not p["sip"] and bool(p.get("emails") or p.get("card"))


def dial(args, lookup=None, send=None):
    target = " ".join(args.words)
    if private_first(target, args.phone, lookup):
        args.words = ["private"] + list(args.words)
        return privatecli.private_call(args, lookup)
    if not (store.is_sip(target) or store.clean_number(target)) and not (lookup or ct.lookup)(" ".join(target.split())):
        return not_found(target)   # (before the account: with none, "add your SIP account" is no answer to an unknown name)
    accounts = store.load_accounts()
    acc = store.find_account(args.account, accounts)
    if args.account and acc is None:
        return fail("CALL_NO_ACCOUNT", "Run: osyr call account list", {"account": args.account})
    if acc is None:
        return fail("CALL_NO_ACCOUNT", "Tell the user to add their SIP account in a terminal: osyr call account add "
                    "<name> --server <host> --user <user> (it asks for the password there).",
                    text="There is no call account yet.")
    what, name, failure = resolve(target, args.phone, lookup)
    if failure:
        return failure
    risk, uri, shown = store.classify(what, acc)
    who = f"{name} ({shown})" if name else shown
    via = f"account '{acc['name']}' ({acc['user']}@{acc['server']})"
    if risk == "spend":
        question = f"Call the phone number {who} through {via}? Calls to phones cost money with your provider."
    else:
        question = f"Call {who} through {via}? (A call between SIP addresses is free.)"
    data = {"to": shown, "name": name, "account": acc["name"], "risk": risk}
    tok = store.token(risk, acc["name"], uri)
    if getattr(args, "confirm", None) != tok:
        here = None if args.json else _ask_here(question)
        if here is None:
            return Result(False, "CONFIRM_REQUIRED", data, question, confirm=tok, text=question)
        if not here:
            return fail("USER_DECLINED", None, data, text="Not called.")
    if send is None:
        pause_talk()
    res = (send or daemon.request)({"op": "dial", "account": acc["name"], "uri": uri, "risk": risk, "shown": shown,
                                    "name": name, "confirm": tok})
    if res is None:
        return fail("CALL_NO_SERVICE", NO_SERVICE_HINT, data, text="The call service is not running.")
    if not res.get("ok"):
        return fail(res.get("code") or "CALL_FAILED", "osyr call status", data,
                    text={"CALL_BUSY": "There is already a call: hang it up first (osyr call hangup)."}.get(
                        res.get("code"), f"The call could not be made ({res.get('code')})."))
    return Result(True, "OK", dict(data, state="calling"), "Hang up: osyr call hangup",
                  text=f"Calling {who}... (EN LLAMADA in the bar; osyr call hangup to end it)")


def _no_answer(op, side, why, state):
    """The call service (side: "service", the SIP one; "private", a private call) did not answer: logged and said."""
    trace.record("call", op, "CALL_NOT_ANSWERING", None, f"{side} {why} state {state or 'none'}")
    return fail("CALL_NOT_ANSWERING", NO_ANSWER_HINT, {"service": side, "reason": why, "call": state or "unknown"},
                text=NO_ANSWER_TEXT)


def _simple(op, extra=None, ok_text="", send=None):
    if send is None and op in ("answer", "hangup", "mute") and private.private_pid():
        res, why = private.ask(op, **(extra or {}))
        if res is None:
            # 12 Dec 2026 (review): a live private call that does not answer is not "no call" (the SIP service below
            # knows nothing of it); a listener with no call goes on to the SIP service as before
            live = store.in_call(store.read_private())
            if live:
                return _no_answer(op, "private", why, live)
        else:
            if op == "hangup" and res.get("ok"):
                return Result(True, "OK", {}, text="Call ended.")
            send = lambda _m, r=res: r   # noqa: E731 (the same answer path below)
    msg = dict({"op": op}, **(extra or {}))
    if send is not None:
        res = send(msg)
        why = "absent" if res is None else None   # (the tests' hook: None means no service)
    else:
        res, why = daemon.ask(msg)
    if res is None and op in IN_CALL_OPS:
        live = store.in_call(store.read_state())   # (the SIP call's state: a private one was asked above)
        if why != "absent" or live:
            # there and silent, or gone while the saved state still says a call: never "there is no call"
            return _no_answer(op, "service", why, live)
        # with no call service and no call in the saved state there is no call: not a fault to repair, and no
        # restart hint to follow
        ringing = op == "answer"
        text = NO_CALL_TEXT.get(op, "There is no call now.")
        return fail("CALL_NOTHING_RINGING" if ringing else "CALL_NO_CALL", text + " Nothing to do: tell the user.",
                    {"service": "off"}, text=text)
    if res is None:
        return fail("CALL_NO_SERVICE", NO_SERVICE_HINT, text="The call service is not running.")
    if not res.get("ok"):
        code = res.get("code") or "CALL_FAILED"
        text = {"CALL_NO_CALL": "There is no call now.", "CALL_NOTHING_RINGING": "No call is ringing.",
                "CALL_BAD_DTMF": "Digits 0-9, * and # only."}.get(code, f"It could not be done ({code}).")
        return fail(code, None, res.get("data"), text=text)
    data = res.get("data") or {}
    if callable(ok_text):
        return Result(True, "OK", data, text=ok_text(data))
    return Result(True, "OK", data, text=ok_text or "Done.")


def status(args, send=None):
    if send is None and store.in_call(store.read_private()) and private.private_pid():
        res = private.request("status")
        if res and res.get("ok"):
            c = (res.get("data") or {}).get("call") or {}
            if c.get("kind") == "group":
                return groupcli.status_result(c)
            words = {"ringing": "Ringing (incoming, private)", "calling": "Private call, waiting for the other side",
                     "active": "In a private call"}
            who = f": {c['peer']}" if c.get("peer") and c["peer"] != "guest" else ""
            call = {"state": c.get("state"), "kind": "private", "muted": c.get("muted")}
            # (only a word about the other side's security key, never the key or the emoji: plan 7.7)
            verified = {"verified": "verified", "changed": "changed", "new": "not verified", "pending": "checking",
                        None: "no key (link call)"}.get(c.get("trust"), "no key (link call)")
            if c.get("state") == "active":
                call["verified"] = verified
            say = {"verified": ", verified contact (same security key as when you compared the emoji)",
                   "changed": ", WARNING: this contact's security key changed: compare the 4 emoji before talking",
                   "not verified": ", not verified: compare the 4 emoji out loud (osyr call verify <name> after)",
                   "checking": ", checking the other side's key",
                   "no key (link call)": ", a link call: compare the 4 emoji out loud when it matters"}
            return Result(True, "OK", {"service": "on", "call": call},
                          "Answer: osyr call answer" if c.get("state") == "ringing" else "Hang up: osyr call hangup",
                          text=words.get(c.get("state"), "Private call") + who + (", microphone muted" if c.get("muted") else "")
                          + (say[verified] if c.get("state") == "active" else ""))
    res = (send or daemon.request)({"op": "status"})
    if res is None:
        n = len(store.load_accounts())
        return Result(True, "OK", {"service": "off", "accounts": n, "call": None},
                      NO_SERVICE_HINT if n else "The person adds an account in a terminal: osyr call account add",
                      text="Calls: the service is off." if n else "Calls: no account.")
    s = res.get("data") or {}
    c = s.get("call")
    regs = ", ".join(f"{k} {v}" for k, v in (s.get("accounts") or {}).items()) or "none"
    if not c:
        return Result(True, "OK", {"service": "on", "call": None, "accounts": s.get("accounts")},
                      text=f"No call now. Accounts: {regs}.")
    # (what an incoming call says its name is comes from the caller: never handed to the model)
    c = {k: v for k, v in c.items() if k != "caller_says"}
    who = f"{c.get('name')} ({c['peer']})" if c.get("name") else c["peer"]
    words = {"ringing": "Ringing (incoming)", "calling": "Calling", "active": "In a call", "held": "On hold"}
    line = f"{words.get(c['state'], c['state'])}: {who}"
    if c.get("seconds"):
        line += f", {c['seconds'] // 60}:{c['seconds'] % 60:02d}"
    if c.get("muted"):
        line += ", microphone muted"
    return Result(True, "OK", {"service": "on", "call": c, "accounts": s.get("accounts")},
                  "Answer: osyr call answer" if c["state"] == "ringing" else "Hang up: osyr call hangup", text=line)


def history(args):
    n = 20
    if args.words[1:2]:
        if not re.fullmatch(r"\d{1,3}", args.words[1]):
            return fail("USAGE", "osyr call history [n]")
        n = max(1, int(args.words[1]))
    rows = store.history(n)
    if not rows:
        return Result(True, "OK", {"calls": []}, text="No calls yet.")
    rows = [{k: v for k, v in r.items() if k != "caller_says"} for r in rows]  # (the caller's own words: not shown)
    lines = []
    for r in rows:
        who = f"{r.get('name')} ({r.get('peer')})" if r.get("name") else r.get("peer")
        how = (f"{r.get('seconds', 0) // 60}:{r.get('seconds', 0) % 60:02d}" if r.get("answered") else
               "missed" if r.get("dir") == "in" else "not answered")
        lines.append(f"{r.get('t')}  {'<-' if r.get('dir') == 'in' else '->'} {who}  {how}")
    return Result(True, "OK", {"calls": rows}, text="\n".join(lines))


def main(args):
    w = args.words
    if not w:
        return status(args)
    first = w[0].lower()
    if first == "account":
        sub = w[1].lower() if len(w) > 1 else "list"
        args.name = w[2] if len(w) > 2 else None
        if sub == "add":
            return account_add(args)
        if sub == "list":
            return account_list(args)
        if sub == "remove" and args.name:
            return account_remove(args)
        return fail("USAGE", "osyr call account add <name> --server <host> --user <user> | account list | "
                    "account remove <name>")
    if first == "answer":
        ringing = store.in_call()
        if ringing == "ringing":
            pause_talk()
        private_ring = ringing == "ringing" and bool(private.private_pid())
        r = _simple("answer", ok_text="Answered: you are talking (osyr call hangup to end).")
        if r.ok and private_ring:
            privatecli.open_window()   # (the check code, the verified mark and the y/n question; best effort)
        return r
    if first == "hangup":
        return _simple("hangup", ok_text="Call ended.")
    if first in ("mute", "hold"):
        state = w[1].lower() if len(w) > 1 else None
        if state not in (None, "on", "off"):
            return fail("USAGE", f"osyr call {first} [on|off]")
        return _simple(first, {"state": state}, (lambda d: "Microphone muted: they do not hear you." if d.get("muted") else
                                                 "Microphone on: they hear you.") if first == "mute" else
                       (lambda d: "Call on hold." if d.get("held") else "Call resumed."))
    if first == "dtmf":
        if len(w) < 2:
            return fail("USAGE", "osyr call dtmf <digits>")
        return _simple("dtmf", {"digits": "".join(w[1:])}, "Sent.")
    if first == "status":
        return status(args)
    if first == "history":
        return history(args)
    if first == "private":
        return privatecli.private_call(args)
    if first == "link":
        return privatecli.link_cmd(args)
    if first == "card":
        return privatecli.card_cmd(args)
    if first == "mylink":
        return privatecli.mylink_cmd(args)
    if first == "listen":
        return privatecli.listen_cmd(args)
    if first == "window":
        return privatecli.window_main()
    if first == "verify":
        return privatecli.verify_cmd(args)
    if first == "unverify":
        return privatecli.unverify_cmd(args)
    if first == "say-code":
        return privatecli.say_code_cmd(args)
    if first == "mailring":
        from . import mailringcli
        return mailringcli.mailring_cmd(args)
    if first == "group":
        return groupcli.group_cmd(args)
    if first in ("camera", "share", "video"):
        from . import videocli
        return {"camera": videocli.camera_cmd, "share": videocli.share_cmd, "video": videocli.video_cmd}[first](args)
    return dial(args)


def register(sub):
    p = sub.add_parser("call", help="phone, SIP and private calls: osyr call <number|sip:address|contact>, private <contact>, "
                       "link, card [save|devices|remove], mylink [new|off|name|hours], mailring [on|off|status|hours|mute|always], verify, unverify, say-code, group <contacts>|link|join|admit|remove|lock, camera on|off, share [stop], video, answer, hangup, mute, hold, dtmf, status, history, account add|list|remove")
    _arguments(p)
    p.set_defaults(func=main)


def parser():
    """The same arguments in a parser of its own: what a command line asks for, read as the command reads it
    (osyr-chat decides who is asked from this, never from words picked out by hand)."""
    import argparse
    p = argparse.ArgumentParser(prog="osyr call", add_help=False)
    _arguments(p)
    return p


def action_of(argv):
    """(action, its words) of 'osyr call ...' arguments (without 'call'): action is one of ACTIONS ('account'
    gives 'account <sub>'), 'call' for a call to someone, 'status' alone; None when they cannot be read."""
    import contextlib
    import io
    try:
        with contextlib.redirect_stderr(io.StringIO()):  # (argparse's complaint is not the chat's to print)
            ns, _ = parser().parse_known_args([a for a in argv if a != "--json"])
    except SystemExit:
        return None, []
    w = list(ns.words)
    if not w:
        return "status", w
    first = w[0].lower()
    if first == "account":
        return "account " + (w[1].lower() if len(w) > 1 else "list"), w
    if first == "group":    # 'group link', 'group admit', ...; 'group' alone or with contacts: a ring (asks itself)
        sub = w[1].lower() if len(w) > 1 and w[1].lower() in groupcli.SUBS else ""
        return ("group " + sub).strip(), w
    if first in ACTIONS:
        return first, w
    return "call", w


def _arguments(p):
    p.add_argument("words", nargs="*", help="a number, a sip: address or a contact's name; or an action")
    p.add_argument("--account", help="which account calls (default: the default account)")
    p.add_argument("--phone", action="store_true", help="a contact's phone number even if it has a SIP address")
    p.add_argument("--server", help="account add: the provider's SIP server")
    p.add_argument("--user", help="account add: the SIP user")
    p.add_argument("--port", type=int, help="account add: the server's port (default 5061, TLS)")
    p.add_argument("--display", help="account add: the name others see")
    p.add_argument("--stun", help="account add: a STUN server, if the provider gives one")
    p.add_argument("--plain", action="store_true", help="account add: plain UDP, NO encryption (asks first)")
    p.add_argument("--default", action="store_true", help="account add: make it the default account")
    p.add_argument("--mail", action="store_true", help="private: a link by mail even when there is a call card")
    p.add_argument("--ring", action="store_true", help="private: ring their OSYR (needs their call card)")
    p.add_argument("--email", help="private: which of the contact's addresses")
    p.add_argument("--video", action="store_true", help="private: the invitation mail says video call (the camera "
                   "still turns on only when the person turns it on)")
    p.add_argument("--device", action="store_true", help="card save / remove: another device of the same contact (for "
                   "mail ring tags; card rings still go to the main card)")
    p.add_argument("--ttl", type=int, help="link: seconds the link stays open for someone to join (60 to 86400)")
    p.add_argument("--confirm", metavar="TOKEN")  # the chat's yes to a call


# --- "contesta" / "cuelga" in conversation mode ---------------------------------------------------------
# While a call rings, these whole utterances answer or refuse it at once, without the model (seconds on a
# small laptop are too many for a ringing phone). Anything else goes to the chat as usual.
SPOKEN = {
    "answer": ("contesta", "contestar", "contestala", "coge", "cogelo", "cogela", "coger", "descuelga", "responde",
               "atiende", "si contesta", "answer", "answer it", "answer the call", "pick up", "pick it up", "accept",
               # (French, Catalan, German, Italian and Portuguese, 10 Dec 2026: the ringing notice tells each its word)
               "reponds", "repondre", "decroche", "despenja", "agafa", "abnehmen", "nimm ab", "annehmen", "rispondi",
               "rispondere", "accetta", "atende", "atender"),
    "hangup": ("cuelga", "colgar", "cuelgala", "rechaza", "rechazala", "no contestes", "no lo cojas", "hang up",
               "reject", "reject it", "decline", "don t answer", "do not answer",
               "raccroche", "refuse", "ne reponds pas", "penja", "rebutja", "no contestis", "auflegen", "leg auf",
               "ablehnen", "riaggancia", "rifiuta", "non rispondere", "desliga", "rejeita", "recusa", "nao atendas"),
}
POLITE = ("por favor", "please", "vale", "ok", "osyr", "oye", "hey", "s il te plait", "si us plau", "bitte",
          "per favore", "se faz favor")


def spoken_action(text):
    """'answer', 'hangup' or None for what was heard."""
    t = ct.fold(text)
    changed = True
    while changed:
        changed = False
        for w in POLITE:
            if t.startswith(w + " ") or t.endswith(" " + w):
                t = (t[len(w) + 1:] if t.startswith(w + " ") else t[:-len(w) - 1]).strip()
                changed = True
    for action, phrases in SPOKEN.items():
        if t in phrases:
            return action
    return None


def pause_talk():
    """A call is about to take the microphone: the chat in conversation mode lets it go now, not at its next
    look (osyr/talk.py, CALL_SIGNAL; it comes back by itself when the call ends)."""
    try:
        from .. import ask, talk, voice
        pid = voice.alive(talk.state_file(), "osyr-chat")
        if pid and ask.handles(pid, talk.CALL_SIGNAL):   # (a real-time signal: its default would end a chat that
            os.kill(pid, talk.CALL_SIGNAL)               # does not catch it yet)
    except Exception:  # noqa: BLE001 (the call goes on: the mode would pause at its next look anyway)
        pass


def other_audio_playing(dump=None):
    """Is something other than the call's ring tone playing (a video, music, the assistant's own voice)? Then a
    "contesta" heard may be that sound, and a ringing call is not answered by voice. dump: pw-dump's JSON
    (tests); None reads it. When it cannot be read, the answer is yes (not by voice)."""
    if dump is None:
        try:
            out = subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=5,
                                 stdin=subprocess.DEVNULL).stdout
            import json
            dump = json.loads(out)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return True
    if not isinstance(dump, list):
        return True
    for o in dump:
        info = (o or {}).get("info") or {}
        props = info.get("props") or {}
        if props.get("media.class") != "Stream/Output/Audio" or info.get("state") != "running":
            continue
        who = " ".join(str(props.get(k) or "") for k in ("application.process.binary", "application.name",
                                                          "node.name")).lower()
        if "baresip" in who:
            continue  # (the ring tone itself)
        return True
    return False
