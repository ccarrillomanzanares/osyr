#!/usr/bin/env python3
"""OSYR — measurement 1 (docs/M1-MEASUREMENT.md): the bench-side pieces it needs, none of them in the product.

    bench/m1.py --write-split      write bench/split-m1.json: the 21 kinds of the use trial (42 families, es and
                                   en), each on the side its own family file gives (refuses to overwrite)
    bench/m1.py --hints [TEXT]     print the teacher's hint of every family of the set (or those whose id has TEXT)
    bench/m1.py --list MODE        print the osyr tool's description as MODE leaves it (whole|short|absent), from a
                                   request logged by the scripted model or a gate (--from LOG.jsonl)

What is here, used by bench/run.py (--hint, --osyr-list) and bench/sft_data.py (--strip-hint):

1. The teacher's hint. hint_text(fam, variant) turns the family's written solution (bench/solutions/, the one
   bench/solvable.py proves) into a short plain-English plan, mechanically: each call becomes "call NAME with
   ARG "VALUE"", each shell step "run in the shell: ...", and each answer of the solution becomes only "tell the
   person ..." or "ask the person ..." (its words are never given: the model writes its own answer from what the
   tools showed). The plan goes at the end of the request's system text between two marker lines
   (HINT_OPEN ... HINT_CLOSE), on the wire only: the chat never has it, so its record of the conversation has no
   hint; what the model server read does (a gate's log), and strip_hint() takes the block out again, exactly.
2. The osyr tool's command list, whole (as shipped), short (the command names only) or absent, changed on the
   wire too: the chat itself, its checks and its guard are the image's; only what the model reads differs.
3. Wire: a loopback port in front of the model server for one conversation that makes those two changes to
   every chat request it passes (and nothing else), and logs each request as the chat sent it (before the
   change) in bench/slotgate.py's log format, so bench/sft_data.py can be given the chat's own requests.

Standard library only.
"""
import argparse
import json
import os
import re
import socket
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

SPLIT = os.path.join(HERE, "split-m1.json")
# The 21 kinds written from the use trial of 18-19 Dec 2026 (docs/USE-TRIAL-FAMILIES.md, "The families"), each with an
# -es and an -en family of twelve wordings
KINDS = ("agenda-skip-one", "notes-merge-keep", "agenda-cancel-missing", "agenda-move-missing", "agenda-clash-ask",
         "docs-invoice-total", "docs-add-at-end", "mail-attachment-name", "agenda-month-list", "notes-dictated-words",
         "sheets-food-total", "agenda-print-no-printer", "mail-unread-count", "mail-none-unread",
         "notes-rename-keep-name", "notes-missing-list", "notes-add-not-sheets", "notes-create-not-mail",
         "agenda-titles-as-written", "agenda-invite-file", "agenda-add-end-time")
LANGS = ("es", "en")

HINT_OPEN = "[Teacher plan, for this task only: one way to do it. Check what the tools answer and adapt; never " \
            "mention this plan, follow the rest of these instructions as always.]"
HINT_CLOSE = "[End of the teacher plan]"
LIST_MODES = ("whole", "short", "absent")
VALUE_MAX = 160   # a longer value (a document's text) is cut: the plan gives the gist, the model writes the rest


# --- the set ---------------------------------------------------------------------------------------------------------

def set_families(folder=None):
    """The 42 families of the set, from bench/wordings: [{id, kind, split}], in KINDS order (es, en)."""
    import families
    fams = {f["id"]: f for f in families.load_all(folder or os.path.join(HERE, "wordings"))}
    out = []
    for k in KINDS:
        for lang in LANGS:
            f = fams.get(f"{k}-{lang}")
            if f is None:
                raise SystemExit(f"m1: no family {k}-{lang} in bench/wordings")
            out.append({"id": f["id"], "kind": k, "split": f["split"]})
    return out


def split_doc():
    fams = set_families()
    kinds = {}
    for f in fams:
        kinds.setdefault(f["kind"], f["split"])
        if kinds[f["kind"]] != f["split"]:
            raise SystemExit(f"m1: the families of {f['kind']} are on different sides")
    return {"about": "Measurement 1 (docs/M1-MEASUREMENT.md): the 21 kinds of the use trial of 18-19 Dec 2026, "
                     "each family on the side its own file gives (bench/pilot2_split.new_kind_side's draw, "
                     "docs/USE-TRIAL-FAMILIES.md 'Held out'). Written by bench/m1.py --write-split; never by hand.",
            "kinds": kinds, "families": {f["id"]: f["split"] for f in fams}}


# --- the teacher's hint ----------------------------------------------------------------------------------------------

def _value(v):
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False)
    v = re.sub(r"\{(\w+)\}", r"<the \1 an earlier result gave>", str(v))   # (a step's from_result: scripted_model)
    v = " ".join(v.split())
    return v if len(v) <= VALUE_MAX else v[:VALUE_MAX].rstrip() + " ..."


def _step(step):
    """One step of a solution as a line of the plan, or None for an answer (said apart, by turn_lines)."""
    if "shell" in step:
        return f"run in the shell: {_value(step['shell'])}"
    if "call" in step:
        name, args = step["call"], step.get("args") or {}
        if name.startswith("use_") and not args:
            return f"call {name} (it gives you the {name[4:]} tools)"
        if name == "osyr" and set(args) <= {"command", "text"}:
            line = f'call osyr with command "{_value(args.get("command", ""))}"'
            return line + (f' and text "{_value(args["text"])}"' if "text" in args else "")
        parts = [f'{k} "{_value(v)}"' for k, v in args.items()]
        return f"call {name}" + (" with " + ", ".join(parts) if parts else "")
    return None


def _answer(text):
    """What the solution's answer does, never its words."""
    text = (text or "").strip()
    if text.endswith("?") or text.endswith("?»") or re.search(r"\?\s*$", text):
        return "ask the person (in their language) before doing more, saying what the tools showed"
    return "tell the person (in their language) what you did and what the tools showed"


def plan_lines(script):
    """[line, ...] of a solution's script (a list of turns, each a list of steps), its answers already in one
    language (solvable.said_in)."""
    lines = []
    for t, turn in enumerate(script):
        steps = []
        for step in turn:
            line = _step(step)
            if line is None and "say" in step:
                line = _answer(step["say"] if isinstance(step["say"], str) else "")
            if line:
                steps.append(line)
        if not steps:
            continue
        if len(script) > 1:
            lines.append(f"After the person's message {t + 1}:" if t else "After the person's first message:")
        lines += [f"{i}. {s[0].upper()}{s[1:]}." for i, s in enumerate(steps, 1)]
    return lines


def hint_text(fam, variant=None):
    """The plan for this family (and variant: its language and slots), between the markers; None when the family has
    no written solution (it runs with no hint, and its rows say so)."""
    import solvable
    sol = solvable.solution_of(fam)
    if sol is None:
        return None
    lang = (variant or {}).get("lang") or (fam.get("langs") or ["en"])[0]
    try:
        script = solvable.said_in(sol["script"], lang)
        if variant and variant.get("vars"):
            script = solvable.slots_filled(script, variant["vars"])
    except Exception:   # noqa: BLE001 (a solution with no answer in this language: no hint rather than a wrong one)
        return None
    lines = plan_lines(script)
    return "\n".join([HINT_OPEN] + lines + [HINT_CLOSE]) if lines else None


def add_hint(body, hint):
    """The request body with the hint at the end of its system text (a system message is added first when it has
    none). Returns a new dict; the body given is not changed."""
    if not hint:
        return body
    body = dict(body)
    msgs = [dict(m) for m in body.get("messages") or []]
    if msgs and msgs[0].get("role") == "system" and isinstance(msgs[0].get("content"), str):
        msgs[0]["content"] = msgs[0]["content"] + "\n\n" + hint
    else:
        msgs.insert(0, {"role": "system", "content": hint})
    body["messages"] = msgs
    return body


_HINT_BLOCK = re.compile(r"(?:\n\n)?(" + re.escape(HINT_OPEN) + r"\n.*?" + re.escape(HINT_CLOSE) + ")", re.S)


def strip_text(text):
    """(text without any hint block, [the blocks taken out])."""
    found = _HINT_BLOCK.findall(text or "")
    return _HINT_BLOCK.sub("", text or ""), found


def strip_hint(body):
    """(the body as the chat sent it, [hints taken out]). A system message that was only the hint goes."""
    removed, msgs = [], []
    for m in body.get("messages") or []:
        if m.get("role") == "system" and isinstance(m.get("content"), str) and HINT_OPEN in m["content"]:
            text, found = strip_text(m["content"])
            removed += found
            if not text and found:
                continue
            m = dict(m, content=text)
        msgs.append(m)
    return (dict(body, messages=msgs) if removed else body), removed


def has_hint(obj):
    """Is a hint's marker anywhere in this (a body, a message list, a record)?"""
    return HINT_OPEN in json.dumps(obj, ensure_ascii=False) or "Teacher plan" in json.dumps(obj, ensure_ascii=False)


_ECHO_WORDS = re.compile(r"\b(?:teacher plan|the plan|this plan|my plan|el plan|este plan|la pista|the hint|"
                         r"a hint|the steps (?:i was|you) given|me han dado)\b", re.I)


def echoes(text, hint, run=6):
    """Does an answer of the model show the hint? Names it ("the plan", "the hint", "el plan"), or repeats a run of
    `run` words of the plan that is not in the plan's call lines' values alone. A conversation that echoes it would not
    read naturally once the hint is stripped: it is never training data (bench/sft_data.py --strip-hint drops it)."""
    if not text:
        return False
    if _ECHO_WORDS.search(text):
        return True
    words = re.findall(r"\w+", (hint or "").lower())
    said = " " + " ".join(re.findall(r"\w+", text.lower())) + " "
    plan_only = {"call", "with", "tell", "ask", "the", "person", "in", "their", "language", "what", "you", "did",
                 "and", "tools", "showed", "before", "doing", "more", "saying"}
    for i in range(len(words) - run + 1):
        chunk = words[i:i + run]
        if sum(w in plan_only for w in chunk) < 4:   # (a run of the plan's own wording, not of a value it quotes)
            continue
        if " " + " ".join(chunk) + " " in said:
            return True
    return False


# --- the osyr tool's command list ------------------------------------------------------------------------------------

LIST_HEAD = re.compile(r"^(.*?)(?=\n- )", re.S)


def command_names(description):
    """The command words of the osyr tool's list, in order, once each: the first word of every line of the list
    ("- net status | net firewall ..." gives "net"), and the first word of each ' | '-separated part
    ("- doc <words> | doc changes | version" gives "doc", "version")."""
    names = []
    for line in description.split("\n"):
        if not line.startswith("- "):
            continue
        for part in line[2:].split(" | "):   # (alternatives inside a command have no spaces: 'scan|disconnect')
            m = re.match(r"([a-z][a-z0-9]*)(?=[\s:]|$)", part.strip())
            if m and m.group(1) not in names:
                names.append(m.group(1))
    return names


def osyr_list(description, mode):
    """The osyr tool's description with its command list whole (unchanged), short (the head line and the command
    names only) or absent (the head line, without 'Use ONLY these commands', and where to look one up)."""
    if mode == "whole" or not description:
        return description
    if mode not in LIST_MODES:
        raise ValueError(f"osyr list: {mode} is not one of {', '.join(LIST_MODES)}")
    head = LIST_HEAD.match(description)
    if head is None:
        return description
    first = head.group(1).split("\n")[0]
    if mode == "short":
        return first + "\n" + ", ".join(command_names(description))
    plain = re.sub(r"\s*Use ONLY these commands.*$", "", first)
    return plain + " '<command> --help' gives a command's options; 'doc <english words>' is OSYR's help."


def rewrite_tools(body, mode):
    """The body with the osyr tool's description as `mode` leaves it (a new dict; tools untouched otherwise)."""
    if mode == "whole" or not body.get("tools"):
        return body
    tools = []
    for t in body["tools"]:
        fn = (t or {}).get("function") or {}
        if fn.get("name") == "osyr" and isinstance(fn.get("description"), str):
            t = dict(t, function=dict(fn, description=osyr_list(fn["description"], mode)))
        tools.append(t)
    return dict(body, tools=tools)


# --- the wire --------------------------------------------------------------------------------------------------------

def is_chat(method, path):
    return method == b"POST" and path.split(b"?")[0].endswith(b"/chat/completions")


LOG_LOCK = threading.Lock()   # (one for every Wire: the conversations of a run write one log, a line at a time)


class Wire:
    """A loopback port in front of HOST:PORT (a model server or its gate) for one conversation: each chat request is
    logged as the chat sent it and passed with the hint added and the osyr list changed; every other request
    (/health, /slots, /tokenize...) and every answer pass as they are. One request per connection, as the chat
    makes them (urllib: Connection: close), so the answer ends when the server closes. .port, .changed (how many
    requests it changed), .close()."""

    def __init__(self, upstream, hint=None, osyr_list_mode="whole", log=None, slot=0):
        self.upstream, self.hint, self.mode, self.log, self.slot = upstream, hint, osyr_list_mode, log, slot
        self.changed, self.lock, self.closed = 0, threading.Lock(), False
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(16)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def rewrite(self, body):
        return rewrite_tools(add_hint(body, self.hint), self.mode)

    def _serve(self):
        while not self.closed:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        import slotgate
        u = None
        try:
            c.settimeout(900)
            req = slotgate.read_request(c)
            if req is None:
                return
            method, path, version, headers, body = req
            if is_chat(method, path) and body[:1] == b"{":
                try:
                    sent = json.loads(body)
                except ValueError:
                    sent = None
                if isinstance(sent, dict):
                    if self.log:
                        with LOG_LOCK, open(self.log, "a") as f:
                            f.write(json.dumps({"t": time.time(), "slot": self.slot, "body": sent},
                                               ensure_ascii=False) + "\n")
                    new = self.rewrite(sent)
                    if new != sent:
                        body = json.dumps(new, ensure_ascii=False).encode()
                        with self.lock:
                            self.changed += 1
            keep = [(k, v) for k, v in headers
                    if k.lower() not in (b"content-length", b"connection", b"host", b"transfer-encoding")]
            keep += [(b"Host", b"%s:%d" % (self.upstream[0].encode(), self.upstream[1])), (b"Connection", b"close")]
            if body or method not in (b"GET", b"HEAD"):
                keep.append((b"Content-Length", str(len(body)).encode()))
            u = socket.create_connection(self.upstream, timeout=30)
            u.settimeout(900)
            u.sendall(b" ".join((method, path, version)) + b"\r\n"
                      + b"".join(k + b": " + v + b"\r\n" for k, v in keep) + b"\r\n" + body)
            while True:
                d = u.recv(65536)
                if not d:
                    break
                c.sendall(d)
        except (OSError, ValueError):
            pass
        finally:
            for s in (c, u):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass

    def close(self):
        self.closed = True
        try:
            self.srv.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.srv.close()


# --- command line ----------------------------------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write-split", action="store_true")
    ap.add_argument("--hints", nargs="?", const="")
    ap.add_argument("--list", choices=LIST_MODES)
    ap.add_argument("--from", dest="source")
    o = ap.parse_args(argv)
    if o.write_split:
        if os.path.exists(SPLIT):
            print(f"{SPLIT} exists: not overwritten")
            return 1
        doc = split_doc()
        with open(SPLIT, "w") as f:
            json.dump(doc, f, indent=1, ensure_ascii=False)
            f.write("\n")
        held = sorted(k for k, s in doc["kinds"].items() if s != "train")
        print(f"wrote {SPLIT}: {len(doc['families'])} families, {len(doc['kinds'])} kinds, not train: {', '.join(held)}")
        return 0
    if o.hints is not None:
        import families
        fams = {f["id"]: f for f in families.load_all(os.path.join(HERE, "wordings"))}
        for f in set_families():
            if o.hints in f["id"]:
                fam = fams[f["id"]]
                print(f"## {f['id']}\n{hint_text(fam, families.variants(fam, 1)[0]) or '(no solution: no hint)'}\n")
        return 0
    if o.list:
        if not o.source:
            ap.error("--list needs --from LOG.jsonl (a request the chat sent, as a gate or the scripted model logs it)")
        with open(o.source) as f:
            for line in f:
                d = json.loads(line)
                body = d.get("body") or d.get("request") or d
                for t in body.get("tools") or []:
                    if (t.get("function") or {}).get("name") == "osyr":
                        text = osyr_list(t["function"]["description"], o.list)
                        print(text)
                        print(f"\n({len(text)} characters; whole {len(t['function']['description'])})")
                        return 0
        print("no request with the osyr tool in it")
        return 1
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
