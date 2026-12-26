"""osyr files search / osyr files index — find the person's documents by what they say, not only by
their name ("the insurance PDF they sent me in summer", "la factura de la luz de octubre").

Fully local (docs/DOCSEARCH-PLAN.md). One file holds the index, ~/.local/share/osyr/docsearch.db
(mode 0600, inside OSYR's own folder, which the assistant never reads and the box never shows):

- words: SQLite FTS5 (accents folded, so 'factura electrica' finds 'Factura eléctrica');
- meaning: a small multilingual embedding model (granite-embedding-107m-multilingual, Apache 2.0,
  ~115 MB) served by the image's own llama-server with --embedding (osyr-embed.service on a unix
  socket, reached through the model guard's embed.sock, started on first use and stopped after 5 minutes
  idle, like the vision model); its vectors are kept as 384 signed bytes per passage and compared here in Python;
- ranking: both lists fused by rank (reciprocal rank fusion), a file's word rank weighted by the share
  of the question's words it holds, with a push for a file whose date fits the months, season or year
  the question names as a time, or whose kind it names (PDF, sheet...).

What is indexed: the files under Documents, Downloads (Mail's saved attachments are in Downloads/Mail),
Desktop and Notes, the person's own XDG names for the first three, and the folders added with
`osyr files index add` (less those removed): only folders strictly inside the home, links resolved
(folder_refused). Never a hidden folder, never what osyr/zones.py hides (keys, passwords, OSYR's own),
never a link or a file whose name says it holds keys or passwords. Text comes from PDF (pdftotext), ODF
(odt, ods, odp), Office (docx, xlsx, pptx) and plain text, each file read in a child process with hard
limits of processor, clock and memory (extract_isolated); pictures are skipped and counted (the image
has no OCR program: osyr/scan.py).

The indexer (`osyr files index run`) is started by a user timer every 15 minutes
(osyr-docsearch.timer) and works only while the computer is plugged in and not busy: it stops on
battery, under load, while the agent's model writes or the chat was used in the last 2 minutes, during
a call or a recording, after 20 minutes, and within a second of a pause. The next run goes on where it
stopped (each file is committed on its own; unchanged files, by size and time, are not read again; a
moved file, by its hash, is only renamed; a file that cannot be read is marked and tried again after
RETRY_DAYS). Whatever is no longer allowed or no longer there leaves the index at the start of every
run, and a search never shows such a file. Its process runs with the lowest CPU and disk priority, and
so does the embedding server.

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
import sys
import time
import urllib.error
import urllib.request
import zipfile

from . import files, llamaclient, trace, zones
from .result import Result, fail

EMBED_URL_ENV = "OSYR_EMBED_URL"
EMBED_URL = llamaclient.base("embed")   # the model guard's embed.sock (osyr/llamaclient.py)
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
le la les un une des du de et ou dans sur pour par avec que qui mon ma mes ton ta tes sa ses ce cette ces il
elle ils elles est était envoyé envoyée trouve trouver cherche chercher montre fichier fichiers
el la els les un una uns unes de del dels i o en amb per que qui meu meva meus meves teu teva seu seva aquest aquesta
em va van enviat trobar troba cerca cercar mostra fitxer fitxers
der die das den dem des ein eine einen einem einer und oder in im an auf zu für von mit mein meine meinen ich du sie
er es ist war wurde welche welcher wo wann wer geschickt gesendet finde finden suche suchen zeige datei dateien
il lo la i gli le un uno una di del della dei delle e o in con per che chi mio mia miei mie tuo tua suo sua è era
inviato trova trovare cerca cercare mostra file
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
# Month and season words that are also ordinary words or names: a time only in context (time_hint)
AMBIGUOUS = {"fall", "marco", "estate", "mars", "april", "august", "june", "mai", "sept", "marc", "juni", "juli"}
TIME_BEFORE = set("""in en de del dels d a al em no na nel nell im am au this last next past since during until
este esta aquest aquesta cet cette ce questo questa dieses diesem diesen letzten pasado pasada passat passada dernier
derniere scorso scorsa passado durante pendant durant wahrend desde depuis seit dal""".split())
AGENT_SLOTS = llamaclient.base("llama") + "/slots"   # the agent's own model, through the guard (ids, is_processing)
CHAT_QUIET = 120                              # seconds after the chat's last line before indexing goes on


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
                    out.append(v.strip().strip('"').replace("$HOME", files.HOME))
    except OSError:
        pass
    return out


def folder_refused(path):
    """Why a folder may not be indexed (a code), or None. Only a real folder strictly inside the home: never the
    home itself or above it, never a link that leads out of it (each is resolved first), never a hidden folder or
    one of zones.hidden() (keys, passwords, OSYR's own). A wrong XDG_DESKTOP_DIR="$HOME/" or a ~/Documents that is
    a link to / would otherwise have the whole home, or the whole disk, indexed."""
    home = os.path.realpath(files.HOME)
    p = os.path.realpath(path)
    if not p.startswith(home + "/"):
        return "NOT_INSIDE_HOME"
    if any(part.startswith(".") for part in p[len(home) + 1:].split("/")) or zones.hidden(p):
        return "HIDDEN"
    if not os.path.isdir(p):
        return "NOT_A_FOLDER"
    return None


def wanted_folders():
    """The folders asked for, before checking: the defaults (or OSYR_DOCSEARCH_FOLDERS in the tests), the XDG names,
    the ones added with 'osyr files index add', less the ones removed."""
    env = os.environ.get(FOLDERS_ENV)
    if env:
        base = env.split(":")
    else:
        base = [os.path.join(files.HOME, d) for d in FOLDERS] + xdg_dirs()
    c = read_conf()
    base += [os.path.join(files.HOME, p) for p in c.get("add", []) if isinstance(p, str)]
    removed = {os.path.realpath(os.path.join(files.HOME, p)) for p in c.get("remove", []) if isinstance(p, str)}
    return [d for d in base if os.path.realpath(d) not in removed]


def roots():
    """The folders indexed: real paths strictly inside the home (folder_refused), each once, none inside another."""
    out = []
    for d in wanted_folders():
        if folder_refused(d):
            continue
        p = os.path.realpath(d)
        if p not in out:
            out.append(p)
    return [p for p in out if not any(p != q and p.startswith(q + "/") for q in out)]


def secret_name(name):
    return bool(SECRET_NAME.search(name))


def kind_of(name):
    ext = os.path.splitext(name)[1].lower()
    return KINDS.get(ext) or ("image" if ext in IMAGES else None)


def allowed(path, rts):
    """May this file be in the index now? Under one of the folders, by no hidden or skipped folder, not a link, not
    a hidden place or a secret-looking name, of a kind that is indexed. Checked when walking, again for every file
    already indexed at the start of each run, and for every result of a search."""
    name = os.path.basename(path)
    if name.startswith(".") or name.endswith("~") or secret_name(name) or not kind_of(name):
        return False
    for r in rts:
        if path.startswith(r + "/"):
            dirs = path[len(r) + 1:].split("/")[:-1]
            if any(d.startswith(".") or d in SKIP_DIRS for d in dirs):
                return False
            return not zones.hidden(path) and not os.path.islink(path) and not zones.holds_private_key(path)
    return False


def candidates(top):
    """Every file under one folder that may be indexed: (path, kind or None)."""
    for d, dirs, names in os.walk(top):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x not in SKIP_DIRS
                         and not zones.hidden(os.path.join(d, x)))
        for n in sorted(names):
            if n.startswith(".") or n.endswith("~"):
                continue
            p = os.path.join(d, n)
            if os.path.islink(p) or zones.hidden(p) or secret_name(n) or zones.holds_private_key(p):
                continue
            yield p, kind_of(n)


# --- Text out of a file ------------------------------------------------------------------------
# Every file is read in a child process with hard limits (extract_isolated): a hostile or broken file can
# neither hang the indexer nor take its memory, and a pause is obeyed within a second. Inside it, every step
# is linear and bounded: XML is streamed with expat, HTML with html.parser, whitespace is tidied line by line
# (no regular expression over the text), and the text kept is capped at TEXT_MAX characters.

EXTRACT_CPU = 60                  # seconds of processor for one file (pdftotext's included: inherited)
EXTRACT_WALL = 900                # seconds of clock (at idle priority it may wait; never forever)
EXTRACT_MEM = 384 * 1024 * 1024   # address space of the child (the service's MemoryMax is 400 MB)
PARTS_MAX = 300                   # parts of one zip document read
PART_BYTES = 20_000_000           # uncompressed bytes of one part
ZIP_BYTES = 60_000_000            # uncompressed bytes of one document in all
PDF_PAGES = 60
RETRY_DAYS = 7                    # a file that failed is tried again after this many days
LIB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The kinds read in a child process: a program of its own (pdftotext) or a zip that inflates. The first index of
# 2,000 files took 686 s with every file in a child (a Python start each) and 357 s before; text is read here
ISOLATED = {".pdf", ".odt", ".ods", ".odp", ".docx", ".xlsx", ".pptx"}


class Unreadable(Exception):
    """A file whose text cannot be had; its code says why (never its name)."""


class Interrupted(Exception):
    """The run must stop (pause, battery, load): the file is not marked, it is read at the next run."""


class Full(Exception):
    pass


def fold(text):
    return files.fold(text)


class Sink:
    """The text of one file as it is read, cut at `cap` characters (Full is raised then: reading stops)."""

    def __init__(self, cap=TEXT_MAX):
        self.parts, self.n, self.cap = [], 0, cap

    def add(self, s):
        if not s:
            return
        room = self.cap - self.n
        if room <= 0:
            raise Full()
        s = s[:room]
        self.parts.append(s)
        self.n += len(s)
        if self.n >= self.cap:
            raise Full()

    def text(self):
        return "".join(self.parts)


PARA = {"p", "h", "si", "tr", "row", "list-item", "page", "table-row"}
BREAK = {"br", "line-break", "tab", "s", "c", "table-cell", "tc"}
SKIP_TEXT = {"instrText", "delText"}


def xml_into(read, sink):
    """Stream an XML part into the sink with expat (no tree in memory; expat itself refuses entity bombs): the
    text in order, a line per paragraph, a space between cells, ODF's and Office's tag names alike."""
    from xml.parsers import expat
    p = expat.ParserCreate(namespace_separator="}")
    depth = [0]

    def start(name, attrs):
        if name.rsplit("}", 1)[-1] in SKIP_TEXT:
            depth[0] += 1

    def end(name):
        tag = name.rsplit("}", 1)[-1]
        if tag in SKIP_TEXT:
            depth[0] -= 1
        elif tag in PARA:
            sink.add("\n")
        elif tag in BREAK:
            sink.add(" ")

    def chars(data):
        if not depth[0]:
            sink.add(data)

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, chars
    try:
        while True:
            block = read(1 << 16)
            if not block:
                break
            p.Parse(block, False)
        p.Parse(b"", True)
    except expat.ExpatError:
        raise Unreadable("BAD_XML")


def xml_text(raw, cap=TEXT_MAX):
    """The text of one XML part given whole (the tests; the indexer streams)."""
    import io
    sink = Sink(cap)
    try:
        xml_into(io.BytesIO(raw).read, sink)
    except Full:
        pass
    return tidy(sink.text())


def zip_into(path, wanted, sink):
    """The named parts of a zip document (patterns), in order, streamed into the sink: at most PARTS_MAX parts and
    ZIP_BYTES in all; a part said to be bigger than PART_BYTES is refused (a zip bomb is never inflated)."""
    try:
        with zipfile.ZipFile(path) as z:
            names = [i for i in z.infolist() if any(re.fullmatch(w, i.filename) for w in wanted)]
            total = 0
            for i in sorted(names, key=lambda i: _natural(i.filename))[:PARTS_MAX]:
                if i.file_size > PART_BYTES:
                    raise Unreadable("PART_TOO_BIG")
                total += i.file_size
                if total > ZIP_BYTES:
                    break
                with z.open(i) as f:
                    xml_into(f.read, sink)
                sink.add("\n")
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError, zlib_error()):
        raise Unreadable("BAD_ZIP")


def zlib_error():
    import zlib
    return zlib.error


def _natural(name):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", name)]


def html_into(text, sink):
    """A web page's text with html.parser (linear), without its scripts and styles."""
    from html.parser import HTMLParser

    class P(HTMLParser):
        skip = 0

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style"):
                self.skip += 1
            elif tag in ("p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"):
                sink.add("\n")

        def handle_endtag(self, tag):
            if tag in ("script", "style") and self.skip:
                self.skip -= 1

        def handle_data(self, data):
            if not self.skip:
                sink.add(data)

    P(convert_charrefs=True).feed(text)


def tidy(text):
    """Whitespace made plain, line by line, without a regular expression: runs of spaces become one, empty lines
    one. Linear in the text whatever it holds."""
    out, blank = [], False
    for line in text.replace("\r", "").split("\n"):
        line = " ".join(line.split())
        if line:
            out.append(line)
            blank = False
        elif out and not blank:
            out.append("")
            blank = True
    return "\n".join(out).strip()


def title_of(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    return " ".join(stem.replace("_", " ").replace("-", " ").replace(".", " ").split())


def extract(path, kind):
    """The text of a file (up to TEXT_MAX characters) and its title, or Unreadable. Run it in extract_isolated:
    this function trusts its limits to the process it runs in."""
    ext = os.path.splitext(path)[1].lower()
    sink = Sink()
    try:
        if ext == ".pdf":
            pdf_into(path, sink)
        elif ext in (".odt", ".ods", ".odp"):
            zip_into(path, [r"content\.xml"], sink)
        elif ext == ".docx":
            zip_into(path, [r"word/document\.xml"], sink)
        elif ext == ".xlsx":
            zip_into(path, [r"xl/sharedStrings\.xml", r"xl/worksheets/sheet\d+\.xml"], sink)
        elif ext == ".pptx":
            zip_into(path, [r"ppt/slides/slide\d+\.xml"], sink)
        else:
            with open(path, "rb") as f:
                raw = f.read(TEXT_MAX * 2)
            if b"\0" in raw[:4096]:
                raise Unreadable("BINARY")
            text = raw.decode("utf-8", errors="replace")
            if text.count("�") > len(text) // 50:
                text = raw.decode("latin-1")
            if ext in (".html", ".htm"):
                html_into(text, sink)
            else:
                sink.add(text)
    except Full:
        pass
    return tidy(sink.text())[:TEXT_MAX], title_of(path)


def pdf_into(path, sink):
    """pdftotext's text, at most TEXT_MAX * 4 bytes of it read (the rest is not waited for)."""
    if not shutil.which("pdftotext"):
        raise Unreadable("NO_PDFTOTEXT")
    p = subprocess.Popen(["pdftotext", "-enc", "UTF-8", "-l", str(PDF_PAGES), path, "-"], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    try:
        raw = p.stdout.read(TEXT_MAX * 4)
    finally:
        p.stdout.close()
        if p.poll() is None:
            p.kill()
        rc = p.wait()
    if rc != 0 and len(raw) < TEXT_MAX * 4:
        raise Unreadable("PDF_FAILED")
    sink.add(raw.decode("utf-8", errors="replace"))


def child_main():
    """The child of extract_isolated: argv = out path kind. Writes {"text", "title"} or {"error"} as JSON."""
    out, path, kind = sys.argv[1:4]
    try:
        text, title = extract(path, kind)
        res = {"text": text, "title": title}
    except Unreadable as e:
        res = {"error": str(e).lower()}
    except MemoryError:
        res = {"error": "too_big"}
    except RecursionError:
        res = {"error": "too_deep"}
    except (OSError, ValueError, LookupError) as e:
        res = {"error": type(e).__name__.lower()}
    fd = os.open(out, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)


def _limits():
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (EXTRACT_CPU, EXTRACT_CPU + 5))
    resource.setrlimit(resource.RLIMIT_AS, (EXTRACT_MEM, EXTRACT_MEM))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def extract_isolated(path, kind, interrupted=lambda: False):
    """extract() in a child process limited to EXTRACT_CPU seconds of processor, EXTRACT_WALL of clock and
    EXTRACT_MEM of memory. Unreadable("TIMEOUT"/"TOO_BIG"/"CRASHED"/...) when it fails; Interrupted when
    interrupted() says so while it works (checked every half second: the child is killed)."""
    import tempfile
    fd, out = tempfile.mkstemp(prefix=".extract-", dir=data_dir())
    os.close(fd)
    code = ("import sys; sys.path.insert(0, sys.argv.pop(1)); from osyr import procname; "
            "procname.own('osyr-docsearch'); from osyr import docsearch; docsearch.child_main()")
    try:
        p = subprocess.Popen([sys.executable, "-I", "-c", code, LIB, out, path, kind], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, preexec_fn=_limits,
                             env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"})
        end = time.monotonic() + EXTRACT_WALL
        while True:
            try:
                rc = p.wait(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if interrupted():
                    _kill(p)
                    raise Interrupted()
                if time.monotonic() > end:
                    _kill(p)
                    raise Unreadable("TIMEOUT")
        if rc < 0:
            import signal
            raise Unreadable("TIMEOUT" if -rc in (signal.SIGXCPU, signal.SIGKILL) else "CRASHED")
        try:
            with open(out, encoding="utf-8") as f:
                res = json.load(f)
        except (OSError, ValueError):
            raise Unreadable("TOO_BIG" if rc == 1 else "CRASHED")   # (a MemoryError before the answer was written)
        if "error" in res:
            raise Unreadable(str(res["error"]).upper()[:30])
        return res["text"], res["title"]
    finally:
        with contextlib.suppress(OSError):
            os.remove(out)


def _kill(p):
    p.kill()
    with contextlib.suppress(subprocess.TimeoutExpired):
        p.wait(timeout=5)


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


def read_file(path, st, kind, interrupted):
    """(status, why, text, title) for one file; Interrupted passes through (nothing is marked then)."""
    if kind == "image":
        return "skipped", "no_ocr", "", title_of(path)
    if st.st_size > MAX_FILE_BYTES:
        return "skipped", "too_big", "", title_of(path)
    try:
        if os.path.splitext(path)[1].lower() in ISOLATED:
            text, title = extract_isolated(path, kind, interrupted)
        else:   # (plain text and web pages: at most TEXT_MAX * 2 bytes, read with linear code, in milliseconds)
            text, title = extract(path, kind)
    except Unreadable as e:
        return "error", str(e).lower(), "", title_of(path)
    except (OSError, ValueError, LookupError) as e:   # (a text file that cannot be opened: marked like the rest)
        return "error", type(e).__name__.lower(), "", title_of(path)
    if not text.strip():
        return "skipped", "no_text", "", title   # (a scanned PDF without its text, an empty file)
    return "ok", None, text, title


def store(db, path, st, digest, kind, got):
    """Put one file's reading (read_file) in the index, its old passages replaced."""
    status, why, text, title = got
    row = db.execute("SELECT id FROM files WHERE path = ?", (path,)).fetchone()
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


def forget_file(db, fid):
    drop_file(db, fid)
    db.execute("DELETE FROM files WHERE id = ?", (fid,))


def move_file(db, fid, path, st):
    """A file moved or renamed: its new path, time and title (the title is searched, in files and in FTS)."""
    title = title_of(path)
    db.execute("UPDATE files SET path = ?, mtime = ?, title = ? WHERE id = ?", (path, st.st_mtime, title, fid))
    first = db.execute("SELECT id FROM chunks WHERE file_id = ? ORDER BY seq LIMIT 1", (fid,)).fetchone()
    if first:
        body = db.execute("SELECT body FROM fts WHERE rowid = ?", first).fetchone()
        db.execute("DELETE FROM fts WHERE rowid = ?", first)
        db.execute("INSERT INTO fts (rowid, title, body) VALUES (?, ?, ?)", (first[0], title, body[0] if body else ""))


# --- The embedding model -----------------------------------------------------------------------

class EmbedUnavailable(Exception):
    pass


def embed(texts, timeout=180):
    """One unit vector per text from the embedding server (osyr-embed), as floats."""
    body = json.dumps({"input": texts}).encode()
    req = urllib.request.Request(embed_url() + "/v1/embeddings", body, {"Content-Type": "application/json"})
    try:
        with llamaclient.urlopen(req, timeout=timeout) as r:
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

def model_busy():
    """Is the agent's own model writing an answer (its llama-server's slots), or was the chat used in the last
    two minutes? A run that took the processor then would slow the person's conversation."""
    try:
        with llamaclient.urlopen(AGENT_SLOTS, timeout=1) as r:
            slots = json.load(r)
        if isinstance(slots, list) and any(isinstance(s, dict) and s.get("is_processing") for s in slots):
            return "model"
    except (OSError, ValueError):
        pass
    try:
        if time.time() - os.path.getmtime(os.path.join(trace.state_dir(), "chat.log")) < CHAT_QUIET:
            return "chat"
    except OSError:
        pass
    return None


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
    why = model_busy()
    if why:
        return why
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
    background = bool(getattr(args, "background", False))
    if not has_fts5():
        return unavailable_background() if background else unavailable()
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
        """Why to stop: a pause is seen at once (one small file read), the rest every CHECK_EVERY seconds."""
        if last[1]:
            return last[1]
        if paused():
            last[1] = "paused"
        elif time.monotonic() - last[0] >= CHECK_EVERY:
            last[0], last[1] = time.monotonic(), busy_reason(background, started)
        return last[1]

    counts = {"seen": 0, "new": 0, "changed": 0, "moved": 0, "removed": 0, "ok": 0, "skipped": 0, "error": 0,
              "embedded": 0}
    reasons = {}
    stopped = stop()
    if stopped:   # (before the database is opened: a forgotten index is not made again while paused)
        return finish(None, counts, reasons, stopped, started)
    db = connect()
    rts = roots()
    # First, what must not stay whatever happens next: files that are no longer allowed (a folder removed from
    # the list, a file renamed to a secret name or moved under a hidden folder) go now; files that are gone are
    # kept aside one moment, in case they only moved (same hash), and go at the end of this run even if it stops
    known, gone = {}, {}
    for fid, path, size, mtime, h, status, indexed in db.execute(
            "SELECT id, path, size, mtime, hash, status, indexed FROM files").fetchall():
        if not allowed(path, rts):
            forget_file(db, fid)
            counts["removed"] += 1
        elif not os.path.isfile(path):
            gone.setdefault(h, []).append(fid)
        else:
            known[path] = (size, mtime, fid, status, indexed or 0)
    db.commit()
    todo, retry_before = [], time.time() - RETRY_DAYS * 86400
    for top in rts:
        for path, kind in candidates(top):
            if kind is None:
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            counts["seen"] += 1
            k = known.get(path)
            if k and k[0] == st.st_size and k[1] == st.st_mtime and not (k[3] == "error" and k[4] < retry_before):
                continue
            todo.append((st.st_mtime, path, kind, st, bool(k)))
            if counts["seen"] % 500 == 0 and stop():
                break
        if stop():
            break
    # The newest first: what came in last is what the person looks for first. A file that cannot be read is
    # marked (status error, tried again after RETRY_DAYS), so no file is tried again run after run
    todo.sort(key=lambda t: t[0], reverse=True)
    for mtime, path, kind, st, had in todo:
        if stop():
            break
        try:
            digest = file_hash(path) if st.st_size <= MAX_FILE_BYTES else f"size:{st.st_size}"
        except OSError as e:   # (no permission to read it: marked, shown by osyr files index, tried again later)
            digest, got = None, ("error", type(e).__name__.lower(), "", title_of(path))
        twin = gone.get(digest) if digest else None
        if twin and not had:
            move_file(db, twin.pop(), path, st)
            counts["moved"] += 1
            db.commit()
            continue
        if digest:
            try:
                got = read_file(path, st, kind, lambda: bool(stop()))
            except Interrupted:
                break
        status, why = store(db, path, st, digest, kind, got)
        db.commit()
        counts["changed" if had else "new"] += 1
        counts[status] += 1
        if why:
            reasons[why] = reasons.get(why, 0) + 1
    for fids in gone.values():
        for fid in fids:
            forget_file(db, fid)
            counts["removed"] += 1
    db.commit()
    embed_error = None
    if not stop():
        try:
            counts["embedded"] = embed_pending(db, stop)
        except EmbedUnavailable as e:
            embed_error = str(e)
            trace.record("files index embed", "fail", "INDEX_EMBED_UNAVAILABLE", None, embed_error)
    first_notice(background)
    return finish(db, counts, reasons, stop() or ("embed_unavailable" if embed_error else None), started)


def first_notice(background):
    """The first background run tells the person, once, that their documents are indexed and how to stop it
    (the owner's decision, 10 Dec 2026: on by default, plugged in and idle only)."""
    c = read_conf()
    if not background or c.get("noticed"):
        return
    c["noticed"] = True
    write_conf(c)
    try:
        from . import notify
        notify.send("Your documents are being indexed",
                            "So that you can find them by what they say. Only while plugged in and idle; it stays "
                            "on this computer. To stop it: osyr files index pause (or forget, to delete it).", timeout_ms=20000)
    except Exception as e:   # noqa: BLE001 (the notice is not the work: traced, never fatal)
        trace.record("files index notice", "fail", "NOTIFY_FAILED", None, type(e).__name__)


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


# Said to the person when this image's SQLite has no full-text search (FTS5): a fault of the build, not of the
# computer, and not something the person can fix (v0.51.0 and v0.52.0 shipped so: a per-package build kept an old
# libsqlite3; board/osyr/post-build.sh now stops such a build)
NOT_AVAILABLE = {
    "en": "Searching inside documents is not available in this OSYR build. You can still find files by their name.",
    "es": "La búsqueda dentro de los documentos no está disponible en esta compilación de OSYR. Puedes seguir "
          "buscando archivos por su nombre.",
    "ca": "La cerca dins dels documents no està disponible en aquesta compilació d'OSYR. Encara pots cercar "
          "fitxers pel nom.",
    "fr": "La recherche dans les documents n'est pas disponible dans cette version d'OSYR. Vous pouvez toujours "
          "chercher des fichiers par leur nom.",
    "de": "Die Suche in Dokumenten ist in diesem OSYR-Build nicht verfügbar. Dateien lassen sich weiter nach "
          "ihrem Namen suchen.",
    "it": "La ricerca dentro i documenti non è disponibile in questa build di OSYR. Puoi ancora cercare i file "
          "per nome.",
    "pt": "A pesquisa dentro dos documentos não está disponível nesta compilação do OSYR. Ainda podes procurar "
          "ficheiros pelo nome.",
}
NOT_AVAILABLE_HINT = ("Document search is not available in this OSYR build (its SQLite has no full-text search, "
                      "FTS5). Do not tell the user to update OSYR or to wait for indexing; use osyr files find "
                      "<words> (by name) or osyr files find --content <words> (inside text files) instead.")


def not_available_text():
    # The person's language from LANG; unset, C or POSIX: English (voice.lang_code falls back to Spanish)
    v = (os.environ.get("LC_ALL") or os.environ.get("LANG") or "").lower()
    return NOT_AVAILABLE.get(v[:2] if len(v) >= 2 and v[:2].isalpha() and v[2:3] in ("", "_", ".", "@", "-")
                             else "en", NOT_AVAILABLE["en"])


def unavailable():
    return fail("INDEX_UNAVAILABLE", NOT_AVAILABLE_HINT, text=not_available_text())


def stop_timer():
    """Stop the 15-minute timer for this session (a build without FTS5 can never index): True if stopped."""
    if not shutil.which("systemctl"):
        return False
    try:
        return subprocess.run(["systemctl", "--user", "stop", "osyr-docsearch.timer"],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def unavailable_background():
    """The timer's run on a build without FTS5: ends cleanly (no failed unit every 15 minutes), stops the timer
    until the next login and leaves a trace."""
    stopped = stop_timer()
    r = Result(True, "INDEX_UNAVAILABLE", {"fts5": False, "timer_stopped": stopped}, NOT_AVAILABLE_HINT,
               text=not_available_text())
    r.trace = f"no fts5 timer {'stopped' if stopped else 'not_stopped'}"
    return r


# --- Searching ---------------------------------------------------------------------------------

def words_of(q):
    """The question's words as written (case kept, for names) and folded."""
    raw = re.findall(r"\w+", q)
    return raw, [fold(w) for w in raw]


def query_terms(q):
    """The question's own content words (its stop words out; all of them if that leaves none)."""
    _, words = words_of(q)
    terms = [w for w in words if w not in STOP and len(w) > 1]
    return terms or [w for w in words if len(w) > 1]


def time_hint(q):
    """The months and the year the question names as a time: ({1..12}, year or None, the words used as time).
    A word that is also an ordinary word or a name ('fall', 'Marco', 'estate', 'mars') counts only written in lower
    case after a word of time ('in', 'de', 'this', 'last'...) or before a year: 'estate planning' and 'facturas de
    Marco' are not dates. Months and seasons are only a push on the date: their words stay in the search."""
    raw, words = words_of(q) if isinstance(q, str) else (list(q), list(q))
    months, year, used = set(), None, set()
    for i, w in enumerate(words):
        if re.fullmatch(r"(19|20)\d\d", w):
            year = int(w)
            continue
        if w not in MONTH_OF and w not in SEASON_OF:
            continue
        if w in AMBIGUOUS:
            before = words[i - 1] if i else ""
            after = words[i + 1] if i + 1 < len(words) else ""
            if not raw[i].islower() or not (before in TIME_BEFORE or re.fullmatch(r"(19|20)\d\d", after)):
                continue
        months.add(MONTH_OF[w]) if w in MONTH_OF else months.update(SEASON_OF[w])
        used.add(w)
    return months, year, used


def about(terms, used=()):
    """What the question is about, for the meaning: its own words without the words used as time, the kind of file
    and the year ('the insurance PDF they sent me in summer' -> 'insurance'). Measured on the test corpus: the
    whole question scored the right document 4th, its subject alone 1st or 2nd (docs/DOCSEARCH-PLAN.md)."""
    return " ".join(t for t in terms if t not in used and t not in KIND_OF and not re.fullmatch(r"(19|20)\d\d", t))


def fts_query(terms):
    """An FTS5 query: any of the words (a word of 4 letters or more also as the start of a longer one)."""
    parts = []
    for t in terms:
        t = t.replace('"', "")
        if t:
            parts.append(f'"{t}"*' if len(t) >= 4 else f'"{t}"')
    return " OR ".join(parts)


def search_index(query, limit=LIMIT, use_meaning=True):
    """[(file row dict, score, why, snippet)], and whether meaning was used. Raises NoIndex. A result whose file is
    gone or is no longer allowed (allowed()) is never shown, and is taken out of the index there and then."""
    db = connect(create=False)
    try:
        raw, folded = words_of(query)
        terms = query_terms(query)
        months, year, used = time_hint(query)
        kinds = {KIND_OF[t] for t in terms if t in KIND_OF}
        lexical, semantic, snippets, cover = {}, {}, {}, {}
        # Every word of the question is searched (a stop word weighs little in BM25 and a month may be in the text:
        # 'estate planning', 'facturas de Marco'); a file then counts by the share of the question's own words it
        # has, so a file found only by 'de' or 'la' counts for nothing
        fq = fts_query(dict.fromkeys(w for w in folded if len(w) > 1))
        content = [t for t in dict.fromkeys(terms) if t not in KIND_OF and t not in used]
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
            if content:
                for t in content:
                    for (fid,) in db.execute("SELECT DISTINCT c.file_id FROM fts JOIN chunks c ON c.id = fts.rowid "
                                             "WHERE fts MATCH ? LIMIT 5000", (fts_query([t]),)):
                        if fid in lexical:
                            cover[fid] = cover.get(fid, 0) + 1 / len(content)
            else:
                cover = {fid: 1.0 for fid in lexical}
        meaning = False
        if use_meaning and db.execute("SELECT 1 FROM chunks WHERE vec IS NOT NULL LIMIT 1").fetchone():
            try:
                qv, qn = quantize(embed([about(terms, used) or query], timeout=60)[0])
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
            if cover.get(fid, 0) > 0:
                scores[fid] = scores.get(fid, 0) + cover[fid] ** 2 / (RRF_K + r)
        for fid, (r, s, cid) in semantic.items():
            scores[fid] = scores.get(fid, 0) + 1 / (RRF_K + r)
        out, rts, purged = [], roots(), 0
        for fid, sc in sorted(scores.items(), key=lambda kv: -kv[1]):
            row = db.execute("SELECT path, title, kind, mtime, size FROM files WHERE id = ?", (fid,)).fetchone()
            if not row:
                continue
            path, title, kind, mtime, size = row
            if not allowed(path, rts) or not os.path.isfile(path):
                forget_file(db, fid)
                purged += 1
                continue
            when = time.localtime(mtime)
            if months and when.tm_mon in months:
                sc *= 1.3
            if year and when.tm_year == year:
                sc *= 1.3
            if kinds:   # ('the PDF of ...': a file of another kind is rarely the one meant, but stays listed)
                sc *= 1.5 if kind in kinds else 0.6
            why = (["words"] if fid in scores and fid in lexical and cover.get(fid, 0) > 0 else []) + \
                (["meaning"] if fid in semantic else [])
            snip = snippets.get(fid) if "words" in why else None
            if not snip and fid in semantic:
                body = db.execute("SELECT body FROM fts WHERE rowid = ?", (semantic[fid][2],)).fetchone()
                snip = (body[0] if body else "")[:SNIPPET]
            out.append(({"path": path, "title": title, "kind": kind, "mtime": mtime, "size": size}, sc, why,
                        " ".join((snip or "").split())[:SNIPPET + 40]))
            if len(out) >= limit * 3:
                break
        if purged:
            db.commit()
            trace.record("files search purge", "ok", "OK", None, f"purged {purged}")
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
    if not data["fts5"]:
        data.update(indexed=0, exists=False)
        return Result(True, "INDEX_UNAVAILABLE", data, NOT_AVAILABLE_HINT, text=not_available_text())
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


def _rel(path):
    """A folder as kept in the settings: relative to the home (resolved), or None when it is not inside it."""
    home = os.path.realpath(files.HOME)
    p = os.path.realpath(files.resolve(path))
    return p[len(home) + 1:] if p.startswith(home + "/") else None


def folders(args):
    rts = roots()
    data = {"folders": [files.short(p) for p in rts],
            "refused": [files.short(os.path.realpath(d)) for d in wanted_folders() if os.path.exists(d) and folder_refused(d)]}
    return Result(True, "OK", data, text="Indexed folders: " + (", ".join(data["folders"]) or "none")
                  + (f"\nNot indexed (outside your folder, hidden or the whole home): {', '.join(data['refused'])}"
                     if data["refused"] else ""))


def add_folder(args):
    why = folder_refused(files.resolve(args.folder))
    if why:
        return fail("INDEX_FOLDER_REFUSED", {
            "NOT_INSIDE_HOME": "Only a folder inside your home folder, never the home folder itself or outside it.",
            "HIDDEN": "Hidden folders and the places with keys and passwords are never indexed.",
            "NOT_A_FOLDER": "There is no such folder."}[why], {"why": why})
    rel = _rel(args.folder)
    c = read_conf()
    c["add"] = sorted(set(c.get("add", [])) | {rel})
    c["remove"] = [x for x in c.get("remove", []) if x != rel]
    write_conf(c)
    kick()
    return Result(True, "OK", {"folders": [files.short(p) for p in roots()]},
                  text=f"{files.short(os.path.join(os.path.realpath(files.HOME), rel))} is indexed from now on.")


def remove_folder(args):
    rel = _rel(args.folder)
    if rel is None:
        return fail("INDEX_FOLDER_REFUSED", "Only a folder inside your home folder.", {"why": "NOT_INSIDE_HOME"})
    c = read_conf()
    c["add"] = [x for x in c.get("add", []) if x != rel]
    c["remove"] = sorted(set(c.get("remove", [])) | {rel})
    write_conf(c)
    kick()   # (its documents leave the index at the next run: allowed() no longer holds for them)
    return Result(True, "OK", {"folders": [files.short(p) for p in roots()]},
                  text=f"{files.short(os.path.join(os.path.realpath(files.HOME), rel))} is no longer indexed; its "
                       "documents leave the index at the next run.")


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
    xs.add_parser("folders", help="which folders are indexed").set_defaults(func=folders)
    a = xs.add_parser("add", help="index one more folder (inside your home folder)")
    a.add_argument("folder")
    a.set_defaults(func=add_folder)
    rm = xs.add_parser("remove", help="stop indexing a folder")
    rm.add_argument("folder")
    rm.set_defaults(func=remove_folder)
    r = xs.add_parser("run", help="index now (the timer runs it in the background)")
    r.add_argument("--background", action="store_true", help="only while plugged in and not busy, at low priority")
    r.set_defaults(func=index_run)
