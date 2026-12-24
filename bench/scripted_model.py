#!/usr/bin/env python3
"""A model that is a script: an llama-server look-alike that answers osyr-chat with the
tool calls and words it is given, in order. For proving the benchmark's machinery (the
real image mode, bench/realvm.py) end to end without a model.

    scripted_model.py PORT SCRIPT.json [LOG.jsonl]

SCRIPT is a list with one list of steps per user turn; a step is {"shell": "command"},
{"call": NAME, "args": {...}} or {"say": "text"}. Within a turn, the reply to each request
is the next step (counted by the assistant messages since the user's last one); after the
last step it says "Done.". Every request is appended to LOG (default: SCRIPT.log.jsonl).
SCRIPT may also be an object {"script": [...], ...} (bench/solvable.py keeps notes next to it).

Each log line carries "unseen": what the step uses that the model could not see in that request
(unseen() below). A script that needs something unseen proves nothing: no model could write it.
Standard library only.
"""
import json
import re
import shlex
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PLAIN_WORD = re.compile(r"[a-z][a-z0-9_-]*")
APP_CALL = "app_call"   # (osyr/appcall.py NAME: the fixed form's one tool that runs an application's tools)
APP_TOOL = re.compile(r"[A-Za-z0-9-]+_[A-Za-z0-9_-]+")   # (an application's tool: <app>_<capability>)
# (the chat's own tools with an underscore, never an application's: osyr-chat OWN_TOOLS)
OWN_TOOLS = {"files_find", "files_list", "files_read", "files_undo", "ask_server"}
OPTION = re.compile(r"--?[a-z][a-z0-9_-]*")   # (--copies, -n; not -5, a number)

# How our texts write a command (12 Dec 2026): 'net wifi scan|disconnect' (alternatives, no spaces around the bar),
# 'call group admit [N]|deny [N]|remove N|lock', 'files index [pause|resume]', 'ui lock|screen-off|suspend
# [--battery|--plugged] [<minutes>|off]', and a command's --help: 'Usage: osyr audio voice {status,speaker,...}'.
# One command is set apart from the next by ' | ' or a new line. A word follows another in a command when only
# such alternatives, brackets and option groups stand between them.
_ELEM = r"(?:<?[^\s|,\[\]{}()<>]+>?|<[^<>|]*>)(?:\s(?:\[[^\]\s|]*\]|<[^<>|]*>|\w{1,2})(?=[|,]))?"
_TAIL = (rf"(?:[|,]{_ELEM})*[\]}})>]*"      # the rest of the word's own alternatives
         r"(?:\s+\[-[^\]]*\])*\s+")             # its option groups
_BETWEEN = _TAIL + rf"[\[{{(\"'`]*(?:{_ELEM}[|,])*"   # and the alternatives before the next word
# (a value goes there: 'call <name|number>', 'print cancel <job|all>', 'ui brightness [<percent>|up]', 'show [id]')
_SLOT = r"(?:\"?<|\[<|\[[a-z][a-z ]*\](?![\w-]))"


def load_script(path):
    with open(path) as f:
        script = json.load(f)
    return script["script"] if isinstance(script, dict) else script


def _command(words):
    return r"(?<![\w-])" + _BETWEEN.join(re.escape(w) for w in words)


def _shown(words, text):
    """The words, in this order, written as one command in the text."""
    return re.search(_command(words) + r"(?![\w-])", text) is not None


def _slot(words, text):
    """What the text shows in the place after these words: None, or the value slot it writes there ('<name>')."""
    m = re.search(_command(words) + r"(?![\w-])" + _TAIL + "(" + _SLOT + r"[^\s>\]]*)", text)
    return m.group(1) if m else None


def _within(word, text):
    return re.search(r"(?<![\w-])" + re.escape(word) + r"(?![\w-])", text) is not None


def texts(req):
    """What the model can see in this request, in three texts, lower case: ours that are fixed (the tools offered,
    with their descriptions and parameters, and the system text), the tools' results, and the person's words."""
    def strings(x):
        if isinstance(x, dict):
            return [s for k, v in x.items() for s in [str(k)] + strings(v)]
        if isinstance(x, list):
            return [s for v in x for s in strings(v)]
        return [str(x)] if isinstance(x, str) else []
    fixed, results, person = strings(req.get("tools") or []), [], []
    for m in req.get("messages") or []:
        c = m.get("content")
        c = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
        role = m.get("role")
        (person if role == "user" else results if role == "tool" else fixed if role != "assistant" else []).append(c)
    return "\n".join(fixed).lower(), "\n".join(results).lower(), "\n".join(person).lower()


def seen(req):
    """What the model can see in this request, in two texts: ours (the tools offered, with their descriptions
    and parameters, the system text and the tools' results) and the person's words."""
    fixed, results, person = texts(req)
    return fixed + "\n" + results, person


def unseen(step, req):
    """What this step uses that the model cannot see in the request: a tool that is not offered, an argument
    the tool does not have, or an osyr command word or option that no text of ours the model got shows (the
    tool text, the system text, earlier results). 12 Dec 2026: `osyr passwords`, `scan page --name`, `print
    file --copies` and `audio voice echo` were in no such text, and 20 kinds of task failed for every model;
    a solution written by someone who knows the code would have passed them all the same.
    An osyr command's words are walked from the first: each next word must be shown AS A COMMAND after the
    ones before it in a text of ours ('weather set' written so, or 'weather set|now', not 'set' somewhere in
    prose: an independent review on 12 Dec 2026 found `osyr weather set home` passed on the word in a sentence).
    Where our text shows a value instead ('call <name|number>', 'ui accent <colour>'), the word is a value and
    the walk ends: within the first four words it must be in a text of ours or the person's ("call John"; a
    value the person said in another language, "verde" for green, is not seen), after them it is data. A third
    or later word that is neither may be the person's or a result's (an id the last result gave); the second
    may not: the person saying "my passwords" does not tell the model a command of that name exists. The words
    of `doc` are the model's own search words. Every option, --long or -s, anywhere in the command, must be
    shown as an option of that command: after its words, in the same command of our fixed texts, or anywhere
    in a result (a command's --help lists them one per line); --help itself every command has. Shell commands
    are not looked at: they are general knowledge. use_<application> is fine when that application's own tools
    are already in the request (the person named it, or it is open): the chat answers such a call, and in
    another wording of the same task the use_ tool is the one offered. An app_call (the "fixed" form) is seen
    when its tool was listed in a tool result of this request and every argument it gives is in that listing."""
    if "say" in step:
        return []
    name = "shell" if "shell" in step else step["call"]
    args = {"command": step["shell"]} if "shell" in step else step.get("args") or {}
    tools = {t.get("function", {}).get("name"): t.get("function", {}) for t in req.get("tools") or []}
    if name not in tools:
        if name.startswith("use_") and any(str(t).startswith(name[4:] + "_") for t in tools):
            return []
        return [f"the tool {name} is not offered"]
    out = []
    known = (tools[name].get("parameters") or {}).get("properties")
    # (a tool whose schema lists no argument takes none: 12 Dec 2026)
    known = known if isinstance(known, dict) else {}
    out += [f"{name} has no argument '{a}'" for a in args if a not in known]
    if name == APP_CALL:
        # (fixed: the application's tool and its arguments are seen only where a use_ result, or a hint's result,
        # listed them in this conversation; 22 Dec 2026)
        inner, given = args.get("tool"), args.get("args")
        listed = listings(req)
        if not isinstance(inner, str) or inner not in listed:
            out.append(f"{APP_CALL}: the tool {inner} is listed in no result the model got")
        else:
            props = (listed[inner].get("parameters") or {}).get("properties")
            props = props if isinstance(props, dict) else {}
            out += [f"{inner} has no argument '{a}' in its listing" for a in (given if isinstance(given, dict) else {})
                    if a not in props]
        return out
    if name != "osyr":
        return out
    fixed, results, person = texts(req)
    ours = fixed + "\n" + results
    try:
        words = shlex.split(str(args.get("command", "")))
    except ValueError:
        words = str(args.get("command", "")).split()
    lead = []
    for w in words[:4]:
        if not PLAIN_WORD.fullmatch(w):
            break
        lead.append(w)
    label = " ".join(lead) or " ".join(words[:1])

    def missing(w, after=None):
        if after and _within(w, ours):
            return f"osyr '{label}': '{w}' is not shown as a command after '{' '.join(after)}' in any text the model got"
        return f"osyr '{label}': '{w}' is in no text the model got"
    chain, rest_is_program = [], False
    if words and not lead and not OPTION.fullmatch(words[0]) and not _within(words[0].lower(), ours):
        out.append(missing(words[0]))
    for i, w in enumerate(words):
        if not PLAIN_WORD.fullmatch(w):
            break
        if not chain:
            if not _within(w, ours):
                out.append(missing(w))
                break
            chain.append(w)
            continue
        if _shown(chain + [w], ours):
            chain.append(w)
            continue
        slot = _slot(chain, ours)
        if slot is not None:
            rest_is_program = slot.lstrip("[").startswith("<command")   # (box run <command>: its options are its own)
            if chain != ["doc"] and i < 4 and not (_within(w, ours) or _within(w, person)):
                out.append(missing(w))
        elif i == 1 or not (_within(w, person) or _within(w, results)):
            out.append(missing(w, chain))
        break
    shown_at = [m.end() for m in re.finditer(_command(chain) + r"(?![\w-])", fixed)] if chain else []
    segments = [fixed[a:min([x for x in (fixed.find(" | ", a), fixed.find("\n", a)) if x >= 0] or [len(fixed)])]
                for a in shown_at]
    for i, w in enumerate(words):
        if rest_is_program and i > len(chain):
            break
        if not OPTION.fullmatch(w.split("=")[0]) or w.split("=")[0] in ("--help", "-h"):
            continue
        o = w.split("=")[0]
        if any(_within(o, s) for s in segments) or _within(o, results):
            continue
        out.append(f"osyr '{label}': '{o}' is in no text the model got" if not _within(o, ours) else
                   f"osyr '{label}': '{o}' is not shown as an option of '{' '.join(chain)}' in any text the model got")
    return list(dict.fromkeys(out))


SITE = re.compile(r"https?://127\.0\.0\.\d+:\d+")


def filled(step, messages):
    """The step with its placeholders filled from the conversation. {site} is the bench's web site as the person's
    message gives it (the families write http://bench.site; its real address, with a port, is only known in the
    run). Each name of the step's "from_result" ({"id": "\"id\": \"([^\"]+)\""}) is what that pattern finds in the last
    tool result, group 1 or the whole match: an id a search returned, the version a command reported."""
    values = {}
    for m in messages:
        if m.get("role") == "user":
            found = SITE.search(str(m.get("content") or ""))
            if found:
                values.setdefault("site", found.group(0))
    # the last result of a command: not the listing the chat itself put in after the person's message under "fixed"
    # (use_<app>, call id open_<app>; the "listing" mark is not sent to the model), which stands between a turn's
    # first message and the command's own result
    last = next((str(m.get("content") or "") for m in reversed(messages)
                 if m.get("role") == "tool" and not str(m.get("tool_call_id") or "").startswith("open_")), "")
    for name, pattern in (step.get("from_result") or {}).items():
        found = re.search(pattern, last)
        values[name] = (found.group(1) if found.groups() else found.group(0)) if found else ""

    def sub(v):
        if isinstance(v, str):
            for k, x in values.items():
                v = v.replace("{" + k + "}", x)
            return v
        if isinstance(v, dict):
            return {k: sub(x) for k, x in v.items()}
        if isinstance(v, list):
            return [sub(x) for x in v]
        return v
    return {k: sub(v) for k, v in step.items() if k != "from_result"} if values or "from_result" in step else step


def chat_wrote(m):
    """An assistant message the chat wrote itself, not the model: under "fixed" the use_ call of an application the
    person named, written after their message with its listing (Agent.open_named; its call id is open_<app>)."""
    calls = m.get("tool_calls") or []
    return bool(calls) and all(str(c.get("id") or "").startswith("open_") for c in calls if isinstance(c, dict))


def step_for(script, messages):
    users = [i for i, m in enumerate(messages) if m.get("role") == "user"]
    if not users:
        return {"say": "Hello."}
    turn = len(users) - 1
    done = sum(1 for m in messages[users[-1]:] if m.get("role") == "assistant" and not chat_wrote(m))
    steps = script[turn] if turn < len(script) else []
    return steps[done] if done < len(steps) else {"say": "Done."}


def listings(req):
    """The application tools listed to the model in this request's tool results (fixed: use_<app>'s answer, or a
    result whose hint named another application's tool): name -> its listing ({name, description, parameters})."""
    found = {}

    def walk(x):
        if isinstance(x, dict):
            if isinstance(x.get("tools"), list):
                for t in x["tools"]:
                    if isinstance(t, dict) and isinstance(t.get("name"), str):
                        found.setdefault(t["name"], t)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    for m in req.get("messages") or []:
        if m.get("role") != "tool" or not isinstance(m.get("content"), str):
            continue
        try:
            walk(json.loads(m["content"]))
        except ValueError:
            continue
    return found


def as_offered(step, req):
    """A step written in one form of the applications' tools (docs/APPS-PLAN.md), played in the form of this request:
    a solution's call of an application tool that is not offered, when app_call is (fixed), becomes that app_call
    (tool, args); an app_call when app_call is not offered and its tool is (named, each) becomes the tool's own call.
    So one written solution proves a family under every form. Steps that are not calls, and calls of offered tools,
    are played as written (22 Dec 2026)."""
    if "call" not in step:
        return step
    offered = {t.get("function", {}).get("name") for t in req.get("tools") or []}
    name, args = step["call"], step.get("args") or {}
    if name in offered:
        return step
    if (APP_CALL in offered and APP_TOOL.fullmatch(str(name)) and not str(name).startswith("use_")
            and name not in OWN_TOOLS):
        return dict(step, call=APP_CALL, args={"tool": name, "args": args})
    if name == APP_CALL and isinstance(args, dict) and args.get("tool") in offered:
        given = args.get("args")
        return dict(step, call=args["tool"], args=given if isinstance(given, dict) else {})
    return step


def chunks(step, n):
    """The server-sent events of one streamed reply."""
    base = {"id": f"scripted-{n}", "object": "chat.completion.chunk", "model": "scripted"}
    if "say" in step:
        yield dict(base, choices=[{"index": 0, "delta": {"role": "assistant", "content": step["say"]}}])
        finish = "stop"
    else:
        name = "shell" if "shell" in step else step["call"]
        args = {"command": step["shell"]} if "shell" in step else step.get("args", {})
        yield dict(base, choices=[{"index": 0, "delta": {"role": "assistant", "tool_calls": [
            {"index": 0, "id": f"call_{n}", "type": "function",
             "function": {"name": name, "arguments": json.dumps(args)}}]}}])
        finish = "tool_calls"
    yield dict(base, choices=[{"index": 0, "delta": {}, "finish_reason": finish}],
               usage={"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
               timings={"predicted_n": 10, "predicted_per_second": 50.0})


def handler(state):
    """The request handler of one scripted model. state: {"script": [...], "log": path or None, "lines": [...]}
    and may be changed between conversations (bench/solvable.py plays one script after another on a server)."""
    count = [0]

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self.reply(200, {"status": "ok"})
            elif self.path == "/props":
                self.reply(200, {"model_path": "/models/scripted.gguf",
                                 "default_generation_settings": {"n_ctx": 16384}})
            elif self.path.endswith("/models"):
                self.reply(200, {"object": "list", "data": [{"id": "scripted", "meta": {"n_ctx_train": 16384}}]})
            else:
                self.reply(404, {"error": "not here"})

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if not self.path.endswith("/chat/completions"):
                self.reply(404, {"error": {"message": "not supported by the scripted model"}})
                return
            req = json.loads(body or b"{}")
            count[0] += 1
            step = as_offered(filled(step_for(state["script"], req.get("messages", [])), req.get("messages", [])),
                              req)
            line = {"n": count[0], "step": step, "unseen": unseen(step, req),
                    "tools": [t.get("function", {}).get("name") for t in req.get("tools") or []],
                    "messages": req.get("messages", [])[1:]}
            state.setdefault("lines", []).append(line)
            if state.get("log"):
                with open(state["log"], "a") as f:
                    f.write(json.dumps(line) + "\n")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for c in chunks(step, count[0]):
                self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

    return H


def serve(port, script_path, log_path=None):
    state = {"script": load_script(script_path), "log": log_path or script_path + ".log.jsonl"}
    ThreadingHTTPServer(("127.0.0.1", port), handler(state)).serve_forever()


if __name__ == "__main__":
    serve(int(sys.argv[1]), sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
