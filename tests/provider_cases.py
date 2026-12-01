#!/usr/bin/env python3
"""External providers (osyr ai): the headers each one gets and what /v1/models tells.

A local server stands in for the provider; the case of Anthropic (1 Dec 2026: pairing
Claude failed with HTTP 400) is checked by its headers, since its host name cannot be
pointed at the stand-in. And 'osyr ai usage': the tokens summed from a sample chat log.
"""
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import types
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import ai  # noqa: E402
from osyr import usage  # noqa: E402

bad = []
SEEN = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(f"{name}: {detail}")


class Models(http.server.BaseHTTPRequestHandler):
    """/v1/models as Anthropic answers it: its own fields, max_input_tokens for the context."""
    def do_GET(self):
        SEEN.append(dict(self.headers))
        if self.path.rstrip("/") != "/v1/models":
            self.send_response(404)
            self.end_headers()
            return
        body = {"data": [{"type": "model", "id": "claude-opus-5-5", "display_name": "Claude Opus 5.5",
                          "max_input_tokens": 1000000, "max_tokens": 128000},
                         {"type": "model", "id": "claude-haiku-5-5", "display_name": "Claude Haiku 5.5",
                          "max_input_tokens": 1000000, "max_tokens": 128000}],
                "has_more": False, "first_id": "claude-opus-5-5", "last_id": "claude-haiku-5-5"}
        out = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


def usage_cases():
    """osyr ai usage: the sums of a sample chat log (and its rotated copy) per provider and
    model, in each window, with the local model apart and a broken line ignored."""
    tmp = tempfile.mkdtemp(prefix="osyr-usage-")
    log = os.path.join(tmp, "chat.log")
    now = datetime.now()

    def ev(days_ago, event="reply", provider="claude", model="claude-sonnet-5-5", prompt=1000, out=50, **kw):
        t = (now - timedelta(days=days_ago)).replace(hour=0, minute=1, second=0)
        local = provider == "local"
        return json.dumps({"t": t.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, "provider": provider,
                           "model": "local" if local else model, "local": local, "host": "h",
                           "prompt_tokens": prompt, "tokens": out, **kw})

    with open(log + ".old", "w") as f:  # rotated at 512 KB: still read
        f.write(ev(40, prompt=9000, out=900, exact=True) + "\n")
        f.write(ev(20, provider="ollama", model="deepseek", prompt=2000, out=0) + "\n")  # old: approximate
    with open(log, "w") as f:
        f.write(ev(3, prompt=3000, out=30, exact=True) + "\n")
        f.write('{"t": "2026-12-01T10:00:00", "event": "reply", "prov\n')  # cut short: ignored
        f.write("not json at all\n")
        f.write(json.dumps({"event": "reply", "provider": "claude", "prompt_tokens": 5}) + "\n")  # no time
        f.write(ev(0, event="start") + "\n")  # not a model request
        f.write(ev(0, prompt=1000, out=40, exact=True) + "\n")
        f.write(ev(0, prompt=2000, out=60, exact=True) + "\n")
        f.write(ev(0, event="look", prompt=800, out=20, exact=True, ok=True) + "\n")
        f.write(ev(0, model="claude-opus-5-5", prompt=500, out=5, exact=True) + "\n")
        f.write(ev(0, provider="local", prompt=1500, out=10) + "\n")
        f.write(ev(0, prompt=None, out=None) + "\n")  # a request without counts: counted, adds nothing
    usage.LOG = log

    def run(**kw):
        return usage.usage(types.SimpleNamespace(days=kw.get("days"), provider=kw.get("provider"), json=True))

    def row(window, provider, model):
        return next((r for r in window["providers"] if (r["provider"], r["model"]) == (provider, model)), None)

    r = run()
    d = r.as_dict()
    check("usage-ok", d["ok"] and d["code"] == "OK" and [w["days"] for w in d["data"]["windows"]] == [1, 7, 30], d)
    today, week, month = d["data"]["windows"]
    sonnet = row(today, "claude", "claude-sonnet-5-5")
    check("usage-today", sonnet == {"provider": "claude", "model": "claude-sonnet-5-5", "requests": 4,
                                    "input_tokens": 3800, "output_tokens": 120, "approximate": 1}, sonnet)
    check("usage-other-model-apart", row(today, "claude", "claude-opus-5-5")["input_tokens"] == 500, today)
    check("usage-local-apart", today["local"] == {"requests": 1, "input_tokens": 1500, "output_tokens": 10}
          and not any(p["provider"] == "local" for p in today["providers"]), today)
    check("usage-week", row(week, "claude", "claude-sonnet-5-5")["input_tokens"] == 6800
          and row(week, "ollama", "deepseek") is None, week)
    check("usage-month", row(month, "ollama", "deepseek") == {"provider": "ollama", "model": "deepseek", "requests": 1,
                                                             "input_tokens": 2000, "output_tokens": 0, "approximate": 1}
          and row(month, "claude", "claude-sonnet-5-5")["requests"] == 5, month)
    check("usage-coverage", d["data"]["since"].startswith((now - timedelta(days=40)).strftime("%Y-%m-%d"))
          and month["complete"], d["data"]["since"])
    check("usage-text", "This counts only what this computer sent" in d["hint"] and "local model" in r.text
          and "approximate" in r.text and "3,800" in r.text, r.text)
    d = run(days=60).as_dict()
    check("usage-days", [w["days"] for w in d["data"]["windows"]] == [60]
          and row(d["data"]["windows"][0], "claude", "claude-sonnet-5-5")["input_tokens"] == 15800, d)
    d = run(days=90).as_dict()
    check("usage-incomplete-window", d["data"]["windows"][0]["complete"] is False, d)
    d = run(provider="ollama", days=30).as_dict()
    w = d["data"]["windows"][0]
    check("usage-provider", [p["provider"] for p in w["providers"]] == ["ollama"] and w["local"]["requests"] == 0, w)
    d = run(provider="local").as_dict()
    check("usage-provider-local", d["data"]["windows"][0]["providers"] == []
          and d["data"]["windows"][0]["local"]["requests"] == 1, d)
    check("usage-bad-days", run(days=0).as_dict()["code"] == "USAGE")
    usage.LOG = os.path.join(tmp, "none.log")
    r = run()
    check("usage-no-log", r.ok and r.data["since"] is None and "not used any model" in r.text, r.as_dict())
    shutil.rmtree(tmp)


def claude_cases():
    """Claude through Anthropic's Messages API (osyr/claude.py): which providers take it, the
    pieces of a request, errors and retries, a look at the screen against the stand-in in
    tests/mock_anthropic.py, and the cached tokens in 'osyr ai usage'."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import mock_anthropic
    from osyr import claude, look

    real = {"url": "https://api.anthropic.com/v1", "api_key": "k", "model": "claude-sonnet-5-5"}
    check("messages-api-for-anthropic", ai.messages_api(real) and ai.is_anthropic(real))
    check("messages-api-flag", ai.messages_api({"url": "http://127.0.0.1:1/v1", "api": "anthropic"})
          and ai.headers({"url": "http://127.0.0.1:1/v1", "api": "anthropic", "api_key": "k"}).get("x-api-key") == "k")
    back = dict(real, api="openai")
    check("openai-layer-on-request", not ai.messages_api(back) and ai.headers(back).get("x-api-key") == "k")
    check("others-not-messages-api", not ai.messages_api({"url": "https://api.openai.com/v1"})
          and not ai.messages_api({"url": "http://127.0.0.1:8083/v1", "local": True}))
    check("messages-version", claude.headers(real)["anthropic-version"] == claude.VERSION
          and claude.endpoint(real) == "https://api.anthropic.com/v1/messages")
    check("effort-default", claude.effort(real) == "low" and claude.effort(dict(real, effort="high")) == "high"
          and claude.effort(dict(real, effort="default")) is None)

    # History -> Messages: results together and first, the question after them, ids made valid
    hist = [{"role": "system", "content": "S"}, {"role": "user", "content": "q"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "a.1", "function": {"name": "osyr", "arguments": '{"command": "net status"}'}},
                {"id": "b", "function": {"name": "look", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "a.1", "content": "r1"}, {"role": "tool", "tool_call_id": "b", "content": ""},
            {"role": "user", "content": "go on"}]
    system, msgs = claude.convert(hist)
    check("convert", system == "S" and [m["role"] for m in msgs] == ["user", "assistant", "user"]
          and [x["type"] for x in msgs[2]["content"]] == ["tool_result", "tool_result", "text"]
          and msgs[1]["content"][0] == {"type": "tool_use", "id": "a_1", "name": "osyr", "input": {"command": "net status"}}
          and msgs[2]["content"][0]["tool_use_id"] == "a_1" and msgs[2]["content"][1]["content"] == "(no output)", msgs)
    b = claude.body(hist, real, tools=[{"type": "function", "function": {"name": "t", "description": "d",
                                                                         "parameters": {"type": "object"}}}])
    check("body", b["tools"] == [{"name": "t", "description": "d", "input_schema": {"type": "object"}}]
          and b["messages"][-1]["content"][-1] == {"type": "text", "text": "go on", "cache_control": {"type": "ephemeral"}}
          and "cache_control" not in json.dumps(hist), b)

    # A stream cut at max_tokens in the middle of a tool call: the call is not kept or run
    ev = [{"type": "message_start", "message": {"usage": {"input_tokens": 10, "cache_read_input_tokens": 90,
                                                          "cache_creation_input_tokens": 5, "output_tokens": 1}}},
          {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
          {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi"}},
          {"type": "content_block_stop", "index": 0},
          {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "t1", "name": "osyr",
                                                                        "input": {}}},
          {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"comm'}},
          {"type": "something_new", "x": 1},
          {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}, "usage": {"output_tokens": 40}},
          {"type": "message_stop"}]
    rep = claude.read_stream([("data: " + json.dumps(e)).encode() for e in ev])
    check("stream-cut-call", rep.text == "Hi" and rep.calls == [] and rep.cut == ["osyr"] and rep.stop_reason == "max_tokens"
          and claude.counts(rep.usage) == {"prompt_tokens": 105, "tokens": 40, "cache_read_input_tokens": 90,
                                           "cache_creation_input_tokens": 5}, vars(rep))
    try:
        claude.read_stream([("data: " + json.dumps(e)).encode() for e in ev[:3]])
        check("stream-incomplete", False, "no error")
    except claude.APIError as e:
        check("stream-incomplete", e.type == "incomplete_answer", str(e))

    # Errors: Anthropic's JSON, or whatever a proxy answered
    e = claude.parse_error(400, b'{"type": "error", "error": {"type": "invalid_request_error", "message": "prompt is '
                                b'too long: 1000001 tokens > 1000000 maximum"}, "request_id": "req_1"}')
    check("error-json", e.too_long and not e.thinking_mismatch and e.request_id == "req_1"
          and str(e) == "Claude API: prompt is too long: 1000001 tokens > 1000000 maximum "
                        "(HTTP 400, invalid_request_error) [request req_1]", str(e))
    check("error-html", claude.parse_error(502, b"<html>Bad gateway</html>").message == "<html>Bad gateway</html>")
    over = claude.APIError(529, "overloaded_error", "Overloaded")
    check("retry-after", claude.retry_wait(over, {"retry-after": "3"}, 0) == 3.0
          and claude.retry_wait(over, {"retry-after": "999"}, 0) == claude.MAX_WAIT
          and claude.retry_wait(over, {}, 1) == 2.0 and claude.retry_wait(over, {}, claude.RETRIES) is None
          and claude.retry_wait(over, {"x-should-retry": "false"}, 0) is None
          and claude.retry_wait(claude.APIError(400, "invalid_request_error", "x"), {}, 0) is None)

    stand = mock_anthropic.Stand()
    p = {"name": "claude", "url": stand.url, "api": "anthropic", "api_key": mock_anthropic.KEY,
         "model": "claude-sonnet-5-5", "local": False}
    # A model that does not take effort: asked again without it, and remembered
    stand.script[:] = [{"http": 400, "type": "invalid_request_error",
                        "message": "output_config.effort: this model does not support effort"}, {"text": "ok"}]
    q = dict(p)
    with claude.post(q, claude.body([{"role": "user", "content": "hi"}], q)) as r:
        rep = claude.read_stream(r)
    check("effort-unsupported", rep.text == "ok" and q.get("_no_effort") and "output_config" in stand.requests[-2]["body"]
          and "output_config" not in stand.requests[-1]["body"], [x["body"].keys() for x in stand.requests])

    # A look at the screen: the PNG as a base64 image block, its tokens; a refusal says so
    png = open(os.path.join(ROOT, "tests", "data", "osyr-session.png"), "rb").read()
    used = {}
    stand.script[:] = [{"text": "A terminal with the OSYR chat."}]
    answer = look.describe("What is there?", png, p, usage=used)
    sent = stand.requests[-1]["body"]
    img = sent["messages"][0]["content"][0]
    check("look-claude", answer == "A terminal with the OSYR chat." and "stream" not in sent
          and img["type"] == "image" and img["source"]["media_type"] == "image/png"
          and __import__("base64").b64decode(img["source"]["data"]) == png
          and sent["messages"][0]["content"][1] == {"type": "text", "text": "What is there?"}
          and used.get("prompt_tokens", 0) > 0 and used.get("completion_tokens", 0) > 0, (answer, used, stand.problems))
    saved = ai.CONFIG
    ai.CONFIG = os.path.join(tempfile.mkdtemp(prefix="osyr-claude-"), "ai.json")
    ai.save({"active": "claude", "providers": {"claude": {k: v for k, v in p.items() if k not in ("name", "local")}}})
    stand.script[:] = [{"refusal": "general_harms"}]
    r = look.look(types.SimpleNamespace(question="What is there?", file=os.path.join(ROOT, "tests", "data", "osyr-session.png")))
    check("look-claude-refusal", r.code == "LOOK_MODEL_FAILED" and "declined" in r.text and "general_harms" in r.text, r.text)
    stand.script[:] = [{"http": 401, "type": "authentication_error", "message": "invalid x-api-key"}]
    r = look.look(types.SimpleNamespace(question="What is there?", file=os.path.join(ROOT, "tests", "data", "osyr-session.png")))
    check("look-claude-error", r.code == "LOOK_MODEL_FAILED" and "invalid x-api-key (HTTP 401, authentication_error)" in r.text,
          r.text)
    ai.CONFIG = saved
    check("stand-saw-no-problems", not stand.problems, stand.problems)
    stand.close()

    # osyr ai usage: the cached input apart (already part of the input)
    tmp = tempfile.mkdtemp(prefix="osyr-usage-cache-")
    log = os.path.join(tmp, "chat.log")
    t = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    with open(log, "w") as f:
        for prompt, read, write in ((2747, 0, 2747), (2782, 2747, 35), (2947, 2782, 165)):
            f.write(json.dumps({"t": t, "event": "reply", "provider": "claude", "model": "claude-sonnet-5-5",
                                "local": False, "prompt_tokens": prompt, "tokens": 10, "exact": True,
                                "cache_read_input_tokens": read, "cache_creation_input_tokens": write}) + "\n")
        f.write(json.dumps({"t": t, "event": "reply", "provider": "ollama", "model": "m", "local": False,
                            "prompt_tokens": 100, "tokens": 1, "exact": True}) + "\n")
    saved, usage.LOG = usage.LOG, log
    r = usage.usage(types.SimpleNamespace(days=1, provider=None, json=True))
    usage.LOG = saved
    rows = {x["provider"]: x for x in r.data["windows"][0]["providers"]}
    check("usage-cache", rows["claude"]["input_tokens"] == 8476 and rows["claude"]["cache_read_tokens"] == 5529
          and rows["claude"]["cache_write_tokens"] == 2947 and "cache_read_tokens" not in rows["ollama"]
          and "(cache: 5,529 read, 2,947 written)" in r.text, (rows, r.text))
    shutil.rmtree(tmp)


def main():
    claude ={"url": "https://api.anthropic.com/v1", "api_key": "sk-ant-test", "key_header": "Authorization"}
    h = ai.headers(claude)
    check("anthropic-key", h.get("x-api-key") == "sk-ant-test", h)
    check("anthropic-version", h.get("anthropic-version") == ai.ANTHROPIC_VERSION, h)
    check("anthropic-no-bearer", "Authorization" not in h, h)
    check("anthropic-no-key", "x-api-key" not in ai.headers(dict(claude, api_key="")), ai.headers(dict(claude, api_key="")))
    other = {"url": "https://api.openai.com/v1", "api_key": "sk-test", "key_header": "Authorization"}
    h = ai.headers(other)
    check("others-bearer", h.get("Authorization") == "Bearer sk-test" and "x-api-key" not in h
          and "anthropic-version" not in h, h)
    custom = {"url": "https://example.com/v1", "api_key": "k", "key_header": "X-Key"}
    check("custom-header", ai.headers(custom).get("X-Key") == "k", ai.headers(custom))
    check("not-anthropic-lookalike", not ai.is_anthropic({"url": "https://api.anthropic.com.example.org/v1"}))

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Models)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    p = {"url": f"http://127.0.0.1:{server.server_address[1]}/v1", "model": "claude-opus-5-5"}
    check("models-listed", ai.model_ids(p) == ["claude-haiku-5-5", "claude-opus-5-5"], ai.model_ids(p))
    n, source = ai.detect_context(p)
    check("context-from-max-input-tokens", n == 1000000 and source == "server /models", (n, source))
    server.shutdown()
    server.server_close()

    usage_cases()
    claude_cases()

    for b in bad:
        print("FAIL", b)
    print(f"provider cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
