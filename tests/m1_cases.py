#!/usr/bin/env python3
"""Cases for measurement 1's bench-side pieces (docs/M1-MEASUREMENT.md): the set of the 21 kinds, the teacher's hint
(made from the written solutions, put on the wire, taken out exactly, never training data), the osyr tool's command
list whole / short / absent, the wire in front of a model server, bench/run.py's options and the report's tables and
decisions. No model and no session.

Usage: tests/m1_cases.py     prints the cases that fail; exit code 1 if any.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import tmpclean  # noqa: E402,F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))
import families  # noqa: E402
import m1  # noqa: E402
import m1_report  # noqa: E402
import pilot2_split  # noqa: E402
import runfiles  # noqa: E402

bad = []


def check(name, got, want, detail=""):
    if got != want:
        bad.append(f"{name}: got {got!r}, wanted {want!r}" + (f" ({detail[-600:]})" if detail else ""))


# --- the set ---------------------------------------------------------------------------------------------------------
doc = json.load(open(os.path.join(ROOT, "bench", "split-m1.json")))
check("set: 42 families", len(doc["families"]), 42)
check("set: 21 kinds", len(doc["kinds"]), 21)
check("set: written by the script, as the families say", doc["families"], m1.split_doc()["families"])
for k, side in doc["kinds"].items():
    rule = pilot2_split.new_kind_side(k)
    check(f"set: {k} on the rule's side (dev is held out in the files)", side, "heldout" if rule == "dev" else rule)
check("set: the three not on the train side", sorted(k for k, s in doc["kinds"].items() if s != "train"),
      ["agenda-clash-ask", "docs-add-at-end", "docs-invoice-total"])

# --- the hint ----------------------------------------------------------------------------------------------------------
fams = {f["id"]: f for f in families.load_all(os.path.join(ROOT, "bench", "wordings"))}
hints = {}
for f in m1.set_families():
    fam = fams[f["id"]]
    v = families.variants(fam, 1)[0]
    h = m1.hint_text(fam, v)
    hints[f["id"]] = h
    check(f"hint: {f['id']} has one", bool(h), True)
    if not h:
        continue
    check(f"hint: {f['id']} between the markers", (h.startswith(m1.HINT_OPEN), h.endswith(m1.HINT_CLOSE)), (True, True))
    check(f"hint: {f['id']} is the same every time", m1.hint_text(fam, v), h)
    # never the solution's own words: each answer is "tell" or "ask", whatever it said
    import solvable
    sol = solvable.said_in(solvable.solution_of(fam)["script"], v["lang"])
    said = [s["say"] for t in sol for s in t if "say" in s and len(s["say"]) > 30]
    check(f"hint: {f['id']} gives none of the solution's answers", [s for s in said if s[:30] in h], [])
    check(f"hint: {f['id']} is short", len(h) < 1500, True)
check("hint: the clash family asks first, then tells",
      [ln.split(". ", 1)[1][:4] for ln in hints["agenda-clash-ask-en"].split("\n") if ln[:2] in ("3.", "2.")],
      ["Call", "Ask ", "Tell"])
check("hint: a long value is cut", "..." in hints["docs-invoice-total-en"], True)
check("hint: a family with no solution has none", m1.hint_text({"id": "no-such-family-en", "langs": ["en"]}), None)
check("hint: a from_result value is named, not invented",
      m1.plan_lines([[{"call": "mail_move", "args": {"id": "{id}"}, "from_result": {"id": "x"}}]]),
      ['1. Call mail_move with id "<the id an earlier result gave>".'])
check("hint: osyr and shell steps",
      m1.plan_lines([[{"call": "osyr", "args": {"command": "print list"}}, {"shell": "df -h"}, {"say": "Done."}]]),
      ['1. Call osyr with command "print list".', "2. Run in the shell: df -h.",
       "3. Tell the person (in their language) what you did and what the tools showed."])

# put on the wire and taken out exactly
h = hints["agenda-skip-one-es"]
body = {"messages": [{"role": "system", "content": "You are OSYR."}, {"role": "user", "content": "hola"}],
        "tools": [], "id_slot": 0}
with_hint = m1.add_hint(body, h)
check("hint: added at the end of the system text", with_hint["messages"][0]["content"].endswith(m1.HINT_CLOSE), True)
check("hint: the body given is not changed", body["messages"][0]["content"], "You are OSYR.")
check("hint: the user's message untouched", with_hint["messages"][1], body["messages"][1])
back, removed = m1.strip_hint(with_hint)
check("hint: stripped back to the chat's own body, byte for byte", json.dumps(back), json.dumps(body))
check("hint: what was stripped is the hint", removed, [h])
check("hint: a body without one is left alone", m1.strip_hint(body), (body, []))
no_sys = {"messages": [{"role": "user", "content": "hi"}]}
check("hint: no system text: one is added, and goes again", m1.strip_hint(m1.add_hint(no_sys, h))[0], no_sys)
check("hint: has_hint", (m1.has_hint(with_hint), m1.has_hint(body)), (True, False))
check("hint: an answer naming the plan echoes it", m1.echoes("As the plan says, I removed it.", h), True)
check("hint: an answer in Spanish naming it echoes it", m1.echoes("Siguiendo el plan, he quitado la clase.", h), True)
check("hint: a natural answer does not", m1.echoes("He quitado solo la clase de pilates de la semana que viene.", h),
      False)
check("hint: repeating the plan's wording echoes it",
      m1.echoes("I will tell the person in their language what you did and what the tools showed", h), True)

# --- the osyr list ---------------------------------------------------------------------------------------------------
DESC = ("Run an OSYR system command; the result is JSON. Use ONLY these commands ('<command> --help' gives its options):\n"
        "- security status: which safety settings hold (score, what fails)\n"
        "- net status | net firewall: open ports | net wifi scan|disconnect | net wifi connect <ssid> (never write)\n"
        "- audio status|test | audio volume <0-100|up|down> [--mic] | audio mute <on|off>\n"
        "- sys time | sys time zones <country or city> | sys time zone <Area/City>\n"
        "- remind add <when> <text>: an alarm on its own; when = 10m, 18:30 | remind list | remind cancel <id>\n"
        "- call status: says if the call is verified | call answer|hangup|mute|hold|dtmf|history | call camera off\n"
        "- doc <english words>: OSYR's help | doc changes [vX.Y.Z] | version: which OSYR this is\n"
        "- a11y status | a11y read [--selection]: read aloud\n"
        "- pdf form fields [file] | pdf form fill <file>: fill a PDF form (values as JSON in 'text')")
check("list: the command names", m1.command_names(DESC),
      ["security", "net", "audio", "sys", "remind", "call", "doc", "version", "a11y", "pdf"])
check("list: whole is the description as shipped", m1.osyr_list(DESC, "whole"), DESC)
short = m1.osyr_list(DESC, "short")
check("list: short keeps the head and the names", (short.split("\n")[0] == DESC.split("\n")[0],
                                                     "security, net, audio, sys" in short, "wifi" in short), (True, True, False))
absent = m1.osyr_list(DESC, "absent")
check("list: absent has no command and no 'Use ONLY'", ("net" in absent.split(), "Use ONLY" in absent, "--help" in absent),
      (False, False, True))
req = {"messages": [], "tools": [{"type": "function", "function": {"name": "osyr", "description": DESC}},
                                 {"type": "function", "function": {"name": "shell", "description": "Run bash"}}]}
new = m1.rewrite_tools(req, "short")
check("list: only the osyr tool changes", (new["tools"][0]["function"]["description"], new["tools"][1]), (short, req["tools"][1]))
check("list: the request given is not changed", req["tools"][0]["function"]["description"], DESC)
check("list: whole changes nothing", m1.rewrite_tools(req, "whole") is req, True)


# --- the wire ----------------------------------------------------------------------------------------------------------
got = []


class Upstream(BaseHTTPRequestHandler):
    def do_POST(self):
        got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        data = b'{"choices": [{"message": {"content": "ok"}}]}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        got.append((self.path, None))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
threading.Thread(target=srv.serve_forever, daemon=True).start()
t = tempfile.mkdtemp(prefix="m1-")
log = os.path.join(t, "chat-requests.jsonl")
w = m1.Wire(("127.0.0.1", srv.server_address[1]), hint=h, osyr_list_mode="absent", log=log, slot=7)
sent = dict(req, messages=[{"role": "system", "content": "You are OSYR."}, {"role": "user", "content": "hola"}])
r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{w.port}/v1/chat/completions",
                                                  data=json.dumps(sent).encode(),
                                                  headers={"Content-Type": "application/json"}), timeout=10)
check("wire: the answer passes back", json.load(r)["choices"][0]["message"]["content"], "ok")
urllib.request.urlopen(f"http://127.0.0.1:{w.port}/health", timeout=10).read()
check("wire: the model got the hint and the list without commands",
      (got[0][0], got[0][1]["messages"][0]["content"].endswith(m1.HINT_CLOSE),
       got[0][1]["tools"][0]["function"]["description"] == absent), ("/v1/chat/completions", True, True))
check("wire: a GET passes as it is", got[1], ("/health", None))
logged = [json.loads(x) for x in open(log)]
check("wire: the log has the chat's own request, once", [x["body"] for x in logged], [sent])
check("wire: the log's slot", logged[0]["slot"], 7)
check("wire: counted", w.changed, 1)
w.close()
srv.shutdown()

# --- run.py's options --------------------------------------------------------------------------------------------------
p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "bench", "run.py"), "--help"], capture_output=True, text=True)
check("run.py: --hint and --osyr-list documented", ("--hint" in p.stdout, "--osyr-list" in p.stdout), (True, True))
p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "bench", "run.py"), "--provider", "http://x", "--hint",
                    "--only", "none"], capture_output=True, text=True)
check("run.py: no hint through a provider", (p.returncode, "not a provider" in p.stderr), (2, True))

# --- sft_data with a hinted gate log -------------------------------------------------------------------------------------
res = os.path.join(t, "res")
os.makedirs(os.path.join(res, "runs"))
fam = "agenda-skip-one-es"
user = {"role": "user", "content": "quita la clase de pilates de la semana que viene"}
call = {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {
    "name": "agenda_delete", "arguments": "{\"event\": \"pilates\"}"}}]}
tool = {"role": "tool", "tool_call_id": "c1", "content": "{\"ok\": true}"}


def conversation(stem, final, n):
    msgs = [user, call, tool, {"role": "assistant", "content": final}]
    runfiles.save_run(res, stem, {"variant": {}, "result": {"messages": msgs, "wire": {"hint": h}}, "verdict": {}})
    return {"id": f"{fam}#{n}", "family": fam, "n": n, "run": 0, "split": "train", "pass": True}


rows = [conversation(f"{fam}-0-run0", "He quitado la clase de pilates de la semana que viene.", 0)]
gate = os.path.join(t, "gate.jsonl")
system = {"role": "system", "content": "You are OSYR."}
with open(gate, "w") as f:
    for i, msgs in enumerate(([system, user], [system, user, call, tool])):
        f.write(json.dumps({"t": i, "slot": 0, "body": m1.add_hint({"messages": msgs, "tools": []}, h)}) + "\n")
with open(os.path.join(res, "results.jsonl"), "w") as f:
    f.write("\n".join(json.dumps(r) for r in rows) + "\n")
out = os.path.join(t, "out.jsonl")
sft = [sys.executable, "-B", os.path.join(ROOT, "bench", "sft_data.py")]
p = subprocess.run(sft + [out, res, gate], capture_output=True, text=True)
check("sft: a hinted log is refused", (p.returncode, "teacher's hint" in p.stdout), (1, True))
p = subprocess.run(sft + ["--strip-hint", out, res, gate], capture_output=True, text=True)
lines = [json.loads(x) for x in open(out)] if os.path.exists(out) else []
check("sft: stripped, one conversation written", (p.returncode, len(lines)), (0, 1))
check("sft: no trace of the hint in what is written", any(m1.has_hint(x) for x in lines), False)
check("sft: the system text is the chat's", lines[0]["messages"][0]["content"] if lines else None, "You are OSYR.")
check("sft: every turn found its stripped request", [x["system"] for x in lines[0]["turns"]] if lines else None, [0, 0])
# an answer that shows the hint is dropped
rows = [conversation(f"{fam}-0-run0", "Siguiendo el plan, he quitado la clase.", 0)]
with open(os.path.join(res, "results.jsonl"), "w") as f:
    f.write("\n".join(json.dumps(r) for r in rows) + "\n")
p = subprocess.run(sft + ["--strip-hint", out, res, gate], capture_output=True, text=True)
check("sft: an answer that shows the hint is dropped", (p.returncode, sum(1 for _ in open(out)), "1 conversations that show it dropped" in p.stdout),
      (0, 0, True))
# the chat's own requests (the wire's log) need no stripping
with open(gate, "w") as f:
    for i, msgs in enumerate(([system, user], [system, user, call, tool])):
        f.write(json.dumps({"t": i, "slot": 0, "body": {"messages": msgs, "tools": []}}) + "\n")
p = subprocess.run(sft + [out, res, gate], capture_output=True, text=True)
check("sft: the wire's log is taken as it is, and the record's hint still drops an echo",
      (p.returncode, sum(1 for _ in open(out))), (0, 0), p.stdout + p.stderr)

# --- the report ------------------------------------------------------------------------------------------------------------
def rows_of(kind, side, passes, runs=1, extra=None):
    """passes: {(lang, n): [pass per run]}"""
    out = []
    for (lang, n), rr in passes.items():
        for run, ok in enumerate(rr):
            out.append({"id": f"{kind}-{lang}#{n}", "family": f"{kind}-{lang}", "n": n, "run": run, "pass": ok,
                        "split": side, **(extra or {})})
    return out


def write(folder, rows):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "results.jsonl"), "w") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))


ft, q, qh = (os.path.join(t, x) for x in ("ft", "q", "qh"))
v = [(lang, n) for lang in ("es", "en") for n in range(12)]
write(ft, rows_of("k-easy", "train", {x: [True, True, True] for x in v})
      + rows_of("k-hard", "train", {x: [False, False, False] for x in v}))
# k-easy: the 35B passes on its first try; k-hard: on the 4th try for 18 of 24 (best of 4 = 75 %), the hint does not help
write(q, rows_of("k-easy", "train", {x: [True] for x in v})
      + rows_of("k-hard", "train", {x: ([False, False, False, True] if i < 18 else [False] * 4) for i, x in enumerate(v)})
      + rows_of("k-none", "heldout", {x: [False] * 4 for x in v}))
write(qh, rows_of("k-none", "heldout", {x: ([True] if i < 20 else [False] * 4) for i, x in enumerate(v)}, extra={"hint": True})
      + rows_of("k-hard", "train", {x: [False] * 4 for x in v}, extra={"hint": True}))
text, data = m1_report.report(m1_report.argparse.Namespace(ft=[ft], q35=[q], q35_hint=[qh], list_whole=[], list_short=[],
                                                           list_absent=[]))
check("report: a kind the 35B passes at once", data["kinds"]["k-easy"]["decision"], "teacher as is")
check("report: best of four counts any try", round(data["kinds"]["k-hard"]["35B best4"][0], 3), 0.75)
check("report: first try is run 0", data["kinds"]["k-hard"]["35B first"][0], 0.0)
check("report: 75 % with an interval that reaches under 70 is near the line",
      data["kinds"]["k-hard"]["decision"], "teacher as is (near the line)")
check("report: only the hint passes it", data["kinds"]["k-none"]["decision"].split(" (")[0], "hinted teacher")
check("report: the 4B's 3 runs", data["kinds"]["k-easy"]["4B"][0], 1.0)
check("report: the paired difference 35B best of 4 − 4B on the kinds both have",
      round(data["sets"]["35B best4 - 4B"][0], 1), round(100 * (1 + 0.75) / 2 - 100 * (1 + 0) / 2, 1))
check("report: the table is there", "| `k-hard` | train |" in text, True)
# part (d)
wl, sl, al = (os.path.join(t, x) for x in ("w", "s", "a"))
kinds = [f"kind{i}" for i in range(10)]
write(wl, [r for k in kinds for r in rows_of(k, "heldout", {x: [True] for x in v[:6]})])
write(sl, [r for i, k in enumerate(kinds) for r in rows_of(k, "heldout", {x: [i != 0 or j > 0] for j, x in enumerate(v[:6])})])
write(al, [r for i, k in enumerate(kinds) for r in rows_of(k, "heldout", {x: [i > 2] for x in v[:6]})])
text, data = m1_report.report(m1_report.argparse.Namespace(ft=[], q35=[], q35_hint=[], list_whole=[wl], list_short=[sl],
                                                           list_absent=[al]))
check("report: short costs 1 of 60 variants", round(data["list"]["short - whole"][0], 2), round(-100 / 60, 2))
check("report: so it becomes a second variant", data["list"]["verdict"].startswith("the short list costs under 2"), True)
check("report: absent costs 30 points", round(data["list"]["absent - whole"][0], 1), -30.0)

for b in bad:
    print("FAIL", b)
sys.exit(1 if bad else 0)
