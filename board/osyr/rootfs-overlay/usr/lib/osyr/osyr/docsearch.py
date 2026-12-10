"""osyr files search / osyr files index — find the person's documents by what they say, not only by
their name ("the insurance PDF they sent me in summer", "la factura de la luz de octubre").

Fully local (docs/DOCSEARCH-PLAN.md). One file holds the index, ~/.local/share/osyr/docsearch.db
(mode 0600, inside OSYR's own folder, which the assistant never reads and the box never shows):

- words: SQLite FTS5 (accents folded, so 'factura electrica' finds 'Factura eléctrica');
- meaning: a small multilingual embedding model (granite-embedding-107m-multilingual, Apache 2.0,
  ~115 MB) served by the image's own llama-server with --embedding (osyr-embed.service, started by
  systemd on first use through 127.0.0.1:8086 and stopped after 5 minutes idle, like the vision
  model); its vectors are kept as 384 signed bytes per passage and compared here in plain Python;
- ranking: both lists fused by rank (reciprocal rank fusion), with a small push for a file whose
  date fits the months, season or year the question names, or whose kind it names (PDF, sheet...).

What is indexed: the files under Documents, Downloads (Mail's saved attachments are in
Downloads/Mail), Desktop and Notes (and the person's own XDG names for the first three), never a
hidden folder, never what osyr/zones.py hides (keys, passwords, OSYR's own), never a file whose name
says it holds keys or passwords. Text comes from PDF (pdftotext), ODF (odt, ods, odp), Office
(docx, xlsx, pptx) and plain text; pictures are skipped and counted (the image has no OCR program:
osyr/scan.py).

The indexer (`osyr files index run`) is started by a user timer every 15 minutes
(osyr-docsearch.timer) and works only while the computer is plugged in and not busy: it stops at
once on battery, under load, during a call or a recording, when paused, or after 20 minutes, and
the next run goes on where it stopped (each file is committed on its own; unchanged files, by size
and time, are not read again; a moved file, by its hash, is only renamed). Its process runs with
the lowest CPU and disk priority, and so does the embedding server.

Traces (tools.log, docs/TRACES.md): the command and its code (cli.py), and for a run counts only
(files, passages, skipped by reason, why it stopped). Never a file's name, a word searched or a
passage.
"""
import array
import contextlib
import fcntl
import hashlib
import json
import operator
import os
import re
import shutil
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
import zipfile
from xml.etree import ElementTree

from . import files, trace, zones
from .result import Result, fail

EMBED_URL_ENV = "OSYR_EMBED_URL"
EMBED_URL = "http://127.0.0.1:8086"
MODEL_DIR = "/usr/share/osyr/models/embed"
FOLDERS_ENV = "OSYR_DOCSEARCH_FOLDERS"   # (the tests: folders to index, separated by ':')
FOLDERS = ("Documents", "Downloads", "Desktop", "Notes")
XDG_KEYS = ("XDG_DOCUMENTS_DIR", "XDG_DOWNLOAD_DIR", "XDG_DESKTOP_DIR")

MAX_FILE_BYTES = 60_000_000       # bigger files are skipped (counted as too_big)
TEXT_MAX = 400_000                # characters of one file that are indexed
CHUNK = 900                       # characters in a passage (the model reads at most 512 tokens)
EMBED_MAX_PER_FILE = 24           # passages of one file given a meaning vector (the rest: words only)
EMBED_BATCH = 8
DIM = 384
RUN_BUDGET = 20 * 60              # a background run stops after this many seconds
CHECK_EVERY = 10                  # seconds between checks of power, load and pause
LIMIT = 8                         # results of a search
SEMANTIC_MIN = 0.55               # below this cosine a passage is not "about" the question
RRF_K = 60
SNIPPET = 220

TEXT_KINDS = {".txt": "text", ".md": "text", ".markdown": "text", ".csv": "text", ".tsv": "text", ".tex": "text",
              ".rst": "text", ".org": "text", ".html": "web page", ".htm": "web page", ".eml": "mail"}
KINDS = dict(TEXT_KINDS, **{".pdf": "pdf", ".odt": "document", ".docx": "document", ".ods": "sheet",
                            ".xlsx": "sheet", ".odp": "slides", ".pptx": "slides"})
IMAGES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".tif", ".tiff", ".bmp", ".heic", ".heif"}
# Names that say a file holds keys or passwords: never indexed, whatever the folder (the seven languages)
SECRET_NAME = re.compile(
    r"\.(kdbx|kdb|key|pem|p12|pfx|gpg|pgp|asc|ovpn|keystore|jks|ppk|age)$|^id_(rsa|dsa|ecdsa|ed25519)"
    r"|wallet\.dat$|credential|password|passwort|contrase[nñ]a|contrasenya|senha|mot[ _-]?de[ _-]?passe"
    r"|parola[ _-]?chiave|kennwort|recovery[ _-]?codes?|backup[ _-]?codes?|seed[ _-]?phrase", re.I)
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "site-packages"}

# The question's own words that say nothing about the content, in the seven languages
STOP = set("""
the a an of in on at to for from by with and or my me i you your they them their this that these those it is was
were be been about which what where when who sent send gave give find look search show file files document documents
de del la las el los un una unos unas y o en con por para que qué mi mis me te tu tus su sus lo le les se al es era
fue sobre cual cuál donde dónde cuando cuándo quien quién envió enviaron mandó mandaron dio dieron busca buscar
encuentra encontrar muestra enseña archivo archivos fichero ficheros documento documentos
le la les un une des du de et ou dans sur pour par avec que qui mon ma mes ton ta tes son sa ses ce cette ces il
elle ils elles est était envoyé envoyée trouve trouver cherche chercher montre fichier fichiers
el la els les un una uns unes de del dels i o en amb per que qui meu meva meus meves teu teva seu seva aquest aquesta
em va van enviat trobar troba cerca cercar mostra fitxer fitxers
der die das den dem des ein eine einen einem einer und oder in im an auf zu für von mit mein meine meinen ich du sie
er es ist war wurde welche welcher wo wann wer geschickt gesendet finde finden suche suchen zeige datei dateien
il lo la i gli le un uno una di del della dei delle e o in con per che chi mio mia miei mie tuo tua suo sua è era
mandato inviato trova trovare cerca cercare mostra file
o a os as um uma uns umas de do da dos das e ou em no na nos nas com por para que quem meu minha meus minhas teu tua
seu sua é era enviou enviaram mandou encontra encontrar procura procurar mostra arquivo arquivos ficheiro
""".split())

MONTHS = [  # the twelve months, each in the seven languages (folded: no accents, lower case)
    "january enero gener janvier januar gennaio janeiro jan ene",
    "february febrero febrer fevrier februar febbraio fevereiro feb",
    "march marzo marc mars marz marco mar",
    "april abril abril avril april aprile abril apr abr",
    "may mayo maig mai mai maggio maio",
    "june junio juny juin juni giugno junho jun",
    "july julio juliol juillet juli luglio julho jul",
    "august agosto agost aout august agosto agosto aug ago",
    "september septiembre setembre septembre september settembre setembro sep sept set",
    "october octubre octubre octobre oktober ottobre outubro oct okt ott out",
    "november noviembre novembre novembre november novembre novembro nov",
    "december diciembre desembre decembre dezember dicembre dezembro dec dic dez des"]
MONTH_OF = {w: i + 1 for i, line in enumerate(MONTHS) for w in line.split() if len(w) > 3}
SEASONS = {  # northern hemisphere, as the owner lives
    (6, 7, 8): "summer verano estiu ete sommer estate verao",
    (12, 1, 2): "winter invierno hivern hiver inverno",
    (3, 4, 5): "spring primavera printemps fruhling fruhjahr",
    (9, 10, 11): "autumn fall otono tardor automne herbst autunno outono"}
SEASON_OF = {w: months for months, words in SEASONS.items() for w in words.split()}
KIND_WORDS = {"pdf": "pdf", "sheet": "spreadsheet excel xlsx ods hoja calculo full calcul tableur tabelle foglio "
              "planilha", "slides": "slides presentation presentacion presentacio diapositivas powerpoint "
              "prasentation presentazione apresentacao diapositive folien", "document": "word docx odt"}
KIND_OF = {w: k for k, words in KIND_WORDS.items() for w in words.split()}


# --- Where things are --------------------------------------------------------------------------

def data_dir():
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(files.HOME, ".local", "share"), "osyr")


def db_path():
    return os.path.join(data_dir(), "docsearch.db")


def conf_path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(files.HOME, ".config"), "osyr",
                        "docsearch.json")


def lock_path():
    return os.path.join(data_dir(), "docsearch.lock")


def embed_url():
    return os.environ.get(EMBED_URL_ENV) or EMBED_URL


def read_conf():
    try:
        with open(conf_path()) as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def write_conf(c):
    path = conf_path()
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(c, f)
    os.replace(tmp, path)


def paused():
    return bool(read_conf().get("paused"))


def xdg_dirs():
    """The person's own names for Documents, Downloads and Desktop (~/.config/user-dirs.dirs), if set."""
    out = []
    try:
        with open(os.path.join(files.HOME, ".config", "user-dirs.dirs")) as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k in XDG_KEYS:
                    v = v.strip().strip('"').replace("$HOME", files.HOME)
                    if v.startswith(files.HOME + "/"):
                        out.append(v)
    except OSError:
        pass
    return out


def roots():
    """The folders indexed (real paths, existing, each once, none inside another)."""
    env = os.environ.get(FOLDERS_ENV)
    want = env.split(":") if env else [os.path.join(files.HOME, d) for d in FOLDERS] + xdg_dirs()
    out = []
    for d in want:
        p = os.path.realpath(d)
        if os.path.isdir(p) and not zones.hidden(p) and p not in out:
            out.append(p)
    return [p for p in out if not any(p != q and p.startswith(q + "/") for q in out)]


def secret_name(name):
    return bool(SECRET_NAME.search(name))


def candidates(top):
    """Every file under one folder that may be indexed: (path, kind or 'image'/None)."""
    for d, dirs, names in os.walk(top):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x not in SKIP_DIRS
                         and not zones.hidden(os.path.join(d, x)))
        for n in sorted(names):
            if n.startswith(".") or n.endswith("~"):
                continue
            p = os.path.join(d, n)
            if os.path.islink(p) or zones.hidden(p) or secret_name(n):
                continue
            ext = os.path.splitext(n)[1].lower()
            yield p, KINDS.get(ext) or ("image" if ext in IMAGES else None)


# --- Text out of a file ------------------------------------------------------------------------

class Unreadable(Exception):
    """A file whose text cannot be had; its code says why (never its name)."""


def fold(text):
    return files.fold(text)


PARA = {"p", "h", "si", "tr", "row", "list-item", "page", "table-row"}
BREAK = {"br", "line-break", "tab", "s", "c", "table-cell", "tc"}
SKIP_TEXT = {"instrText", "delText"}


def xml_text(raw):
    """The text of an XML part, a line per paragraph (ODF and Office alike: their tag names, without the
    namespace). The tree is walked with a list, not recursion: a document nested ten thousand deep is read."""
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError:
        raise Unreadable("BAD_XML")
    out = []
    stack = [(root, False)]
    while stack:
        el, closing = stack.pop()
        tag = el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""
        if closing:
            out.append("\n" if tag in PARA else " " if tag in BREAK else "")
            if el.tail:
                out.append(el.tail)
            continue
        if el.text and tag not in SKIP_TEXT:
            out.append(el.text)
        stack.append((el, True))
        stack.extend((child, False) for child in reversed(list(el)))
    return re.sub(r"[ \t]+\n", "\n", "".join(out))


def zip_parts(path, wanted):
    """The named parts of a zip document (patterns), each read up to 20 MB (a zip bomb is not read)."""
    try:
        with zipfile.ZipFile(path) as z:
            names = [i for i in z.infolist() if any(re.fullmatch(w, i.filename) for w in wanted)]
            out = []
            for i in sorted(names, key=lambda i: _natural(i.filename)):
                if i.file_size > 20_000_000:
                    raise Unreadable("PART_TOO_BIG")
                with z.open(i) as f:
                    out.append(f.read(20_000_001))
            return out
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError):
        raise Unreadable("BAD_ZIP")


def _natural(name):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", name)]


def extract(path, kind):
    """The text of a file (up to TEXT_MAX characters) and its title, or Unreadable."""
    ext = os.path.splitext(path)[1].lower()
    title = re.sub(r"[_\-.]+", " ", os.path.splitext(os.path.basename(path))[0]).strip()
    if ext == ".pdf":
        if not shutil.which("pdftotext"):
            raise Unreadable("NO_PDFTOTEXT")
        try:
            r = subprocess.run(["pdftotext", "-enc", "UTF-8", "-l", "60", path, "-"], capture_output=True,
                               timeout=120, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise Unreadable("PDF_TIMEOUT")
        if r.returncode != 0:
            raise Unreadable("PDF_FAILED")
        text = r.stdout.decode("utf-8", errors="replace")
    elif ext in (".odt", ".ods", ".odp"):
        text = "\n".join(xml_text(p) for p in zip_parts(path, [r"content\.xml"]))
    elif ext == ".docx":
        text = "\n".join(xml_text(p) for p in zip_parts(path, [r"word/document\.xml"]))
    elif ext == ".xlsx":
        text = "\n".join(xml_text(p) for p in zip_parts(path, [r"xl/sharedStrings\.xml", r"xl/worksheets/sheet\d+\.xml"]))
    elif ext == ".pptx":
        text = "\n".join(xml_text(p) for p in zip_parts(path, [r"ppt/slides/slide\d+\.xml"]))
    else:
        with open(path, "rb") as f:
            raw = f.read(TEXT_MAX * 2)
        if b"\0" in raw[:4096]:
            raise Unreadable("BINARY")
        text = raw.decode("utf-8", errors="replace")
        if text.count("�") > len(text) // 50:
            text = raw.decode("latin-1")
        if ext in (".html", ".htm"):
            text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", text)
            text = re.sub(r"(?s)<[^>]+>", " ", text)
            text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"[ \t\f\v]+", " ", text.replace("\r", ""))
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return text[:TEXT_MAX], title


def passages(text):
    """The text cut into passages of about CHUNK characters, at paragraph or sentence ends when it can."""
    out, cur = [], ""
    for para in re.split(r"\n\n+", text):
        para = para.strip()
        while len(para) > CHUNK:
            cut = max(para.rfind(". ", 0, CHUNK), para.rfind("\n", 0, CHUNK), para.rfind(" ", 0, CHUNK))
            cut = cut + 1 if cut > CHUNK // 2 else CHUNK
            if cur:
                out.append(cur)
                cur = ""
            out.append(para[:cut].strip())
            para = para[cut:].strip()
        if cur and len(cur) + len(para) + 2 > CHUNK:
            out.append(cur)
            cur = ""
        cur = (cur + "\n\n" + para) if cur else para
    if cur:
        out.append(cur)
    return [p for p in out if p.strip()]


# --- The index ---------------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, size INTEGER, mtime REAL,
    hash TEXT, kind TEXT, title TEXT, status TEXT, why TEXT, chars INTEGER, indexed REAL);
CREATE INDEX IF NOT EXISTS files_hash ON files(hash);
CREATE TABLE IF NOT EXISTS chunks (id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL, seq INTEGER, want_vec INTEGER,
    vec BLOB, norm REAL);
CREATE INDEX IF NOT EXISTS chunks_file ON chunks(file_id);
CREATE INDEX IF NOT EXISTS chunks_todo ON chunks(want_vec) WHERE want_vec = 1 AND vec IS NULL;
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(title, body, tokenize = "unicode61 remove_diacritics 2");
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class NoIndex(Exception):
    pass


def has_fts5():
    try:
        c = sqlite3.connect(":memory:")
        c.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        c.close()
        return True
    except sqlite3.Error:
        return False


def connect(create=True):
    path = db_path()
    if not create and not os.path.exists(path):
        raise NoIndex()
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    old = os.umask(0o077)   # (the database and its journal: the person's alone)
    try:
        db = sqlite3.connect(path, timeout=30)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        if create:
            db.executescript(SCHEMA)
    finally:
        os.umask(old)
    for p in (path, path + "-wal", path + "-shm"):
        with contextlib.suppress(OSError):
            os.chmod(p, 0o600)
    return db


def meta(db, key, value=None):
    if value is None:
        row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None
    db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, str(value)))


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def drop_file(db, file_id):
    for (cid,) in db.execute("SELECT id FROM chunks WHERE file_id = ?", (file_id,)).fetchall():
        db.execute("DELETE FROM fts WHERE rowid = ?", (cid,))
    db.execute("DELETE FROM chunks WHERE file_id = ?", (file_id,))


def store(db, path, st, digest, kind):
    """Read one file and put it in the index (its old passages replaced). Returns its status."""
    row = db.execute("SELECT id FROM files WHERE path = ?", (path,)).fetchone()
    status, why, text, title = "ok", None, "", os.path.basename(path)
    if kind == "image":
        status, why = "skipped", "no_ocr"
    elif st.st_size > MAX_FILE_BYTES:
        status, why = "skipped", "too_big"
    else:
        try:
            text, title = extract(path, kind)
            if not text.strip():
                status, why = "skipped", "no_text"   # (a scanned PDF without its text, an empty file)
        except Unreadable as e:
            status, why = "error", str(e).lower()
        except (OSError, ValueError, MemoryError) as e:
            status, why = "error", type(e).__name__.lower()
    values = (st.st_size, st.st_mtime, digest, kind, title, status, why, len(text), time.time())
    if row:
        fid = row[0]
        drop_file(db, fid)
        db.execute("UPDATE files SET size=?, mtime=?, hash=?, kind=?, title=?, status=?, why=?, chars=?, indexed=? "
                   "WHERE id = ?", values + (fid,))
    else:
        fid = db.execute("INSERT INTO files (size, mtime, hash, kind, title, status, why, chars, indexed, path) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?)", values + (path,)).lastrowid
    # The title (the file's name) is a passage of its own too: a question can be about the name alone
    parts = passages(text) if status == "ok" else []
    for seq, body in enumerate(parts or [""]):
        want = 1 if status == "ok" and seq < EMBED_MAX_PER_FILE else 0
        cid = db.execute("INSERT INTO chunks (file_id, seq, want_vec) VALUES (?, ?, ?)", (fid, seq, want)).lastrowid
        db.execute("INSERT INTO fts (rowid, title, body) VALUES (?, ?, ?)", (cid, title if seq == 0 else "", body))
    return status, why


# --- The embedding model -----------------------------------------------------------------------

class EmbedUnavailable(Exception):
    pass


def embed(texts, timeout=180):
    """One unit vector per text from the embedding server (osyr-embed), as floats."""
    body = json.dumps({"input": texts}).encode()
    req = urllib.request.Request(embed_url() + "/v1/embeddings", body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)["data"]
    except urllib.error.HTTPError as e:
        raise EmbedUnavailable(f"HTTP_{e.code}")
    except (OSError, ValueError, KeyError) as e:
        raise EmbedUnavailable(type(e).__name__)
    out = []
    for d in sorted(data, key=lambda d: d.get("index", 0)):
        v = d["embedding"]
        if len(v) != DIM:
            raise EmbedUnavailable("WRONG_DIM")
        out.append(v)
    return out


def quantize(v):
    """A vector as DIM signed bytes and its length (the bytes' own, for the cosine)."""
    m = max(abs(x) for x in v) or 1.0
    q = array.array("b", (max(-127, min(127, round(x * 127 / m))) for x in v))
    return q.tobytes(), sum(x * x for x in q) ** 0.5 or 1.0


def embed_pending(db, stop):
    """Meaning vectors for the passages still without one, newest files first. Returns how many."""
    done = 0
    while not stop():
        rows = db.execute("SELECT c.id, f.title, fts.body FROM chunks c JOIN files f ON f.id = c.file_id "
                          "JOIN fts ON fts.rowid = c.id WHERE c.want_vec = 1 AND c.vec IS NULL "
                          "ORDER BY f.mtime DESC, c.seq LIMIT ?", (EMBED_BATCH,)).fetchall()
        if not rows:
            break
        texts = [(f"{title}\n{body}" if title and body else body or title)[:CHUNK + 200] for _, title, body in rows]
        try:
            vecs = embed(texts)
        except EmbedUnavailable:
            if len(rows) == 1:
                raise
            vecs = []
            for t in texts:   # (one passage the server refuses must not stop the rest)
                try:
                    vecs.append(embed([t[:CHUNK // 2]])[0])
                except EmbedUnavailable as e:
                    if str(e).startswith("HTTP_"):   # (the server answered: this passage, not the server)
                        vecs.append(None)
                    else:
                        raise
        for (cid, _, _), v in zip(rows, vecs):
            if v is None:
                db.execute("UPDATE chunks SET want_vec = 0 WHERE id = ?", (cid,))
            else:
                blob, norm = quantize(v)
                db.execute("UPDATE chunks SET vec = ?, norm = ? WHERE id = ?", (blob, norm, cid))
        db.commit()
        done += len(rows)
    return done


# --- Running the indexer -----------------------------------------------------------------------

def busy_reason(background, started):
    """Why a run must stop now, or None."""
    if paused():
        return "paused"
    if not background:
        return None
    if time.monotonic() - started > RUN_BUDGET:
        return "budget"
    try:
        from . import power
        if not power.on_ac():
            return "battery"
    except Exception:   # noqa: BLE001 (a laptop that cannot tell: index all the same)
        pass
    try:
        load = os.getloadavg()[0]
        if load > max(2.0, (os.cpu_count() or 2) * 0.6) + 2.5:   # (+2.5: this run and its server count too)
            return "load"
    except OSError:
        pass
    try:
        from . import idle
        if idle.busy():
            return "busy"
    except Exception:   # noqa: BLE001
        pass
    return None


@contextlib.contextmanager
def run_lock():
    os.makedirs(data_dir(), mode=0o700, exist_ok=True)
    fd = os.open(lock_path(), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        yield False
        return
    try:
        os.ftruncate(fd, 0)
        os.write(fd, str(os.getpid()).encode())
        yield True
    finally:
        os.close(fd)


def running():
    """The pid of an indexer at work, or None."""
    try:
        fd = os.open(lock_path(), os.O_RDONLY)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return None
    except OSError:
        pid = os.read(fd, 20).decode(errors="ignore").strip()
        return int(pid) if pid.isdigit() else -1
    finally:
        os.close(fd)


def index_run(args):
    if not has_fts5():
        return unavailable()
    background = bool(getattr(args, "background", False))
    if background:
        with contextlib.suppress(OSError):
            os.nice(19)
        with contextlib.suppress(OSError, AttributeError):
            os.sched_setscheduler(0, os.SCHED_IDLE, os.sched_param(0))
    with run_lock() as mine:
        if not mine:
            return Result(True, "INDEX_ALREADY_RUNNING", {"pid": running()}, text="The index is being built already.")
        return _run(background)


def _run(background):
    started = time.monotonic()
    last = [0.0, None]

    def stop():
        if time.monotonic() - last[0] >= CHECK_EVERY or last[1]:
            last[0], last[1] = time.monotonic(), last[1] or busy_reason(background, started)
        return last[1]

    counts = {"seen": 0, "new": 0, "changed": 0, "moved": 0, "removed": 0, "ok": 0, "skipped": 0, "error": 0,
              "embedded": 0}
    reasons = {}
    stopped = stop()
    if stopped:   # (before the database is opened: a forgotten index is not made again while paused)
        return finish(None, counts, reasons, stopped, started)
    db = connect()
    known = {p: (s, m, i) for i, p, s, m in db.execute("SELECT id, path, size, mtime FROM files")}
    todo, seen, walked = [], set(), True
    for top in roots():
        for path, kind in candidates(top):
            if kind is None:
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            seen.add(path)
            counts["seen"] += 1
            k = known.get(path)
            if k and k[0] == st.st_size and k[1] == st.st_mtime:
                continue
            todo.append((st.st_mtime, path, kind, st, bool(k)))
            if counts["seen"] % 500 == 0 and stop():
                walked = False
                break
        if not walked:
            break
    gone = [(p, v[2]) for p, v in known.items() if p not in seen] if walked else []
    gone_by_hash = {}
    for p, fid in gone:
        h = db.execute("SELECT hash FROM files WHERE id = ?", (fid,)).fetchone()[0]
        gone_by_hash.setdefault(h, []).append((p, fid))
    # The newest first: what came in last is what the person looks for first
    todo.sort(key=lambda t: t[0], reverse=True)
    for mtime, path, kind, st, had in todo:
        if stop():
            break
        try:
            digest = file_hash(path) if st.st_size <= MAX_FILE_BYTES else f"size:{st.st_size}"
        except OSError:
            continue
        twin = gone_by_hash.get(digest)
        if twin and not had:
            old, fid = twin.pop()
            db.execute("UPDATE files SET path = ?, mtime = ? WHERE id = ?", (path, st.st_mtime, fid))
            gone.remove((old, fid))
            counts["moved"] += 1
            db.commit()
            continue
        status, why = store(db, path, st, digest, kind)
        db.commit()
        counts["changed" if had else "new"] += 1
        counts[status] += 1
        if why:
            reasons[why] = reasons.get(why, 0) + 1
    if walked and not stop():
        for p, fid in gone:
            drop_file(db, fid)
            db.execute("DELETE FROM files WHERE id = ?", (fid,))
            counts["removed"] += 1
        db.commit()
    embed_error = None
    if not stop():
        try:
            counts["embedded"] = embed_pending(db, stop)
        except EmbedUnavailable as e:
            embed_error = str(e)
            trace.record("files index embed", "fail", "INDEX_EMBED_UNAVAILABLE", None, embed_error)
    return finish(db, counts, reasons, stop() or ("embed_unavailable" if embed_error else None), started)


def finish(db, counts, reasons, stopped, started):
    took = time.monotonic() - started
    if db is not None:
        meta(db, "last_run", time.strftime("%Y-%m-%dT%H:%M:%S"))
        meta(db, "last_stop", stopped or "done")
        meta(db, "last_seconds", round(took, 1))
        db.commit()
        db.close()
    data = dict(counts, stopped=stopped or None, skipped_why=reasons, seconds=round(took, 1))
    r = Result(True, "OK" if not stopped else "INDEX_STOPPED", data,
               {"paused": "Indexing is paused: osyr files index resume.",
                "battery": "It goes on when the computer is plugged in.",
                "embed_unavailable": "Searching by words works; by meaning, once the embedding model answers "
                                     "(systemctl status osyr-embed).",
                }.get(stopped, "It goes on by itself at the next run." if stopped else None),
               text=(f"Indexed: {counts['new']} new, {counts['changed']} changed, {counts['moved']} moved, "
                     f"{counts['removed']} removed, {counts['embedded']} passages given a meaning"
                     + (f"; stopped ({stopped})" if stopped else "")))
    r.trace = (f"seen {counts['seen']} new {counts['new']} changed {counts['changed']} moved {counts['moved']} "
               f"removed {counts['removed']} error {counts['error']} skipped {counts['skipped']} "
               f"embedded {counts['embedded']} stop {stopped or 'done'}")
    return r


def unavailable():
    return fail("INDEX_UNAVAILABLE", "This OSYR's SQLite has no full-text search (FTS5): update OSYR (osyr update).",
                text="Searching inside documents needs a newer OSYR.")


# --- Searching ---------------------------------------------------------------------------------

def query_terms(q):
    words = [w for w in re.findall(r"\w+", fold(q)) if w]
    terms = [w for w in words if w not in STOP and len(w) > 1]
    return terms or [w for w in words if len(w) > 1]


def time_hint(terms):
    """The months and the year the question names: ({1..12}, year or None)."""
    months, year = set(), None
    for t in terms:
        if t in MONTH_OF:
            months.add(MONTH_OF[t])
        elif t in SEASON_OF:
            months.update(SEASON_OF[t])
        elif re.fullmatch(r"(19|20)\d\d", t):
            year = int(t)
    return months, year


def about(terms):
    """What the question is about, for the meaning: its own words without the time and the kind of file
    ('the insurance PDF they sent me in summer' -> 'insurance'). Measured on the test corpus: the whole
    question scored the right document 4th, its subject alone 1st or 2nd (docs/DOCSEARCH-PLAN.md)."""
    return " ".join(t for t in terms if t not in MONTH_OF and t not in SEASON_OF and t not in KIND_OF
                    and not re.fullmatch(r"(19|20)\d\d", t))


def fts_query(terms):
    """An FTS5 query: any of the words (a word of 4 letters or more also as the start of a longer one)."""
    parts = []
    for t in terms:
        t = t.replace('"', "")
        if t in MONTH_OF or t in SEASON_OF:
            continue   # (a month is matched on the date, below; a word on the page that says 'summer' is weak)
        parts.append(f'"{t}"*' if len(t) >= 4 else f'"{t}"')
    return " OR ".join(parts)


def search_index(query, limit=LIMIT, use_meaning=True):
    """[(file row dict, score, why, snippet)], and whether meaning was used. Raises NoIndex."""
    db = connect(create=False)
    try:
        terms = query_terms(query)
        months, year = time_hint(terms)
        kinds = {KIND_OF[t] for t in terms if t in KIND_OF}
        lexical, semantic, snippets, cover = {}, {}, {}, {}
        fq = fts_query([t for t in terms if t not in KIND_OF] or terms)
        if fq:
            rows = db.execute("SELECT c.file_id, c.id, bm25(fts, 4.0, 1.0) AS r, "
                              "snippet(fts, 1, '[', ']', '…', 18) FROM fts JOIN chunks c ON c.id = fts.rowid "
                              "WHERE fts MATCH ? ORDER BY r LIMIT 300", (fq,)).fetchall()
            for fid, cid, rank, snip in rows:
                if fid not in lexical:
                    lexical[fid] = len(lexical)
                    snippets[fid] = snip
            # How many of the question's words each file has: one common word ('facture' in every bill) is
            # weak evidence, so a file's word rank counts in proportion to the share of words it holds
            words = [t for t in terms if t not in KIND_OF and fts_query([t])]
            if len(words) > 1:
                for t in words:
                    for (fid,) in db.execute("SELECT DISTINCT c.file_id FROM fts JOIN chunks c ON c.id = fts.rowid "
                                             "WHERE fts MATCH ? LIMIT 5000", (fts_query([t]),)):
                        if fid in lexical:
                            cover[fid] = cover.get(fid, 0) + 1 / len(words)
        meaning = False
        if use_meaning and db.execute("SELECT 1 FROM chunks WHERE vec IS NOT NULL LIMIT 1").fetchone():
            try:
                qv, qn = quantize(embed([about(terms) or query], timeout=60)[0])
                meaning = True
            except EmbedUnavailable as e:
                trace.record("files search embed", "fail", "INDEX_EMBED_UNAVAILABLE", None, str(e))
            if meaning:
                q = array.array("b", qv).tolist()
                best = {}
                mul = operator.mul
                for cid, fid, blob, norm in db.execute("SELECT id, file_id, vec, norm FROM chunks WHERE vec IS NOT NULL"):
                    s = sum(map(mul, q, array.array("b", blob))) / (qn * norm)
                    if s > best.get(fid, (-1, 0))[0]:
                        best[fid] = (s, cid)
                ranked = sorted(best.items(), key=lambda kv: -kv[1][0])
                top = ranked[0][1][0] if ranked else 0
                for fid, (s, cid) in ranked[:200]:
                    if s < SEMANTIC_MIN or s < top - 0.15:
                        break
                    semantic[fid] = (len(semantic), s, cid)
        scores = {}
        for fid, r in lexical.items():
            scores[fid] = scores.get(fid, 0) + cover.get(fid, 1.0) ** 2 / (RRF_K + r)
        for fid, (r, s, cid) in semantic.items():
            scores[fid] = scores.get(fid, 0) + 1 / (RRF_K + r)
        out = []
        for fid, sc in scores.items():
            row = db.execute("SELECT path, title, kind, mtime, size FROM files WHERE id = ?", (fid,)).fetchone()
            if not row:
                continue
            path, title, kind, mtime, size = row
            when = time.localtime(mtime)
            if months and when.tm_mon in months:
                sc *= 1.3
            if year and when.tm_year == year:
                sc *= 1.3
            if kinds:   # ('the PDF of ...': a file of another kind is rarely the one meant, but stays listed)
                sc *= 1.5 if kind in kinds else 0.6
            why = (["words"] if fid in lexical else []) + (["meaning"] if fid in semantic else [])
            snip = snippets.get(fid)
            if not snip and fid in semantic:
                body = db.execute("SELECT body FROM fts WHERE rowid = ?", (semantic[fid][2],)).fetchone()
                snip = (body[0] if body else "")[:SNIPPET]
            out.append(({"path": path, "title": title, "kind": kind, "mtime": mtime, "size": size}, sc, why,
                        " ".join((snip or "").split())[:SNIPPET + 40]))
        out.sort(key=lambda x: -x[1])
        return out[:limit], meaning
    finally:
        db.close()


def hits_as_data(hits):
    top = hits[0][1] if hits else 1
    return [{"path": files.short(f["path"]), "title": f["title"], "kind": f["kind"],
             "date": time.strftime("%Y-%m-%d", time.localtime(f["mtime"])), "snippet": snip,
             "score": round(sc / top, 2), "why": "+".join(why)} for f, sc, why, snip in hits]


def search(args):
    query = " ".join(args.words).strip()
    if not query:
        return fail("USAGE", "Say what the document is about: osyr files search <words>")
    if not has_fts5():
        return unavailable()
    # The passages found are the person's documents: a remote provider sees them only after a yes
    provider = os.environ.get(files.REMOTE_ENV) or ""
    if provider:
        token = hashlib.sha256("\0".join(["files-search", provider, query]).encode()).hexdigest()[:12]
        if getattr(args, "confirm", None) != token:
            question = (f"Search inside your documents for: {query}. The names of the files found and the "
                        f"passages that match go to {provider}.")
            return Result(False, "CONFIRM_REQUIRED", {}, question, confirm=token, text=question)
    try:
        hits, meaning = search_index(query, max(1, min(args.limit, 30)))
    except NoIndex:
        return Result(True, "INDEX_EMPTY", {"files": []}, "The documents are not indexed yet (it happens by itself "
                      "while the computer is plugged in and free; osyr files index status). Try osyr files find <words>.",
                      text="Your documents are not indexed yet.")
    except sqlite3.Error as e:
        return fail("INDEX_BROKEN", "The index cannot be read: osyr files index rebuild.", {"error": type(e).__name__})
    pending = _pending()
    hint = None
    if not meaning:
        hint = "Only by words: the search by meaning is not ready (osyr files index status)."
    elif pending:
        hint = f"{pending} documents are still being indexed: some may be missing."
    if not hits:
        return Result(True, "FILES_NONE", {"files": []}, (hint + " " if hint else "") +
                      "Nothing in the documents matches: try other words, or osyr files find <name>.",
                      text="Nothing in your documents matches.")
    data = hits_as_data(hits)
    r = Result(True, "OK", {"files": data, "by_meaning": meaning}, hint,
               text="\n".join(f'{h["date"]}  {h["path"]}\n    {h["snippet"]}' for h in data))
    r.trace = f"results {len(data)} meaning {'yes' if meaning else 'no'}"
    return r


def _pending():
    try:
        db = connect(create=False)
    except NoIndex:
        return 0
    try:
        return db.execute("SELECT COUNT(DISTINCT file_id) FROM chunks WHERE want_vec = 1 AND vec IS NULL").fetchone()[0]
    except sqlite3.Error:
        return 0
    finally:
        db.close()


# --- Status, pause, resume, rebuild, forget ----------------------------------------------------

def model_file():
    try:
        return next((os.path.join(MODEL_DIR, n) for n in sorted(os.listdir(MODEL_DIR)) if n.endswith(".gguf")), None)
    except OSError:
        return None


def status(args):
    data = {"paused": paused(), "running": running(), "folders": [files.short(p) for p in roots()],
            "fts5": has_fts5(), "model": os.path.basename(model_file() or "") or None}
    try:
        db = connect(create=False)
    except NoIndex:
        data.update(indexed=0, exists=False)
        return Result(True, "OK", data, "Indexing starts by itself while the computer is plugged in and free.",
                      text="Not indexed yet." + (" Paused." if data["paused"] else ""))
    try:
        by = dict(db.execute("SELECT status, COUNT(*) FROM files GROUP BY status").fetchall())
        why = dict(db.execute("SELECT why, COUNT(*) FROM files WHERE why IS NOT NULL GROUP BY why").fetchall())
        chunks, vecs, todo = db.execute("SELECT COUNT(*), COUNT(vec), SUM(want_vec = 1 AND vec IS NULL) "
                                        "FROM chunks").fetchone()
        errors = [files.short(p) for (p,) in db.execute("SELECT path FROM files WHERE status = 'error' "
                                                         "ORDER BY mtime DESC LIMIT 5")]
        data.update(exists=True, indexed=by.get("ok", 0), skipped=by.get("skipped", 0), errors=by.get("error", 0),
                    why=why, passages=chunks, with_meaning=vecs, waiting_meaning=todo or 0,
                    last_run=meta(db, "last_run"), last_stop=meta(db, "last_stop"), unreadable=errors)
    finally:
        db.close()
    size = sum(os.path.getsize(p) for p in (db_path(), db_path() + "-wal") if os.path.exists(p))
    data["size"] = files.human(size)
    text = (f"{data['indexed']} documents indexed ({data['passages']} passages, {data['with_meaning']} by meaning), "
            f"{data['skipped']} skipped, {data['errors']} unreadable; index {data['size']}"
            + (f"; pictures skipped (no text reader for images): {why.get('no_ocr')}" if why.get("no_ocr") else "")
            + ("; paused" if data["paused"] else "") + ("; indexing now" if data["running"] else "")
            + (f"; last run {data['last_run']} ({data['last_stop']})" if data["last_run"] else ""))
    if errors:
        text += "\nCould not read: " + ", ".join(errors)
    return Result(True, "OK", data, text=text)


def kick():
    """Start the background run now (systemd), if there is a user manager; never fails."""
    if not shutil.which("systemctl"):
        return False
    try:
        return subprocess.run(["systemctl", "--user", "start", "--no-block", "osyr-docsearch.service"],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def pause(args):
    c = read_conf()
    c["paused"] = True
    write_conf(c)
    return Result(True, "OK", {"paused": True, "running": running()},
                  text="Indexing paused: a run in progress stops within seconds. osyr files index resume goes on.")


def resume(args):
    c = read_conf()
    c["paused"] = False
    write_conf(c)
    started = kick()
    return Result(True, "OK", {"paused": False, "started": started},
                  text="Indexing goes on" + (" now." if started else " at the next run (every 15 minutes)."))


def remove_db():
    for p in (db_path(), db_path() + "-wal", db_path() + "-shm", db_path() + "-journal"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(p)


def rebuild(args):
    pid = running()
    if pid:
        return fail("INDEX_BUSY", "The index is being built right now: osyr files index pause, then rebuild.")
    remove_db()
    c = read_conf()
    c["paused"] = False
    write_conf(c)
    started = kick()
    return Result(True, "OK", {"started": started},
                  text="The index was deleted and is built again" + (" now." if started else " at the next run."))


def forget(args):
    pid = running()
    if pid:
        return fail("INDEX_BUSY", "The index is being built right now: osyr files index pause, then forget.")
    existed = os.path.exists(db_path())
    remove_db()
    c = read_conf()
    c["paused"] = True
    write_conf(c)
    return Result(True, "OK", {"deleted": existed, "paused": True},
                  text="The index of your documents is deleted and indexing is paused (osyr files index resume "
                       "builds it again).")


def register(s):
    """Inside 'osyr files': search, and index status|pause|resume|rebuild|forget|run."""
    se = s.add_parser("search", help="find documents by what they say (the index): words or meaning")
    se.add_argument("words", nargs="+")
    se.add_argument("--limit", type=int, default=LIMIT)
    se.add_argument("--confirm", metavar="TOKEN")
    se.set_defaults(func=search)
    ix = s.add_parser("index", help="the index of your documents: status, pause, resume, rebuild, forget")
    xs = ix.add_subparsers(dest="index_action")
    ix.set_defaults(func=status)
    xs.add_parser("status", help="how much is indexed").set_defaults(func=status)
    xs.add_parser("pause", help="stop indexing until resume").set_defaults(func=pause)
    xs.add_parser("resume", help="go on indexing").set_defaults(func=resume)
    xs.add_parser("rebuild", help="delete the index and build it again").set_defaults(func=rebuild)
    xs.add_parser("forget", help="delete the index and pause indexing").set_defaults(func=forget)
    r = xs.add_parser("run", help="index now (the timer runs it in the background)")
    r.add_argument("--background", action="store_true", help="only while plugged in and not busy, at low priority")
    r.set_defaults(func=index_run)
