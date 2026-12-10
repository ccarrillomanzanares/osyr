#!/usr/bin/env python3
"""OSYR — 'look at the screen' against a remote OpenAI-compatible server (fake, local)

Usage: tests/look_cases.py     prints the cases that fail; exit code 1 if any.
The owner's laptop test (v0.52.0): the remote 35B got the whole screenshot, answered in one piece and
Cloudflare cut it at 100 s (HTTP 524). Now: the picture is scaled down, the answer is streamed, no
reasoning, few tokens, and a total time limit with a clear message.
"""
import base64
import io
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import tmpclean  # noqa: E402,F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import look  # noqa: E402
from PIL import Image  # noqa: E402

bad = []
seen = []
MODE = {"slow": False}


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"data": [{"id": "fake-35b", "meta": {"n_ctx_train": 262144}}]}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seen.append(req)
        if not req.get("stream"):  # like Cloudflare: a long silent answer is cut at 100 s
            self.send_response(524); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        for w in ["A ", "terminal ", "window."]:
            if MODE["slow"]:
                time.sleep(0.4)
            self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": w}}]}).encode() + b"\n\n")
            self.wfile.flush()
        self.wfile.write(b"data: " + json.dumps({"choices": [], "usage": {"prompt_tokens": 700, "completion_tokens": 3}}).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
p = {"name": "remote", "url": f"http://127.0.0.1:{srv.server_port}/v1", "local": False, "model": "fake-35b"}

# a 1366x768 screenshot with some detail
big = Image.effect_noise((1366, 768), 40).convert("RGB")
buf = io.BytesIO(); big.save(buf, "PNG"); png = buf.getvalue()

used = {}
answer = look.describe("What is there?", png, p, usage=used)
req = seen[-1]
url = req["messages"][0]["content"][1]["image_url"]["url"]
head, data = url.split(",", 1)
sent = Image.open(io.BytesIO(base64.b64decode(data)))
check("streamed-answer", answer == "A terminal window." and req["stream"] is True, answer)
check("usage-read", used.get("prompt_tokens") == 700 and used.get("completion_tokens") == 3, used)
check("no-thinking", req.get("chat_template_kwargs") == {"enable_thinking": False}, req)
check("few-tokens", req["max_tokens"] <= 600, req["max_tokens"])
check("picture-scaled", max(sent.size) <= 1024 and sent.size[0] / sent.size[1] > 1.7, sent.size)
check("picture-smaller", len(base64.b64decode(data)) < len(png), (len(base64.b64decode(data)), len(png)))
check("mime-matches", head == "data:image/jpeg;base64" and sent.format == "JPEG"
      or head == "data:image/png;base64" and sent.format == "PNG", (head, sent.format))

# a small picture is left alone (and never made bigger)
small = io.BytesIO(); Image.new("RGB", (400, 200), "white").save(small, "PNG")
look.describe("x", small.getvalue(), p)
img = seen[-1]["messages"][0]["content"][1]["image_url"]["url"].split(",", 1)[1]
check("small-not-grown", Image.open(io.BytesIO(base64.b64decode(img))).size == (400, 200))
check("garbage-passes", look.shrink(b"not a picture") == (b"not a picture", "image/png"))

# a total time limit, with a clear message (the pieces keep coming, but the answer takes too long)
MODE["slow"] = True
look.TOTAL_SECONDS = 0.5
try:
    look.describe("x", png, p)
    check("time-limit", False, "no error")
except look.EmptyAnswer as e:
    check("time-limit", "longer than" in str(e), str(e))
srv.shutdown()

if bad:
    print(f"{len(bad)} failing: {', '.join(bad)}")
    sys.exit(1)
