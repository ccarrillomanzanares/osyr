"""Stand-in for Anthropic's Messages API (POST /v1/messages), for the tests: no key, no network.

It checks each request strictly against the documented wire format and answers with scripted
replies, streamed as the real server streams them (message_start with usage, thinking blocks
with a signature, text deltas, tool_use with input_json_delta, message_delta with stop_reason
and cumulative usage, message_stop), or as one JSON message when not streamed.

What it checks (a request that breaks any rule gets a 400 invalid_request_error and the rule is
kept in .problems, so a test sees it even if the chat recovers):
  headers   x-api-key, anthropic-version, JSON content type, not Python's user agent, no Bearer
  body      only known fields; no temperature/top_p/top_k (rejected from API version 2026-10-21);
            model; max_tokens; effort among the documented levels; thinking absent or adaptive;
            no tool_choice any/tool
  system    a list of non-empty text blocks
  tools     name (pattern), description, input_schema of type object, nothing else
  messages  start with user, alternate, end with user (no prefill); non-empty text; tool_use ids
            in the documented pattern; every tool_use answered in the next user message, all its
            tool_results together and before any text; no tool_result without its tool_use; no
            OpenAI leftovers (tool_calls, role tool)
  thinking  a thinking block sent back must be one this server produced, unchanged, and in the
            same conversation: nothing before it changed (the history-editing check). If it did,
            the documented 400 ("bound to a different conversation") is the answer.
  cache     at most 4 breakpoints; none on thinking blocks or empty text

Prompt caching is simulated: a "token" is 4 characters of the canonical JSON; a request reads the
longest prefix written earlier at a breakpoint and writes a cache entry at each of its own
breakpoints (if the prefix reaches the 512-token minimum). usage then reports input_tokens,
cache_creation_input_tokens and cache_read_input_tokens as the real API does.

Usage: start a Stand() in a test (stand.url is the provider URL, ending in /v1), put replies in
stand.script, read stand.requests and stand.problems. Script entries:
  {"text": "...", "think": True, "tools": [("name", {...input...})], "stop": "end_turn"}
  {"refusal": "cyber", "text": "partial"}         stop_reason refusal with stop_details
  {"http": 529, "type": "overloaded_error", "message": "...", "headers": {"retry-after": "0"}}
  {"http": 429, "type": "rate_limit_error", "code": "enforced_spend_limit_reached"}
  {"stream_error": "overloaded_error"}             an error event in the middle of the stream
  {"odd": "server_tool_use", "stop": "tool_use"}  a block of another type (only its start and stop)
When the script is empty, the answer is the text "OK.".
"""
import base64
import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "sk-ant-test-123"
VERSIONS = ("2023-06-01", "2026-10-21")
MIN_CACHE = 512
FIELDS = {"model", "max_tokens", "messages", "system", "tools", "tool_choice", "stream", "output_config",
          "metadata", "stop_sequences", "thinking", "cache_control", "service_tier"}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
ID = re.compile(r"^[a-zA-Z0-9_-]+$")
NAME = re.compile(r"^[a-zA-Z0-9_-]{1,128}$")


def strip_cc(x):
    if isinstance(x, dict):
        return {k: strip_cc(v) for k, v in x.items() if k != "cache_control"}
    if isinstance(x, list):
        return [strip_cc(v) for v in x]
    return x


def canon(x):
    return json.dumps(strip_cc(x), sort_keys=True, ensure_ascii=False)


def tokens(x):
    return max(1, len(canon(x)) // 4)


class Stand:
    def __init__(self):
        self.script, self.requests, self.problems = [], [], []
        self.cache = set()      # keys of the prefixes written at a breakpoint
        self.signed = {}        # signature -> (thinking text, key of the conversation before it)
        self.lock = threading.Lock()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        self.n = 0

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    # --- checks ---------------------------------------------------------------------------

    def check(self, hdrs, b):
        bad = []
        if hdrs.get("x-api-key") != KEY:
            bad.append("x-api-key missing or wrong")
        if hdrs.get("anthropic-version") not in VERSIONS:
            bad.append(f"anthropic-version {hdrs.get('anthropic-version')!r}")
        if "authorization" in {k.lower() for k in hdrs}:
            bad.append("Authorization header sent to Anthropic")
        if not (hdrs.get("content-type") or "").startswith("application/json"):
            bad.append("content-type")
        if (hdrs.get("user-agent") or "").startswith("Python-urllib"):
            bad.append("Python user agent")
        for k in b:
            if k in ("temperature", "top_p", "top_k"):
                bad.append(f"{k}: removed from the Messages API (version 2026-10-21)")
            elif k not in FIELDS:
                bad.append(f"{k}: Extra inputs are not permitted")
        if not isinstance(b.get("model"), str) or not b.get("model"):
            bad.append("model")
        if not isinstance(b.get("max_tokens"), int) or isinstance(b.get("max_tokens"), bool) or b["max_tokens"] < 1:
            bad.append("max_tokens")
        oc = b.get("output_config")
        if oc is not None and (set(oc) - {"effort"} or oc.get("effort") not in EFFORTS):
            bad.append(f"output_config {oc}")
        th = b.get("thinking")
        if th is not None and th.get("type") != "adaptive":
            bad.append(f'"thinking.type.{th.get("type")}" is not supported for this model')
        if (b.get("tool_choice") or {}).get("type") in ("any", "tool"):
            bad.append('tool_choice: type "tool" and "any" are not supported for this model.')
        system = b.get("system")
        if system is not None and not (isinstance(system, str) or (
                isinstance(system, list) and all(x.get("type") == "text" and x.get("text") for x in system))):
            bad.append("system: a string or a list of non-empty text blocks")
        for t in b.get("tools") or []:
            if set(t) - {"name", "description", "input_schema", "cache_control"}:
                bad.append(f"tools: unknown fields {sorted(set(t) - {'name', 'description', 'input_schema', 'cache_control'})}")
            if not NAME.match(str(t.get("name"))):
                bad.append(f"tools: name {t.get('name')!r}")
            if (t.get("input_schema") or {}).get("type") != "object":
                bad.append(f"tools.{t.get('name')}: input_schema must be an object schema")
        bad += self.check_messages(b.get("messages"))
        marks = [x for x in self.blocks(b) if isinstance(x, dict) and "cache_control" in x]
        if len(marks) + (1 if "cache_control" in b else 0) > 4:
            bad.append("more than 4 cache breakpoints")
        for x in marks:
            if x.get("type") in ("thinking", "redacted_thinking") or (x.get("type") == "text" and not x.get("text")):
                bad.append(f"cache_control on a {x.get('type')} block")
            cc = x["cache_control"]
            if cc.get("type") != "ephemeral" or cc.get("ttl", "5m") not in ("5m", "1h") or set(cc) - {"type", "ttl"}:
                bad.append(f"cache_control {x['cache_control']}")
        return bad

    def check_messages(self, msgs):
        bad = []
        if not isinstance(msgs, list) or not msgs:
            return ["messages: at least one"]
        if msgs[0].get("role") != "user":
            bad.append("messages: the first must be a user message")
        if msgs[-1].get("role") != "user":
            bad.append("This model does not support assistant message prefill. "
                       "The conversation must end with a user message.")
        pending = []  # tool_use ids of the previous assistant message
        for i, m in enumerate(msgs):
            role, content = m.get("role"), m.get("content")
            if set(m) - {"role", "content"}:
                bad.append(f"messages.{i}: unknown fields {sorted(set(m) - {'role', 'content'})}")
            if role not in ("user", "assistant"):
                bad.append(f"messages.{i}: role {role!r}")
            if i and msgs[i - 1].get("role") == role:
                bad.append(f"messages.{i}: two {role} messages in a row")
            blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
            if not isinstance(blocks, list) or not blocks:
                bad.append(f"messages.{i}: empty content")
                continue
            if role == "user":
                results = [x.get("tool_use_id") for x in blocks if x.get("type") == "tool_result"]
                if pending and sorted(results) != sorted(pending):
                    bad.append(f"messages.{i}: tool_use ids {pending} need their tool_result blocks "
                               f"in this message, found {results}")
                if not pending and results:
                    bad.append(f"messages.{i}: tool_result without a tool_use before it")
                kinds = [x.get("type") for x in blocks]
                if results and kinds[:len(results)] != ["tool_result"] * len(results):
                    bad.append(f"messages.{i}: the tool results must come first, before any text")
                pending = []
            for j, x in enumerate(blocks):
                t = x.get("type")
                if t == "text" and not x.get("text"):
                    bad.append(f"messages.{i}.content.{j}: text blocks must be non-empty")
                elif t == "tool_use":
                    if role != "assistant":
                        bad.append(f"messages.{i}.content.{j}: tool_use in a user message")
                    if not ID.match(str(x.get("id"))) or not isinstance(x.get("input"), dict):
                        bad.append(f"messages.{i}.content.{j}: tool_use id or input")
                    pending.append(x.get("id"))
                elif t == "tool_result":
                    if not ID.match(str(x.get("tool_use_id"))):
                        bad.append(f"messages.{i}.content.{j}: tool_use_id")
                elif t in ("thinking", "redacted_thinking"):
                    if role != "assistant":
                        bad.append(f"messages.{i}.content.{j}: thinking in a user message")
                elif t == "image":
                    src = x.get("source") or {}
                    try:
                        ok = (src.get("type") == "base64" and src.get("media_type") in
                              ("image/png", "image/jpeg", "image/gif", "image/webp")
                              and "\n" not in src["data"] and base64.b64decode(src["data"], validate=True))
                    except (KeyError, ValueError, TypeError):
                        ok = False
                    if not ok:
                        bad.append(f"messages.{i}.content.{j}: image source")
                elif t not in ("text",):
                    bad.append(f"messages.{i}.content.{j}: block type {t!r}")
            if role == "assistant" and any(k in m for k in ("tool_calls",)):
                bad.append("OpenAI tool_calls")
        return bad

    def binding(self, b):
        """The history-editing check: each thinking block sent back must be unchanged and see the
        same conversation before it as when it was produced."""
        for i, m in enumerate(b["messages"]):
            if m["role"] != "assistant" or not isinstance(m["content"], list):
                continue
            for j, x in enumerate(m["content"]):
                if x.get("type") != "thinking":
                    continue
                kept = self.signed.get(x.get("signature"))
                if kept is None or kept[0] != x.get("thinking"):
                    return (f"messages.{i}.content.{j}: `thinking` or `redacted_thinking` blocks in the latest "
                            "assistant message cannot be modified. These blocks must remain as they were in "
                            "the original response.")
                if kept[1] != self.conversation_key(b, i):
                    return (f"messages.{i}.content.{j}: Invalid `signature` in `thinking` block. The block is "
                            "bound to a different conversation. Remove the block, or set "
                            "`thinking.block_binding.prefix_mismatch_behavior` to \"drop_block\".")
        return None

    @staticmethod
    def conversation_key(b, upto):
        tools = sorted(strip_cc(b.get("tools") or []), key=lambda t: t.get("name", ""))
        return hashlib.sha256(canon([tools, b.get("system"), b["messages"][:upto]]).encode()).hexdigest()

    @staticmethod
    def blocks(b):
        out = list(b.get("tools") or [])
        out += b["system"] if isinstance(b.get("system"), list) else ([b["system"]] if b.get("system") else [])
        for m in b.get("messages") or []:
            c = m.get("content")
            out += [{"role": m.get("role"), "text": c}] if isinstance(c, str) else [dict(x, _role=m.get("role")) for x in c]
        return out

    def usage(self, b):
        """input_tokens / cache_creation_input_tokens / cache_read_input_tokens, as the API counts them."""
        items = self.blocks(b)
        cum, keys, h = [0], [], hashlib.sha256()
        for x in items:
            h.update(canon(x).encode())
            keys.append(h.copy().hexdigest())
            cum.append(cum[-1] + tokens(x))
        marks = [i for i, x in enumerate(items) if "cache_control" in x]
        if "cache_control" in b and items:
            marks.append(len(items) - 1)
        read = max((cum[i + 1] for i, k in enumerate(keys) if k in self.cache), default=0)
        written = 0
        for i in marks:
            if cum[i + 1] >= MIN_CACHE:
                self.cache.add(keys[i])
                written = max(written, cum[i + 1] - read)
        total = cum[-1]
        return {"input_tokens": total - read - written, "cache_creation_input_tokens": written,
                "cache_read_input_tokens": read}

    # --- answers ----------------------------------------------------------------------------

    def handler(self):
        stand = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send_json(self, code, obj, hdrs=None):
                out = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.send_header("request-id", "req_stand")
                for k, v in (hdrs or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(out)

            def error(self, code, kind, message, hdrs=None, error_code=None):
                err = {"type": kind, "message": message}
                if error_code:
                    err["details"] = {"error_code": error_code}
                self.send_json(code, {"type": "error", "error": err, "request_id": "req_stand"}, hdrs)

            def do_GET(self):
                if self.path.rstrip("/") == "/v1/models":
                    self.send_json(200, {"data": [{"type": "model", "id": "claude-sonnet-5-5",
                                                   "max_input_tokens": 1000000}], "has_more": False})
                else:
                    self.error(404, "not_found_error", "Not found")

            def do_POST(self):
                hdrs = {k.lower(): v for k, v in self.headers.items()}
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path != "/v1/messages":
                    return self.error(404, "not_found_error", f"no route {self.path}")
                try:
                    b = json.loads(raw)
                except ValueError:
                    return self.error(400, "invalid_request_error", "body is not JSON")
                with stand.lock:
                    stand.requests.append({"headers": hdrs, "body": b})
                    bad = stand.check(hdrs, b)
                    if bad:
                        stand.problems += bad
                        return self.error(400, "invalid_request_error", "; ".join(bad))
                    why = stand.binding(b)
                    if why:
                        return self.error(400, "invalid_request_error", why)
                    step = stand.script.pop(0) if stand.script else {"text": "OK."}
                    if step.get("http"):
                        return self.error(step["http"], step.get("type", "api_error"),
                                          step.get("message", "scripted error"), step.get("headers"), step.get("code"))
                    usage = stand.usage(b)
                    stand.n += 1
                    content = stand.content(step, b)
                out = sum(tokens(x) for x in content) + (20 if step.get("think") else 0)
                stop = step.get("stop") or ("refusal" if step.get("refusal") else
                                            "tool_use" if step.get("tools") else "end_turn")
                details = ({"type": "refusal", "category": step["refusal"], "explanation": "scripted"}
                           if step.get("refusal") else None)
                if not b.get("stream"):
                    return self.send_json(200, {"id": f"msg_{stand.n}", "type": "message", "role": "assistant",
                                                "model": b["model"], "content": content, "stop_reason": stop,
                                                "stop_sequence": None, "stop_details": details,
                                                "usage": dict(usage, output_tokens=out)})
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()

                def ev(kind, data):
                    self.wfile.write(f"event: {kind}\ndata: {json.dumps(dict(data, type=kind))}\n\n".encode())
                    self.wfile.flush()

                ev("message_start", {"message": {"id": f"msg_{stand.n}", "type": "message", "role": "assistant",
                                                 "content": [], "model": b["model"], "stop_reason": None,
                                                 "stop_sequence": None, "usage": dict(usage, output_tokens=1)}})
                ev("ping", {})
                for i, x in enumerate(content):
                    if x["type"] == "thinking":
                        ev("content_block_start", {"index": i, "content_block": {"type": "thinking", "thinking": "",
                                                                                 "signature": ""}})
                        ev("content_block_delta", {"index": i, "delta": {"type": "thinking_delta",
                                                                          "thinking": x["thinking"]}})
                        ev("content_block_delta", {"index": i, "delta": {"type": "signature_delta",
                                                                          "signature": x["signature"]}})
                    elif x["type"] == "text":
                        ev("content_block_start", {"index": i, "content_block": {"type": "text", "text": ""}})
                        words = re.findall(r"\S+\s*", x["text"])
                        for w in words:
                            ev("content_block_delta", {"index": i, "delta": {"type": "text_delta", "text": w}})
                        if step.get("stream_error"):
                            ev("error", {"error": {"type": step["stream_error"], "message": "Overloaded"}})
                            return
                    elif x["type"] == "tool_use":
                        ev("content_block_start", {"index": i, "content_block": {"type": "tool_use", "id": x["id"],
                                                                                 "name": x["name"], "input": {}}})
                        # (a tool that takes nothing: one empty piece and no more, as the real API sends it)
                        js = json.dumps(x["input"]) if x["input"] else ""
                        ev("content_block_delta", {"index": i, "delta": {"type": "input_json_delta", "partial_json": ""}})
                        for k in range(0, len(js), 7):
                            ev("content_block_delta", {"index": i, "delta": {"type": "input_json_delta",
                                                                              "partial_json": js[k:k + 7]}})
                    else:  # a block of a type the chat does not know ("odd" in the script)
                        ev("content_block_start", {"index": i, "content_block": x})
                    ev("content_block_stop", {"index": i})
                ev("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None, "stop_details": details},
                                     "usage": dict(usage, output_tokens=out)})
                ev("message_stop", {})

        return H

    def content(self, step, b):
        out = []
        if step.get("think"):
            # display "omitted" (the default on current models): the text is empty, the signature is not
            sig = "sig" + hashlib.sha256(f"{self.n}{canon(b['messages'])}".encode()).hexdigest()[:40]
            self.signed[sig] = ("", self.conversation_key(b, len(b["messages"])))
            out.append({"type": "thinking", "thinking": "", "signature": sig})
        if step.get("text"):
            out.append({"type": "text", "text": step["text"]})
        for k, (name, args) in enumerate(step.get("tools") or []):
            out.append({"type": "tool_use", "id": f"toolu_{self.n:02d}{k}", "name": name, "input": args})
        if step.get("odd"):
            out.append({"type": step["odd"], "id": f"odd_{self.n:02d}"})
        return out
