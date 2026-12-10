"""osyr doc — the OSYR help by topic, for the agent and for the person.

The source is the same as for Super+F1 and help.html (/usr/share/osyr/help.md):
each "## ..." section is a topic. Given words, it returns the closest sections
(words in common, the title counts three times), trimmed to fit in ~1,000
tokens. Without words, the list of topics.

"osyr doc changes [vX.Y.Z]" (or "version") is apart: the installed version and what it brought,
from /usr/share/osyr/changes.md (scripts/changes-md.py writes it from the site's changelog).

A section may end with a hidden line "<!-- search: words -->": more words that
find it (other ways to say it, and in Spanish), counted like the body's and
never shown (osyr-help and help.html skip it too).
"""
import os
import re

from .result import Result, fail

HELP = os.environ.get("OSYR_HELP", "/usr/share/osyr/help.md")
MAX_CHARS = 3000
SEARCH = re.compile(r"(?m)^<!--\s*search:(.*?)-->\s*$")
STOP = set("a an and are as at be by can do does for from how i in is it me my of on or the this "
           "to what when where which with you your".split())


def sections():
    try:
        text = open(HELP, encoding="utf-8").read()
    except OSError:
        return []
    out = []
    for block in re.split(r"(?m)^## ", text)[1:]:
        title, _, body = block.partition("\n")
        extra = " ".join(SEARCH.findall(body))
        out.append((title.strip(), SEARCH.sub("", body).strip(), extra))
    return out


def words(text):
    return {w for w in re.findall(r"[a-z0-9áéíóúñü+-]+", text.lower()) if w not in STOP and len(w) > 1}


def score(query, title, body, extra=""):
    q = words(query)
    if not q:
        return 0
    # The whole query as a phrase among the section's own search words (written for this) weighs more
    # than the same words met in passing in a sentence of some other section ("every day at 8 ..." in the intro)
    phrase = 0
    if len(q) > 1 and " ".join(re.findall(r"[a-z0-9áéíóúñü+-]+", query.lower())) in " ".join(re.findall(r"[a-z0-9áéíóúñü+-]+", extra.lower())):
        phrase = 2
    return 3 * len(q & words(title)) + len(q & (words(body) | words(extra))) + phrase


CHANGES = os.environ.get("OSYR_CHANGES", "/usr/share/osyr/changes.md")
CHANGES_WORDS = ("changes", "changelog", "version")


def versions():
    """[(name, date, text)] from the list of changes the system carries, newest first: the first
    one is the version of the OSYR code installed (the file comes with it)."""
    try:
        text = open(CHANGES, encoding="utf-8").read()
    except OSError:
        return []
    out = []
    for block in re.split(r"(?m)^## ", text)[1:]:
        title, _, body = block.partition("\n")
        name, _, date = title.partition(" — ")
        out.append((name.strip(), date.strip(), body.strip()))
    return out


def changes(args):
    """osyr doc changes [vX.Y.Z]: which version this is, and what it (or the one named) brought."""
    all_ = versions()
    if not all_:
        return fail("DOC_MISSING", "This system does not carry its list of changes; it is at ccmai.org/osyr.",
                    {"file": CHANGES})
    want = next((w.lower().lstrip("v") for w in args.words[1:] if re.fullmatch(r"v?\d+\.\d+(\.\d+)?", w.lower())), None)
    found = next((v for v in all_ if want and v[0].lstrip("v") == want), None)
    if want and not found:
        return Result(True, "DOC_NOT_FOUND", {"installed": all_[0][0], "known": [v[0] for v in all_]},
                      "Say which versions are known; do not invent changes.",
                      text=f"No notes for version {want} here. Known: " + ", ".join(v[0] for v in all_))
    name, date, body = found or all_[0]
    cut = body if len(body) <= MAX_CHARS else body[:MAX_CHARS].rsplit("\n", 1)[0] + "\n(more at ccmai.org/osyr)"
    return Result(True, "OK", {"installed": all_[0][0], "version": name, "date": date, "text": cut,
                               "known": [v[0] for v in all_]},
                  text=f"This is OSYR {all_[0][0]}.\n\n## {name} — {date}\n{cut}")


def doc(args):
    if args.words and args.words[0].lower() in CHANGES_WORDS:
        return changes(args)
    secs = sections()
    if not secs:
        return fail("DOC_MISSING", None, {"file": HELP})
    if not args.words:
        topics = [t for t, _, _ in secs]
        return Result(True, "OK", {"topics": topics},
                      text="Topics:\n" + "\n".join(f"  {t}" for t in topics) + "\nRun: osyr doc <words>")
    query = " ".join(args.words)
    ranked = sorted(((score(query, t, b, x), t, b) for t, b, x in secs), reverse=True)
    best = [(t, b) for s, t, b in ranked if s > 0][:2]
    if not best:
        return Result(True, "DOC_NOT_FOUND", {"query": query, "topics": [t for t, _, _ in secs]},
                      "Nothing about that in the OSYR help: say so, do not invent steps.",
                      text=f'Nothing about "{query}" in the OSYR help.')
    out, used = [], 0
    for t, b in best:
        part = b[:MAX_CHARS - used]
        out.append({"topic": t, "text": part})
        used += len(part)
        if used >= MAX_CHARS:
            break
    return Result(True, "OK", {"query": query, "sections": out},
                  text="\n\n".join(f"## {s['topic']}\n{s['text']}" for s in out))


def register(sub):
    p = sub.add_parser("doc", help="OSYR help by topic: osyr doc <words>")
    p.add_argument("words", nargs="*")
    p.set_defaults(func=doc)
