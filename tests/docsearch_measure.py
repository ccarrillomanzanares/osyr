#!/usr/bin/env python3
"""OSYR — measures osyr files search with the real embedding model on this computer: indexing time,
index size, query latency and memory, on the made-up corpus of tests/docsearch_corpus.py; and where the
documents the cases look for come in the results.

Needs the built image's target (build/output/target: llama-server, pdftotext) and the model in
models/embed/ (scripts/download-model.sh). Starts its own llama-server on a free local port, as
osyr-embed.service would (2 threads), and stops it at the end (only the process it started).

Usage: tests/docsearch_measure.py [--files 2000] [--target DIR] [--threads 2]
"""
import argparse
import glob
import json
import os
import resource
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import docsearch_corpus  # noqa: E402

QUERIES = [  # (question, the target it should find)
    ("la factura de la luz de octubre", "electricity_oct"),
    ("the insurance PDF they sent me in summer", "home_insurance"),
    ("el PDF del seguro que me mandaron en verano", "home_insurance"),
    ("seguro del coche", "car_insurance_en"),
    ("car insurance renewal", "car_insurance_en"),
    ("cuota de la hipoteca", "mortgage_xlsx"),
    ("the mortgage spreadsheet", "mortgage_xlsx"),
    ("itinerario del viaje a Japón", "trip_odt"),
    ("my trip to Japan", "trip_odt"),
    ("revisión de la caldera", "boiler_md"),
    ("when is the next boiler check", "boiler_md"),
    ("quarterly sales slides", "slides_pptx"),
    ("la facture d'électricité d'octobre", "electricity_oct"),
    ("die Versicherung für das Auto", "car_insurance_en"),
    ("il viaggio in Giappone", "trip_odt"),
    ("a apólice do seguro da casa", "home_insurance"),
    ("la pòlissa de l'assegurança de la casa", "home_insurance"),
]


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def peak_rss(pid, out, stop):
    while not stop.is_set():
        try:
            with open(f"/proc/{pid}/status") as f:
                for line in f:
                    if line.startswith("VmHWM:"):
                        out["kb"] = max(out.get("kb", 0), int(line.split()[1]))
        except OSError:
            return
        stop.wait(0.5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", type=int, default=2000)
    ap.add_argument("--target", default=os.path.join(ROOT, "build", "output", "target"))
    ap.add_argument("--threads", type=int, default=2)
    a = ap.parse_args()
    target = a.target
    model = sorted(glob.glob(os.path.join(ROOT, "models", "embed", "*.gguf")))
    if not model or not os.path.exists(os.path.join(target, "usr", "bin", "llama-server")):
        sys.exit("needs models/embed/*.gguf and the image's target (llama-server)")
    work = tempfile.mkdtemp(prefix="osyr-docsearch-measure-")
    home = os.path.join(work, "home")
    bindir = os.path.join(work, "bin")
    os.makedirs(bindir)
    loader = [f"{target}/lib/ld-linux-x86-64.so.2", "--library-path", f"{target}/usr/lib:{target}/lib"]
    with open(os.path.join(bindir, "pdftotext"), "w") as f:
        f.write("#!/bin/sh\nexec " + " ".join(loader) + f" {target}/usr/bin/pdftotext \"$@\"\n")
    os.chmod(os.path.join(bindir, "pdftotext"), 0o755)
    t = time.monotonic()
    corpus = docsearch_corpus.make(home, a.files)
    made = time.monotonic() - t
    flags = open("/proc/cpuinfo").read()
    variant = "haswell" if " avx2" in flags else "sandybridge" if " avx" in flags else "x64"
    port = free_port()
    log = open(os.path.join(work, "embed.log"), "w")
    # The same options as osyr-llama embed (osyr-embed.service)
    server = subprocess.Popen(loader + [f"{target}/usr/bin/llama-server", "-m", model[0], "--embedding",
                                        "--host", "127.0.0.1", "--port", str(port), "-t", str(a.threads),
                                        "-c", "2048", "-np", "4", "-b", "2048", "-ub", "512", "--device", "none"],
                              env=dict(os.environ, GGML_BACKEND_PATH=f"{target}/usr/lib/ggml/libggml-cpu-{variant}.so"),
                              stdout=log, stderr=subprocess.STDOUT)
    rss, stop = {}, threading.Event()
    try:
        t0 = time.monotonic()
        for _ in range(240):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2)
                break
            except OSError:
                time.sleep(0.25)
        up = time.monotonic() - t0
        threading.Thread(target=peak_rss, args=(server.pid, rss, stop), daemon=True).start()
        env = dict(os.environ, HOME=home, XDG_STATE_HOME=os.path.join(work, "state"),
                   XDG_RUNTIME_DIR=work, OSYR_EMBED_URL=f"http://127.0.0.1:{port}",
                   PATH=bindir + os.pathsep + os.environ["PATH"],
                   PYTHONPATH=os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
        env.pop("OSYR_CHAT_REMOTE", None)
        t1 = time.monotonic()
        r = subprocess.run([sys.executable, "-m", "osyr.cli", "--json", "files", "index", "run"], env=env,
                           capture_output=True, text=True)
        took = time.monotonic() - t1
        child = resource.getrusage(resource.RUSAGE_CHILDREN)
        run = json.loads(r.stdout)
        st = json.loads(subprocess.run([sys.executable, "-m", "osyr.cli", "--json", "files", "index", "status"],
                                       env=env, capture_output=True, text=True).stdout)["data"]
        db = os.path.join(home, ".local", "share", "osyr", "docsearch.db")
        size = sum(os.path.getsize(p) for p in (db, db + "-wal") if os.path.exists(p))
        lat, ranks = [], []
        for q, want in QUERIES:
            t2 = time.monotonic()
            out = subprocess.run([sys.executable, "-m", "osyr.cli", "--json", "files", "search", *q.split()],
                                 env=env, capture_output=True, text=True)
            lat.append(time.monotonic() - t2)
            found = [h["path"] for h in json.loads(out.stdout)["data"].get("files", [])]
            path = "~" + corpus["targets"][want][len(home):]
            ranks.append((q, found.index(path) + 1 if path in found else None))
        # One query in-process: the search alone, without Python's start
        sys.path.insert(0, env["PYTHONPATH"])
        os.environ.update(HOME=home, OSYR_EMBED_URL=env["OSYR_EMBED_URL"])
        from osyr import docsearch, files
        files.HOME = home
        t3 = time.monotonic()
        docsearch.search_index("la factura de la luz de octubre")
        inproc = time.monotonic() - t3
        ru = resource.getrusage(resource.RUSAGE_SELF)
        report = {
            "files": corpus["count"], "corpus_s": round(made, 1), "server_start_s": round(up, 2),
            "index_s": round(took, 1), "indexer_cpu_s": round(child.ru_utime + child.ru_stime, 1),
            "indexer_peak_rss_mb": round(child.ru_maxrss / 1024), "server_peak_rss_mb": round(rss.get("kb", 0) / 1024),
            "run": run["data"], "status": {k: st.get(k) for k in ("indexed", "skipped", "errors", "passages",
                                                                  "with_meaning", "why")},
            "index_mb": round(size / 1e6, 1),
            "query_s_median": round(sorted(lat)[len(lat) // 2], 2), "query_s_max": round(max(lat), 2),
            "query_inprocess_s": round(inproc, 2), "search_peak_rss_mb": round(ru.ru_maxrss / 1024),
            "ranks": ranks, "top1": sum(1 for _, r in ranks if r == 1), "top3": sum(1 for _, r in ranks if r and r <= 3),
            "secrets_indexed": [p for p in corpus["secrets"] if p in open(db, "rb").read().decode("utf-8", "ignore")],
        }
        print(json.dumps(report, indent=1, ensure_ascii=False))
    finally:
        stop.set()
        server.terminate()
        try:
            server.wait(10)
        except subprocess.TimeoutExpired:
            server.kill()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
