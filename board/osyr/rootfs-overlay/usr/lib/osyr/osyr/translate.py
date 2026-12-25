"""osyr translate — translation with no Internet (docs/TRANSLATE-PLAN.md).

    osyr translate text --to en [--from es] <words...> | --text "..."
    osyr translate file <path or name> --to en [--from es]     a new file beside it
    osyr translate page --to es [--more] [--window]            the page open in the browser
    osyr translate list                                        languages and downloaded models
    osyr translate get <from> <to>                             download what that pair needs
    osyr translate remove <from> <to> | all

The engine is Bergamot (Firefox Translations: Marian with int8 models), run as the program
`translator-cli` of the image (mozilla/translations, inference/), one process per direction and
call, on one thread: with two or more it can crash while loading the model (measured 8 Dec 2026). Seven languages: en, es, ca, fr, de,
it, pt; each one to and from English, and the other pairs through English (two models).

Models are not in the image. Each direction is downloaded the first time it is needed, from the
addresses and sha256 pinned in /usr/share/osyr/translate/catalog.json (part of the signed code),
into ~/.local/share/osyr/translate/<from><to>/. Nothing is downloaded without a yes: a command that
needs a model answers CONFIRM_REQUIRED with the size, and runs with the token after the yes.

Every translation leaves a trace in tools.log (trace.py): the languages, the counts (blocks,
characters, words), the seconds and the engine; never any text, file name or address.

For the tests: OSYR_TRANSLATE_ENGINE=fake (a stand-in engine: a phrase table from
OSYR_TRANSLATE_FAKE, else '[to] text'), OSYR_TRANSLATE_CATALOG, OSYR_TRANSLATE_MODELS,
OSYR_BERGAMOT.
"""
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from . import files, trace, zones
from . import yesno
from .result import Result, fail

LANGS = {"en": "English", "es": "Spanish", "ca": "Catalan", "fr": "French", "de": "German", "it": "Italian",
         "pt": "Portuguese"}
PIVOT = "en"
# Names a person or a small model may write instead of the code
NAMES = {
    "en": "en english eng ingles inglés anglais englisch inglese anglès angles inglês",
    "es": "es spanish español espanol castellano castilian espagnol spanisch spagnolo espanyol espanhol",
    "ca": "ca catalan catalán català catala catalão catalano katalanisch",
    "fr": "fr french francés frances français francais französisch franzosisch francese francès francês",
    "de": "de german alemán aleman deutsch allemand tedesco alemany alemão",
    "it": "it italian italiano italien italienisch italià",
    "pt": "pt portuguese portugués portugues português portugais portugiesisch portoghese portuguès",
}
CATALOG = os.environ.get("OSYR_TRANSLATE_CATALOG", "/usr/share/osyr/translate/catalog.json")
BERGAMOT = os.environ.get("OSYR_BERGAMOT", "translator-cli")
TEXT_MAX = 20000          # characters of a text or a page in one command
FILE_MAX = 400000         # characters of a file
FILE_EXTS = (".txt", ".md", ".docx", ".odt")
CALL_TIMEOUT = 900
MB = 1000 * 1000


class TranslateError(Exception):
    def __init__(self, code, hint=None, data=None, text=None):
        super().__init__(code)
        self.code, self.hint, self.data, self.text = code, hint, data or {}, text

    def result(self):
        return fail(self.code, self.hint, self.data, text=self.text or self.hint)


# --- Languages ---------------------------------------------------------------------------------------

def lang_code(said):
    """'en', 'English', 'inglés' -> 'en'; None for one that is not offered."""
    w = (said or "").strip().lower().strip(".")
    for code, names in NAMES.items():
        if w in names.split():
            return code
    return None


# The commonest short words of each language, the ones another of the seven rarely writes
STOPWORDS = {
    "en": "the and of to is in that it for you with on are this was have be not they at from but what which "
          "will would there their we can your has were been an or by if all one do",
    "es": "el la los las de que y en un una es por con para no se del al lo como más pero sus le ya o este "
          "también fue ha muy hay está son tiene cuando sobre entre yo él ella nosotros",
    "ca": "el la els les de que i en un una és per amb no es del al com més però seus ja o aquest també "
          "va ha molt hi està són té quan sobre entre jo ell ella nosaltres amb això aquesta",
    "fr": "le la les de des que et en un une est pour avec ne pas se du au ce comme plus mais ses il elle "
          "nous vous ils sont dans qui sur être été fait cette aussi",
    "de": "der die das und ist nicht ein eine zu den mit von sich des auf für im dem es auch an als wie "
          "aber wir sie ich er war wird werden sind nach bei",
    "it": "il lo la gli le di che e è un una per con non si del della al come più ma sono anche questo "
          "nel alla dei delle ha essere molto",
    "pt": "o a os as de que e em um uma é para com não se do da ao como mais mas seus já ou este também "
          "foi tem muito há está são quando sobre nós ele ela você",
}
_STOP = {k: set(v.split()) for k, v in STOPWORDS.items()}
# Letters that give a language away
MARKS = {"es": "ñ¿¡", "ca": "·", "fr": "çœ", "de": "äöüß", "pt": "ãõ", "it": "", "en": ""}


def detect(text):
    """(code, sure) for a text in one of the seven languages, from its commonest words."""
    words = re.findall(r"[^\W\d_]+(?:[·'][^\W\d_]+)?", (text or "").lower())[:2000]
    if not words:
        return None, False
    score = {k: 0.0 for k in LANGS}
    for w in words:
        hits = [k for k, s in _STOP.items() if w in s]
        for k in hits:
            score[k] += 1.0 / len(hits)
    low = (text or "").lower()
    for k, letters in MARKS.items():
        score[k] += sum(low.count(c) for c in letters) * 0.5
    if "l·l" in low:
        score["ca"] += 3
    best = sorted(score.items(), key=lambda kv: -kv[1])
    (code, top), (_, second) = best[0], best[1]
    if top <= 0:
        return None, False
    return code, top >= 2 and top >= 1.3 * second


def route(src, tgt):
    """The directions that take src to tgt: one, or two through English."""
    if src == tgt:
        return []
    if PIVOT in (src, tgt):
        return [src + tgt]
    return [src + PIVOT, PIVOT + tgt]


# --- Models -----------------------------------------------------------------------------------------

def models_dir():
    return os.environ.get("OSYR_TRANSLATE_MODELS") or os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "osyr", "translate")


def catalog():
    try:
        with open(CATALOG, encoding="utf-8") as f:
            cat = json.load(f)
        return cat.get("directions", cat) if isinstance(cat, dict) else {}
    except (OSError, ValueError):
        return {}


def entry_of(direction):
    e = catalog().get(direction[:2] + "-" + direction[2:])
    if not e:
        raise TranslateError("TRANSLATE_NO_MODEL_FOR_PAIR", "Languages: " + ", ".join(LANGS),
                             {"direction": direction[:2] + "-" + direction[2:]})
    return e


def download_size(e):
    return sum(int(f["size"]) for f in e["files"])


def installed(direction):
    """Downloaded and checked: its folder has 'ready', written last."""
    return os.path.isfile(os.path.join(models_dir(), direction, "ready"))


def missing(directions):
    return [d for d in directions if not installed(d)]


def pair_name(direction):
    return f"{LANGS[direction[:2]]} to {LANGS[direction[2:]]}"


def unpack(src, dest, how, size=None):
    """A downloaded file as the engine reads it (zstd or gzip), at most size bytes plus one."""
    limit = (int(size) if size else 1 << 31) + 1
    if how == "zstd":
        with open(dest, "wb") as out:
            p = subprocess.run(["zstd", "-d", "-q", "-c", "--", src], stdout=out, stderr=subprocess.PIPE,
                               timeout=300)
        if p.returncode != 0:
            raise TranslateError("TRANSLATE_BAD_MODEL", "Run the command again; if it repeats, /report.",
                                 {"error": "zstd"})
    elif how == "gzip":
        with gzip.open(src, "rb") as f, open(dest, "wb") as out:
            while True:
                block = f.read(1 << 20)
                if not block:
                    break
                out.write(block)
                if out.tell() > limit:
                    break
    else:
        shutil.copyfile(src, dest)
    if size and os.path.getsize(dest) != int(size):
        raise TranslateError("TRANSLATE_BAD_MODEL", "Run the command again; if it repeats, /report.",
                             {"error": "unpacked size"})


def file_sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class Redirects(urllib.request.HTTPRedirectHandler):
    """Only to https, and only to a host the catalog names."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urllib.parse.urlsplit(newurl)
        if u.scheme != "https" or u.hostname not in catalog_hosts():
            raise urllib.error.URLError(f"redirect refused to {u.scheme}://{u.hostname}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def catalog_hosts():
    return {urllib.parse.urlsplit(f["url"]).hostname for e in catalog().values() for f in e.get("files", [])}


def fetch(f, dest, attempts=4, pause=3):
    """One file to dest (resuming dest.part): never more than its size, then its sha256. None, or the failure."""
    size, part, error = int(f["size"]), dest + ".part", ""
    scheme = urllib.parse.urlsplit(f["url"]).scheme
    if scheme not in ("https", "file"):
        return fail("TRANSLATE_BAD_SOURCE", "The catalog names an address that is not https.", {"file": f["name"]})
    opener = urllib.request.build_opener(Redirects)
    for _ in range(attempts):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have >= size:
            break
        req = urllib.request.Request(f["url"], headers={"User-Agent": "osyr"})
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            with opener.open(req, timeout=60) as r:
                if have and getattr(r, "status", None) != 206:
                    have = 0
                with open(part, "ab" if have else "wb") as out:
                    while True:
                        block = r.read(min(1 << 20, size + 1 - have))
                        if not block:
                            break
                        out.write(block)
                        have += len(block)
                        if have > size:  # (more than the catalog says: not the file, whatever it is)
                            break
        except (urllib.error.URLError, OSError, ValueError) as e:
            error = str(getattr(e, "reason", e))
            if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 404, 416):
                break
            if "redirect refused" in error:
                break
            time.sleep(pause)
        if os.path.exists(part) and os.path.getsize(part) > size:
            break
    got = os.path.getsize(part) if os.path.exists(part) else 0
    if got != size:
        if got > size:
            os.remove(part)
        return fail("MODEL_DOWNLOAD_FAILED", "Run it again: it continues where it stopped.",
                    {"file": f["name"], "error": error or ("too big" if got > size else "cut")})
    if file_sha256(part) != f["sha256"]:
        os.remove(part)
        return fail("MODEL_BAD_CHECKSUM", "Run it again; if it repeats, report it with /report.", {"file": f["name"]})
    os.replace(part, dest)
    return None


def download(direction):
    """Downloads one direction and checks every file against the catalog; 'ready' is written last. A
    failure of any kind leaves nothing of it behind."""
    e = entry_of(direction)
    final = os.path.join(models_dir(), direction)
    work = final + ".part"
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, mode=0o700)
    start = time.monotonic()
    try:
        for f in e["files"]:
            raw = os.path.join(work, "download")
            err = fetch(f, raw)
            if err:
                raise TranslateError(err.code, err.hint, err.data | {"direction": direction}, err.text)
            out = os.path.join(work, f["name"])
            unpack(raw, out, f.get("compression") or "none", f.get("unpacked_size"))
            os.remove(raw)
            if f.get("unpacked_sha256") and file_sha256(out) != f["unpacked_sha256"]:
                raise TranslateError("MODEL_BAD_CHECKSUM", "Run the command again; if it repeats, /report.",
                                     {"direction": direction, "file": f["name"]})
        with open(os.path.join(work, "config.yml"), "w", encoding="utf-8") as cfg:
            cfg.write(bergamot_config(e, final))
        with open(os.path.join(work, "ready"), "w", encoding="utf-8") as r:
            json.dump({"version": e.get("version"), "files": [f["name"] for f in e["files"]]}, r)
        if os.path.isdir(final):
            shutil.rmtree(final)
        os.replace(work, final)
    except BaseException as x:
        shutil.rmtree(work, ignore_errors=True)
        code = x.code if isinstance(x, TranslateError) else type(x).__name__.upper()[:40]
        trace.record("translate get", "fail", code if re.fullmatch(r"[A-Z][A-Z0-9_]*", code) else "ERROR",
                     time.monotonic() - start, f"pair={direction}")
        raise
    trace.record("translate get", "download", "OK", time.monotonic() - start,
                 f"pair={direction} bytes={download_size(e)}")


def bergamot_config(e, folder):
    """The engine's settings for one direction: Mozilla's own (pipeline/eval/translators.py, "the same as on
    inference"): greedy, int8, the shortlist; the files by their full path, in the folder they will be in."""
    role = {f["role"]: os.path.join(folder, f["name"]) for f in e["files"]}
    if "vocab" in role:
        vocabs = [role["vocab"], role["vocab"]]
    else:
        vocabs = [role["srcvocab"], role["trgvocab"]]
    lines = ["# written by osyr translate", "bergamot-mode: wasm", "models:", f"  - {role['model']}", "vocabs:",
             *[f"  - {v}" for v in vocabs]]
    if "lex" in role:
        lines += ["shortlist:", f"  - {role['lex']}", "  - false"]
    precision = e.get("gemm_precision") or ("int8shiftAlphaAll" if "alphas" in role["model"] else "int8shiftAll")
    lines += ["beam-size: 1", "normalize: 1.0", "word-penalty: 0", "max-length-break: 128",
              "mini-batch-words: 1024", "workspace: 128", "max-length-factor: 2.0", "skip-cost: true",
              "cpu-threads: 1", "quiet: true", "quiet-translation: true", f"gemm-precision: {precision}",
              "alignment: soft"]
    return "\n".join(lines) + "\n"


def ensure(directions, args, what):
    """None when every direction is here (or was just downloaded after the yes); otherwise the
    question, with the size, as CONFIRM_REQUIRED (or, at a terminal, asked here)."""
    fake = os.environ.get("OSYR_TRANSLATE_ENGINE") == "fake"
    if not fake:
        engine_ready()  # (no model is offered to a computer that could not run it)
    need = missing(directions)
    if not need or fake and not os.environ.get("OSYR_TRANSLATE_CATALOG"):
        return None
    entries = [entry_of(d) for d in need]
    size = sum(download_size(e) for e in entries)
    token = "get-" + "-".join(need)
    names = ", ".join(pair_name(d) for d in need)
    data = {"download": [d[:2] + "-" + d[2:] for d in need], "download_mb": round(size / MB, 1)}
    folder = models_dir()
    os.makedirs(folder, mode=0o700, exist_ok=True)
    st = os.statvfs(folder)
    if st.f_bavail * st.f_frsize < size * 3 + 50 * MB:
        raise TranslateError("TRANSLATE_NO_SPACE", "Free some space in your folder and try again.", data)
    question = (f"To translate {what} this computer needs the translation model{'s' if len(need) > 1 else ''} "
                f"{names}: {data['download_mb']:g} MB to download once from Mozilla (Firefox Translations), "
                "checked before use. After that, translating needs no Internet. Download it?")
    if getattr(args, "confirm", None) != token:
        if not args.json and sys.stdin.isatty() and args.confirm is None:
            print(question)
            if not yesno.yes(yesno.typed("[y/N] ")):
                return Result(True, "TRANSLATE_CANCELLED", data, text="Nothing was downloaded.")
        else:
            return Result(False, "CONFIRM_REQUIRED", data, question, confirm=token, text=question)
    for d in need:
        download(d)
    return None


# --- Engines ----------------------------------------------------------------------------------------

def has_avx2():
    """The engine is built for AVX2 (FBGEMM): on an older processor it would die of an illegal instruction."""
    try:
        with open(os.path.join(os.environ.get("OSYR_PROC", "/proc"), "cpuinfo")) as f:
            for line in f:
                if line.startswith("flags"):
                    return "avx2" in line.split()
    except OSError:
        pass
    return True  # (cannot tell: let the engine try)


def engine_ready():
    """The engine's program, or why it cannot run here: asked before a model is offered for download."""
    exe = shutil.which(BERGAMOT)
    if not exe:
        raise TranslateError("TRANSLATE_NO_ENGINE", "This OSYR has no translation engine yet: update it.")
    if not has_avx2():
        raise TranslateError("TRANSLATE_NO_AVX2", "This computer's processor is too old for the offline "
                                                  "translator (it needs AVX2). Tell the user.")
    return exe


class Bergamot:
    name = "bergamot"

    def run(self, direction, text):
        cfg = os.path.join(models_dir(), direction, "config.yml")
        if not os.path.isfile(cfg):
            raise TranslateError("TRANSLATE_NOT_DOWNLOADED", f"Run: osyr translate get {direction[:2]} {direction[2:]}",
                                 {"direction": direction})
        exe = engine_ready()
        start = time.monotonic()
        try:
            # One thread (several crash at load now and then) and OpenBLAS's own pool off
            p = subprocess.run([exe, "--model-config-paths", cfg, "--cpu-threads", "1"],
                               input=text, capture_output=True, text=True, timeout=CALL_TIMEOUT,
                               cwd=os.path.dirname(cfg), env=dict(os.environ, OPENBLAS_NUM_THREADS="1"))
        except subprocess.TimeoutExpired:
            raise TranslateError("TIMEOUT", "The text is too long for one go: translate it in parts.")
        if p.returncode != 0:
            # (the exit code, or the signal that ended it: a crash at load shows as signal=11)
            how = f"signal={-p.returncode}" if p.returncode < 0 else f"exit={p.returncode}"
            trace.record("translate engine", "fail", "TRANSLATE_ENGINE_FAILED", time.monotonic() - start,
                         f"pair={direction} {how}")
            raise TranslateError("TRANSLATE_ENGINE_FAILED", "Tell the user; /report sends the details.",
                                 {"exit": p.returncode, "error": trace.scrub(p.stderr[-300:])})
        return p.stdout.rstrip("\n")


class Fake:
    """For the tests and the bench: a phrase table, else '[to] text'."""
    name = "fake"

    def __init__(self):
        self.table = {}
        path = os.environ.get("OSYR_TRANSLATE_FAKE")
        if path:
            try:
                with open(path, encoding="utf-8") as f:
                    self.table = json.load(f)
            except (OSError, ValueError):
                pass

    @staticmethod
    def key(text):
        return " ".join(re.findall(r"\w+", text.lower()))

    def run(self, direction, text):
        table = {self.key(k): v for k, v in self.table.get(direction[:2] + "-" + direction[2:], {}).items()}
        out = []
        for para in text.split("\n\n"):
            key = para.strip()
            out.append(table.get(self.key(key)) or (f"[{direction[2:]}] {key}" if key else para))
        return "\n\n".join(out)


def engine():
    return Fake() if os.environ.get("OSYR_TRANSLATE_ENGINE") == "fake" else Bergamot()


SEP = "\n\n"


def translate_blocks(blocks, src, tgt, eng=None):
    """A list of texts in, the same number out: joined by blank lines for one run of the engine per
    direction; when the engine does not give the blank lines back, one run per text."""
    eng = eng or engine()
    out = [b for b in blocks]
    todo = [i for i, b in enumerate(blocks) if b.strip()]
    for direction in route(src, tgt):
        parts = [re.sub(r"\n\s*\n+", "\n", out[i].strip()) for i in todo]
        if not parts:
            break
        got = eng.run(direction, SEP.join(parts)).split(SEP)
        if len(got) != len(parts):
            got = [eng.run(direction, p) for p in parts]
        for i, g in zip(todo, got):
            out[i] = g.strip()
    return out


# --- What is translated --------------------------------------------------------------------------------

def languages(args, sample):
    """(src, tgt) from the options and the text; raises TranslateError when one cannot be known."""
    tgt = lang_code(args.to)
    if not tgt:
        raise TranslateError("TRANSLATE_LANGUAGE", "Languages: " + ", ".join(f"{k} ({v})" for k, v in LANGS.items()),
                             {"to": args.to})
    if args.source:
        src = lang_code(args.source)
        if not src:
            raise TranslateError("TRANSLATE_LANGUAGE", "Languages: " + ", ".join(LANGS), {"from": args.source})
    else:
        src, sure = detect(sample)
        if not src:
            raise TranslateError("TRANSLATE_UNKNOWN_LANGUAGE", "Say which language it is in: --from <language>.")
    return src, tgt


def record(action, src, tgt, blocks, chars, seconds, eng):
    words = sum(len(b.split()) for b in blocks)
    trace.record(f"translate {action}", "translated", "OK", seconds,
                 f"from={src} to={tgt} pivot={int(len(route(src, tgt)) > 1)} blocks={len(blocks)} "
                 f"chars={chars} words={words} engine={eng.name}")


def guarded(fn):
    def run(args):
        try:
            return fn(args)
        except TranslateError as e:
            return e.result()
    return run


def same_language(src, text, data):
    return Result(True, "OK", data | {"from": src, "to": src, "text": text},
                  "It is already in that language.", text=text)


@guarded
def text_cmd(args):
    text = args.text if args.text is not None else " ".join(args.words)
    if not text.strip():
        return fail("USAGE", "Give the text: osyr translate text --to en <text>, or --text \"...\"")
    if len(text) > TEXT_MAX:
        return fail("TRANSLATE_TOO_LONG", "Save it in a file and translate the file.", {"chars": len(text)})
    src, tgt = languages(args, text)
    if src == tgt:
        return same_language(src, text, {})
    asked = ensure(route(src, tgt), args, f"from {LANGS[src]} to {LANGS[tgt]}")
    if asked:
        return asked
    eng, start = engine(), time.monotonic()
    paras = re.split(r"\n\s*\n", text.strip())
    out = SEP.join(translate_blocks(paras, src, tgt, eng))
    record("text", src, tgt, paras, len(text), time.monotonic() - start, eng)
    # (12 Dec 2026, translate-and-print: the models saved the translation with `shell cat >`; a file keeps a copy)
    return Result(True, "OK", {"from": src, "to": tgt, "text": out},
                  "To keep a translated copy of a file: osyr translate file FILE --to " + tgt, text=out)


# Files: read with the Documents application's readers (Falken's docodf)

def docodf():
    from . import falkencli
    folder = os.path.join(falkencli.LIB, "apps", "documents")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import docodf as d
    return d


def read_file(path, ext):
    d = docodf()
    with open(path, "rb") as f:
        data = f.read(d.MAX_FILE + 1)
    if len(data) > d.MAX_FILE:
        raise TranslateError("TRANSLATE_TOO_LONG", "The file is too large to translate here.")
    try:
        if ext == ".odt":
            return d.read_odt(data)
        if ext == ".docx":
            return d.read_docx(data)
        if ext == ".md":
            r = d.Reading()
            r.kind, r.links = "md", False
            r.blocks = d.blocks_of(data.decode("utf-8", "replace"))
            return r
        return d.read_plain(data.decode("utf-8", "replace"), "txt")
    except d.Refused as e:
        raise TranslateError("CANNOT_READ", f"It cannot be read: {e}.")


def block_texts(b):
    if b["t"] in ("h", "li", "p"):
        return [b["text"]]
    if b["t"] == "table":
        return [c for row in b["rows"] for c in row]
    return []


MD_SPECIAL = re.compile(r"([\\`*_\[\]<>|])")
MD_LEAD = re.compile(r"^(\s*)(#|[-+]\s|\d{1,9}[.)]\s)")


def md_escape(text, block=None):
    """Plain text as Markdown that reads back as the same text."""
    out = MD_SPECIAL.sub(r"\\\1", text)
    if block is not None and block["t"] == "p":
        # ('\- ', '\# '; a number is escaped at its dot: '1\. ')
        out = MD_LEAD.sub(lambda m: m.group(1) + (re.sub(r"([.)])", r"\\\1", m.group(2), count=1)
                                                  if m.group(2)[0].isdigit() else "\\" + m.group(2)), out)
    return out


def odf_plain(text, block=None):
    """Plain text for docodf, which has no escapes: the few marks it would take for bold, italics, underline or a
    link are swapped for look-alikes, only when it would take them."""
    d = docodf()
    if all(not flags and not href for _, flags, href in d.runs_of(text)):
        return text
    out = text.replace("*", "\u2217").replace("_", "\uff3f").replace("<u>", "< u>").replace("](", "] (")
    return out


def login_place(path):
    home = os.path.expanduser("~")
    return zones.login(path, home) or zones.login(os.path.dirname(path), home)


def pieces(blocks, d):
    """The texts of the blocks to translate, as (block index, cell or None, plain text)."""
    out = []
    for i, b in enumerate(blocks):
        if b["t"] in ("h", "li", "p"):
            out.append((i, None, d.plain_of(b["text"])))
        elif b["t"] == "table":
            for r, row in enumerate(b["rows"]):
                for c, cell in enumerate(row):
                    out.append((i, (r, c), d.plain_of(cell)))
    return out


def free_path(folder, stem, ext):
    for n in range(1, 100):
        p = os.path.join(folder, f"{stem}{ext}" if n == 1 else f"{stem} ({n}){ext}")
        if not os.path.lexists(p):
            return p
    raise TranslateError("TRANSLATE_NO_NAME", "Too many translations of this file beside it.")


def write_new(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def find_file(said):
    p = files.resolve(said)
    if not os.path.exists(p) and "/" not in said:
        same = files.by_name(said)
        if len(same) > 1:
            raise TranslateError("FILES_SEVERAL", "Several files have that name: give its path.",
                                 {"files": [files.short(x) for x in same]})
        if same:
            p = same[0]
    err = files.check(p)
    if err:
        raise TranslateError(err.code, err.hint, err.data)
    if os.path.isdir(p):
        raise TranslateError("FILES_IS_FOLDER", "Give a file, not a folder.", {"path": files.short(p)})
    return p


@guarded
def file_cmd(args):
    path = find_file(args.path)
    stem, ext = os.path.splitext(os.path.basename(path))
    ext = ext.lower()
    if ext not in FILE_EXTS:
        return fail("TRANSLATE_FILE_KIND", "Files that can be translated: " + ", ".join(FILE_EXTS),
                    {"path": files.short(path)})
    if not os.access(os.path.dirname(path), os.W_OK):
        return fail("TRANSLATE_READ_ONLY_FOLDER", "Copy the file to your folder and translate the copy.",
                    {"path": files.short(path)})
    if login_place(path):
        # A file there is read when the person logs in or a program starts: a new one would act later,
        # out of sight (zones.LOGIN). Not written there; the person copies it elsewhere.
        return fail("TRANSLATE_LOGIN_PLACE", "That folder holds settings read at login or by a program: a new file "
                                             "there would be run or read later. Copy the file to ~/Documents and "
                                             "translate the copy.", {"path": files.short(path)})
    d = docodf()
    r = read_file(path, ext)
    work = pieces(r.blocks, d)
    texts = [t for _, _, t in work]
    chars = sum(len(t) for t in texts)
    if not chars:
        return fail("TRANSLATE_EMPTY", "The file has no text.", {"path": files.short(path)})
    if chars > FILE_MAX:
        return fail("TRANSLATE_TOO_LONG", "The file is too long to translate here.", {"chars": chars})
    src, tgt = languages(args, "\n".join(texts[:200]))
    if src == tgt:
        return fail("TRANSLATE_SAME_LANGUAGE", f"It is already in {LANGS[src]}.", {"from": src})
    asked = ensure(route(src, tgt), args, f"from {LANGS[src]} to {LANGS[tgt]}")
    if asked:
        return asked
    eng, start = engine(), time.monotonic()
    done = translate_blocks(texts, src, tgt, eng)
    blocks = [dict(b, rows=[list(row) for row in b["rows"]]) if b["t"] == "table" else dict(b) for b in r.blocks]
    out_ext = ".odt" if ext in (".docx", ".odt") else ext
    # The translation is plain text: written back as Markdown (the .md, and the .odt through docodf, which reads
    # Markdown), a '*', '_' or '[...](...)' in it must stay as it is, never become bold or a link
    keep = md_escape if out_ext == ".md" else odf_plain if out_ext == ".odt" else (lambda t, b=None: t)
    for (i, cell, _), new in zip(work, done):
        if cell is None:
            blocks[i]["text"] = keep(new, blocks[i])
        else:
            blocks[i]["rows"][cell[0]][cell[1]] = keep(new, None)
    out = free_path(os.path.dirname(path), f"{stem}.{tgt}", out_ext)
    if out_ext == ".odt":
        title = (translate_blocks([r.title], src, tgt, eng)[0] if r.title else f"{stem} ({tgt})")
        layout = r.layout or d.default_layout()
        write_new(out, d.odt_bytes(title, blocks, layout))
    elif out_ext == ".md":
        write_new(out, ("\n\n".join(d.parts_of(blocks)) + "\n").encode("utf-8"))
    else:
        write_new(out, ("\n\n".join(b["text"] for b in blocks) + "\n").encode("utf-8"))
    record("file", src, tgt, texts, chars, time.monotonic() - start, eng)
    lost = ["bold and italics"] if ext in (".docx", ".odt", ".md") else []
    if any(href for b in r.blocks for t in block_texts(b) for _, _, href in d.runs_of(t)):
        lost.append("links (their words are kept, not where they go)")
    if ext == ".docx":
        lost.append("the Word format: it is saved as OpenDocument (.odt), which Word opens")
    data = {"from": src, "to": tgt, "path": files.short(path), "saved": files.short(out), "parts": len(texts)}
    if lost:
        data["lost"] = lost
    return Result(True, "OK", data, "The original is not changed.",
                  text=f"Translated from {LANGS[src]} to {LANGS[tgt]}: {files.short(out)}")


# The page: read through the browser application (Falken), as browser.read gives it

def read_page(more=False):
    from . import falkencli
    res = falkencli.run("browser", ["read"] + (["--more", "true"] if more else []), True)
    if not res.ok:
        raise TranslateError(res.code, res.hint or "Open the page in the browser first.", res.data)
    return res.data


def can_show():
    return bool(os.environ.get("WAYLAND_DISPLAY")) and bool(shutil.which("foot"))


def show_window(title, text):
    """The translation in a window of its own (foot with less), beside the browser. Its text is kept in a private
    file of the session only while the window is open: the window deletes it when it closes."""
    if not can_show():
        raise TranslateError("NO_VIEW", "There is no screen: give the translation in the chat (without --window).")
    folder = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir(), "osyr")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix="translation-", suffix=".txt", dir=folder)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write((title + "\n\n" if title else "") + text + "\n")
    from . import a11y   # (the person's look and accessibility options, as every terminal of OSYR's)
    cmd = a11y.terminal("--log-level=error", "--app-id=osyr-translation", "--title", "Translation",
                        "sh", "-c", 'less -R -- "$1"; rm -f -- "$1"', "sh", path)
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        os.unlink(path)
        raise TranslateError("NO_VIEW", "The window did not open: give the translation in the chat.")


@guarded
def page_cmd(args):
    if args.window and not can_show():
        raise TranslateError("NO_VIEW", "There is no screen: give the translation in the chat (without --window).")
    page = read_page(args.more)
    text = str(page.get("text") or "")[:TEXT_MAX]
    title = str(page.get("title") or "")
    if not text.strip():
        return fail("TRANSLATE_EMPTY", "The page has no text to translate.", {"site": page.get("site")})
    src, tgt = languages(args, title + "\n" + text)
    base = {"site": page.get("site"), "truncated": bool(page.get("truncated"))}
    if src == tgt:
        return same_language(src, text, base | {"title": title})
    asked = ensure(route(src, tgt), args, f"from {LANGS[src]} to {LANGS[tgt]}")
    if asked:
        return asked
    eng, start = engine(), time.monotonic()
    paras = [title] + re.split(r"\n\s*\n|\n", text.strip())
    done = translate_blocks(paras, src, tgt, eng)
    new_title, body = done[0], "\n".join(p for p in done[1:] if p.strip())
    record("page", src, tgt, paras, len(title) + len(text), time.monotonic() - start, eng)
    data = base | {"from": src, "to": tgt, "title": new_title}
    hint = "There is more of the page: osyr translate page --more." if base["truncated"] and not args.more else None
    if args.window:
        show_window(new_title, body)
        return Result(True, "OK", data | {"window": True}, hint,
                      text=f"The translation is in a window: {new_title}")
    return Result(True, "OK", data | {"text": body}, hint, text=f"{new_title}\n\n{body}")


# --- Models: list, get, remove -------------------------------------------------------------------------

def list_cmd(args):
    cat = catalog()
    rows = []
    for name, e in sorted(cat.items()):
        d = name.replace("-", "")
        rows.append({"direction": name, "installed": installed(d), "mb": round(download_size(e) / MB, 1)})
    lines = [f'{"*" if r["installed"] else " "} {r["direction"]}  {LANGS[r["direction"][:2]]} to '
             f'{LANGS[r["direction"][3:]]}  ({r["mb"]:g} MB{", downloaded" if r["installed"] else ""})' for r in rows]
    return Result(True, "OK", {"languages": LANGS, "models": rows, "pivot": PIVOT},
                  "Other pairs go through English (two models).",
                  text="\n".join(lines) or "No translation models are known.")


@guarded
def get_cmd(args):
    src, tgt = lang_code(args.source_lang), lang_code(args.target_lang)
    if not src or not tgt or src == tgt:
        return fail("TRANSLATE_LANGUAGE", "Languages: " + ", ".join(LANGS))
    directions = route(src, tgt)
    asked = ensure(directions, args, f"from {LANGS[src]} to {LANGS[tgt]}")
    if asked:
        return asked
    return Result(True, "OK", {"from": src, "to": tgt, "installed": True},
                  text=f"{LANGS[src]} to {LANGS[tgt]} can be translated with no Internet.")


@guarded
def remove_cmd(args):
    if args.source_lang == "all":
        gone = [d for d in os.listdir(models_dir()) if not d.startswith(".")] if os.path.isdir(models_dir()) else []
    else:
        src, tgt = lang_code(args.source_lang), lang_code(args.target_lang or "")
        if not src or not tgt:
            return fail("TRANSLATE_LANGUAGE", "osyr translate remove <from> <to>, or all")
        gone = [d for d in route(src, tgt) if os.path.isdir(os.path.join(models_dir(), d))]
    for d in gone:
        shutil.rmtree(os.path.join(models_dir(), d), ignore_errors=True)
    return Result(True, "OK", {"removed": gone}, text=f"Removed: {', '.join(gone) or 'nothing'}.")


def register(sub):
    p = sub.add_parser("translate", help="translate texts, files and web pages, with no Internet")
    s = p.add_subparsers(dest="action", required=True)

    def common(q):
        q.add_argument("--to", required=True, help="language: en, es, ca, fr, de, it, pt")
        q.add_argument("--from", dest="source", help="its language (found by itself if not given)")
        q.add_argument("--confirm", metavar="TOKEN")

    t = s.add_parser("text", help="translate a text: osyr translate text --to en hola, ¿qué tal?")
    t.add_argument("words", nargs="*")
    t.add_argument("--text", help="the text, as it is (line ends and quotes kept)")
    common(t)
    t.set_defaults(func=text_cmd)
    f = s.add_parser("file", help="translate a .txt, .md, .docx or .odt file into a new file beside it")
    f.add_argument("path")
    common(f)
    f.set_defaults(func=file_cmd)
    g = s.add_parser("page", help="translate the page open in the browser")
    g.add_argument("--more", action="store_true", help="a longer part of the page")
    g.add_argument("--window", action="store_true", help="show it in a window instead of the chat")
    common(g)
    g.set_defaults(func=page_cmd)
    s.add_parser("list", help="languages and downloaded models").set_defaults(func=list_cmd)
    m = s.add_parser("get", help="download the models a pair needs: osyr translate get es en")
    m.add_argument("source_lang")
    m.add_argument("target_lang")
    m.add_argument("--confirm", metavar="TOKEN")
    m.set_defaults(func=get_cmd)
    r = s.add_parser("remove", help="delete downloaded models: osyr translate remove es en | all")
    r.add_argument("source_lang")
    r.add_argument("target_lang", nargs="?")
    r.set_defaults(func=remove_cmd)
