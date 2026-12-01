#!/usr/bin/env python3
"""A model that is a script: an llama-server look-alike that answers osyr-chat with the
tool calls and words it is given, in order. For proving the benchmark's machinery (the
real image mode, bench/realvm.py) end to end without a model.

    scripted_model.py PORT SCRIPT.json [LOG.jsonl]

SCRIPT is a list with one list of steps per user turn; a step is {"shell": "command"},
{"call": NAME, "args": {...}} or {"say": "text"}. Within a turn, the reply to each request
is the next step (counted by the assistant messages since the user's last one); after the
last step it says "Done.". Every request is appended to LOG (default: SCRIPT.log.jsonl).
Standard library only.
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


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


def serve(port, script_path, log_path=None):
    with open(script_path) as f:
        script = json.load(f)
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
            step = step_for(script, req.get("messages", []))
            with open(log_path or script_path + ".log.jsonl", "a") as f:
                f.write(json.dumps({"n": count[0], "step": step, "messages": req.get("messages", [])[1:]}) + "\n")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for c in chunks(step, count[0]):
                self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()


if __name__ == "__main__":
    serve(int(sys.argv[1]), sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
