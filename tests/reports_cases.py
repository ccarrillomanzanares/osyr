#!/usr/bin/env python3
"""Cases for the tools that read results.jsonl besides bench/report.py (deadkinds, pilot2_gate, method_report):
a row with "error" (the session or the checker failed: verify.error_verdict) is no verdict on the model. It is in no
count and no rate, and each tool says how many rows it left out (12 Dec 2026). The results are made up.

Usage: tests/reports_cases.py     prints the cases that fail; exit code 1 if any.
"""
import json
import os
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))
import deadkinds  # noqa: E402
import method_report  # noqa: E402
import pilot2_gate  # noqa: E402
import report  # noqa: E402
import rowfilter  # noqa: E402

bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(f"{name}: {detail}")


def row(fid, passed, n=0, run=0, error=None, failed=None):
    r = {"id": f"{fid}#{n}", "family": fid, "n": n, "run": run, "pass": passed, "failed": failed or ([] if passed else ["state: x"]),
         "seconds": 5.0, "calls": 2, "asked": 0}
    if error:
        r.update({"pass": False, "failed": [f"error: {error}"], "error": error})
    return r


def folder(rows):
    d = tempfile.mkdtemp(prefix="osyr-reports-")
    with open(os.path.join(d, "results.jsonl"), "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return d


def run_tool(*args):
    p = subprocess.run([sys.executable, "-B", *args], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def main():
    # --- the shared rule, and report.py keeps it
    rows = [row("a-es", True), row("a-es", False, error="session: boom"), row("b-es", False)]
    check("rowfilter errors", len(rowfilter.errors(rows)) == 1)
    check("rowfilter measured", len(rowfilter.measured(rows)) == 2)
    check("report uses the same rule", report.errors(rows) == rowfilter.errors(rows) and report.measured(rows) == rowfilter.measured(rows))
    check("left_out silent at 0", rowfilter.left_out(0) == "")

    # --- deadkinds
    # videos-play: every row an error for model "m" (it is not dead: nothing was measured); notes-add: 1 pass + 4 errors
    # (100 %, not 20 %); mail-send: really dead (0 of 2) plus an error row whose text must not be its failed check
    rows = ([row("videos-play-es", False, n=i, error="session: boom") for i in range(3)]
            + [row("notes-add-es", True, n=0)] + [row("notes-add-es", False, n=i, error="verifier: x") for i in range(1, 5)]
            + [row("mail-send-es", False, n=i) for i in range(2)] + [row("mail-send-es", False, n=2, error="session: late")])
    d = folder(rows)
    data = deadkinds.load([d], {})
    check("deadkinds: error rows are not counted in n", data["notes-add"]["n"] == 1, data["notes-add"])
    check("deadkinds: pass count unchanged", data["notes-add"]["pass"] == 1)
    check("deadkinds: errors counted apart", data["notes-add"]["errors"] == 4 and data["videos-play"]["errors"] == 3)
    check("deadkinds: an all-error kind has no measured row", data["videos-play"]["n"] == 0)
    check("deadkinds: an error line is no failed check", not any(k.startswith("error") for v in data.values() for k in v["failed"]),
          [dict(v["failed"]) for v in data.values()])
    check("deadkinds: a real failure still counts", data["mail-send"]["n"] == 2 and data["mail-send"]["pass"] == 0)
    explained = os.path.join(d, "explained.json")
    with open(explained, "w") as f:
        json.dump({"mail-send": "made up"}, f)
    code, out = run_tool(os.path.join(ROOT, "bench", "deadkinds.py"), f"m={d}", "--explained", explained)
    dead = out.split("## Dead")[1].split("## Low")[0] if "## Dead" in out else out
    check("deadkinds: an all-error kind is not dead", "videos-play" not in dead, dead)
    check("deadkinds: a really dead kind still is", "mail-send" in dead, dead)
    check("deadkinds: a kind with errors but a pass is not dead", "notes-add" not in dead, dead)
    check("deadkinds: prints the rows left out and their kinds",
          "8 rows left out" in out and "videos-play 3" in out and "notes-add 4" in out and "mail-send 1" in out, out[:600])
    check("deadkinds: exit 0 when the dead kind is explained", code == 0, f"{code} {out[-300:]}")
    code, out = run_tool(os.path.join(ROOT, "bench", "deadkinds.py"), f"m={folder([row('x-es', True)])}")
    check("deadkinds: no errors says so", "0 rows left out" in out, out[:300])

    # --- pilot2_gate: rates
    ft = folder([row("f-es", True, n=0), row("f-es", False, n=0, run=1, error="session: x"),   # id f-es#0: 1 of 1
                 row("g-es", False, n=0, error="session: x"),                                    # only errors: out
                 row("h-es", False, n=0)])                                                       # a real 0
    base = folder([row("f-es", False, n=0), row("g-es", True, n=0), row("h-es", False, n=0), row("h-es", False, n=0, run=1, error="s")])
    r_ft, r_base = pilot2_gate.rates([ft]), pilot2_gate.rates([base])
    check("gate: an error row does not lower a rate", r_ft.get("f-es#0") == 1.0, r_ft)
    check("gate: an id with only errors is not rated", "g-es#0" not in r_ft, r_ft)
    check("gate: a real fail is a 0", r_ft.get("h-es#0") == 0.0)
    check("gate: out of the paired comparison", sorted(set(r_ft) & set(r_base)) == ["f-es#0", "h-es#0"], sorted(set(r_ft) & set(r_base)))
    line, only = pilot2_gate.left_out_line("ft", [ft], [base])
    check("gate: says the rows left out", line.startswith("ft: 2 rows"), line)
    check("gate: says the ids that dropped out", "1 ids had only error rows (1 of them asked of the other side" in line, line)
    line, _ = pilot2_gate.left_out_line("base", [base], [ft])
    check("gate: the other side", line.startswith("base: 1 rows left out") and "0 ids" not in line, line)
    line, _ = pilot2_gate.left_out_line("x", [folder([row("a-es", True)])], [ft])
    check("gate: no errors, no line", line == "", line)

    # --- pilot2_gate --not-worse: rule 1 as non-inferiority (docs/TRAINING-ROUND-FIXED.md)
    with tempfile.TemporaryDirectory() as t:
        split = os.path.join(t, "split.json")
        fams = {f"k{i}-es": "heldout" for i in range(12)}
        with open(split, "w") as f:
            json.dump({"families": fams, "kinds": {f"k{i}": {"families": [f"k{i}-es"], "split": "heldout", "app": "a"}
                                                   for i in range(12)}}, f)
        same_ft = folder([row(f"k{i}-es", i % 3 != 0, n=n) for i in range(12) for n in range(4)])
        same_base = folder([row(f"k{i}-es", i % 3 != 0, n=n) for i in range(12) for n in range(4)])
        worse = folder([row(f"k{i}-es", False, n=n) for i in range(12) for n in range(4)])
        gate = os.path.join(ROOT, "bench", "pilot2_gate.py")
        code, out = run_tool(gate, "--ft", same_ft, "--base", same_base, "--split-file", split)
        check("gate: equal is no +10 gain", "1. held out" in out and "all:" in out and "NOT PASSED" in out.split("2.")[0], out[:600])
        code, out = run_tool(gate, "--ft", same_ft, "--base", same_base, "--split-file", split, "--not-worse", "3")
        check("gate --not-worse: equal passes rule 1", "passed" in out.split("2.")[0].split("all:")[1], out[:600])
        code, out = run_tool(gate, "--ft", worse, "--base", same_base, "--split-file", split, "--not-worse", "3")
        check("gate --not-worse: clearly worse fails rule 1", "NOT PASSED" in out.split("2.")[0], out[:600])

    # --- method_report
    def m(task, way, passed, n=0, error=None):
        return row(f"method-{task}-{way}-es", passed, n=n, error=error)
    d = folder([m("t1", "person", True), m("t1", "person", False, n=1, error="session: x"), m("t1", "person", True, n=2),
                m("t1", "backend", False, n=0), m("t2", "backend", False, n=0, error="session: y")])
    t = method_report.summary([d])
    c = t["t1"]["person"]
    check("method: errors out of n", c["n"] == 2 and c["passed"] == 2 and c["pass_rate"] == 1.0, c)
    check("method: a real fail counts", t["t1"]["backend"]["n"] == 1 and t["t1"]["backend"]["pass_rate"] == 0.0)
    check("method: an all-error task has no cell", "t2" not in t, list(t))
    code, out = run_tool(os.path.join(ROOT, "bench", "method_report.py"), d)
    check("method: prints the rows left out", "2 rows left out" in out, out[-300:])
    code, out = run_tool(os.path.join(ROOT, "bench", "method_report.py"), d, "--json")
    check("method: --json stays JSON on stdout", code == 0, out[:200])

    for b in bad:
        print("FAIL", b)
    print(f"reports cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
