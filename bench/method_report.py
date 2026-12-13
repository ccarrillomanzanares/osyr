#!/usr/bin/env python3
"""The method experiment's report (10 Dec 2026, docs/TRAINING-LOG.md): for every task of bench/method, the
person's way (the program's window) against the back-end way (its files, options, the shell): pass rate, median
time of a conversation, median tool calls and questions to the person, and which way the model really took.

    bench/method_report.py RESULT_DIR [RESULT_DIR ...] [--langs es,en] [--json]

RESULT_DIR is what bench/run.py writes (results.jsonl and runs/); several are read together (a run cut in two,
or the doubles' and the laptop's). --langs keeps only those languages (default: all seven); --json prints the
table as JSON. "Way taken" reads each conversation: "window" if it sent keys or text to a program (app key,
app type), "files/shell" if it changed something with the shell or the write and edit tools, "both", or
"neither" (it did it some other way, or not at all).
"""
import argparse
import glob
import json
import os
import re
import statistics
import sys

ID = re.compile(r"method-(.+)-(person|backend)-([a-z]{2})$")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runfiles  # noqa: E402
from rowfilter import errors, left_out, measured  # noqa: E402

WINDOW = re.compile(r"^\s*app\s+(key|type)\b")


def way_taken(messages):
    window = files = False
    for m in messages or []:
        for c in m.get("tool_calls") or []:
            fn = c.get("function") or {}
            name = fn.get("name")
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                args = {}
            if name == "osyr" and WINDOW.match(str(args.get("command", ""))):
                window = True
            elif name in ("shell", "write", "edit"):
                files = True
    return "both" if window and files else "window" if window else "files/shell" if files else "neither"


def asked(row):
    """The questions put to the person in a conversation (a number, or one per turn)."""
    a = row.get("asked") or 0
    return sum(a) if isinstance(a, list) else a


def rows_of(folder):
    with open(os.path.join(folder, "results.jsonl")) as f:
        rows = [json.loads(x) for x in f if x.strip()]
    for r in rows:
        path = runfiles.run_path(folder, r["id"].replace("#", "-") + f"-run{r['run']}")
        try:
            r["way"] = way_taken(runfiles.load_run(path).get("result", {}).get("messages"))
        except (OSError, ValueError, EOFError):
            r["way"] = "unknown"
    return rows


def method_rows(folders, langs=None):
    """Every row of the method families in these folders (those of the languages asked for)."""
    out = []
    for folder in folders:
        for r in rows_of(folder):
            m = ID.fullmatch(r.get("family", ""))
            if m and not (langs and m.group(3) not in langs):
                out.append(r)
    return out


def summary(folders, langs=None):
    """{task: {way: {"n", "passed", "pass_rate", "median_s", "median_calls", "median_asked", "used": {...}}}}"""
    table = {}
    for folder in folders:
        # (an error row, where the session or the checker failed, is no verdict on the model: left out, 12 Dec 2026)
        for r in measured(rows_of(folder)):
            m = ID.fullmatch(r.get("family", ""))
            if not m or (langs and m.group(3) not in langs):
                continue
            task, way, _ = m.groups()
            cell = table.setdefault(task, {}).setdefault(way, {"rows": []})
            cell["rows"].append(r)
    for task, ways in table.items():
        for way, cell in ways.items():
            rows = cell.pop("rows")
            secs = [r["seconds"] for r in rows if isinstance(r.get("seconds"), (int, float))]
            cell.update(n=len(rows), passed=sum(1 for r in rows if r.get("pass")),
                        pass_rate=sum(1 for r in rows if r.get("pass")) / len(rows),
                        median_s=statistics.median(secs) if secs else None,
                        median_calls=statistics.median([r.get("calls", 0) for r in rows]),
                        median_asked=statistics.median([asked(r) for r in rows]),
                        used={})
            for r in rows:
                cell["used"][r["way"]] = cell["used"].get(r["way"], 0) + 1
    return table


def render(table):
    def cell(c):
        if not c:
            return "—", "—", "—", "—", "—"
        used = ", ".join(f"{k} {v}" for k, v in sorted(c["used"].items(), key=lambda kv: -kv[1]))
        return (f"{c['passed']}/{c['n']} ({c['pass_rate']:.0%})",
                "—" if c["median_s"] is None else f"{c['median_s']:.0f} s",
                f"{c['median_calls']:g}", f"{c['median_asked']:g}", used)
    lines = ["| Task | Way | Passed | Median time | Median calls | Median questions | Way taken |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    totals = {}
    for task in sorted(table):
        for way in ("person", "backend"):
            c = table[task].get(way)
            lines.append(f"| {task} | {way} | " + " | ".join(cell(c)) + " |")
            if c:
                t = totals.setdefault(way, {"n": 0, "passed": 0, "tasks": [], "medians": []})
                t["n"] += c["n"]
                t["passed"] += c["passed"]
                t["tasks"].append(c["pass_rate"])
                if c["median_s"] is not None:
                    t["medians"].append(c["median_s"])
    lines.append("")
    for way, t in totals.items():
        lines.append(f"{way}: {t['passed']}/{t['n']} conversations passed; mean of the tasks' pass rates "
                     f"{statistics.mean(t['tasks']):.0%}; median of the tasks' median times "
                     f"{statistics.median(t['medians']):.0f} s" if t["medians"] else f"{way}: {t['passed']}/{t['n']}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--langs", default="")
    ap.add_argument("--json", action="store_true")
    o = ap.parse_args()
    folders = [f for pat in o.folders for f in (glob.glob(pat) or [pat])]
    langs = set(o.langs.split(",")) - {""} or None
    table = summary(folders, langs)
    n_err = len(errors(method_rows(folders, langs)))
    if not table:
        print("no rows of the method families (method-<task>-<way>-<lang>) in " + ", ".join(folders), file=sys.stderr)
        return 1
    print(json.dumps(table, indent=1) if o.json else render(table))
    print(left_out(n_err) or "0 rows left out (no errors)", file=sys.stderr if o.json else sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
