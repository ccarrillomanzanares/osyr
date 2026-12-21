"""claude — Anthropic's own Messages API (POST /v1/messages), with prompt caching.

Why: Anthropic's OpenAI-compatible layer does not cache prompts, and every request of a
conversation resends all of it (tools, system prompt, every turn and tool result): almost
all the cost was input tokens. The Messages API caches that prefix: a cache read costs a
twentieth of the input price on Claude Sonnet 5.5 and Opus 5.5 (1 Dec 2026).

Used by osyr-chat and look.py when ai.messages_api(p) is true: the provider is
api.anthropic.com (or has "api": "anthropic" in ai.json, as the tests' stand-in does), and
not "api": "openai" (the way back to the OpenAI-compatible layer, without a new image).

The chat keeps its history in the OpenAI shape (system, user, assistant with tool_calls,
tool). This module turns it into Messages blocks at request time. What Claude answered is
kept whole on its assistant message, under "anthropic_content" (thinking blocks with their
signatures, text, tool_use), and sent back unchanged: the API requires thinking blocks to
come back as they were, and an unchanged prefix is what the cache matches.

Caching: two breakpoints. One on the system prompt, which caches tools + system (the same
in every conversation: a new conversation within 5 minutes reads it too); one on the last
block of the last message, which caches the whole conversation so far for the next request
of the turn and the next turn. Entries last 5 minutes from their last use.

Standard library only (the image has no anthropic SDK): the wire format is the documented
one, https://platform.claude.com/docs/en/api/messages and .../build-with-claude/streaming.
"""
import base64
import json
import re
import time
import urllib.error
import urllib.request

from . import ai as aiconf

# The current API version. The Messages requests here never send temperature, top_p or top_k
# (rejected from 2026-10-21) nor documents or citations, so they are the same under both.
VERSION = "2026-10-21"
MAX_TOKENS = 16000  # thinking counts toward it; only what is generated is billed
# Effort: how much the model thinks. "low" by default: OSYR's turns are short questions
# about the computer with a tool call or two; at low the model skips thinking on simple
# requests (faster first word, fewer output tokens, which cost 5 times input), while from
# medium up it thinks before almost every reply. "effort" in the provider (ai.json) changes
# it: low, medium, high, xhigh, max, or "default" to send none (the model's own default).
EFFORT = "low"
# Cache lifetime 1 hour (2 Dec 2026): a chat often waits more than 5 minutes between
# questions. Writing costs 2x the input price instead of 1.25x; each read refreshes the hour.
CACHE = {"type": "ephemeral", "ttl": "1h"}
RETRIES = 3          # 429 (rate limit), 529 (overloaded) and 5xx: tried again this many times
RETRY_STATUS = (408, 409, 429, 500, 502, 503, 504, 529)
MAX_WAIT = 30        # seconds, whatever retry-after says
THINKING = ("thinking", "redacted_thinking")


class ClaudeError(Exception):
    pass


class APIError(ClaudeError):
    """An error answer from the API: HTTP status, Anthropic's error type and message."""

    def __init__(self, status, kind, message, request_id=None, code=None):
        super().__init__(message)
        self.status, self.type, self.message = status, kind or "error", message or ""
        self.request_id, self.code = request_id, code

    def __str__(self):
        where = f"HTTP {self.status}, " if self.status else ""
        return (f"Claude API: {self.message} ({where}{self.type})"
                + (f" [request {self.request_id}]" if self.request_id else ""))

    @property
    def too_long(self):
        m = self.message.lower()
        return self.type == "request_too_large" or (self.status == 400 and "prompt is too long" in m)

    @property
    def thinking_mismatch(self):
        """A thinking block sent back no longer matches its conversation (something before it
        changed: older turns forgotten, a handover's note) or was altered."""
        m = self.message.lower()
        return self.status == 400 and "thinking" in m and any(
            w in m for w in ("signature", "cannot be modified", "different conversation"))

    @property
    def effort_unsupported(self):
        m = self.message.lower()
        return self.status == 400 and ("effort" in m or "output_config" in m)


class Refusal(ClaudeError):
    """stop_reason "refusal": the model's safety classifiers declined the request."""

    def __init__(self, details=None):
        d = details if isinstance(details, dict) else {}
        self.category, self.explanation = d.get("category"), d.get("explanation")
        why = f" ({self.category})" if self.category else ""
        super().__init__(f"Claude declined to answer this{why}. Ask in another way, "
                         "or use another model with /ai.")


def parse_error(status, raw):
    """APIError from an error answer: {"type": "error", "error": {"type", "message"}, "request_id"}.
    A body that is not that (a proxy's HTML page) is shown as it is, cut short."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw or "")
    try:
        d = json.loads(text)
        err = d.get("error") or {}
        return APIError(status, err.get("type"), err.get("message") or text.strip()[:300],
                        d.get("request_id"), (err.get("details") or {}).get("error_code"))
    except (ValueError, AttributeError):
        return APIError(status, "error", text.strip()[:300] or f"HTTP {status}")


def headers(p):
    h = aiconf.headers(p)  # x-api-key, User-Agent, Content-Type
    h["anthropic-version"] = VERSION
    return h


def endpoint(p):
    return p["url"].rstrip("/") + "/messages"  # https://api.anthropic.com/v1 -> /v1/messages


def effort(p):
    e = str(p.get("effort") or EFFORT).lower()
    return None if e in ("default", "none", "off") or p.get("_no_effort") else e


def safe_id(s):
    """Tool call ids from other models (the local one's "call0") in the form the API takes."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(s or "")) or "call"


def tool_defs(tools):
    """OpenAI function tools -> Messages tools (name, description, input_schema), same order."""
    out = []
    for t in tools:
        f = t.get("function") or t
        out.append({"name": f["name"], "description": f.get("description") or "",
                    "input_schema": f.get("parameters") or {"type": "object", "properties": {}}})
    return out


def _blocks_from_openai(m):
    blocks = [{"type": "text", "text": m["content"]}] if (m.get("content") or "").strip() else []
    for c in m.get("tool_calls") or []:
        fn = c.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except ValueError:
            args = {}
        blocks.append({"type": "tool_use", "id": safe_id(c.get("id")), "name": fn.get("name") or "",
                       "input": args if isinstance(args, dict) else {}})
    return blocks


def convert(history):
    """The chat's history (OpenAI shape) -> (system text, Messages messages). The results of
    one assistant turn's tool calls go together in one user message, as the API asks; a user
    question right after tool results (a turn that stopped there) joins that same message,
    after the results. Stored blocks are reused, never changed: callers copy before marking."""
    system, out = None, []

    def user(blocks):
        if out and out[-1]["role"] == "user":
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": "user", "content": list(blocks)})

    for m in history:
        role = m.get("role")
        if role == "system":
            system = m.get("content") if system is None else system
        elif role == "user":
            content = m.get("content")
            if isinstance(content, list):  # already blocks
                user(content)
            else:
                user([{"type": "text", "text": str(content or "").strip() or "..."}])
        elif role == "assistant":
            blocks = m.get("anthropic_content")
            blocks = list(blocks) if blocks is not None else _blocks_from_openai(m)
            if blocks:
                if out and out[-1]["role"] == "assistant":  # two in a row: never from the chat
                    out[-1]["content"].extend(blocks)
                else:
                    out.append({"role": "assistant", "content": blocks})
        elif role == "tool":
            user([{"type": "tool_result", "tool_use_id": safe_id(m.get("tool_call_id")),
                   "content": str(m.get("content") or "") or "(no output)"}])
    return system, out


def body(history, p, tools=None, stream=True, max_tokens=MAX_TOKENS):
    """The request: system prompt and the conversation, with the two cache breakpoints."""
    system, msgs = convert(history)
    if msgs:
        last = dict(msgs[-1], content=list(msgs[-1]["content"]))
        last["content"][-1] = dict(last["content"][-1], cache_control=CACHE)
        msgs[-1] = last
    b = {"model": p.get("model") or "", "max_tokens": max_tokens}
    if system:
        b["system"] = [{"type": "text", "text": system, "cache_control": CACHE}]
    if tools:
        b["tools"] = tool_defs(tools)
    b["messages"] = msgs
    e = effort(p)
    if e:
        b["output_config"] = {"effort": e}
    if stream:
        b["stream"] = True
    return b


def retry_wait(err, hdrs, attempt):
    """Seconds to wait before trying again, or None if it is not worth it."""
    if err.status not in RETRY_STATUS or attempt >= RETRIES:
        return None
    if str((hdrs or {}).get("x-should-retry", "")).lower() == "false":
        return None
    if err.code == "enforced_spend_limit_reached":  # the monthly spend cap: it keeps failing
        return None
    try:
        return max(0.0, min(MAX_WAIT, float((hdrs or {}).get("retry-after"))))
    except (TypeError, ValueError):
        return float(min(MAX_WAIT, 2 ** attempt))


def post(p, b, on_wait=None, sleep=time.sleep, timeout=600):
    """Sends the request; returns the open response. Busy answers are retried; an error
    answer becomes APIError. A model that does not take effort gets the request without it."""
    attempt = 0
    while True:
        req = urllib.request.Request(endpoint(p), data=json.dumps(b).encode(), headers=headers(p))
        try:
            return urllib.request.urlopen(req, timeout=timeout, context=aiconf.ssl_context(p))
        except urllib.error.HTTPError as e:
            try:
                raw = e.read()
            except OSError:
                raw = b""
            err = parse_error(e.code, raw)
            if err.effort_unsupported and "output_config" in b and not p.get("_no_effort"):
                p["_no_effort"] = True  # an older model: remembered for this session
                b = {k: v for k, v in b.items() if k != "output_config"}
                continue
            wait = retry_wait(err, e.headers, attempt)
            if wait is None:
                raise err from None
            if on_wait:
                on_wait(err, wait)
            sleep(wait)
            attempt += 1


class Reply:
    def __init__(self):
        self.content, self.usage = [], {}
        self.stop_reason = self.stop_details = None
        self.cut = []  # tool calls whose input was cut short (max_tokens): not kept, not run
        self.kinds = []  # the type of every block that came, in order (kept or not): for the log

    @property
    def text(self):
        return "".join(b.get("text") or "" for b in self.content if b.get("type") == "text")

    @property
    def calls(self):
        return [b for b in self.content if b.get("type") == "tool_use"]

    @property
    def lost_call(self):
        """stop_reason tool_use, yet no call that can run and none cut short: the model meant to
        use a tool and nothing will run (on 5 Dec 2026 such answers ended turns in silence)."""
        return self.stop_reason == "tool_use" and not self.calls and not self.cut


def read_stream(lines, on_text=None, on_event=None):
    """The server-sent events of a streamed answer -> Reply. Text is passed to on_text as it
    arrives; thinking is kept (not shown); tool_use input comes as pieces of JSON. on_event gets
    each event's type (a ping too) before it is read, and before its text reaches on_text."""
    rep, blocks, partial, done = Reply(), {}, {}, False
    for raw in lines:
        line = raw.decode("utf-8", "replace").strip() if isinstance(raw, bytes) else raw.strip()
        if not line.startswith("data:"):
            continue
        ev = json.loads(line[5:].strip())
        kind = ev.get("type")
        if on_event:
            on_event(kind)
        if kind == "message_start":
            rep.usage.update((ev.get("message") or {}).get("usage") or {})
        elif kind == "content_block_start":
            blocks[ev["index"]] = dict(ev.get("content_block") or {})
        elif kind == "content_block_delta":
            b, d = blocks.setdefault(ev["index"], {}), ev.get("delta") or {}
            dk = d.get("type")
            if dk == "text_delta":
                b["text"] = (b.get("text") or "") + d.get("text", "")
                if on_text and d.get("text"):
                    on_text(d["text"])
            elif dk == "input_json_delta":
                partial[ev["index"]] = partial.get(ev["index"], "") + d.get("partial_json", "")
            elif dk == "thinking_delta":
                b["thinking"] = (b.get("thinking") or "") + d.get("thinking", "")
            elif dk == "signature_delta":
                b["signature"] = (b.get("signature") or "") + d.get("signature", "")
        elif kind == "content_block_stop":
            i = ev["index"]
            b = blocks.get(i) or {}
            if b.get("type") == "tool_use" and i in partial:
                # (a tool that takes nothing arrives as one empty piece: it is whole, not cut)
                piece = partial.pop(i)
                try:
                    b["input"] = json.loads(piece) if piece.strip() else {}
                except ValueError:
                    b["_cut"] = True
        elif kind == "message_delta":
            d = ev.get("delta") or {}
            rep.stop_reason = d.get("stop_reason") or rep.stop_reason
            rep.stop_details = d.get("stop_details") or rep.stop_details
            rep.usage.update(ev.get("usage") or {})  # cumulative counts
        elif kind == "message_stop":
            done = True
            break
        elif kind == "error":
            err = ev.get("error") or {}
            raise APIError(529 if err.get("type") == "overloaded_error" else 0,
                           err.get("type"), err.get("message") or "error in the answer's stream")
    if not done:
        raise APIError(0, "incomplete_answer", "the answer stopped before it was complete")
    for i in sorted(blocks):
        b = blocks[i]
        rep.kinds.append(str(b.get("type") or "?"))
        if b.get("type") == "text" and not b.get("text"):
            continue  # an empty text block is rejected when sent back
        if b.get("type") == "tool_use" and (b.get("_cut") or i in partial):
            rep.cut.append(b.get("name"))
            continue
        rep.content.append(b)
    return rep


def counts(usage):
    """The answer's tokens for the chat log: prompt_tokens is all the input (uncached, written
    to the cache and read from it), as other providers report it; the cached parts apart."""
    def n(k):
        v = (usage or {}).get(k)
        return v if isinstance(v, int) and v > 0 else 0
    read, write = n("cache_read_input_tokens"), n("cache_creation_input_tokens")
    return {"prompt_tokens": n("input_tokens") + read + write, "tokens": n("output_tokens"),
            "cache_read_input_tokens": read, "cache_creation_input_tokens": write}


def strip_thinking(history):
    """Drops every thinking block kept in the history (text and tool calls stay): the
    documented recovery when the conversation before them changed. Returns how many."""
    n = 0
    for m in history:
        blocks = m.get("anthropic_content")
        if blocks:
            kept = [b for b in blocks if b.get("type") not in THINKING]
            n += len(blocks) - len(kept)
            m["anthropic_content"] = kept
    return n


def describe_image(question, png, p, usage=None, sleep=time.sleep):
    """look.py: one question about a PNG, not streamed, not cached (the image is new each time).
    usage gets prompt_tokens and completion_tokens (and the cache fields) as look.py expects."""
    b = {"model": p.get("model") or "", "max_tokens": 4096, "messages": [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                     "data": base64.b64encode(png).decode()}},
        {"type": "text", "text": question}]}]}
    e = effort(p)
    if e:
        b["output_config"] = {"effort": e}
    with post(p, b, sleep=sleep) as r:
        resp = json.load(r)
    if usage is not None:
        c = counts(resp.get("usage"))
        usage.update(prompt_tokens=c["prompt_tokens"], completion_tokens=c["tokens"],
                     cache_read_input_tokens=c["cache_read_input_tokens"],
                     cache_creation_input_tokens=c["cache_creation_input_tokens"])
    if resp.get("stop_reason") == "refusal":
        raise Refusal(resp.get("stop_details"))
    return "".join(x.get("text") or "" for x in resp.get("content") or [] if x.get("type") == "text").strip()
