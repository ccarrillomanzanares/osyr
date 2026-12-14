"""osyr security — which of OSYR's safe settings hold on this computer (docs/HARDENING-SPEC.md, part A).

osyr security status [CATEGORY] [--all]   a score per category, then what fails (--all: what passes too)
osyr security list                        the checks and the value each expects; nothing is read

It reads and changes nothing, asks for nothing, and runs as the person; with sudo it reads a few more places.
The checks and their probes are in osyr/secchecks.py. A low score is not an error: the command is ok when the
checks ran. The score is settings that hold, not a guarantee that nothing is wrong.
"""
import os

from . import secchecks
from .result import Result, fail

# (the last words of the output: the text of a person's terminal and the hint of the assistant's result are this one)
SUDO_HINT = ("{n} check(s) need administrator rights to be read: the user can run 'sudo osyr security status' "
             "in a terminal to include them (do not run it yourself).")
# (beside the score in the assistant's result: it said "89/100, well protected" from the number alone, 14 Dec 2026)
SCORE_MEANS = ("score: the percent of the settings read that hold (passed of total); the unknown ones are not "
               "counted. It counts settings, it is not a grade of how safe the computer is.")
ORDER = {"fail": 0, "unknown": 1, "na": 2, "pass": 3}
ANCHORS = ("/etc/passwd", "/proc/cmdline")   # a system has at least one of these


def score(passed, failed):
    """Whole percent of the checks that were counted; None when none were (never 100 for nothing)."""
    total = passed + failed
    return None if total == 0 else (200 * passed + total) // (2 * total)


def summarize(results):
    cats = []
    for cid, title in secchecks.CATEGORIES:
        mine = [r for r in results if r["category"] == cid]
        if not mine:
            continue
        p = sum(r["state"] == "pass" for r in mine)
        f = sum(r["state"] == "fail" for r in mine)
        cats.append({"id": cid, "title": title, "passed": p, "total": p + f, "score": score(p, f)})
    p = sum(r["state"] == "pass" for r in results)
    f = sum(r["state"] == "fail" for r in results)
    return {"score": score(p, f), "passed": p, "total": p + f,
            "unknown": sum(r["state"] == "unknown" for r in results),
            "na": sum(r["state"] == "na" for r in results),
            "as_root": os.geteuid() == 0, "categories": cats}


def line(r):
    text = f"- {r['title']} ({r['id']}): "
    if r["state"] == "fail":
        return text + f"expected {r['expected']}, found {r['found']}. {r['fix']}"
    return text + r["found"]


MADE_UP = ("These values come from a made-up tree (OSYR_SEC_ROOT), not from this computer.")


def report(s, shown, all_, category=None, made_up=False):
    pct = lambda v: "-" if v is None else f"{v}%"
    if category:   # (a part is never worded as the whole computer's score)
        title = dict(secchecks.CATEGORIES)[category]
        lines = [f"Safety settings that hold in one part only, {title} (not the whole computer): {s['passed']} of "
                 f"{s['total']} ({pct(s['score'])}). This counts settings, it is not a guarantee."]
    else:
        lines = [f"Safety settings that hold: {s['passed']} of {s['total']} ({pct(s['score'])}). "
                 "This counts settings, it is not a guarantee."]
    if made_up:
        lines.insert(0, MADE_UP)
    for c in s["categories"]:
        lines.append(f"  {c['title']}: {c['passed']} of {c['total']} ({pct(c['score'])})")
    for state, head in (("fail", "Not as expected:"), ("unknown", "Could not be read:"),
                        ("na", "Do not apply to this computer:"), ("pass", "Hold:")):
        rows = [r for r in shown if r["state"] == state]
        if rows and (state in ("fail", "unknown") or all_):
            lines.append(head)
            lines += [line(r) for r in rows]
    return "\n".join(lines)


def status(args):
    category = getattr(args, "category", None)
    if not any(os.path.exists(secchecks.P(a)) for a in ANCHORS):
        # (a wrong or empty OSYR_SEC_ROOT would read as a computer where everything is missing: it is refused)
        return fail("NO_SYSTEM", hint="There is no system to read here: neither /etc/passwd nor /proc/cmdline is "
                                      "there. If OSYR_SEC_ROOT is set, it names a folder that is not a system's.")
    made_up = bool(secchecks.root())
    results, errors = secchecks.run(category)
    s = summarize(results)
    shown = sorted(results, key=lambda r: ORDER[r["state"]]) if args.all else \
        sorted([r for r in results if r["state"] != "pass"], key=lambda r: ORDER[r["state"]])
    # (the list the model reads is cut at 4,000 characters: what passes is only counted unless --all asks for it)
    data = {**s, "score_means": SCORE_MEANS, "category": category, "made_up": made_up, "checks": shown}
    r = Result(True, "OK", data, hint=SUDO_HINT.format(n=s["unknown"]) if s["unknown"] and not s["as_root"] else None,
               text=report(s, shown, args.all, category, made_up))
    # the trace: counts and ids only, never a value found
    r.trace = f"score={s['score']} failed={s['total'] - s['passed']} unknown={s['unknown']}" + \
        (" made_up=1" if made_up else "") + "".join(f" error={i}:{c}" for i, c in errors)
    return r


def listing(args):
    checks = [secchecks.describe(c) for c in secchecks.CHECKS]
    lines = []
    for cid, title in secchecks.CATEGORIES:
        lines.append(f"{title}:")
        lines += [f"- {c['title']} ({c['id']}): expects {c['expected']}" for c in checks if c["category"] == cid]
    return Result(True, "OK", {"categories": [{"id": c, "title": t} for c, t in secchecks.CATEGORIES], "checks": checks},
                  text="\n".join(lines))


def register(sub):
    p = sub.add_parser("security", help="is this computer set up safely: a score by category and what fails (changes nothing)")
    s = p.add_subparsers(dest="action", required=True)
    st = s.add_parser("status", help="the safety settings that hold and the ones that do not")
    st.add_argument("category", nargs="?", choices=secchecks.category_ids(), help="only this category")
    st.add_argument("--all", action="store_true", help="list the checks that pass too")
    st.set_defaults(func=status)
    s.add_parser("list", help="the checks and the value each expects (reads nothing)").set_defaults(func=listing)
