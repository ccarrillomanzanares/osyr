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
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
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
    summary_cache_cases(run, row)


def summary_cache_cases(run, row):
    """Prompt caching in the daily summary: the cache counts of Claude's reply events, added
    by record(), give the same totals as the log alone; and a summary written before them
    (rows without the two keys) still reads, and takes them once a cached answer comes."""
    now = datetime.now()
    day = now.date().isoformat()

    def ev(days_ago, minute, model="claude-sonnet-5-5", prompt=100, read=None, write=None):
        t = (now - timedelta(days=days_ago)).replace(hour=0, minute=minute, second=0)
        e = {"t": t.strftime("%Y-%m-%dT%H:%M:%S"), "event": "reply", "provider": "claude", "model": model,
             "local": False, "prompt_tokens": prompt, "tokens": 10, "exact": True}
        if read is not None:  # an answer through the Messages API: both keys, maybe zero
            e.update(cache_read_input_tokens=read, cache_creation_input_tokens=write)
        return e

    sample = [ev(2, 1, prompt=2747, read=0, write=2747), ev(2, 2, prompt=2782, read=2747, write=35),
              ev(0, 1, prompt=2947, read=2782, write=165), ev(0, 2, prompt=3100, read=0, write=0),
              ev(0, 3, model="claude-opus-5-5", prompt=500),  # through the OpenAI layer: no cache keys
              ev(0, 4, prompt=None, read=None, write=None)]
    both, alone = tempfile.mkdtemp(prefix="osyr-cache-sum-"), tempfile.mkdtemp(prefix="osyr-cache-log-")
    for e in sample:  # as dbg() does in one; only the log in the other
        for d in (both, alone):
            with open(os.path.join(d, "chat.log"), "a") as f:
                f.write(json.dumps(e) + "\n")
        usage.record(e, os.path.join(both, "usage.json"))

    def counted(d, **kw):
        usage.LOG = os.path.join(d, "chat.log")
        return run(**kw)

    def rows(r):
        return [w["providers"] for w in r.data["windows"]]

    s, why = usage.load(os.path.join(both, "usage.json"))
    sonnet = next((x for x in s["days"][day] if x["model"] == "claude-sonnet-5-5"), None) if s else None
    opus = next((x for x in s["days"][day] if x["model"] == "claude-opus-5-5"), None) if s else None
    check("summary-cache-row", sonnet and sonnet["cache_read_tokens"] == 2782 and sonnet["cache_write_tokens"] == 165
          and opus and "cache_read_tokens" not in opus and "cache_write_tokens" not in opus, (s, why))
    a, b = counted(both), counted(alone)
    check("summary-cache-from-summary", a.data["summary_since"] == sample[0]["t"]
          and a.data["log_since"] is None and b.data["summary_since"] is None, (a.data, b.data))
    check("summary-cache-same-as-log", rows(a) == rows(b) and a.text.splitlines()[1:] == b.text.splitlines()[1:],
          (rows(a), rows(b)))
    week = row(a.data["windows"][1], "claude", "claude-sonnet-5-5")
    check("summary-cache-week", week["cache_read_tokens"] == 5529 and week["cache_write_tokens"] == 2947
          and week["input_tokens"] == 11576, week)
    check("summary-cache-text", "(cache: 2,782 read, 165 written)" in a.text
          and "(cache: 5,529 read, 2,947 written)" in a.text
          and not any("claude-opus-5-5" in line and "cache:" in line for line in a.text.splitlines()), a.text)

    # A summary from before the cache counts: rows without the two keys read as no cache, and a
    # cached answer on the same day adds them to the old row
    old = os.path.join(both, "usage.json")
    with open(old, "w") as f:
        json.dump({"version": 1, "since": f"{day}T00:00:00", "days": {day: [
            {"provider": "claude", "model": "claude-sonnet-5-5", "local": False, "requests": 2,
             "input_tokens": 900, "output_tokens": 20, "exact": 2, "approximate": 0}]}}, f)
    os.remove(os.path.join(both, "chat.log"))
    r = counted(both, days=1)
    w = r.data["windows"][0]
    x = row(w, "claude", "claude-sonnet-5-5")
    check("summary-cache-old-rows", r.ok and r.data["note"] is None and x["input_tokens"] == 900
          and "cache_read_tokens" not in x and "cache:" not in r.text, (r.data, r.text))
    usage.record(ev(0, 30, prompt=1000, read=700, write=50), old)
    x = row(counted(both, days=1).data["windows"][0], "claude", "claude-sonnet-5-5")
    check("summary-cache-old-row-grows", x["requests"] == 3 and x["input_tokens"] == 1900
          and x["cache_read_tokens"] == 700 and x["cache_write_tokens"] == 50, x)
    shutil.rmtree(both)
    shutil.rmtree(alone)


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
          and b["messages"][-1]["content"][-1] == {"type": "text", "text": "go on", "cache_control": claude.CACHE}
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
    # A tool that takes nothing (notes_hide): its input arrives as one empty piece, and the call is whole
    ev0 = [{"type": "message_start", "message": {"usage": {"input_tokens": 10, "output_tokens": 1}}},
           {"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "t9", "name": "notes_hide",
                                                                         "input": {}}},
           {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": ""}},
           {"type": "content_block_stop", "index": 0},
           {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 28}},
           {"type": "message_stop"}]
    rep0 = claude.read_stream([("data: " + json.dumps(e)).encode() for e in ev0])
    check("stream-call-with-no-arguments", [(x["name"], x["input"]) for x in rep0.calls] == [("notes_hide", {})]
          and rep0.cut == [], vars(rep0))
    rep0 = claude.read_stream([("data: " + json.dumps(e)).encode() for e in ev0[:2] + ev0[3:]])
    check("stream-call-with-no-pieces", [(x["name"], x["input"]) for x in rep0.calls] == [("notes_hide", {})]
          and rep0.cut == [], vars(rep0))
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


def rename_cases():
    """osyr ai rename and the names pairing proposes: key and roles kept, bad names refused."""
    from types import SimpleNamespace as NS
    old_cfg = ai.CONFIG
    tmp = tempfile.mkdtemp(prefix="osyr-ai-rename-")
    ai.CONFIG = os.path.join(tmp, "ai.json")
    try:
        ai.save({"active": "custom", "second": "custom", "providers": {
            "custom": {"url": "https://webuillama.ccmai.org/v1", "api_key": "sk-secret", "model": "m"},
            "claude": {"url": "https://api.anthropic.com/v1", "api_key": "sk-ant", "model": "c"}}})
        r = ai.rename(NS(old="custom", new="vps"))
        cfg = ai.load()
        check("rename-ok", r.ok and "vps" in cfg["providers"] and "custom" not in cfg["providers"], r.code)
        check("rename-key-kept", cfg["providers"]["vps"].get("api_key") == "sk-secret")
        check("rename-roles", cfg["active"] == "vps" and cfg["second"] == "vps", cfg)
        check("rename-no-key-shown", "sk-secret" not in json.dumps(r.data) + (r.text or ""))
        check("rename-file-mode", oct(os.stat(ai.CONFIG).st_mode & 0o777) == "0o600")
        for old, new, code in (("vps", "claude", "AI_NAME_TAKEN"), ("vps", "local", "AI_RESERVED_NAME"),
                               ("local", "x", "AI_RESERVED_NAME"), ("nope", "x", "AI_UNKNOWN_PROVIDER"),
                               ("vps", "bad name", "AI_BAD_NAME"), ("vps", "a/b", "AI_BAD_NAME"),
                               ("vps", "", "AI_BAD_NAME"), ("vps", "x" * 25, "AI_BAD_NAME"),
                               ("vps", "ñu", "AI_BAD_NAME")):
            r = ai.rename(NS(old=old, new=new))
            check(f"rename-refuse-{new[:6]!r}", not r.ok and r.code == code, (r.ok, r.code))
        check("rename-refused-changes-nothing", set(ai.load()["providers"]) == {"vps", "claude"})
    finally:
        ai.CONFIG = old_cfg
        shutil.rmtree(tmp, ignore_errors=True)
    s = ai.suggest_name
    check("name-host", s("https://webuillama.ccmai.org/v1") == "webuillama", s("https://webuillama.ccmai.org/v1"))
    check("name-api", s("https://api.example.com/v1") == "example", s("https://api.example.com/v1"))
    check("name-www", s("https://www.foo.org/v1") == "foo")
    check("name-ip", s("http://192.168.1.5:8080/v1") == "server" and s("http://[::1]:8080/v1") == "server")
    check("name-localhost", s("http://localhost:8080/v1") == "localhost")
    check("name-unique", s("https://a.example.com/v1", {"a"}) == "a-2" and s("https://a.example.com", {"a", "a-2"}) == "a-3")
    check("name-local-never", s("https://local.example.com") == "local-2")
    check("name-empty", s("") == "server" and s("nonsense") == "server")
    check("name-simple", ai.simple_name("my-vps_2") and not ai.simple_name("a b") and not ai.simple_name("x" * 25))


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
    rename_cases()

    for b in bad:
        print("FAIL", b)
    print(f"provider cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
