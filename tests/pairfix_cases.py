#!/usr/bin/env python3
"""OSYR — cases for adding an AI provider that does not answer at first (22 Dec 2026: four failed tries to pair a
server of the person's own): the address checked before any request, the key header and the /v1 worked out and
said, advice by kind of failure, the reason kept in tools.log, and AI_UNKNOWN_PROVIDER saying what is there.

Usage: tests/pairfix_cases.py     prints the cases that fail; exit code 1 if any. No model, no root.
A stand-in server answers like the ones that failed (the key in X-API-Key, an address that needs /v1, a CDN's 403);
`osyr ai add` runs through the real command line, with its own XDG folders.
"""
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
from types import SimpleNamespace as NS

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
TMP = tempfile.mkdtemp(prefix="osyr-pairfix-")
HOME = os.path.join(TMP, "home")
os.makedirs(HOME)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local", "state"), XDG_RUNTIME_DIR=HOME)
sys.path.insert(0, LIB)
from osyr import ai, pair, trace  # noqa: E402

bad = []
KEY = "sk-secret-0123456789abcdef"


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


class Server(http.server.BaseHTTPRequestHandler):
    """/v1/models, taking the key in the header MODE["header"]; anything else is 404 (or 403 under /403/)."""
    MODE = {"header": "Authorization", "n": 0}
    SEEN = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        m = Server.MODE
        m["n"] += 1
        Server.SEEN.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
        if self.path.startswith("/403/"):
            return self._send(403, b"{}")
        if self.path.rstrip("/") != "/v1/models":
            return self._send(404, b"{}")
        want = m["header"]
        got = self.headers.get(want)
        ok = got == (f"Bearer {KEY}" if want == "Authorization" else KEY)
        if not ok:
            return self._send(401, b'{"error": "bad key"}')
        self._send(200, json.dumps({"data": [{"id": "m1", "meta": {"n_ctx_train": 8192}}]}).encode())

    def _send(self, code, body):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
threading.Thread(target=server.serve_forever, daemon=True).start()
PORT = server.server_address[1]
BASE = f"http://127.0.0.1:{PORT}"


def setmode(header="Authorization"):
    Server.MODE.update(header=header, n=0)
    Server.SEEN.clear()


# --- The address's shape -------------------------------------------------------------------------------------
GOOD = ["https://host/v1", "https://host:8443/v1", "http://127.0.0.1:8080/v1", "https://a.b-c.example.org/v1/",
        "http://[::1]:8080/v1", "HTTPS://Host.Example/api", "https://host", "http://my_host:80/v1"]
BAD = {"": "empty", "   ": "empty", "host/v1": "start with", "ftp://host/v1": "start with",
       "https://": "server name", "https://host:/8443/v1": "port is empty", "https://host:/v1": "port is empty",
       "https://host:abc/v1": "number", "https://host:0/v1": "number", "https://host:99999/v1": "number",
       "https://host:-1/v1": "number", "https://ho st/v1": "space", "https://host/v1 x": "space",
       "https://user:pw@host/v1": "user name", "https://.host/v1": "server name",
       "https:/host/v1": "start with", "https://host:８０/v1": "number"}
for u in GOOD:
    check(f"url-good {u}", ai.url_problem(u) is None, ai.url_problem(u))
for u, word in BAD.items():
    why = ai.url_problem(u)
    check(f"url-bad {u!r}", why is not None and word in why, why)
    r = ai.bad_url(u)
    check(f"url-bad-result {u!r}", r is not None and r.code == "AI_BAD_URL" and not r.ok
          and r.data["kind"] == "bad-url" and "https://host[:port]/v1" in r.text and r.trace == "reason=bad url", r and r.text)
check("url-not-corrected", ai.bad_url("https://host:/8443/v1") is not None and "8443" not in (ai.bad_url("https://host:/8443/v1").text))

# the same rule in the phone page (scripts/pair.html): its JS function gives the same verdicts
node = shutil.which("node")
html = open(os.path.join(ROOT, "scripts", "pair.html"), encoding="utf-8").read()
check("page-has-rule", "function urlProblem" in html and "urlProblem(provider.url)" in html)
if node:
    fn = re.search(r"function urlProblem\(u\) \{.*?\n\}\n", html, re.S).group(0)
    cases = GOOD + list(BAD)
    out = subprocess.run([node, "-e", fn + f"; for (const u of {json.dumps(cases)}) console.log(JSON.stringify([u, urlProblem(u)]))"],
                         capture_output=True, text=True, timeout=30)
    got = {json.loads(l)[0]: json.loads(l)[1] for l in out.stdout.splitlines()}
    check("page-rule-runs", len(got) == len(cases), out.stderr[-300:])
    for u in cases:
        # (the page trims the address before checking it; Python's rule is the same one)
        check(f"page-same {u!r}", (got.get(u) is None) == (ai.url_problem(u) is None), (got.get(u), ai.url_problem(u)))

# --- Servers that wanted something else ---------------------------------------------------------------------
def prov(url, key=KEY, header="Authorization"):
    return {"url": url, "api_key": key, "key_header": header, "model": ""}

setmode("Authorization")
d = ai.connect(prov(BASE + "/v1"))
check("connect-ok-one-request", d["ok"] and d["requests"] == 1 and not d["notes"] and Server.MODE["n"] == 1, d)

setmode("X-API-Key")
d = ai.connect(prov(BASE + "/v1"))
check("connect-x-api-key", d["ok"] and d["p"]["key_header"] == "X-API-Key" and d["requests"] == 2
      and d["notes"] == ["the server takes the key in X-API-Key"], d)
setmode("api-key")
d = ai.connect(prov(BASE + "/v1"))
check("connect-api-key", d["ok"] and d["p"]["key_header"] == "api-key" and d["requests"] == 3, d)
setmode("api-key")
d = ai.connect(prov(BASE + "/v1", header="X-API-Key"))
check("connect-skips-the-one-tried", d["ok"] and d["requests"] == 3 and d["p"]["key_header"] == "api-key", d)

setmode("Authorization")
d = ai.connect(prov(BASE))
check("connect-adds-v1", d["ok"] and d["p"]["url"] == BASE + "/v1" and d["requests"] == 2
      and d["notes"] == ["the server's address ends in /v1: added it"], d)
setmode("X-API-Key")
d = ai.connect(prov(BASE))
check("connect-v1-and-header", d["ok"] and d["p"]["url"] == BASE + "/v1" and d["p"]["key_header"] == "X-API-Key"
      and d["requests"] == 3 and len(d["notes"]) == 2, d)

setmode("Authorization")
d = ai.connect(prov(BASE + "/v1", key="old-key"))
check("connect-wrong-key-bounded", not d["ok"] and d["status"] == 401 and d["kind"] == "key"
      and d["requests"] == 3 and Server.MODE["n"] == 3, (d["requests"], Server.MODE["n"]))
setmode("Authorization")
d = ai.connect(prov(BASE + "/other", key="old-key"))
check("connect-404-then-key-bounded", Server.MODE["n"] <= 4 and d["requests"] <= 4, Server.MODE["n"])
setmode()
d = ai.connect(prov(BASE + "/nothing/here"))
check("connect-404-stays", not d["ok"] and d["status"] == 404 and d["kind"] == "not-found" and d["requests"] == 2
      and Server.MODE["n"] == 2, d)
setmode()
d = ai.connect(prov(BASE + "/403/x"))
check("connect-403-bounded", not d["ok"] and d["status"] == 403 and d["kind"] == "forbidden"
      and d["requests"] == 3 and Server.MODE["n"] == 3, d)
setmode()
d = ai.connect(prov(BASE + "/403/x", key=""))
check("connect-no-key-no-header-tries", not d["ok"] and d["requests"] == 1, d)
# the key goes only to the address given (or with /v1 added), only in a header, never in the path or the query
setmode("X-API-Key")
ai.connect(prov(BASE))
check("key-only-in-headers-same-host", all(KEY not in path and "key" not in path.lower() for path, _ in Server.SEEN)
      and all(path in ("/models", "/v1/models") for path, _ in Server.SEEN), Server.SEEN)

# the other failures
import socket  # noqa: E402
s = socket.socket(); s.bind(("127.0.0.1", 0)); closed = s.getsockname()[1]; s.close()
d = ai.connect(prov(f"http://127.0.0.1:{closed}/v1"))
check("kind-network", not d["ok"] and d["kind"] == "network" and d["reason"] == "network" and d["requests"] == 1, d)
d = ai.connect(prov("http://nonexistent-host.invalid/v1"))
check("kind-name", not d["ok"] and d["kind"] in ("name", "network") and d["requests"] == 1, d)
check("kind-name-word", ai.probe_detail(prov("http://nonexistent-host.invalid/v1"))["reason"] in ("name", "network"))
check("probe-kept", ai.probe(prov(BASE + "/nothing")) == (False, "HTTP 404", "refused"))
d = {"ok": False, "error": "[SSL: CERTIFICATE_VERIFY_FAILED]", "status": None, "kind": "certificate",
     "reason": "certificate", "requests": 1}
r = ai.unreachable("https://x/v1", d, "Cannot reach")
check("advice-certificate", r.code == "AI_UNREACHABLE" and "certificate" in r.hint and r.trace == "reason=certificate requests=1", r.trace)
for status, kind, word in ((401, "key", "current one"), (403, "forbidden", "refuse"), (404, "not-found", "/v1"),
                           (503, "server", "later")):
    r = ai.unreachable("https://x/v1", {"ok": False, "error": f"HTTP {status}", "status": status, "kind": kind,
                                         "reason": f"HTTP {status}", "requests": 3}, "Cannot reach")
    check(f"advice-{status}", r.code == "AI_UNREACHABLE" and word in r.hint and word in r.text and r.data["status"] == status
          and r.data["kind"] == kind and r.trace == f"reason=HTTP {status} requests=3", (r.hint, r.trace))

# --- add, through the real command line: what is said, kept and never leaked -------------------------------
def osyr(*args, stdin=None):
    code = "import sys; sys.path.insert(0, %r); from osyr.cli import main; sys.exit(main())" % LIB
    p = subprocess.run([sys.executable, "-B", "-c", code, "ai", *args], input=stdin, capture_output=True, text=True,
                       env=dict(os.environ), timeout=60, cwd=TMP)
    try:
        out = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        out = {"unreadable": p.stdout[-300:]}
    return p, out


def tools_log():
    try:
        return open(trace.log_path(), encoding="utf-8").read()
    except OSError:
        return ""


def add(name, url, key=KEY, extra=()):
    return osyr("add", name, "--url", url, "--api-key-stdin", "--context", "8192", "--json", *extra,
                stdin=(key or "") + "\n")


setmode("X-API-Key")
p, out = add("good", BASE)
check("add-fixes-both", out.get("ok") and out["data"]["fixed"] == ["the server's address ends in /v1: added it",
                                                                    "the server takes the key in X-API-Key"], out)
cfg = ai.load()
check("add-saved-fixed", cfg["providers"]["good"]["url"] == BASE + "/v1" and cfg["providers"]["good"]["key_header"] == "X-API-Key"
      and cfg["providers"]["good"]["api_key"] == KEY, cfg["providers"].get("good"))
check("add-trace-fixed", '"detail": "fixed=v1,key-header"' in tools_log(), tools_log())

setmode("Authorization")
p, out = add("badkey", BASE + "/v1", key="old-key-0000")
check("add-401", not out["ok"] and out["code"] == "AI_UNREACHABLE" and out["data"]["status"] == 401
      and out["data"]["kind"] == "key" and "current one" in out["hint"], out)
p, out = add("p404", BASE + "/zzz")
check("add-404", out["code"] == "AI_UNREACHABLE" and out["data"]["status"] == 404 and "/v1" in out["hint"], out)
p, out = add("p403", BASE + "/403/v1")
check("add-403", out["code"] == "AI_UNREACHABLE" and out["data"]["status"] == 403, out)
n = Server.MODE["n"]
p, out = add("slash", "https://host:/8443/v1")
check("add-bad-url-no-request", out["code"] == "AI_BAD_URL" and Server.MODE["n"] == n and "port is empty" in out["data"]["why"], out)
p2, _ = add("slash", "https://host:/8443/v1", extra=())
human = subprocess.run([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, %r); from osyr.cli import main; sys.exit(main())" % LIB,
                        "ai", "add", "x", "--url", "https://host:/8443/v1", "--no-key"], capture_output=True, text=True,
                       env=dict(os.environ), timeout=60, cwd=TMP)
check("add-bad-url-text", human.returncode == 1 and "port is empty" in human.stderr and "https://host[:port]/v1" in human.stderr, human.stderr)

log = tools_log()
for code, reason in (("AI_UNREACHABLE", "reason=HTTP 401"), ("AI_UNREACHABLE", "reason=HTTP 404"),
                     ("AI_UNREACHABLE", "reason=HTTP 403"), ("AI_BAD_URL", "reason=bad url")):
    check(f"log-{reason}", f'"code": "{code}"' in log and reason in log, log[-600:])
check("log-no-key", KEY not in log and "old-key" not in log and "127.0.0.1" not in log and "8443" not in log, log[-600:])
everything = log + "".join(str(v) for v in (p.stdout, p.stderr)) + human.stdout + human.stderr
check("no-key-in-any-output", KEY not in everything and "old-key-0000" not in everything)
check("config-private", oct(os.stat(ai.CONFIG).st_mode & 0o777) == "0o600")

# --- an unknown provider says what there is ----------------------------------------------------------------
for verb in ("use", "models", "remove"):
    p, out = osyr(verb, "nope", "--json")
    check(f"unknown-{verb}", out["code"] == "AI_UNKNOWN_PROVIDER" and "local, good" in out["hint"] and "osyr ai pair" in out["hint"]
          and "/pair" in out["hint"] and out["data"]["providers"] == ["local", "good"] and out["data"]["name"] == "nope", out)
p, out = osyr("rename", "nope", "x", "--json")
check("unknown-rename", out["code"] == "AI_UNKNOWN_PROVIDER" and "osyr ai pair" in out["hint"], out)
check("unknown-short", len(out["hint"]) < 160 and KEY not in json.dumps(out), len(out["hint"]))
many = {"active": "local", "providers": {f"p{i}": {"url": "https://h/v1"} for i in range(12)}}
r = ai.unknown_provider("zz", many)
check("unknown-many-cut", "and 5 more" in r.hint and len(r.hint) < 200, r.hint)

# --- pair.py takes the same road ---------------------------------------------------------------------------
check("pair-uses-the-check", "ai.bad_url(url)" in open(os.path.join(LIB, "osyr", "pair.py")).read()
      and "ai.connect(p)" in open(os.path.join(LIB, "osyr", "pair.py")).read())

server.shutdown()
shutil.rmtree(TMP, ignore_errors=True)
print(f"{len(bad)} failed" if bad else "pairfix cases: all ok")
sys.exit(1 if bad else 0)
