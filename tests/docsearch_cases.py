#!/usr/bin/env python3
"""OSYR — osyr files search and osyr files index (osyr/docsearch.py) on a small made-up corpus
(tests/docsearch_corpus.py), with a stand-in embedding server: a word-hashing model whose few "concepts"
join words of different languages (seguro = insurance = póliza), so that a search by meaning can be
told from one by words. The real model is measured apart (tests/docsearch_measure.py).

What is checked: what is indexed and what never is (keys, passwords, hidden folders, OSYR's own), the
text out of PDF, ODF and Office files, words and meaning and why each result matched, the date and
kind pushes, incremental runs (unchanged, changed, moved, removed), pause and resume, a missing
embedding server (words still work, the fault traced), the question before a remote provider sees
passages, files find falling to the index, forget and rebuild, the database's mode, the traces
(counts only), and the chat's rules for the new commands.

Usage: tests/docsearch_cases.py     prints the cases that fail; exit code 1 if any.
"""
import hashlib
import http.server
import importlib.machinery
import importlib.util
import json
import math
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import resource
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
sys.path.insert(0, os.path.join(ROOT, "tests"))
import docsearch_corpus  # noqa: E402

WORK = tempfile.mkdtemp(prefix="osyr-docsearch-cases-")
HOME = os.path.join(WORK, "home")
os.makedirs(HOME)
os.environ.update(HOME=HOME, USER="osyr", XDG_STATE_HOME=os.path.join(WORK, "state"), XDG_RUNTIME_DIR=WORK)
for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "OSYR_CHAT_REMOTE", "OSYR_DOCSEARCH_FOLDERS", "NOTES_DIR"):
    os.environ.pop(k, None)
# pdftotext (poppler, in the image): where the computer running the tests has none, a stand-in that
# reads the text of the corpus's own simple PDFs ("(...) Tj")
# (always the stand-in, also where pdftotext exists: a file whose name says 'hang' makes it never finish)
if True:
    fake = os.path.join(WORK, "bin")
    os.makedirs(fake)
    with open(os.path.join(fake, "pdftotext"), "w") as f:
        f.write("#!/usr/bin/env python3\nimport re, sys, time\n"
                "if 'hang' in sys.argv[-2]:\n    time.sleep(3600)\n"
                "raw = open(sys.argv[-2], 'rb').read().decode('latin-1')\n"
                "if not raw.startswith('%PDF'): sys.exit(1)\n"
                "print('\\n'.join(m.replace('\\\\(', '(').replace('\\\\)', ')') for m in "
                "re.findall(r'\\(((?:\\\\.|[^\\\\)])*)\\) Tj', raw)))\n")
    os.chmod(os.path.join(fake, "pdftotext"), 0o755)
    os.environ["PATH"] = fake + os.pathsep + os.environ["PATH"]
sys.path.insert(0, LIB)
from osyr import docsearch, files, trace  # noqa: E402

files.HOME = HOME

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


# --- A stand-in embedding server --------------------------------------------------------------

CONCEPTS = [{"insurance", "seguro", "seguros", "poliza", "policy", "assurance", "versicherung", "assicurazione",
             "apolice", "assegurança"},
            {"electricity", "electricidad", "luz", "electricite", "strom", "kwh", "iberdrola"},
            {"japan", "japon", "giappone", "tokio", "kioto"},
            {"boiler", "caldera", "heizung"}]


def fake_vector(text):
    v = [0.0] * docsearch.DIM
    for w in re.findall(r"\w+", files.fold(text)):
        hit = next((i for i, c in enumerate(CONCEPTS) if w in c), None)
        if hit is not None:
            v[hit] += 3.0
        else:
            v[4 + int(hashlib.md5(w.encode()).hexdigest(), 16) % (docsearch.DIM - 4)] += 0.3
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


CALLS = {"n": 0, "texts": 0}


class Embedder(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        CALLS["n"] += 1
        CALLS["texts"] += len(body["input"])
        out = json.dumps({"data": [{"index": i, "embedding": fake_vector(t)}
                                   for i, t in enumerate(body["input"])]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Embedder)
threading.Thread(target=server.serve_forever, daemon=True).start()
EMBED = f"http://127.0.0.1:{server.server_address[1]}"
os.environ[docsearch.EMBED_URL_ENV] = EMBED


def closed_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}"


class Args:
    def __init__(self, **kw):
        self.__dict__.update(dict(words=[], limit=8, confirm=None, background=False, inside="~", content=False), **kw)


def run(background=False):
    return docsearch.index_run(Args(background=background))


def search(q, **kw):
    return docsearch.search(Args(words=q.split(), **kw))


def paths(r):
    return [h["path"] for h in r.data.get("files", [])]


def short(p):
    return files.short(p)


def tools_log():
    try:
        with open(trace.log_path()) as f:
            return [json.loads(line) for line in f]
    except OSError:
        return []


# --- The cases --------------------------------------------------------------------------------

def extraction_cases():
    t = docsearch.xml_text(b"<r><p>Hello <span>world</span> again</p><p>Second</p></r>")
    check("xml-order", t.strip().split("\n") == ["Hello world again", "Second"], repr(t))
    deep = b"<a>" * 5000 + b"x" + b"</a>" * 5000
    try:
        check("xml-deep", docsearch.xml_text(deep).strip() == "x")
    except RecursionError:
        check("xml-deep", False, "recursion")
    bad = os.path.join(WORK, "bad.docx")
    with open(bad, "wb") as f:
        f.write(b"not a zip")
    try:
        docsearch.extract(bad, "document")
        check("bad-zip", False, "no error")
    except docsearch.Unreadable as e:
        check("bad-zip", str(e) == "BAD_ZIP", str(e))
    bomb = os.path.join(WORK, "bomb.docx")
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"<a>" + b" " * 21_000_000 + b"</a>")
    try:
        docsearch.extract(bomb, "document")
        check("zip-bomb", False, "read whole")
    except docsearch.Unreadable as e:
        check("zip-bomb", str(e) == "PART_TOO_BIG", str(e))
    text = ("Una frase corta. " * 400).strip()
    parts = docsearch.passages(text)
    check("passages-size", parts and all(len(p) <= docsearch.CHUNK for p in parts) and
          "".join(p.replace(" ", "") for p in parts) == text.replace(" ", ""), [len(p) for p in parts])
    check("secret-names", all(docsearch.secret_name(n) for n in ("passwords.txt", "Contraseñas.md", "id_rsa",
                                                                  "a.kdbx", "srv.pem", "Passwort-Liste.odt",
                                                                  "senha.txt"))
          and not any(docsearch.secret_name(n) for n in ("factura.pdf", "poliza.pdf", "notes.md")))
    check("terms", docsearch.query_terms("la factura de la luz de octubre") == ["factura", "luz", "octubre"],
          docsearch.query_terms("la factura de la luz de octubre"))
    th = docsearch.time_hint
    check("time-hint", th("el seguro de verano 2026")[:2] == ({6, 7, 8}, 2026) and th("facture d'octobre")[:2] ==
          ({10}, None) and th("a fatura de outubro")[:2] == ({10}, None), (th("el seguro de verano 2026"),))
    q = "the insurance PDF they sent me in summer"
    check("about", docsearch.about(docsearch.query_terms(q), th(q)[2]) == "insurance",
          docsearch.about(docsearch.query_terms(q), th(q)[2]))
    # Real words that are also months or seasons stay words (the review's cases): no date, and in the search
    for q, word in (("estate planning documents", "estate"), ("facturas de Marco", "marco"),
                    ("the fall of rome essay", "fall"), ("letter about my son", "son"),
                    ("il mandato del sindaco", "mandato")):
        months, _, used = th(q)
        check(f"word-not-time {word}", not months and word in docsearch.query_terms(q) and
              word in docsearch.about(docsearch.query_terms(q), used) and
              word in docsearch.fts_query([w for w in docsearch.words_of(q)[1]]), (months, docsearch.query_terms(q)))
    check("time-in-context", th("the bill from last fall")[0] == {9, 10, 11} and th("in estate 2025")[:2] ==
          ({6, 7, 8}, 2025) and th("de marco")[0] == {3}, (th("the bill from last fall"), th("de marco")))


def index_cases(corpus):
    st = docsearch.status(Args())
    check("status-before", st.ok and st.data["exists"] is False, st.data)
    r = run()
    d = r.data
    check("run-ok", r.ok and r.code == "OK", (r.code, d))
    check("run-counts", d["new"] == corpus["count"] + 20 and d["error"] == 0 and d["embedded"] > 0, d)
    check("run-images-skipped", d["skipped_why"].get("no_ocr") == 20, d["skipped_why"])
    db = docsearch.db_path()
    check("db-private", stat.S_IMODE(os.stat(db).st_mode) == 0o600 and
          stat.S_IMODE(os.stat(os.path.dirname(db)).st_mode) == 0o700)
    raw = b"".join(open(p, "rb").read() for p in (db, db + "-wal") if os.path.exists(p)).decode("utf-8", "ignore")
    leaked = [p for p in corpus["secrets"] if os.path.basename(p) in raw]
    check("secrets-not-indexed", not leaked and "hunter2" not in raw and "secreto123" not in raw, leaked)
    st = docsearch.status(Args())
    check("status-after", st.data["indexed"] == corpus["count"] and st.data["skipped"] == 20 and
          st.data["with_meaning"] > 0 and st.data["last_stop"] == "done", st.data)
    check("status-folders", set(st.data["folders"]) == {"~/Documents", "~/Downloads", "~/Desktop", "~/Notes"},
          st.data["folders"])


def search_cases(corpus):
    t = corpus["targets"]
    r = search("la factura de la luz de octubre")
    check("search-words", r.ok and paths(r)[:1] == [short(t["electricity_oct"])], paths(r))
    h = r.data["files"][0] if r.data.get("files") else {}
    check("search-fields", set(h) >= {"path", "title", "date", "snippet", "score", "why", "kind"} and
          h.get("score") == 1.0 and h.get("kind") == "pdf" and h.get("date") == "2026-11-03", h)
    check("search-snippet-why", "[" in h.get("snippet", "") and "words" in h.get("why", ""), h)
    r = search("insurance")   # no document says 'insurance' but the car one; the Spanish policy by meaning
    check("search-meaning", short(t["home_insurance"]) in paths(r) and r.data.get("by_meaning") is True, paths(r))
    mine = [x for x in r.data["files"] if x["path"] == short(t["home_insurance"])]
    check("search-meaning-why", mine and mine[0]["why"] == "meaning", mine)
    r = search("the insurance PDF they sent me in summer")
    check("search-kind-season", paths(r)[:1] == [short(t["home_insurance"])], paths(r))
    r = search("mi viaje a Japón")
    check("search-odt", paths(r)[:1] == [short(t["trip_odt"])], paths(r))
    r = search("hipoteca")
    check("search-xlsx", paths(r)[:1] == [short(t["mortgage_xlsx"])], paths(r))
    r = search("quarterly revenue")
    check("search-pptx", paths(r)[:1] == [short(t["slides_pptx"])], paths(r))
    r = search("Póliza seguro hogar")
    check("search-no-secrets", not any("password" in p or "contrase" in p or ".hidden" in p or p.endswith(".pem")
                                       for p in paths(r)), paths(r))
    r = search("zzqx wvvk")
    check("search-none", r.ok and r.code == "FILES_NONE" and not paths(r), r.code)
    r = docsearch.search(Args(words=[]))
    check("search-empty", not r.ok and r.code == "USAGE")
    r = files.find(Args(words=["potencia", "contratada"], inside="~"))
    check("find-falls-to-index", r.ok and r.data.get("by_index") and
          r.data["files"][0]["path"] == short(t["electricity_oct"]), (r.code, r.data))
    os.makedirs(os.path.join(HOME, "Music"), exist_ok=True)
    r = files.find(Args(words=["potencia", "contratada"], inside="~/Music"))
    check("find-index-keeps-folder", not r.data.get("by_index"), r.data)


def remote_cases():
    os.environ["OSYR_CHAT_REMOTE"] = "Claude"
    try:
        r = search("factura luz")
        check("remote-asks", not r.ok and r.code == "CONFIRM_REQUIRED" and r.confirm and "Claude" in r.hint, r.code)
        r2 = search("factura luz", confirm=r.confirm)
        check("remote-after-yes", r2.ok and paths(r2), r2.code)
        r3 = search("factura agua", confirm=r.confirm)
        check("remote-token-per-query", r3.code == "CONFIRM_REQUIRED")
        # files find with a remote provider looks at names only: never the index without the yes
        f = files.find(Args(words=["potencia", "contratada"], inside="~"))
        check("remote-find-no-index", not f.data.get("by_index"), f.data)
    finally:
        os.environ.pop("OSYR_CHAT_REMOTE")


def incremental_cases(corpus):
    t = corpus["targets"]
    n = CALLS["texts"]
    r = run()
    d = r.data
    check("again-nothing", d["new"] == 0 and d["changed"] == 0 and d["removed"] == 0 and d["embedded"] == 0, d)
    check("again-no-embedding", CALLS["texts"] == n, CALLS["texts"] - n)
    # changed: new text, found by its new words; moved: renamed without being read; removed
    boiler = t["boiler_md"]
    with open(boiler, "a") as f:
        f.write("\nCambiado el termostato por uno programable marca Zorblax.\n")
    moved_from = t["trip_odt"]
    moved_to = os.path.join(HOME, "Documents", "viajes", "japon-2026.odt")
    os.makedirs(os.path.dirname(moved_to))
    os.rename(moved_from, moved_to)
    gone = t["slides_pptx"]
    os.remove(gone)
    r = run()
    d = r.data
    check("incr-counts", d["changed"] == 1 and d["moved"] == 1 and d["removed"] == 1 and d["new"] == 0, d)
    check("incr-changed-found", paths(search("Zorblax"))[:1] == [short(boiler)])
    check("incr-moved-found", paths(search("itinerario Japón"))[:1] == [short(moved_to)], paths(search("itinerario Japón")))
    check("incr-removed-gone", short(gone) not in paths(search("quarterly revenue")))


def pause_cases():
    r = docsearch.pause(Args())
    check("pause", r.ok and docsearch.paused())
    newdoc = os.path.join(HOME, "Documents", "nueva.txt")
    with open(newdoc, "w") as f:
        f.write("Documento nuevo sobre el huerto de tomates.")
    r = run()
    check("paused-run-stops", r.code == "INDEX_STOPPED" and r.data["stopped"] == "paused" and r.data["new"] == 0,
          (r.code, r.data))
    docsearch.kick = lambda: False   # (no user manager here)
    r = docsearch.resume(Args())
    check("resume", r.ok and not docsearch.paused() and r.data["started"] is False)
    r = run()
    check("resumed-run", r.data["new"] == 1, r.data)
    # Battery and load stop a background run (never a run asked for by hand)
    from osyr import power
    real = power.on_ac
    power.on_ac = lambda: False
    try:
        with open(os.path.join(HOME, "Documents", "otra.txt"), "w") as f:
            f.write("Otra nota sobre el riego por goteo.")
        r = run(background=True)
        check("battery-stops-background", r.data["stopped"] == "battery" and r.data["new"] == 0, r.data)
        r = run()
        check("battery-hand-run", r.data["new"] == 1, r.data)
    finally:
        power.on_ac = real
    # One indexer at a time
    with docsearch.run_lock() as mine:
        check("lock-mine", mine)
        r = run()
        check("lock-second", r.code == "INDEX_ALREADY_RUNNING", r.code)
        check("running-pid", docsearch.running() == os.getpid(), docsearch.running())
        r = docsearch.rebuild(Args())
        check("rebuild-busy", not r.ok and r.code == "INDEX_BUSY")
    check("running-none", docsearch.running() is None)


def no_embedder_cases():
    os.environ[docsearch.EMBED_URL_ENV] = closed_port()
    try:
        with open(os.path.join(HOME, "Notes", "receta.md"), "w") as f:
            f.write("Receta de croquetas de jamón de la abuela.")
        before = len(tools_log())
        r = run()
        check("no-embedder-words-indexed", r.data["new"] == 1 and r.data["stopped"] == "embed_unavailable", r.data)
        lines = tools_log()[before:]
        check("no-embedder-traced", any(x["tool"] == "files index embed" and x["code"] == "INDEX_EMBED_UNAVAILABLE"
                                        for x in lines), lines)
        r = search("croquetas jamón")
        check("no-embedder-search-words", r.ok and paths(r)[:1] == ["~/Notes/receta.md"] and
              r.data["by_meaning"] is False and "meaning" in (r.hint or ""), (paths(r), r.hint))
        st = docsearch.status(Args())
        check("status-waiting-meaning", st.data["waiting_meaning"] >= 1, st.data)
    finally:
        os.environ[docsearch.EMBED_URL_ENV] = EMBED
    r = run()
    check("embedder-back", r.data["embedded"] >= 1 and r.data["stopped"] is None, r.data)


def cli_cases(corpus):
    """Through the command line, as the chat runs it: JSON, and the traces with counts only."""
    env = dict(os.environ, PYTHONPATH=LIB)
    before = len(tools_log())
    out = subprocess.run([sys.executable, "-m", "osyr.cli", "--json", "files", "search", "factura", "de", "la", "luz"],
                         env=env, capture_output=True, text=True)
    d = json.loads(out.stdout)
    check("cli-search-json", d["ok"] and d["data"]["files"][0]["path"].endswith("2026-10_iberdrola.pdf"), out.stdout[:300])
    out = subprocess.run([sys.executable, "-m", "osyr.cli", "--json", "files", "index", "status"], env=env,
                         capture_output=True, text=True)
    check("cli-status-json", json.loads(out.stdout)["ok"], out.stdout[:300])
    out = subprocess.run([sys.executable, "-m", "osyr.cli", "files", "index", "run"], env=env, capture_output=True,
                         text=True)
    check("cli-run-text", out.returncode == 0 and out.stdout.startswith("Indexed:"), out.stdout + out.stderr)
    lines = tools_log()[before:]
    text = json.dumps(lines, ensure_ascii=False)
    check("trace-lines", [x["tool"] for x in lines] == ["files search", "files index status", "files index run"]
          or [x["tool"] for x in lines] == ["files search", "files index", "files index run"], [x["tool"] for x in lines])
    check("trace-no-words", "factura" not in text and "luz" not in text and "iberdrola" not in text.lower()
          and "Documents" not in text, text)
    run_line = [x for x in lines if x["tool"] == "files index run"]
    check("trace-counts", run_line and re.fullmatch(r"(\w+ [\w-]+ ?)+", run_line[0].get("detail", "")), run_line)


def forget_cases():
    r = docsearch.forget(Args())
    check("forget", r.ok and r.data["deleted"] and not os.path.exists(docsearch.db_path()) and docsearch.paused())
    r = search("factura")
    check("search-after-forget", r.ok and r.code == "INDEX_EMPTY", r.code)
    r = run()
    check("forget-stays-paused", r.data["stopped"] == "paused" and r.data["new"] == 0 and
          not os.path.exists(docsearch.db_path()), r.data)
    r = docsearch.rebuild(Args())
    check("rebuild", r.ok and not docsearch.paused())
    r = run()
    check("rebuild-run", r.data["new"] > 50, r.data)


def chat_cases():
    loader = importlib.machinery.SourceFileLoader("osyr_chat_docsearch", os.path.join(OVERLAY, "usr", "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_docsearch", loader))
    loader.exec_module(chat)
    ro = chat.is_read_only
    check("chat-search-free", ro(["files", "search", "factura", "luz", "--json"]))
    check("chat-status-free", ro(["files", "index"]) and ro(["files", "index", "status", "--json"]))
    check("chat-folders-free", ro(["files", "index", "folders", "--json"]))
    for w in ("pause", "resume", "rebuild", "forget", "run", "add", "remove"):
        check(f"chat-index-{w}-asks", not ro(["files", "index", w, "--json"]))
    check("chat-rebuild-no-always", chat.always_key(["files", "index", "rebuild"]) == "" and
          chat.always_key(["files", "index", "forget"]) == "" and chat.always_key(["files", "index", "pause"]) != "")
    line = chat.TOOLS[0]["function"]["description"]
    check("chat-line", "files search <what it says>" in line and "files index [status|pause|resume|rebuild|forget]" in line)


def hostile_cases():
    """Files made to hurt the indexer: each read within seconds and little memory, or marked, never retried in a
    loop, and the rest indexed. (Before the review's fixes: spaces.docx and tags.html hung for minutes in a regular
    expression, cells.xlsx took 430-520 MB, a PDF that never ended was waited for 120 s and then again every run.)"""
    folder = os.path.join(HOME, "Documents", "hostile")
    made = docsearch_corpus.hostile(folder)
    for name in ("spaces.docx", "tags.html", "cells.xlsx", "deep.odt", "laughs.docx"):
        t = time.monotonic()
        try:
            text, _ = docsearch.extract_isolated(made[name], docsearch.kind_of(name))
            got = ("ok", len(text))
        except docsearch.Unreadable as e:
            got = ("unreadable", str(e))
        took = time.monotonic() - t
        check(f"hostile-fast {name}", took < 20, f"{took:.1f} s {got}")
        if name == "tags.html":
            check("hostile-html-text", got[0] == "ok" and got[1] > 0, got)
        if name == "cells.xlsx":
            check("hostile-cells-capped", got == ("ok", got[1]) and got[1] <= docsearch.TEXT_MAX, got)
        if name == "laughs.docx":
            check("hostile-entities-refused", got == ("unreadable", "BAD_XML") or (got[0] == "ok" and got[1] < 1000), got)
    # The memory of reading the big sheet, in a process of its own (the extraction's real peak)
    code = ("import sys, resource; sys.path.insert(0, sys.argv[1]); from osyr import docsearch; "
            "docsearch.extract(sys.argv[2], 'sheet'); print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)")
    out = subprocess.run([sys.executable, "-I", "-c", code, LIB, made["cells.xlsx"]], capture_output=True, text=True)
    peak = int(out.stdout.strip() or 0) // 1024
    check("hostile-cells-memory", out.returncode == 0 and 0 < peak < 120, f"{peak} MB {out.stderr[-200:]}")
    # In a run: the hanging PDF hits the deadline and is marked; the rest is indexed; the next run does not try it
    old = docsearch.EXTRACT_WALL
    docsearch.EXTRACT_WALL = 3
    try:
        t = time.monotonic()
        r = run()
        took = time.monotonic() - t
        check("hostile-run", r.ok and r.data["error"] >= 1 and r.data["skipped_why"].get("timeout") == 1 and took < 60,
              (took, r.data))
        db = docsearch.connect()
        st = dict(db.execute("SELECT path, status FROM files WHERE path LIKE ?", (folder + "/%",)).fetchall())
        db.close()
        check("hostile-others-indexed", st.get(made["spaces.docx"]) == "ok" and st.get(made["tags.html"]) == "ok"
              and st.get(made["hang-report.pdf"]) == "error", st)
        r = run()
        check("hostile-not-retried", r.data["new"] == 0 and r.data["changed"] == 0 and r.data["error"] == 0, r.data)
        # ...until RETRY_DAYS have gone by
        db = docsearch.connect()
        db.execute("UPDATE files SET indexed = indexed - ? WHERE status = 'error'", (docsearch.RETRY_DAYS * 86400 + 60,))
        db.commit()
        db.close()
        r = run()
        check("hostile-retried-later", r.data["skipped_why"].get("timeout") == 1 and r.data["changed"] == r.data["error"],
              r.data)
        # A pause while a file is being read: obeyed within seconds, the file not marked
        db = docsearch.connect()
        db.execute("UPDATE files SET indexed = 0 WHERE status = 'error'")
        db.commit()
        db.close()
        docsearch.EXTRACT_WALL = 600
        threading.Timer(1.5, lambda: docsearch.pause(Args())).start()
        t = time.monotonic()
        r = run()
        took = time.monotonic() - t
        check("pause-within-seconds", r.data["stopped"] == "paused" and took < 6 and r.data["changed"] == 0,
              (took, r.data))
        docsearch.resume(Args())
    finally:
        docsearch.EXTRACT_WALL = old
    import shutil as sh
    sh.rmtree(folder)
    run()


def unreadable_text_cases():
    """A text file that cannot be opened is marked, and the run goes on."""
    p = os.path.join(HOME, "Documents", "cerrado.txt")
    with open(p, "w") as f:
        f.write("no se puede leer")
    os.chmod(p, 0)
    try:
        r = run()
        check("text-unreadable-marked", r.ok and r.data["skipped_why"].get("permissionerror") == 1 or os.geteuid() == 0,
              r.data)
    finally:
        os.chmod(p, 0o644)
        os.remove(p)
    run()


def privacy_cases():
    """Only folders strictly inside the home, links resolved: never the home, never above it."""
    real = os.path.realpath(HOME)
    cfg = os.path.join(HOME, ".config", "user-dirs.dirs")
    os.makedirs(os.path.dirname(cfg), exist_ok=True)
    with open(cfg, "w") as f:
        f.write('XDG_DESKTOP_DIR="$HOME/"\nXDG_DOCUMENTS_DIR="$HOME/.."\nXDG_DOWNLOAD_DIR="/etc"\n')
    rts = docsearch.roots()
    check("xdg-home-refused", real not in rts and os.path.dirname(real) not in rts and "/etc" not in rts and
          all(p.startswith(real + "/") for p in rts), rts)
    os.remove(cfg)
    link = os.path.join(HOME, "Desktop")
    moved = os.path.join(HOME, "Desktop.real")
    os.rename(link, moved)
    for target in ("/", HOME):
        os.symlink(target, link)
        check(f"link-refused {target}", all(p.startswith(real + "/") and p != real for p in docsearch.roots()) and
              docsearch.folder_refused(link) == "NOT_INSIDE_HOME", docsearch.roots())
        os.remove(link)
    os.rename(moved, link)
    for bad in ("~", "/", "/etc", "~/..", "~/.ssh", "~/.local/share/osyr"):
        r = docsearch.add_folder(Args(folder=bad))
        check(f"add-refused {bad}", not r.ok and r.code == "INDEX_FOLDER_REFUSED", r.code)
    proj = os.path.join(HOME, "Projects")
    os.makedirs(proj, exist_ok=True)
    with open(os.path.join(proj, "plan.txt"), "w") as f:
        f.write("Plan del proyecto Quetzalcoatl para el jardin.")
    docsearch.kick = lambda: False
    r = docsearch.add_folder(Args(folder="~/Projects"))
    check("add-folder", r.ok and "~/Projects" in r.data["folders"], (r.code, r.data))
    run()
    check("added-indexed", paths(search("Quetzalcoatl"))[:1] == ["~/Projects/plan.txt"])
    r = docsearch.folders(Args())
    check("folders-list", "~/Projects" in r.data["folders"])
    r = docsearch.remove_folder(Args(folder="~/Projects"))
    check("remove-folder", r.ok and "~/Projects" not in r.data["folders"])
    check("removed-not-shown", "~/Projects/plan.txt" not in paths(search("Quetzalcoatl")))
    r = docsearch.remove_folder(Args(folder="~/Notes"))
    check("remove-default", r.ok and "~/Notes" not in r.data["folders"])
    r = run()
    check("removed-purged", r.data["removed"] >= 2, r.data)
    docsearch.add_folder(Args(folder="~/Notes"))
    run()


def stale_cases(corpus):
    """What left the allowed places goes, even when a run stops early, and is never shown by a search."""
    t = corpus["targets"]
    docs = os.path.join(HOME, "Documents")
    a = os.path.join(docs, "carta-tia.txt")
    b = os.path.join(docs, "receta-tia.txt")
    c = os.path.join(docs, "viaje-tia.txt")
    for p, text in ((a, "Carta de la tía Wilhelmina sobre la herencia."), (b, "Receta de la tía Wilhelmina."),
                    (c, "Viaje de la tía Wilhelmina a Oporto.")):
        with open(p, "w") as f:
            f.write(text)
    run()
    check("stale-before", len(paths(search("Wilhelmina"))) == 3, paths(search("Wilhelmina")))
    os.rename(a, os.path.join(docs, "passwords-tia.txt"))        # a secret name now
    os.makedirs(os.path.join(docs, ".privado"), exist_ok=True)
    os.rename(b, os.path.join(docs, ".privado", "receta-tia.txt"))  # under a hidden folder
    os.remove(c)
    # A search alone drops them (and takes them out of the index)
    r = search("Wilhelmina")
    check("stale-search-drops", paths(r) == [], paths(r))
    db = docsearch.connect()
    n = db.execute("SELECT COUNT(*) FROM files WHERE path LIKE '%tia%'").fetchone()[0]
    db.close()
    check("stale-search-purges", n == 0, n)
    # And a run that stops at once still removes them
    for p, text in ((a, "Otra carta de Wilhelmina."), (c, "Otro viaje de Wilhelmina.")):
        with open(p, "w") as f:
            f.write(text)
    run()
    os.rename(a, os.path.join(docs, "contraseñas-tia.txt"))
    os.remove(c)
    with open(os.path.join(docs, "nuevo-tia.txt"), "w") as f:
        f.write("Nada que ver.")
    real, calls = docsearch.busy_reason, [0]

    def soon(background, started):
        calls[0] += 1
        return "load" if calls[0] > 1 else None
    docsearch.busy_reason, old_check = soon, docsearch.CHECK_EVERY
    docsearch.CHECK_EVERY = 0
    try:
        r = run()
    finally:
        docsearch.busy_reason, docsearch.CHECK_EVERY = real, old_check
    db = docsearch.connect()
    left = [p for (p,) in db.execute("SELECT path FROM files WHERE path LIKE '%tia%'")]
    db.close()
    check("stale-partial-run", r.data["stopped"] == "load" and r.data["removed"] >= 2 and
          not any("contrase" in p or p == c for p in left), (r.data, left))
    run()


def move_title_cases():
    """A renamed file is found by its new name, no longer by its old one."""
    docs = os.path.join(HOME, "Documents")
    old = os.path.join(docs, "factura-zarzamora.txt")
    with open(old, "w") as f:
        f.write("Total 92,40 kWh")
    run()
    check("title-before", paths(docsearch.search(Args(words=["zarzamora"])))[:1] == ["~/Documents/factura-zarzamora.txt"])
    new = os.path.join(docs, "seguro-frambuesa.txt")
    os.rename(old, new)
    r = run()
    check("title-moved", r.data["moved"] == 1, r.data)
    check("title-new-found", paths(search("frambuesa"))[:1] == ["~/Documents/seguro-frambuesa.txt"])
    check("title-old-gone", paths(search("zarzamora")) == [], paths(search("zarzamora")))
    db = docsearch.connect()
    title = db.execute("SELECT title FROM files WHERE path = ?", (new,)).fetchone()[0]
    db.close()
    check("title-row", title == "seguro frambuesa", title)


def consent_cases():
    os.environ["OSYR_CHAT_REMOTE"] = "Claude"
    try:
        f = files.find(Args(words=["potencia", "contratada"], inside="~", content=True))
        check("consent-says-passages", f.code == "CONFIRM_REQUIRED" and "passages" in f.hint and "Claude" in f.hint, f.hint)
        f = files.find(Args(words=["potencia", "contratada"], inside="~", content=True, confirm=f.confirm))
        check("consent-then-index", f.ok and f.data.get("by_index") and f.data["files"][0].get("snippet"), f.data)
    finally:
        os.environ.pop("OSYR_CHAT_REMOTE")


class Slots(http.server.BaseHTTPRequestHandler):
    busy = False

    def do_GET(self):
        out = json.dumps([{"id": 0, "is_processing": Slots.busy}]).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


def busy_cases():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slots)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    old = docsearch.AGENT_SLOTS
    docsearch.AGENT_SLOTS = f"http://127.0.0.1:{srv.server_address[1]}/slots"
    from osyr import power, idle
    real_ac, real_busy, real_load = power.on_ac, idle.busy, os.getloadavg
    power.on_ac, idle.busy = (lambda: True), (lambda: None)
    load = [0.0]   # (the load the product reads: given here, never this computer's)
    os.getloadavg = lambda: (load[0], load[0], load[0])
    chat_log = os.path.join(trace.state_dir(), "chat.log")
    try:
        if os.path.exists(chat_log):
            os.utime(chat_log, (0, 0))
        check("idle-not-busy", docsearch.busy_reason(True, time.monotonic()) is None,
              docsearch.busy_reason(True, time.monotonic()))
        load[0] = 10000.0
        check("load-busy", docsearch.busy_reason(True, time.monotonic()) == "load")
        load[0] = 0.0
        Slots.busy = True
        check("model-busy", docsearch.busy_reason(True, time.monotonic()) == "model")
        check("model-busy-hand-run", docsearch.busy_reason(False, time.monotonic()) is None)
        Slots.busy = False
        os.makedirs(os.path.dirname(chat_log), exist_ok=True)
        with open(chat_log, "a") as f:
            f.write("{}\n")
        check("chat-busy", docsearch.busy_reason(True, time.monotonic()) == "chat")
        os.utime(chat_log, (0, 0))
    finally:
        docsearch.AGENT_SLOTS = old
        power.on_ac, idle.busy, os.getloadavg = real_ac, real_busy, real_load
        srv.shutdown()


def notice_cases():
    from osyr import notify, power
    sent = []
    real_send, real_ac = notify.send, power.on_ac
    notify.send = lambda *a, **k: sent.append(a) or True
    power.on_ac = lambda: True
    real_busy = docsearch.busy_reason
    docsearch.busy_reason = lambda background, started: docsearch.paused() and "paused" or None
    try:
        c = docsearch.read_conf()
        c.pop("noticed", None)
        docsearch.write_conf(c)
        run(background=True)
        run(background=True)
        check("first-notice-once", len(sent) == 1 and "pause" in sent[0][1], sent)
    finally:
        notify.send, power.on_ac, docsearch.busy_reason = real_send, real_ac, real_busy


def unit_cases():
    """The embedding server listens on a unix socket only its service can create; the guard in front of it (v0.60:
    osyr-llama-guard in the embed role, where systemd-socket-proxyd was) goes nowhere else."""
    unit = open(os.path.join(OVERLAY, "etc", "systemd", "system", "osyr-embed-proxy.service")).read()
    check("proxy-to-socket", "osyr-llama-guard --role embed --upstream /run/osyr-embed/embed.sock --exit-idle 300" in unit)
    srv = open(os.path.join(OVERLAY, "etc", "systemd", "system", "osyr-embed.service")).read()
    check("server-runtime-dir", "RuntimeDirectory=osyr-embed" in srv and "--unix-socket /run/osyr-embed/embed.sock" in srv)
    # a busy processor must not make it fail (11 Dec 2026): a start timeout longer than the readiness wait, the wait says
    # in the journal that it is still going, and a failure retries after a pause
    t = re.search(r"TimeoutStartSec=(\d+)", srv)
    w = re.search(r"-lt (\d+)", srv)
    check("server-start-tolerates-busy-cpu", bool(t and w) and int(t.group(1)) >= 300 and int(t.group(1)) > int(w.group(1))
          and "still loading its model" in srv and "Restart=on-failure" in srv and "RestartSec=" in srv, (t, w))
    check("server-start-limit-set", "StartLimitBurst=" in srv and "StartLimitIntervalSec=" in srv)
    launcher = open(os.path.join(OVERLAY, "usr", "bin", "osyr-llama")).read()
    check("server-on-socket", 'sock=${EMBED_SOCKET:-/run/osyr-embed/embed.sock}' in launcher and '--host "$sock"' in launcher
          and "8087" not in launcher)


def no_fts5_cases():
    """A build whose SQLite has no FTS5 (v0.51.0 and v0.52.0 on the laptop, 10 Dec 2026): search, index status and
    a foreground run say plainly that document search is not available in this build (never "update OSYR" nor
    "indexing starts by itself"), in the person's language; the timer's background run ends cleanly (exit 0, no
    failed unit every 15 minutes), stops the timer and leaves a trace."""
    real_has, real_stop, real_lang = docsearch.has_fts5, docsearch.stop_timer, os.environ.get("LANG")
    stopped = []
    lc_all = os.environ.pop("LC_ALL", None)
    docsearch.has_fts5 = lambda: False
    docsearch.stop_timer = lambda: stopped.append(1) or True
    try:
        os.environ["LANG"] = "en_US.UTF-8"
        for name, r in (("search", search("insurance")), ("status", docsearch.status(Args())), ("run", run())):
            said = (r.text or "") + " " + (r.hint or "")
            check(f"no-fts5-{name}-code", r.code == "INDEX_UNAVAILABLE", r.code)
            check(f"no-fts5-{name}-not-available", "not available in this OSYR build" in said, said)
            check(f"no-fts5-{name}-no-update", "update OSYR (" not in said and "newer OSYR" not in said
                  and "starts by itself" not in said, said)
        check("no-fts5-search-fails", not search("insurance").ok)
        r = run(background=True)
        check("no-fts5-background-ok", r.ok and r.code == "INDEX_UNAVAILABLE" and stopped == [1], (r.ok, r.code, stopped))
        check("no-fts5-background-trace", "no fts5 timer stopped" in (getattr(r, "trace", "") or ""), getattr(r, "trace", None))
        os.environ["LANG"] = "es_ES.UTF-8"
        check("no-fts5-es", "no está disponible en esta compilación de OSYR" in (search("seguro").text or ""))
        check("no-fts5-hint-content", "osyr files find --content" in (search("x").hint or ""))
        for v in ("C.UTF-8", "POSIX", ""):
            os.environ["LANG"] = v
            check(f"no-fts5-english-for-{v or 'unset'}", docsearch.not_available_text() == docsearch.NOT_AVAILABLE["en"])
        os.environ["LANG"] = "ca_ES.UTF-8"
        check("no-fts5-ca", docsearch.not_available_text() == docsearch.NOT_AVAILABLE["ca"])
        check("no-fts5-seven-languages", set(docsearch.NOT_AVAILABLE) == {"es", "en", "fr", "ca", "de", "it", "pt"})
        env = dict(os.environ, LANG="en_US.UTF-8", PYTHONPATH=LIB)
        code = ("import sys; from osyr import docsearch, cli; docsearch.has_fts5 = lambda: False; "
                "docsearch.stop_timer = lambda: True; sys.argv = ['osyr', 'files', 'index', 'run', '--background']; "
                "sys.exit(cli.main())")
        p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        check("no-fts5-unit-exit-0", p.returncode == 0, (p.returncode, p.stdout[-300:], p.stderr[-300:]))
    finally:
        docsearch.has_fts5, docsearch.stop_timer = real_has, real_stop
        if lc_all is not None:
            os.environ["LC_ALL"] = lc_all
        if real_lang is None:
            os.environ.pop("LANG", None)
        else:
            os.environ["LANG"] = real_lang


def main():
    corpus = docsearch_corpus.make(HOME, 120, seed=3)
    no_fts5_cases()
    if not docsearch.has_fts5():
        print(f"SKIP: this computer's SQLite has no FTS5 (no-FTS5 cases: {TOTAL - len(FAILED)}/{TOTAL} pass)")
        return 1 if FAILED else 0
    extraction_cases()
    index_cases(corpus)
    search_cases(corpus)
    remote_cases()
    incremental_cases(corpus)
    pause_cases()
    no_embedder_cases()
    cli_cases(corpus)
    hostile_cases()
    unreadable_text_cases()
    privacy_cases()
    stale_cases(corpus)
    move_title_cases()
    consent_cases()
    busy_cases()
    notice_cases()
    unit_cases()
    forget_cases()
    chat_cases()
    server.shutdown()
    print(f"docsearch: {TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
