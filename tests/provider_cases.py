#!/usr/bin/env python3
"""External providers (osyr ai): the headers each one gets and what /v1/models tells.

A local server stands in for the provider; the case of Anthropic (1 Dec 2026: pairing
Claude failed with HTTP 400) is checked by its headers, since its host name cannot be
pointed at the stand-in.
"""
import http.server
import json
import os
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import ai  # noqa: E402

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


def main():
    claude = {"url": "https://api.anthropic.com/v1", "api_key": "sk-ant-test", "key_header": "Authorization"}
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

    for b in bad:
        print("FAIL", b)
    print(f"provider cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
