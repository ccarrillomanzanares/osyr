#!/usr/bin/env python3
"""Runs the benchmark: every variant of every family in its own disposable
session (sandbox/session), with the real osyr-chat and the model given, and
writes the trajectories, the verdicts and the report.

    bench/run.py --model FILE.gguf [options]     starts the image's llama-server with it
    bench/run.py --server HOST:PORT [options]    uses a llama-server that is already running; several,
                                                 separated by commas, run that many variants at once
    bench/run.py --provider URL [options]        the model is a provider (an OpenAI-compatible base
                                                 address), as after /pair: the chat reaches it through
                                                 a model gate and treats it as remote (what the user
                                                 asked to remember is not sent). Its key, header and
                                                 host name: --second-key-file, --second-key-header,
                                                 --second-name

    --tasks DIR      the families (default: bench/tasks)
    --only TEXT      only the families whose id contains TEXT (several, with commas: any of them)
    --split S        train | heldout | dev | all (default all)
    --split-file F   the families' split from F (bench/split-pilot2.json, docs/TRAINING-PILOT2.md) instead of
                     their files: wordings families can then be train, dev or heldout. A family F does not
                     name keeps its own
    --measure-only M  all (default) | skip | only: the measure-only families (fr, ca, de, it, pt) with the rest,
                     left out, or alone (pilot 3 measures them apart, with fewer runs)
    --split-file-only  with --split-file: leave out every family the file does not name (pilot 3 measures and
                     trains pilot 2's split as drawn; families written since are in neither)
    --variants N     variants per family (default 10: the benchmark's own)
    --runs N         times every variant is run (default 3)
    --temperature T  the sampling temperature (default 0); each run has its own seed (run + 1)
    --until-pass     a variant's next run only when no earlier run of it passed (best of --runs samples: the
                     training data, docs/TRAINING-PILOT2.md); a run is started only once the one before it ended
    --label NAME     name of the results folder (default: the model's file name)
    --out DIR        where results folders go (default: build/bench)
    --no-shell       without the shell tool (OSYR_SHELL=0)
    --hint           the teacher's hint (measurement 1, docs/M1-MEASUREMENT.md): the family's written solution as a
                     short plan, added to the system text of every request on its way to the model only (bench/m1.py:
                     the chat never has it; OUT/LABEL/chat-requests.jsonl logs the requests as the chat sent them)
    --osyr-list M    whole (default) | short | absent: the osyr tool's command list as the model reads it, changed on
                     the way to the model only (bench/m1.py); the chat, its checks and its guard are the image's
    --env OSYR_X=V   one more variable for the chat inside (several allowed), to compare two ways of
                     the same code: OSYR_FALKEN_APPS=0 runs without the Falken applications
    --write          with the write and edit tools (OSYR_WRITE=1)
    --threads N      llama-server threads with --model (default 4)
    --minutes N      time limit of one variant (default 12)
    --jobs N         variants at once (default 1): with --model, that many model servers, each with
                     its --threads; with --provider, that many conversations (and requests) at
                     once on it
    --second URL     a second model for ask_server: an OpenAI-compatible base address, reached
                     from the session through a model gate (sandbox/modelgate.py)
    --second-key-file F, --second-key-header H, --second-name HOST   its key, the header the key
                     goes in, and its host name when URL is a loopback address with TLS

Results: OUT/LABEL/results.jsonl (one line per variant and run), OUT/LABEL/runs/
(the full trajectory of each) and OUT/LABEL/report.md. A run that is repeated
with the same label goes on where it stopped.

The sampling is fixed: temperature 0 and one seed per run. See
docs/BENCH-TASK-FORMAT.md for the format and the scores.
"""
import argparse
import atexit
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "sandbox"))
sys.path.insert(0, HERE)      # first: sandbox/ has a report.py of its own
import families  # noqa: E402
import modelgate  # noqa: E402
import relay  # noqa: E402
import report  # noqa: E402
import runfiles  # noqa: E402
import verify  # noqa: E402

TARGET = os.path.join(ROOT, "build", "output", "target")
SCENARIO = os.path.join(ROOT, "tests", "doubles", "laptop.json")


def merge(base, patch):
    """'patch' over 'base': tables are merged, anything else is replaced."""
    if isinstance(base, dict) and isinstance(patch, dict):
        out = dict(base)
        for k, v in patch.items():
            out[k] = merge(base.get(k), v)
        return out
    return patch


def start_server(model, threads, log, slots="slots"):
    """The image's llama-server on a free local port, as tests/run.py starts it."""
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    flags = open("/proc/cpuinfo").read()
    variant = "haswell" if " avx2" in flags else "sandybridge" if " avx" in flags else "x64"
    slots = os.path.join(os.path.dirname(log), os.path.basename(log).replace("llama-server", "slots").replace(".log", ""))
    os.makedirs(slots, exist_ok=True)
    env = dict(os.environ, GGML_BACKEND_PATH=f"{TARGET}/usr/lib/ggml/libggml-cpu-{variant}.so")
    cmd = [f"{TARGET}/lib/ld-linux-x86-64.so.2", "--library-path", f"{TARGET}/usr/lib:{TARGET}/lib",
           f"{TARGET}/usr/bin/llama-server", "-m", model, "--host", "127.0.0.1", "--port", str(port),
           "-c", "8192", "-t", str(threads), "-np", "1", "--jinja",
           # the chat saves the fixed prompt it has read and restores it in the next session
           "--slot-save-path", slots]
    proc = subprocess.Popen(cmd, env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT)
    end = time.time() + 600
    while time.time() < end:
        if proc.poll() is not None:
            raise SystemExit(f"llama-server ended: see {log}")
        try:
            if urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=3).status == 200:
                return proc, port
        except OSError:
            time.sleep(1)
    proc.kill()
    raise SystemExit("llama-server did not come up in ten minutes")


# The sessions' folders not yet removed: a run stopped by a signal removes them at exit (worker threads never reach
# their finally then). Before, stopped runs left thousands of /tmp/osb-* behind (9 Dec 2026).
LIVE_WORK = set()


@atexit.register
def _remove_live_work():
    for work in list(LIVE_WORK):
        shutil.rmtree(work, ignore_errors=True)


def _terminated(signum, _frame):
    _remove_live_work()
    os._exit(128 + signum)


def one(variant, run, host, port, opts):
    """Runs one variant in a session. Returns what the driver wrote, or a stub if it wrote nothing."""
    work = tempfile.mkdtemp(prefix="osb-", dir="/tmp")   # short: a socket's path has a length limit
    LIVE_WORK.add(work)
    share = os.path.join(work, "share")
    os.makedirs(share)
    try:
        with open(SCENARIO) as f:
            scenario = json.load(f)
        setup = variant.get("setup", {})
        scenario = merge(scenario, setup.get("machine", {}))
        scenario["sysfs"] = merge(scenario.get("sysfs", {}), setup.get("sysfs", {}))
        with open(os.path.join(share, "scenario.json"), "w") as f:
            json.dump(scenario, f)
        with open(os.path.join(share, "variant.json"), "w") as f:
            json.dump(dict(variant, timeout=opts.minutes * 60 - 60), f, ensure_ascii=False)
        for name in ("driver.py", "website.py", "pdf_fixtures.py"):  # driver.py imports them for setup.web and setup.pdf_forms
            shutil.copy(os.path.join(HERE, name), share)
        gate = srv = wire = None
        if port and (getattr(opts, "hint", False) or getattr(opts, "osyr_list", "whole") != "whole"):
            # (measurement 1: the hint and the osyr list are changed on the wire, between the chat and the model)
            import m1
            hint = m1.hint_text(opts.fam_by_id[variant["family"]], variant) if opts.hint else None
            wire = m1.Wire((host, port), hint=hint, osyr_list_mode=opts.osyr_list, slot=port,
                           log=getattr(opts, "wire_log", None))
            host, port = "127.0.0.1", wire.port
        upstream = opts.upstream
        remote = bool(variant.get("remote")) and bool(port) and upstream is None
        if remote:
            # a family that is about what a remote provider is asked and told (`remote = true`, 20 Dec 2026): the
            # model server is reached through the gate as a provider, and the chat has no local server (inside.sh
            # then makes "sandbox" the active provider, which is not local)
            upstream = modelgate.Upstream(f"http://{host}:{port}", None, "Authorization", "", 1, None)
            # (the gate was made for the public sandbox and takes 16 tools: under the remote form the chat sends one
            # more, app_call, and the model would never be offered it)
            upstream.max_tools = 64
        if upstream is not None:   # a provider behind its gate: the second model, or the only one
            gate = modelgate.Gate(os.path.join(work, "model.sock"), upstream, 100).start()
        if port and not remote:
            srv = relay.listen_socket(os.path.join(work, "llama.sock"), host, port)
            threading.Thread(target=relay.serve_forever, args=(srv, (host, port)), daemon=True).start()
        env = ["OSYR_SANDBOX=0", "OSYR_SANDBOX_SKEL=0", f"OSYR_TEMPERATURE={opts.temperature:g}", f"OSYR_SEED={run + 1}",
               "OSYR_DOUBLES_SCENARIO=/run/osyr/share/scenario.json",
               f"OSYR_SHELL={0 if opts.no_shell else 1}", f"OSYR_WRITE={1 if opts.write else 0}"] + list(opts.env) \
            + [f"{k}={v}" for k, v in sorted(variant.get("env", {}).items())]   # (the family's own: OSYR_METHOD)
        # (a home folder with room for the box: osyr box installs nothing with less than 500 MB free; and for the screen
        # recorder, which refuses to start with less than 2 GiB free: 2048 MB made every `screen record start` answer
        # SCREEN_DISK_LOW, 12 Dec 2026. It lives in memory and takes only what is written)
        cmd = [os.path.join(ROOT, "sandbox", "session"), "--minutes", str(opts.minutes), "--home-mb", "4096",
               "--share", share]
        if "system" in scenario:   # an administration task: a whole system to change, and its doubles
            cmd.insert(1, "--system")
        for e in env:
            cmd += ["--env", e]
        cmd += [work, "python3", "/run/osyr/share/driver.py", "/run/osyr/share"]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=opts.minutes * 60 + 60)
        if srv is not None:
            relay.stop(srv)
        if gate is not None:
            gate.close()
        try:
            with open(os.path.join(share, "result.json")) as f:
                res = json.load(f)
        except (OSError, ValueError):
            res = {"id": variant["id"], "finished": False, "messages": [], "asked": [], "before": {}, "after": {},
                   "error": (p.stdout + p.stderr)[-2000:] or f"the session ended with code {p.returncode} and no result"}
        if wire is not None:   # (what the model read that the chat did not send: kept with the run's record)
            res["wire"] = {"hint": wire.hint, "osyr_list": wire.mode, "changed": wire.changed}
        return res
    finally:
        if wire is not None:
            wire.close()
        shutil.rmtree(work, ignore_errors=True)
        LIVE_WORK.discard(work)


def main():
    # a SIGTERM (a timeout, a kill) removes the sessions' folders and ends at once, as it did before (an exit
    # through SystemExit would wait for the worker threads; the sessions die with this process: --die-with-parent)
    signal.signal(signal.SIGTERM, _terminated)
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--model")
    ap.add_argument("--server")
    ap.add_argument("--tasks", default=os.path.join(HERE, "tasks"))
    ap.add_argument("--only", default="")
    ap.add_argument("--split", default="all", choices=("train", "heldout", "dev", "all"))
    ap.add_argument("--split-file")
    ap.add_argument("--split-file-only", action="store_true")
    ap.add_argument("--measure-only", default="all", choices=("all", "skip", "only"))
    ap.add_argument("--variants", type=int, default=families.BENCH_VARIANTS)
    # (variants 0-9 are the benchmark's; training data is drawn from 10 on: --first 10)
    ap.add_argument("--first", type=int, default=0)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--until-pass", action="store_true")
    ap.add_argument("--label")
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "bench"))
    ap.add_argument("--no-shell", action="store_true")
    ap.add_argument("--hint", action="store_true")
    ap.add_argument("--osyr-list", default="whole", choices=("whole", "short", "absent"))
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--minutes", type=int, default=12)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--provider")
    ap.add_argument("--second")
    ap.add_argument("--second-key-file")
    ap.add_argument("--second-key-header", default="Authorization")
    ap.add_argument("--second-name")
    opts = ap.parse_args()
    if sum(map(bool, (opts.model, opts.server, opts.provider))) != 1:
        ap.error("give --model FILE, --server HOST:PORT or --provider URL")
    if opts.provider and opts.second:
        ap.error("--provider is the only model: no --second with it")
    if (opts.hint or opts.osyr_list != "whole") and opts.provider:
        ap.error("--hint and --osyr-list change the requests to a model server (--model or --server), not a provider")

    opts.upstream = None
    if opts.second or opts.provider:
        key = open(opts.second_key_file).read().strip() if opts.second_key_file else None
        opts.upstream = modelgate.Upstream(opts.second or opts.provider, key, opts.second_key_header, "",
                                           opts.jobs if opts.provider else 1, opts.second_name,
                                           {"chat_template_kwargs": {"enable_thinking": False}})
    fams = families.load_all(opts.tasks)
    if opts.split_file:
        try:
            from pilot2_extra import load_split   # with the extra training families, when that file is there
        except ImportError:
            load_split = lambda p: json.load(open(p))
        given = load_split(opts.split_file)["families"]
        if opts.split_file_only:
            fams = [f for f in fams if f["id"] in given]
        for f in fams:
            f["split"] = given.get(f["id"], f["split"])
    if opts.measure_only != "all":
        fams = [f for f in fams if bool(f.get("measure_only")) == (opts.measure_only == "only")]
    fams = [f for f in fams
            if any(t in f["id"] for t in opts.only.split(",")) and opts.split in ("all", f["split"])]
    # The pixel checks need Pillow on THIS machine; without it every one of them used to fail silently (0 % on every exam
    # host since pilot 3, 12 Dec 2026). Stop before the first conversation, not after hours of runs.
    pixel = sorted(f["id"] for f in fams if any(verify.needs_pillow(line) for line in f.get("expect", {}).get("state", [])))
    if pixel:
        try:
            verify.need_pillow()
        except verify.CheckerUnavailable as e:
            ap.error(f"{e}. Families with pixel checks selected: {', '.join(pixel[:8])}{' ...' if len(pixel) > 8 else ''}. "
                     f"Install Pillow (python3-pil) or leave them out with --only")
    # (the box double is in every test session: a family that needs the box is run. 'box' was never in this set, and
    # box-python-script was skipped in every run from 7 to 12 Dec 2026)
    have = {"box"} | ({"shell"} if not opts.no_shell else set())
    have |= {"write"} if opts.write else set()
    have |= {"server"} if opts.second else set()
    skipped = [f["id"] for f in fams if not set(f["needs"]) <= have]
    fams = [f for f in fams if set(f["needs"]) <= have]
    def drawn(f):
        """The family's variants asked for; for training data (--first 10) as many as it has: a family
        with few values runs out of new conversations, and that is not an error there."""
        try:
            return families.variants(f, opts.variants, opts.first)
        except families.FamilyError:
            if not opts.first:
                raise
            out = []
            for n in range(opts.first, opts.first + opts.variants):
                try:
                    out.append(families.variants(f, 1, n)[0])
                except families.FamilyError:
                    break
            print(f"{f['id']}: {len(out)} variants from {opts.first} (no more new conversations)", flush=True)
            return out
    todo = [(r, v) for r in range(opts.runs) for f in fams for v in drawn(f)]
    label = opts.label or os.path.splitext(os.path.basename(opts.model or (opts.server or "provider").replace(":", "-")))[0]
    out = os.path.join(opts.out, label)
    os.makedirs(os.path.join(out, "runs"), exist_ok=True)
    opts.fam_by_id = {f["id"]: f for f in fams}
    # (the requests as the chat sent them, for training data without the hint; not kept for the list alone)
    opts.wire_log = os.path.join(out, "chat-requests.jsonl") if opts.hint else None
    if opts.hint:
        import m1
        bare = sorted(f["id"] for f in fams if m1.hint_text(f) is None)
        print(f"teacher's hint: {len(fams) - len(bare)} families" + (f"; none for (no solution): {', '.join(bare)}"
                                                                    if bare else ""), flush=True)
    results = os.path.join(out, "results.jsonl")
    done = set()
    if os.path.exists(results):
        with open(results) as f:
            done = {(json.loads(x)["run"], json.loads(x)["id"]) for x in f if x.strip()}
    todo = [(r, v) for r, v in todo if (r, v["id"]) not in done]
    print(f"{len(fams)} families, {opts.variants} variants from {opts.first}, {opts.runs} runs: {len(todo)} to run"
          + (f" ({len(done)} already done)" if done else "")
          + (f"; skipped for what they need: {', '.join(skipped)}" if skipped else ""), flush=True)

    procs, servers = [], []
    if opts.model:
        for j in range(opts.jobs):   # one model server per job: each chat wants a server's only slot
            proc, port = start_server(os.path.abspath(opts.model), opts.threads,
                                      os.path.join(out, f"llama-server{j or ''}.log"))
            procs.append(proc)
            servers.append(("127.0.0.1", port))
    elif opts.server:
        for one_server in opts.server.split(","):   # each chat wants a server's only slot
            host, _, port = one_server.strip().rpartition(":")
            servers.append((host or "127.0.0.1", int(port)))
    else:
        servers = [(None, 0)] * opts.jobs
    t0 = time.time()
    lock, queue, count = threading.Lock(), list(todo), [0]
    # --until-pass: what earlier runs gave (from results.jsonl when the run goes on where it stopped)
    ended, passed = set(done), set()
    if opts.until_pass and os.path.exists(results):
        with open(results) as f:
            passed = {json.loads(x)["id"] for x in f if x.strip() and json.loads(x)["pass"]}

    def work(host, port):
        while True:
            with lock:
                if not queue:
                    return
                r, v = queue.pop(0)
                if opts.until_pass and r > 0:
                    if v["id"] in passed:
                        continue
                    if (r - 1, v["id"]) not in ended:   # its earlier run is still going: later
                        queue.append((r, v))
                        if all(x[0] > 0 and (x[0] - 1, x[1]["id"]) not in ended for x in queue):
                            lock.release()
                            time.sleep(5)
                            lock.acquire()
                        continue
            try:
                res = one(v, r, host, port, opts)
                verdict = verify.verify(v, res)
            finally:   # (a run that raised has ended too: the runs after it must not wait for it for ever)
                with lock:
                    ended.add((r, v["id"]))
            runfiles.save_run(out, v["id"].replace("#", "-") + f"-run{r}", {"variant": v, "result": res, "verdict": verdict})
            row = {"id": v["id"], "family": v["family"], "n": v["n"], "run": r, "lang": v["lang"], "mode": v["mode"],
                   "category": v["category"], "level": v["level"], "split": v["split"],
                   "measure_only": v.get("measure_only", False),
                   **({"hint": bool((res.get("wire") or {}).get("hint"))} if opts.hint else {}),
                   **({"osyr_list": opts.osyr_list} if opts.osyr_list != "whole" else {}),
                   **{k: verdict[k] for k in ("pass", "failed", "handover", "calls", "asked", "seconds")},
                   **({"error": verdict["error"]} if verdict.get("error") else {})}
            with lock:
                if verdict["pass"]:
                    passed.add(v["id"])
                count[0] += 1
                with open(results, "a") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(f"[{count[0]}/{len(todo)}] {'ERROR' if verdict.get('error') else 'pass' if verdict['pass'] else 'FAIL'} {v['id']} run {r} "
                      f"({v['lang']}{' voice' if v['mode'] == 'voice' else ''}, {verdict['seconds']} s)"
                      + ("" if verdict["pass"] else f": {verdict['failed'][0]}"), flush=True)

    try:
        workers = [threading.Thread(target=work, args=srv) for srv in servers]
        for w in workers:
            w.start()
        for w in workers:
            w.join()
    finally:
        for proc in procs:
            proc.terminate()
    text = (f"# Benchmark run: {label}\n\n{time.strftime('%Y-%m-%d %H:%M')} · families from "
            f"`{os.path.relpath(opts.tasks, ROOT)}` · shell {'off' if opts.no_shell else 'on'}, "
            f"write tools {'on' if opts.write else 'off'} · {round((time.time() - t0) / 60)} minutes this time\n\n"
            + report.report(report.load(out)))
    with open(os.path.join(out, "report.md"), "w") as f:
        f.write(text)
    print("\n" + text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
