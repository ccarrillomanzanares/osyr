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
import subprocess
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
        return usage.usage(types.SimpleNamespace(days=kw.get("days"), provider=kw.get("provider"),
                                                 month=kw.get("month"), json=True))

    def row(window, provider, model):
        return next((r for r in window["providers"] if (r["provider"], r["model"]) == (provider, model)), None)

    r = run()
    d = r.as_dict()
    check("usage-ok", d["ok"] and d["code"] == "OK" and [w["label"] for w in d["data"]["windows"]]
          == ["Today", "Last 7 days", "Last 30 days", "This month", "Last month"], d)
    today, week, month, this_month, last_month = d["data"]["windows"]
    check("usage-no-summary-yet", d["data"]["summary_since"] is None and d["data"]["note"] is None, d["data"])
    first = now.date().replace(day=1)
    check("usage-this-month", this_month["from"] == first.isoformat() and this_month["to"] == now.date().isoformat()
          and this_month["month"] == f"{now:%Y-%m}", this_month)
    check("usage-last-month", last_month["to"] == (first - timedelta(days=1)).isoformat()
          and last_month["from"] == (first - timedelta(days=1)).replace(day=1).isoformat(), last_month)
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
    # --month: a whole month (the sample's inputs by the day they fall on)
    sample = [(40, 9000), (20, 2000), (3, 3000)] + [(0, n) for n in (1000, 2000, 800, 500)]
    old = (now - timedelta(days=40)).date()
    d = run(month=f"{old:%Y-%m}").as_dict()
    w = d["data"]["windows"][0]
    want = sum(n for ago, n in sample if f"{(now - timedelta(days=ago)):%Y-%m}" == f"{old:%Y-%m}")
    check("usage-month-arg", len(d["data"]["windows"]) == 1 and w["from"] == old.replace(day=1).isoformat()
          and sum(p["input_tokens"] for p in w["providers"]) == want, (want, w))
    check("usage-bad-month", run(month="2026-13").as_dict()["code"] == "USAGE"
          and run(month="2026-11", days=3).as_dict()["code"] == "USAGE"
          and run(month=f"{now.year + 1}-01").as_dict()["code"] == "USAGE")
    usage.LOG = os.path.join(tmp, "none.log")
    r = run()
    check("usage-no-log", r.ok and r.data["since"] is None and "not used any model" in r.text, r.as_dict())
    shutil.rmtree(tmp)
    summary_cases(run, row)


def summary_cases(run, row):
    """The daily summary next to the log (usage.json): written as osyr-chat logs, combined
    with the log without counting anything twice, kept when the log loses its lines, safe
    with several chats at once, capped, and a damaged one ignored with a note."""
    tmp = tempfile.mkdtemp(prefix="osyr-summary-")
    log = os.path.join(tmp, "chat.log")
    path = os.path.join(tmp, "usage.json")
    usage.LOG = log
    now = datetime.now()

    def ev(days_ago, minute, provider="claude", prompt=100, out=10, **kw):
        t = (now - timedelta(days=days_ago)).replace(hour=0, minute=minute, second=0)
        local = provider == "local"
        return {"t": t.strftime("%Y-%m-%dT%H:%M:%S"), "event": kw.pop("event", "reply"), "provider": provider,
                "model": "local" if local else "claude-sonnet-5-5", "local": local,
                "prompt_tokens": prompt, "tokens": out, **kw}

    def logged(e, summary=True):
        """What osyr-chat's dbg() does: the line in the log, then the summary."""
        with open(log, "a") as f:
            f.write(json.dumps(e) + "\n")
        if summary:
            usage.record(e, usage.summary_path(log))

    def today_input(d):
        r = row(d["data"]["windows"][0], "claude", "claude-sonnet-5-5")
        return r and r["input_tokens"]

    # An OSYR from before the summary logged two answers; the updated one logs two more
    logged(ev(10, 1, prompt=100), summary=False)
    logged(ev(0, 1, prompt=200), summary=False)
    logged(ev(0, 2, prompt=400, exact=True))
    logged(ev(0, 3, provider="local", prompt=800))
    logged(ev(0, 4, event="tool"))  # not a model request: not in the summary
    s, why = usage.load(path)
    day = now.date().isoformat()
    check("summary-written", why is None and s["since"] == ev(0, 2)["t"]
          and sorted(r["provider"] for r in s["days"][day]) == ["claude", "local"], (s, why))
    claude = next(r for r in s["days"][day] if r["provider"] == "claude") if s else None
    check("summary-row", claude == {"provider": "claude", "model": "claude-sonnet-5-5", "local": False, "requests": 1,
                                    "input_tokens": 400, "output_tokens": 10, "exact": 1, "approximate": 0}, claude)
    d = run(days=30).as_dict()
    w = d["data"]["windows"][0]
    check("summary-and-log-once", row(w, "claude", "claude-sonnet-5-5")["input_tokens"] == 700
          and row(w, "claude", "claude-sonnet-5-5")["requests"] == 3 and w["local"]["input_tokens"] == 800
          and w["local"]["requests"] == 1, w)
    check("summary-coverage", d["data"]["since"] == ev(10, 1)["t"] and d["data"]["summary_since"] == ev(0, 2)["t"]
          and d["data"]["log_since"] == ev(10, 1)["t"], d["data"])
    check("summary-and-log-today", today_input(run(days=1).as_dict()) == 600)

    # The log rotates twice and loses everything it had: the summary still has its part
    os.remove(log)
    logged(ev(0, 5, prompt=1000, exact=True))
    d = run(days=1).as_dict()
    check("summary-outlives-log", today_input(d) == 1400 and d["data"]["since"] == ev(0, 2)["t"]
          and d["data"]["log_since"] is None, d["data"])
    r = run()
    check("summary-text", "its records go back to" in r.text and "(the records start on" in r.text, r.text)

    # Older days only in the summary: a window is whole once the summary covers its start
    s, _ = usage.load(path)
    old = (now - timedelta(days=80)).date()
    s["since"] = f"{old.isoformat()}T09:00:00"
    s["days"][old.isoformat()] = [{"provider": "claude", "model": "claude-sonnet-5-5", "local": False, "requests": 2,
                                   "input_tokens": 5000, "output_tokens": 70, "exact": 2, "approximate": 0}]
    with open(path, "w") as f:
        json.dump(s, f)
    d = run(days=90).as_dict()
    w = d["data"]["windows"][0]
    check("summary-old-days", row(w, "claude", "claude-sonnet-5-5")["input_tokens"] == 6400
          and not w["complete"] and run(days=80).as_dict()["data"]["windows"][0]["complete"], w)
    w = run(month=f"{old:%Y-%m}").as_dict()["data"]["windows"][0]
    check("summary-month", row(w, "claude", "claude-sonnet-5-5")["input_tokens"] == 5000, w)

    # Several chats writing at once: every answer counted
    os.remove(path)
    lib = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from osyr import usage\n"
            "for i in range(40): usage.record({'t': sys.argv[3], 'event': 'reply', 'provider': 'claude',"
            " 'model': 'm' + sys.argv[4], 'prompt_tokens': 10, 'tokens': 1, 'exact': True}, sys.argv[2])")
    t = now.strftime("%Y-%m-%dT%H:%M:%S")
    procs = [subprocess.Popen([sys.executable, "-B", "-c", code, lib, path, t, str(i % 2)]) for i in range(4)]
    codes = [p.wait() for p in procs]
    s, why = usage.load(path)
    rows = s["days"][day] if s else []
    check("summary-concurrent", codes == [0] * 4 and len(rows) == 2 and sum(r["requests"] for r in rows) == 160
          and sum(r["input_tokens"] for r in rows) == 1600 and sum(r["exact"] for r in rows) == 160, (codes, why, rows))
    check("summary-no-temporary-left", not [n for n in os.listdir(tmp) if n.startswith(".usage-")], os.listdir(tmp))

    # Capped: only the newest KEEP_DAYS days are kept, and "since" moves with them
    keep, usage.KEEP_DAYS = usage.KEEP_DAYS, 3
    os.remove(path)
    for ago in (5, 4, 3, 2, 1):
        usage.record(ev(ago, 1), path)
    s, _ = usage.load(path)
    usage.KEEP_DAYS = keep
    first = (now - timedelta(days=3)).date().isoformat()
    check("summary-capped", sorted(s["days"])[0] == first and len(s["days"]) == 3
          and s["since"] == first + "T00:00:00", s)
    check("summary-cap-3-years", usage.KEEP_DAYS >= 3 * 365)

    # Damaged: ignored with a note (the log alone counts); the next answer keeps it aside and starts again
    logged(ev(0, 1, prompt=300), summary=False)
    with open(path, "w") as f:
        f.write('{"version": 1, "since": "2026-12-01T00:0')
    r = run(days=1)
    d = r.as_dict()
    check("summary-damaged-ignored", d["ok"] and today_input(d) == 1300 and d["data"]["summary_since"] is None
          and "could not be read" in d["data"]["note"] and "could not be read" in r.text, d)
    logged(ev(0, 59, prompt=50, exact=True))
    d = run(days=1).as_dict()
    check("summary-damaged-replaced", os.path.exists(path + ".bad") and today_input(d) == 1350
          and "started again" in (d["data"]["note"] or "") and "usage.json.bad" in d["data"]["note"], d["data"])
    with open(path, "w") as f:
        json.dump({"since": "yesterday", "days": []}, f)
    d = run(days=1).as_dict()
    check("summary-wrong-shape", today_input(d) == 1350 and "not a usage summary" in d["data"]["note"], d["data"])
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
