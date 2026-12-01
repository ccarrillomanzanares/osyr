"""osyr ai usage — the tokens the assistant used, per provider and model.

With an ordinary API key nobody can read the account's real consumption from the
provider (Anthropic, for one, only gives it to an organisation's admin key), so
OSYR counts what it sends itself. The source is the chat's technical log
(~/.local/state/osyr/chat.log, written by osyr-chat): every model answer is a
"reply" event and every look at the screen a "look" event, with the provider,
the model, prompt_tokens (input) and tokens (output). "exact": true marks the
events whose counts are the provider's own (from 1 Dec 2026); before that the
output of a remote model was counted by the pieces of text it streamed, and an
answer that was only a tool call counted 0.

The log is rotated at 512 KB (chat.log -> chat.log.old, and the older one is
lost), so it covers the last few thousand answers: the result says from when.
It counts only what this computer sent through the OSYR chat, not other uses of
the same key. No prices: what a token costs is for the person to decide.
"""
import json
import os
from datetime import date, datetime, timedelta

from .result import Result, fail

LOG = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"),
                   "osyr", "chat.log")
WINDOWS = (1, 7, 30)
SCOPE = ("This counts only what this computer sent through the OSYR assistant, not other uses "
         "of the same API key; the provider's own console shows the whole account.")


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def events(log=None):
    """The reply and look events of the log and its rotated copy, oldest first. Lines
    that are not valid JSON, or have no readable time, are skipped."""
    log = log or LOG
    out = []
    for path in (log + ".old", log):
        try:
            f = open(path, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with f:
            for line in f:
                try:
                    e = json.loads(line)
                    if not isinstance(e, dict) or e.get("event") not in ("reply", "look"):
                        continue
                    e["_when"] = datetime.strptime(e["t"], "%Y-%m-%dT%H:%M:%S")
                except (ValueError, KeyError, TypeError):
                    continue
                out.append(e)
    return out


def is_local(e):
    return e.get("local") is True or e.get("provider") == "local"


def tally(evs, days, today, provider=None):
    """Sums for the last `days` calendar days (today counts as one)."""
    start = today - timedelta(days=days - 1)
    rows, local = {}, {"requests": 0, "input_tokens": 0, "output_tokens": 0}
    for e in evs:
        if e["_when"].date() < start:
            continue
        if provider and (e.get("provider") or "") != provider and not (provider == "local" and is_local(e)):
            continue
        if is_local(e):
            row = local
        else:
            key = (e.get("provider") or "?", e.get("model") or "?")
            row = rows.setdefault(key, {"provider": key[0], "model": key[1], "requests": 0,
                                        "input_tokens": 0, "output_tokens": 0, "approximate": 0})
            if e.get("exact") is not True:
                row["approximate"] += 1
        row["requests"] += 1
        row["input_tokens"] += _int(e.get("prompt_tokens"))
        row["output_tokens"] += _int(e.get("tokens"))
        add_cached(row, e)
    providers =sorted(rows.values(), key=lambda r: (r["provider"], r["model"]))
    return {"days": days, "from": start.isoformat(), "providers": providers, "local": local}


# --- Prompt caching (Claude through its Messages API, from 1 Dec 2026) -------------------
# Its reply events also carry cache_read_input_tokens (input read from the cache, billed at
# a small fraction of the input price) and cache_creation_input_tokens (written to it, a
# little above the input price). Both are already part of prompt_tokens, so "input" stays
# all the input; a row gets these two keys only once a request of it used the cache.

CACHED = (("cache_read_input_tokens", "cache_read_tokens"), ("cache_creation_input_tokens", "cache_write_tokens"))


def add_cached(row, e):
    for src, dst in CACHED:
        n = _int(e.get(src))
        if n:
            row[dst] = row.get(dst, 0) + n


def cached_text(row):
    if not row.get("cache_read_tokens") and not row.get("cache_write_tokens"):
        return ""
    return (f'   (cache: {row.get("cache_read_tokens", 0):,} read, '
            f'{row.get("cache_write_tokens", 0):,} written)')


def label(days):
    return "Today" if days == 1 else f"Last {days} days"


def fmt(row):
    return (f'{row["requests"]:>5} requests   input {row["input_tokens"]:>11,}   '
            f'output {row["output_tokens"]:>9,}')


def usage(args):
    days = getattr(args, "days", None)
    if days is not None and not 1 <= days <= 3650:
        return fail("USAGE", "Use --days with a number of days from 1 to 3650.", {"days": days})
    provider = getattr(args, "provider", None)
    evs = events()
    today = date.today()
    since = evs[0]["_when"] if evs else None
    windows = [tally(evs, n, today, provider) for n in ((days,) if days else WINDOWS)]
    for w in windows:
        w["complete"] = since is not None and since.date() <= date.fromisoformat(w["from"])
    data = {"log": LOG, "since": since.isoformat() if since else None, "windows": windows,
            "provider": provider}

    if not evs:
        return Result(True, "OK", data, SCOPE,
                      text="The assistant has not used any model on this computer yet (the chat log is empty).")
    lines = [f"Tokens used by the OSYR assistant on this computer (from its chat log, which goes back to "
             f"{since:%-d %b %Y %H:%M})" + (f", provider {provider}" if provider else "") + ":"]
    approximate = False
    width = max([len(f'{r["provider"]} {r["model"]}') for w in windows for r in w["providers"]] + [len("local model")])
    for w in windows:
        title = label(w["days"]) + ("" if w["complete"] else f" (the log starts on {since:%-d %b})")
        lines.append("")
        lines.append(title + ":")
        if not w["providers"] and not w["local"]["requests"]:
            lines.append("  nothing")
        for r in w["providers"]:
            lines.append(f'  {(r["provider"] + " " + r["model"]):<{width}}  {fmt(r)}' + cached_text(r)
                         + (f'   ({r["approximate"]} approximate)' if r["approximate"] else ""))
            approximate = approximate or r["approximate"] > 0
        if w["local"]["requests"]:
            lines.append(f'  {"local model":<{width}}  {fmt(w["local"])}   (on this computer: free)')
    if approximate:
        lines.append("")
        lines.append("Approximate: logged by an older OSYR, which counted a remote model's output by the pieces "
                     "of text it sent (and an answer that only called a tool as 0): lower than real.")
    lines.append("")  # the hint (SCOPE) follows
    return Result(True, "OK", data, SCOPE, text="\n".join(lines))


def register(sub):
    u = sub.add_parser("usage", help="tokens the assistant used, per provider and model (today, 7 and 30 days)")
    u.add_argument("--days", type=int, help="only the last N days (today counts as one)")
    u.add_argument("--provider", help="only this provider (a name from: osyr ai list)")
    u.set_defaults(func=usage)
