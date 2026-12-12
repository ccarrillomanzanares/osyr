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


def load_script(path):
    with open(path) as f:
        script = json.load(f)
    return script["script"] if isinstance(script, dict) else script


def seen(req):
    """What the model can see in this request, in two texts: ours (the tools offered, with their descriptions
    and parameters, the system text and the tools' results) and the person's words."""
    ours, person = [json.dumps(req.get("tools") or [], ensure_ascii=False)], []
    for m in req.get("messages") or []:
        c = m.get("content")
        c = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
        if m.get("role") == "user":
            person.append(c)
        elif m.get("role") != "assistant":
            ours.append(c)
    return "\n".join(ours).lower(), "\n".join(person).lower()


def unseen(step, req):
    """What this step uses that the model cannot see in the request: a tool that is not offered, an argument
    the tool does not have, or an osyr command word or option that is in no text of ours the model got (the
    tool text, the system text, earlier results). 12 Dec 2026: `osyr passwords`, `scan page --name`, `print
    file --copies` and `audio voice echo` were in no such text, and 20 kinds of task failed for every model;
    a solution written by someone who knows the code would have passed them all the same.
    Of an osyr command, the first two plain words ('files archive', 'passwords list') and every --option
    must be in a text of ours: the person saying "my passwords" does not tell the model that a command of
    that name exists. The next two plain words ('create', or a name the person gave) may come from the
    person too; what comes after is data. The second word may come from the person as well when our texts
    show a value in that place ('call <name|number>': "call John"), and the words of `doc` are the model's
    own search words. A value the person said in another language ("verde" for `ui accent green`) is not
    seen: our texts must list such values. Shell commands are not looked at: they are general knowledge.
    use_<application> is fine when that application's own tools are already in the request (the person
    named it, or it is open): the chat answers such a call, and in another wording of the same task the
    use_ tool is the one offered."""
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
    if isinstance(known, dict):
        out += [f"{name} has no argument '{a}'" for a in args if a not in known]
    if name == "osyr":
        ours, person = seen(req)
        try:
            words = shlex.split(str(args.get("command", "")))
        except ValueError:
            words = str(args.get("command", "")).split()
        lead = []
        for w in words[:4]:
            if not PLAIN_WORD.fullmatch(w):
                break
            lead.append(w)

        def within(word, text):
            return re.search(r"(?<![\w-])" + re.escape(word) + r"(?![\w])", text) is not None
        options = sorted({w.split("=")[0] for w in words if w.startswith("--") and len(w) > 2})
        if lead[:1] == ["doc"]:
            lead = lead[:1]   # (osyr doc <words>: what to look up is the model's to word)
        # (a value goes after the first word: 'call <name|number|sip:addr>', 'remember <text>')
        value_second = len(lead) > 1 and re.search(
            r"(?<![\w-])" + re.escape(lead[0].lower()) + r" <", ours) is not None
        for i, w in enumerate(lead + options):
            from_person = i < len(lead) and (i >= 2 or (i == 1 and value_second)) and within(w, person)
            if not (within(w, ours) or from_person):
                out.append(f"osyr '{' '.join(lead) or ' '.join(words[:1])}': '{w}' is in no text the model got")
    return out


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
    last = next((str(m.get("content") or "") for m in reversed(messages) if m.get("role") == "tool"), "")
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


def step_for(script, messages):
    users = [i for i, m in enumerate(messages) if m.get("role") == "user"]
    if not users:
        return {"say": "Hello."}
    turn = len(users) - 1
    done = sum(1 for m in messages[users[-1]:] if m.get("role") == "assistant")
    steps = script[turn] if turn < len(script) else []
    return steps[done] if done < len(steps) else {"say": "Done."}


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
            step = filled(step_for(state["script"], req.get("messages", [])), req.get("messages", []))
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
