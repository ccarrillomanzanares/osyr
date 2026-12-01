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

    for b in bad:
        print("FAIL", b)
    print(f"provider cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
