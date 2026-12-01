"""osyr ai usage — the tokens the assistant used, per provider and model.

With an ordinary API key nobody can read the account's real consumption from the
provider (Anthropic, for one, only gives it to an organisation's admin key), so
OSYR counts what it sends itself. Every model answer is a "reply" event of the
chat's technical log (~/.local/state/osyr/chat.log, written by osyr-chat) and every
look at the screen a "look" event, with the provider, the model, prompt_tokens
(input) and tokens (output). "exact": true marks the events whose counts are the
provider's own (from 1 Dec 2026); before that the output of a remote model was
counted by the pieces of text it streamed, and an answer that was only a tool
call counted 0.

The log is rotated at 512 KB (chat.log -> chat.log.old, and the older one is
lost), so it covers only the last few thousand answers. So osyr-chat also adds
each of those events to a daily summary next to it (usage.json, record() below):
one row per day, provider and model, kept for 3 years and never touched by the
log's rotation. The count takes the summary from the moment it was started
("since") and the log for what came before (a computer updated today has only
the log), so nothing is counted twice; the result says how far back it can see.
It counts only what this computer sent through the OSYR chat, not other uses of
the same key. No prices: what a token costs is for the person to decide.
"""
import calendar
import fcntl
import json
import os
import tempfile
from datetime import date, datetime, timedelta

from .result import Result, fail

LOG = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"),
                   "osyr", "chat.log")
KEEP_DAYS = 3 * 366  # the summary keeps about 3 years of days (a few hundred KB at most)
TIME = "%Y-%m-%dT%H:%M:%S"
WINDOWS = (1, 7, 30)
SCOPE = ("This counts only what this computer sent through the OSYR assistant, not other uses "
         "of the same API key; the provider's own console shows the whole account.")


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def summary_path(log=None):
    """The daily summary: usage.json next to the chat log."""
    return os.path.join(os.path.dirname(log or LOG), "usage.json")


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
                    e["_when"] = datetime.strptime(e["t"], TIME)
                except (ValueError, KeyError, TypeError):
                    continue
                out.append(e)
    return out


def is_local(e):
    return e.get("local") is True or e.get("provider") == "local"


# --- Prompt caching (Claude through its Messages API, from 1 Dec 2026) ----------------------------
# Its reply events also carry cache_read_input_tokens (input read from the cache, billed at a small
# fraction of the input price) and cache_creation_input_tokens (written to it, a little above the
# input price). Both are already part of prompt_tokens, so "input" stays all the input. A row (of
# the summary, or of a count) gets cache_read_tokens and cache_write_tokens only once a request of
# it used the cache, so rows written before 1 Dec, without them, still read as no cache at all.

CACHED = (("cache_read_input_tokens", "cache_read_tokens"), ("cache_creation_input_tokens", "cache_write_tokens"))


def cached(e):
    """The cache counts of one logged event, by the names a row uses (only those above zero)."""
    return {dst: _int(e.get(src)) for src, dst in CACHED if _int(e.get(src))}


def add_cached(row, r):
    """Adds the cache counts of a row (or of cached(event)) to another row."""
    for _, k in CACHED:
        if _int(r.get(k)):
            row[k] = _int(row.get(k)) + _int(r.get(k))


# --- The daily summary ----------------------------------------------------------------------------
# {"version": 1, "since": "2026-12-01T20:15:02", "days": {"2026-12-01": [{"provider": "claude",
#  "model": "claude-sonnet-5-5", "local": false, "requests": 3, "input_tokens": 9100,
#  "output_tokens": 310, "exact": 3, "approximate": 0, "cache_read_tokens": 5400,
#  "cache_write_tokens": 2900}, ...], ...}}  (the two cache keys only once a request used the cache)
# "since": the first event it holds (or the first day kept, once older days are dropped).
# Written whole to a temporary file and renamed over the old one, under a lock
# (usage.json.lock), so two chats writing at once both count and a reader never sees half.

def load(path):
    """(summary, None), (None, "missing") or (None, the reason it cannot be read)."""
    try:
        with open(path, encoding="utf-8") as f:
            s = json.load(f)
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError) as e:
        return None, f"{type(e).__name__}: {e}"[:200]
    try:
        datetime.strptime(s["since"], TIME)
        if not isinstance(s["days"], dict):
            raise TypeError("days is not an object")
        for day, rows in s["days"].items():
            date.fromisoformat(day)
            if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                raise TypeError(f"{day} is not a list of rows")
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        return None, f"not a usage summary ({type(e).__name__}: {e})"[:200]
    return s, None


def record(e, path=None):
    """Adds one reply or look event, as osyr-chat logs it, to the daily summary. Never
    raises: the chat goes on if the summary cannot be written. A summary that cannot
    be read is kept as usage.json.bad and a new one started (it says so)."""
    if not isinstance(e, dict) or e.get("event") not in ("reply", "look"):
        return
    path = path or summary_path()
    try:
        when = datetime.strptime(e["t"], TIME)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # released when the file closes
            s, why = load(path)
            if s is None:
                s = {"version": 1, "since": e["t"], "days": {}}
                if why != "missing":
                    os.replace(path, path + ".bad")
                    s["damaged"] = {"at": e["t"], "kept_as": os.path.basename(path) + ".bad", "error": why}
            local = is_local(e)
            key = ("local", "local") if local else (e.get("provider") or "?", e.get("model") or "?")
            rows = s["days"].setdefault(when.date().isoformat(), [])
            row = next((r for r in rows if (r.get("provider"), r.get("model")) == key), None)
            if row is None:
                row = {"provider": key[0], "model": key[1], "local": local, "requests": 0,
                       "input_tokens": 0, "output_tokens": 0, "exact": 0, "approximate": 0}
                rows.append(row)
            row["requests"] = _int(row.get("requests")) + 1
            row["input_tokens"] = _int(row.get("input_tokens")) + _int(e.get("prompt_tokens"))
            row["output_tokens"] = _int(row.get("output_tokens")) + _int(e.get("tokens"))
            n = "exact" if e.get("exact") is True else "approximate"
            row[n] = _int(row.get(n)) + 1
            add_cached(row, cached(e))
            keep = sorted(s["days"])[-KEEP_DAYS:]
            if len(keep) < len(s["days"]):
                s["days"] = {d: s["days"][d] for d in keep}
                s["since"] = max(s["since"], keep[0] + "T00:00:00")
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".usage-")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(s, f, ensure_ascii=False, separators=(",", ":"))
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, path)
            except BaseException:
                os.unlink(tmp)
                raise
    except (OSError, ValueError, KeyError, TypeError):
        pass


# --- Counting -------------------------------------------------------------------------------------

def sources(log=None):
    """What there is to count: (log events, summary or None, why the summary is missing).
    Log events at or after the summary's "since" are left out: the summary has them."""
    evs = events(log)
    s, why = load(summary_path(log))
    if s is not None:
        cut = datetime.strptime(s["since"], TIME)
        evs = [e for e in evs if e["_when"] < cut]
    return evs, s, why


def _rows(evs, summary):
    """(day, row) for every log event and every summary row; a log event is a row of one request."""
    for e in evs:
        yield e["_when"].date(), {"provider": e.get("provider"), "model": e.get("model"), "local": is_local(e),
                                  "requests": 1, "input_tokens": _int(e.get("prompt_tokens")),
                                  "output_tokens": _int(e.get("tokens")),
                                  "approximate": 0 if e.get("exact") is True else 1, **cached(e)}
    for day, rows in ((summary or {}).get("days") or {}).items():
        d = date.fromisoformat(day)
        for r in rows:
            yield d, r


def tally(rows, start, end, provider=None):
    """Sums of the rows from day `start` to day `end`, both included."""
    out, local = {}, {"requests": 0, "input_tokens": 0, "output_tokens": 0}
    for day, r in rows:
        if not start <= day <= end:
            continue
        lo = is_local(r)
        if provider and (r.get("provider") or "") != provider and not (provider == "local" and lo):
            continue
        if lo:
            row = local
        else:
            key = (r.get("provider") or "?", r.get("model") or "?")
            row = out.setdefault(key, {"provider": key[0], "model": key[1], "requests": 0,
                                       "input_tokens": 0, "output_tokens": 0, "approximate": 0})
            row["approximate"] += _int(r.get("approximate"))
        for k in ("requests", "input_tokens", "output_tokens"):
            row[k] += _int(r.get(k))
        add_cached(row, r)
    providers = sorted(out.values(), key=lambda r: (r["provider"], r["model"]))
    return {"from": start.isoformat(), "to": end.isoformat(), "providers": providers, "local": local}


def rolling(days, today):
    return {"label": "Today" if days == 1 else f"Last {days} days", "days": days,
            "from": today - timedelta(days=days - 1), "to": today}


def month(first, today):
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    label = ("This month" if first <= today <= last else
             "Last month" if last == today.replace(day=1) - timedelta(days=1) else "Month")
    return {"label": label, "month": f"{first:%Y-%m}", "name": f"{first:%B %Y}", "from": first, "to": min(last, today)}


def cached_text(row):
    if not row.get("cache_read_tokens") and not row.get("cache_write_tokens"):
        return ""
    return (f'   (cache: {row.get("cache_read_tokens", 0):,} read, '
            f'{row.get("cache_write_tokens", 0):,} written)')


def fmt(row):
    return (f'{row["requests"]:>5} requests   input {row["input_tokens"]:>11,}   '
            f'output {row["output_tokens"]:>9,}')


def usage(args):
    days = getattr(args, "days", None)
    want = getattr(args, "month", None)
    if days is not None and not 1 <= days <= 3650:
        return fail("USAGE", "Use --days with a number of days from 1 to 3650.", {"days": days})
    today = date.today()
    first = None
    if want is not None:
        try:
            first = datetime.strptime(want, "%Y-%m").date()
        except ValueError:
            first = None
        if first is None or days is not None or first > today:
            return fail("USAGE", "Use --month with a month that has begun, as 2026-11 (and not with --days).",
                        {"month": want})
    provider = getattr(args, "provider", None)
    evs, summary, why = sources()
    rows = list(_rows(evs, summary))
    starts = [e["_when"] for e in evs[:1]] + ([datetime.strptime(summary["since"], TIME)] if summary else [])
    since = min(starts) if starts else None
    if first:
        spans = [month(first, today)]
    elif days:
        spans = [rolling(days, today)]
    else:
        this = today.replace(day=1)
        spans = [rolling(n, today) for n in WINDOWS] + [month(this, today),
                                                        month((this - timedelta(days=1)).replace(day=1), today)]
    windows = []
    for span in spans:
        w = {k: v for k, v in span.items() if k not in ("from", "to")}
        w.update(tally(rows, span["from"], span["to"], provider))
        w["complete"] = since is not None and since.date() <= span["from"]
        windows.append(w)
    note = None
    if why != "missing" and summary is None:
        note = (f"The daily summary ({summary_path()}) could not be read ({why}): this counts only the chat "
                f"log, which is rotated and loses its oldest lines. The next answer starts a new summary.")
    elif summary and summary.get("damaged"):
        b = summary["damaged"]
        note = (f"The daily summary could not be read on {b.get('at', '?')[:10]} and was started again "
                f"(the damaged copy is {b.get('kept_as', '?')} next to it); before that, only the chat log counts.")
    data = {"log": LOG, "summary": summary_path(), "since": since.isoformat() if since else None,
            "summary_since": summary["since"] if summary else None,
            "log_since": evs[0]["_when"].isoformat() if evs else None,
            "windows": windows, "provider": provider, "note": note}

    if since is None:
        return Result(True, "OK", data, SCOPE,
                      text="The assistant has not used any model on this computer yet (the chat log is empty)."
                      + (f"\n{note}" if note else ""))
    if summary and evs:
        where = f"the chat log, then from {datetime.strptime(summary['since'], TIME):%-d %b} its daily summary"
    elif summary:
        where = "its daily summary, kept for 3 years"
    else:
        where = "its chat log, which keeps only the latest few thousand answers"
    lines = [f"Tokens used by the OSYR assistant on this computer (its records go back to {since:%-d %b %Y %H:%M}: "
             f"{where})" + (f", provider {provider}" if provider else "") + ":"]
    approximate = False
    width = max([len(f'{r["provider"]} {r["model"]}') for w in windows for r in w["providers"]] + [len("local model")])
    for w in windows:
        about = ([w["name"]] if "month" in w else []) + ([] if w["complete"] else [f"the records start on {since:%-d %b}"])
        lines.append("")
        lines.append(w["label"] + (f' ({", ".join(about)})' if about else "") + ":")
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
    if note:
        lines.append("")
        lines.append(note)
    lines.append("")  # the hint (SCOPE) follows
    return Result(True, "OK", data, SCOPE, text="\n".join(lines))


def register(sub):
    u = sub.add_parser("usage", help="tokens the assistant used, per provider and model "
                                     "(today, 7 and 30 days, this month and last month)")
    u.add_argument("--days", type=int, help="only the last N days (today counts as one)")
    u.add_argument("--month", help="only this month, as 2026-11")
    u.add_argument("--provider", help="only this provider (a name from: osyr ai list)")
    u.set_defaults(func=usage)
