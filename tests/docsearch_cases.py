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
import zipfile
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
if not shutil.which("pdftotext"):
    fake = os.path.join(WORK, "bin")
    os.makedirs(fake)
    with open(os.path.join(fake, "pdftotext"), "w") as f:
        f.write("#!/usr/bin/env python3\nimport re, sys\nraw = open(sys.argv[-2], 'rb').read().decode('latin-1')\n"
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
    check("time-hint", docsearch.time_hint(["verano", "2026"]) == ({6, 7, 8}, 2026) and
          docsearch.time_hint(["octobre"]) == ({10}, None) and docsearch.time_hint(["outubro"]) == ({10}, None))
    check("about", docsearch.about(docsearch.query_terms("the insurance PDF they sent me in summer")) == "insurance",
          docsearch.about(docsearch.query_terms("the insurance PDF they sent me in summer")))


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
    for w in ("pause", "resume", "rebuild", "forget", "run"):
        check(f"chat-index-{w}-asks", not ro(["files", "index", w, "--json"]))
    check("chat-rebuild-no-always", chat.always_key(["files", "index", "rebuild"]) == "" and
          chat.always_key(["files", "index", "forget"]) == "" and chat.always_key(["files", "index", "pause"]) != "")
    line = chat.TOOLS[0]["function"]["description"]
    check("chat-line", "files search <what it says>" in line and "files index [pause|resume|rebuild|forget]" in line)


def main():
    corpus = docsearch_corpus.make(HOME, 120, seed=3)
    if not docsearch.has_fts5():
        print("SKIP: this computer's SQLite has no FTS5")
        return 0
    extraction_cases()
    index_cases(corpus)
    search_cases(corpus)
    remote_cases()
    incremental_cases(corpus)
    pause_cases()
    no_embedder_cases()
    cli_cases(corpus)
    forget_cases()
    chat_cases()
    server.shutdown()
    print(f"docsearch: {TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
