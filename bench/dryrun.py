#!/usr/bin/env python3
"""OSYR — one family's conversation with a scripted model (bench/scripted_model.py) instead of a real one: proves
that a family loads, that its setup is made, that its checks run, and that a correct trajectory passes them.
No model server is started (the owner needs the VPS's CPU).

    bench/dryrun.py FAMILY_ID SCRIPT.json [--variant N] [--port P] [--tasks DIR] [--out DIR] [--show]

SCRIPT is what bench/scripted_model.py reads: one list of steps per user turn, a step being
{"call": NAME, "args": {...}}, {"shell": "command"} or {"say": "text"}. The image root is
$OSYR_SANDBOX_ROOT, or ~/osyr/build/output/target when that is not set. Prints the verdict; --show also prints the
conversation (calls and their results, shortened). Exit 0 when the variant passes.
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("family")
    ap.add_argument("script")
    ap.add_argument("--variant", type=int, default=0)
    ap.add_argument("--port", type=int, default=18931)
    ap.add_argument("--tasks", default=os.path.join(HERE, "wordings"))
    ap.add_argument("--out")
    ap.add_argument("--show", action="store_true")
    o = ap.parse_args()
    env = dict(os.environ)
    env.setdefault("OSYR_SANDBOX_ROOT", os.path.expanduser("~/osyr/build/output/target"))
    out = o.out or tempfile.mkdtemp(prefix="dryrun-")
    label = f"dry-{o.family}-{o.variant}-{int(time.time() * 1000)}"
    model = subprocess.Popen([sys.executable, os.path.join(HERE, "scripted_model.py"), str(o.port), o.script,
                              os.path.join(out, label + ".model.jsonl")])
    try:
        time.sleep(0.8)
        if model.poll() is not None:
            print(f"the scripted model did not start (port {o.port} taken?)")
            return 2
        run = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--server", f"127.0.0.1:{o.port}",
                              "--tasks", o.tasks, "--only", o.family, "--first", str(o.variant), "--variants", "1",
                              "--runs", "1", "--label", label, "--out", out], env=env, capture_output=True, text=True,
                             timeout=900)
    finally:
        model.terminate()   # only the process started here
        model.wait()
    runs = [p for p in glob.glob(os.path.join(out, label, "runs", "*.json"))
            if os.path.basename(p).startswith(o.family + "-")]
    if not runs:
        print(run.stdout[-2000:], run.stderr[-2000:])
        return 2
    d = json.load(open(runs[0]))
    v, r = d["verdict"], d["result"]
    print(f"{'PASS' if v['pass'] else 'FAIL'} {d['variant']['id']}: failed {v['failed']} unchecked {v.get('unchecked')}"
          + (f" error {r['error'][:500]}" if r.get("error") else ""))
    if o.show or not v["pass"]:
        for m in r.get("messages", []):
            text = m.get("content") if isinstance(m.get("content"), str) else json.dumps(m.get("content"))
            calls = [(c["function"]["name"], c["function"].get("arguments")) for c in m.get("tool_calls") or []]
            print(f"  {m.get('role')}: {(text or '')[:400]!r}" + (f" calls {calls}" if calls else ""))
    if not o.out:
        shutil.rmtree(out, ignore_errors=True)
    return 0 if v["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
