"""osyr pdf form — fill in a PDF form (an application from a town hall, the tax office) into a new file
(docs/PDFFORMS-PLAN.md).

    osyr pdf form fields [FILE] [--from N]       the form's boxes: number, label, kind, options, value
    osyr pdf form fill FILE --values JSON [--lang xx]
                                                 a new file beside it ("<name>-filled.pdf"), after the
                                                 person has read every value (CONFIRM_REQUIRED)

Without FILE, 'fields' takes the newest PDF in ~/Downloads, ~/Documents, ~/Desktop or the home folder
(the one just downloaded or saved) and says which, so the assistant can check it with the person.

Only real form fields (AcroForm) are filled: text boxes, checkboxes, radio buttons, drop-down lists and
list boxes. A flat PDF (printed or scanned, no fields) and a form made only with XFA cannot be filled
here: the command says so and stops. A signature box is never filled, and nothing is ever signed or
sent: that is the person's. The original is never written; the new file is made in a private folder
(~/.cache/osyr/pdfform, 0700, removed on every way out and, if a command was killed, by the next one),
read back, and only then copied to its final name, which must still be free. The copy keeps no script
and no action that opens a program or an address or sends the form (without_actions).

qpdf runs at nice 10 in a process group of its own, with a memory limit (QPDF_MEMORY), killed if this
command dies, and the whole command has a deadline (DEADLINE, under osyr-chat's 180 s).

The work is done by qpdf (in the image as part of the printing system, kept on purpose in the
defconfig): its JSON gives the fields and takes the changes (--update-from-json), and
--generate-appearances draws the text into the boxes so that the values show in every viewer and when
printed. After writing, the new file's values are read back and compared with what was asked.

What a form holds is personal: the trace (tools.log) gets counts, kinds and codes only, never a value,
a label or a file's name. With a remote provider osyr-chat asks before sending the fields (their
values may be filled already), as it does for osyr files read.

For the tests: OSYR_QPDF (the qpdf program; default 'qpdf').
"""
import ctypes
import hashlib
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import tempfile
import time
import unicodedata

from . import files, zones
from .result import Result, fail

QPDF = os.environ.get("OSYR_QPDF", "qpdf")
DEADLINE = 120             # seconds for the whole command, every qpdf run included (osyr-chat waits 180)
QPDF_MEMORY = 1 << 30      # address space of one qpdf run
JSON_MAX = 64 << 20        # the most of qpdf's JSON read into memory
MAX_BYTES = 100 * 1024 * 1024
FIELDS_SHOWN = 80          # fields per answer ('--from' for the rest)
VALUE_MAX = 2000           # characters of one value
NEWEST_DIRS = ("Downloads", "Documents", "Desktop", "")
# Actions a filled copy never keeps: they run code, open programs or addresses, or send the form somewhere
RISKY_ACTIONS = {"/JavaScript", "/Launch", "/URI", "/SubmitForm", "/ImportData", "/GoToR", "/GoToE", "/Rendition",
                 "/Sound", "/Movie", "/RichMediaExecute"}

# Bits of /Ff (PDF 32000-1, 12.7.3.1 and 12.7.4)
READ_ONLY, REQUIRED = 1 << 0, 1 << 1
MULTILINE, COMB = 1 << 12, 1 << 24
COMBO, EDIT, MULTI = 1 << 17, 1 << 18, 1 << 21

LANGS = ("en", "es", "ca", "fr", "de", "it", "pt")
# The new file's name and the question the person reads, in the seven languages of OSYR
SUFFIX = {"en": "filled", "es": "rellenado", "ca": "emplenat", "fr": "rempli", "de": "ausgefuellt",
          "it": "compilato", "pt": "preenchido"}
WORDS = {
    "en": {"ask": "Fill in {form} and save it as a new file, {new} (the original stays as it is). Check every value:",
           "empty": "Left empty", "required": "required", "yes": "yes", "no": "no",
           "font": "Some letters may not show in these boxes (the form's font lacks them): {labels}",
           "scripts": "Scripts and links that would open or send something are not kept in the copy.",
           "never": "It is not signed or sent: that is yours."},
    "es": {"ask": "¿Relleno {form} y lo guardo como un archivo nuevo, {new} (el original no cambia)? Revisa cada valor:",
           "empty": "Quedan vacíos", "required": "obligatorio", "yes": "sí", "no": "no",
           "font": "Algunas letras pueden no verse en estas casillas (la letra del formulario no las tiene): {labels}",
           "scripts": "Los scripts y enlaces que abrirían o enviarían algo no se copian.",
           "never": "No se firma ni se envía: eso lo haces tú."},
    "ca": {"ask": "Emplenar {form} i desar-lo com un fitxer nou, {new} (l'original no canvia)? Revisa cada valor:",
           "empty": "Queden buits", "required": "obligatori", "yes": "sí", "no": "no",
           "font": "Algunes lletres poden no veure's en aquestes caselles (la lletra del formulari no les té): {labels}",
           "scripts": "Els scripts i enllaços que obririen o enviarien alguna cosa no es copien.",
           "never": "No es signa ni s'envia: això ho fas tu."},
    "fr": {"ask": "Remplir {form} et l'enregistrer comme nouveau fichier, {new} (l'original ne change pas) ? Vérifiez chaque valeur :",
           "empty": "Restent vides", "required": "obligatoire", "yes": "oui", "no": "non",
           "font": "Certaines lettres pourraient ne pas s'afficher dans ces cases (la police du formulaire ne les a pas) : {labels}",
           "scripts": "Les scripts et liens qui ouvriraient ou enverraient quelque chose ne sont pas copiés.",
           "never": "Il n'est ni signé ni envoyé : c'est à vous de le faire."},
    "de": {"ask": "{form} ausfüllen und als neue Datei {new} speichern (das Original bleibt unverändert)? Prüfen Sie jeden Wert:",
           "empty": "Bleiben leer", "required": "Pflichtfeld", "yes": "ja", "no": "nein",
           "font": "Manche Buchstaben werden in diesen Feldern vielleicht nicht angezeigt (der Schrift des Formulars fehlen sie): {labels}",
           "scripts": "Skripte und Links, die etwas öffnen oder senden würden, werden nicht übernommen.",
           "never": "Es wird weder unterschrieben noch gesendet: das machen Sie selbst."},
    "it": {"ask": "Compilo {form} e lo salvo come nuovo file, {new} (l'originale non cambia)? Controlla ogni valore:",
           "empty": "Restano vuoti", "required": "obbligatorio", "yes": "sì", "no": "no",
           "font": "Alcune lettere potrebbero non vedersi in queste caselle (il carattere del modulo non le ha): {labels}",
           "scripts": "Gli script e i collegamenti che aprirebbero o invierebbero qualcosa non vengono copiati.",
           "never": "Non viene firmato né inviato: lo fai tu."},
    "pt": {"ask": "Preencho {form} e guardo-o como um ficheiro novo, {new} (o original não muda)? Verifique cada valor:",
           "empty": "Ficam vazios", "required": "obrigatório", "yes": "sim", "no": "não",
           "font": "Algumas letras podem não aparecer nestas caixas (a letra do formulário não as tem): {labels}",
           "scripts": "Os scripts e ligações que abririam ou enviariam algo não são copiados.",
           "never": "Não é assinado nem enviado: isso é consigo."},
}
# A checkbox's value as a person or a model may say it, in the seven languages
YES = {"yes", "y", "true", "1", "on", "x", "si", "sí", "oui", "ja", "sì", "sim", "checked", "marcado", "marcada",
       "marcat", "coché", "coche", "angekreuzt", "spuntato", "selezionato", "assinalado", "marcar", "tick", "ticked"}
NO = {"no", "n", "false", "0", "off", "non", "nein", "não", "nao", "unchecked", "desmarcado", "sin marcar", ""}

# PDFDocEncoding where it is not Latin-1 (PDF 32000-1, Annex D)
PDFDOC = {0x18: "˘", 0x19: "ˇ", 0x1A: "ˆ", 0x1B: "˙", 0x1C: "˝", 0x1D: "˛", 0x1E: "˚", 0x1F: "˜",
          0x80: "•", 0x81: "†", 0x82: "‡", 0x83: "…", 0x84: "—", 0x85: "–", 0x86: "ƒ", 0x87: "⁄", 0x88: "‹",
          0x89: "›", 0x8A: "−", 0x8B: "‰", 0x8C: "„", 0x8D: "“", 0x8E: "”", 0x8F: "‘", 0x90: "’", 0x91: "‚",
          0x92: "™", 0x93: "ﬁ", 0x94: "ﬂ", 0x95: "Ł", 0x96: "Œ", 0x97: "Š", 0x98: "Ÿ", 0x99: "Ž", 0x9A: "ı",
          0x9B: "ł", 0x9C: "œ", 0x9D: "š", 0x9E: "ž", 0xA0: "€"}


class FormError(Exception):
    def __init__(self, code, hint=None, data=None, detail=None):
        super().__init__(code)
        self.result = fail(code, hint, data or {})
        self.detail = detail   # for the trace: fixed words and counts only


# --- qpdf, in a private folder, with a deadline ------------------------------------------------

def work_root():
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(files.HOME, ".cache"), "osyr", "pdfform")


class Work:
    """One command's private folder (0700, under ~/.cache/osyr/pdfform) for qpdf's JSON, the update and the copy
    being written, and its deadline. Removed when the command ends, whatever way; what a command killed outright
    left behind is removed by the next one (a folder older than any command can live)."""
    dir = None
    until = 0.0

    @classmethod
    def start(cls):
        root = work_root()
        os.makedirs(root, mode=0o700, exist_ok=True)
        os.chmod(root, 0o700)
        for n in os.listdir(root):
            p = os.path.join(root, n)
            try:
                if time.time() - os.lstat(p).st_mtime > DEADLINE + 60:
                    shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
            except OSError:
                pass
        cls.dir = tempfile.mkdtemp(prefix="run-", dir=root)
        cls.until = time.monotonic() + DEADLINE

    @classmethod
    def end(cls):
        if cls.dir:
            shutil.rmtree(cls.dir, ignore_errors=True)
        cls.dir = None

    @classmethod
    def path(cls, name):
        return os.path.join(cls.dir, name)


def _child():
    """In qpdf before it starts: low priority, a memory limit, and killed when this command dies (the chat's
    time limit kills `osyr` itself)."""
    try:
        os.nice(10)   # (beside the model on a laptop: never in its way)
    except OSError:
        pass
    try:
        resource.setrlimit(resource.RLIMIT_AS, (QPDF_MEMORY, QPDF_MEMORY))
    except (ValueError, OSError):
        pass
    try:
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)   # PR_SET_PDEATHSIG
    except (OSError, AttributeError):
        pass


def qpdf(*argv, out=None):
    """(exit code, the end of stderr). stdout goes to `out` (a file in the private folder) or nowhere. 0 is fine
    and 3 is fine with warnings (a repaired file). qpdf runs in a process group of its own, killed on any way out."""
    remaining = Work.until - time.monotonic()
    if remaining <= 1:
        raise FormError("PDF_FORM_TIMEOUT", "The PDF took too long to read; it may be very large or damaged.",
                        detail="deadline")
    err_path = Work.path("stderr")
    with open(out or os.devnull, "wb") as so, open(err_path, "wb") as se:
        try:
            p = subprocess.Popen([QPDF, *argv], stdout=so, stderr=se, stdin=subprocess.DEVNULL,
                                 start_new_session=True, preexec_fn=_child)
        except FileNotFoundError:
            raise FormError("PDF_FORM_NO_TOOL", "This OSYR image has no qpdf: forms cannot be filled here.",
                            detail="no qpdf")
        try:
            code = p.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            raise FormError("PDF_FORM_TIMEOUT", "The PDF took too long to read; it may be very large or damaged.",
                            detail="qpdf timeout")
        finally:
            if p.returncode is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    pass
                p.wait()
    with open(err_path, "rb") as fh:
        fh.seek(max(0, os.path.getsize(err_path) - 2000))
        err = fh.read().decode("utf-8", "replace")
    if code < 0:   # (killed: the memory limit, most often)
        raise FormError("PDF_FORM_TOO_COMPLEX", "The PDF is too large or complex to read here.",
                        detail=f"qpdf signal {-code}")
    return code, err


def dump(path):
    """qpdf's JSON of the file: the fields, the encryption and every object (no stream data)."""
    out = Work.path("dump.json")
    code, err = qpdf("--json=2", "--json-stream-data=none", "--json-key=acroform", "--json-key=encrypt",
                     "--json-key=qpdf", "--", path, out=out)
    if code not in (0, 3):
        if "password" in err.lower():
            raise FormError("PDF_FORM_PASSWORD", "The PDF is locked with a password. Ask the user to open it "
                            "with its password and save an unlocked copy, then fill that copy.", detail="password")
        raise FormError("PDF_FORM_BROKEN", "The PDF is damaged or not a PDF: it cannot be read. If it came from the "
                        "Internet, download it again.", detail=f"qpdf exit {code}")
    if os.path.getsize(out) > JSON_MAX:
        raise FormError("PDF_FORM_TOO_COMPLEX", "The PDF is too large or complex to read here.", detail="json too big")
    try:
        with open(out, encoding="utf-8") as fh:
            return json.load(fh)
    except ValueError:
        raise FormError("PDF_FORM_BROKEN", "The PDF is damaged: it cannot be read.", detail="bad json")
    finally:
        os.unlink(out)


# --- values as qpdf writes them in JSON ---------------------------------------------------

def text_of(v):
    """A PDF string or name from qpdf's JSON as text ("u:..." text, "b:..." bytes, "/Name")."""
    if not isinstance(v, str):
        return None
    if v.startswith("u:"):
        return v[2:]
    if v.startswith("b:"):
        try:
            raw = bytes.fromhex(v[2:])
        except ValueError:
            return ""
        if raw[:2] in (b"\xfe\xff", b"\xff\xfe"):
            return raw.decode("utf-16", errors="replace")
        if raw[:3] == b"\xef\xbb\xbf":
            return raw[3:].decode("utf-8", errors="replace")
        return "".join(PDFDOC.get(c, chr(c)) for c in raw)
    if v.startswith("n:"):
        v = v[2:]
    if v.startswith("/"):
        return re.sub(r"#([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), v[1:])
    return v


def plain(text, limit=120):
    """A label as it may be shown: one line, no control characters."""
    s = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in str(text or ""))
    s = " ".join(s.split())
    return s if len(s) <= limit else s[:limit - 1] + "…"


def short_name(fullname):
    """'topmostSubform[0].Page1[0].Nombre[0]' -> 'Nombre'."""
    last = (fullname or "").split(".")[-1]
    return re.sub(r"\[\d+\]$", "", last) or fullname


def fold(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return " ".join(s.split())


# --- the form ------------------------------------------------------------------------------

def read_form(path):
    """{"fields": [...], "xfa": bool, "acro_ref", "acro", "catalog_ref", "catalog", "objects": {...}}.
    Each field: n, name, label, type (text, check, radio, choice, list, signature, button), value,
    options (list of {"value", "shown"}), required, read_only, max, multiline, page, ref, widgets."""
    d = dump(path)
    enc = d.get("encrypt") or {}
    if enc.get("encrypted") and not (enc.get("capabilities") or {}).get("modifyforms", True):
        raise FormError("PDF_FORM_LOCKED", "Whoever made this PDF did not allow filling it in. Tell the user; "
                        "they may ask for a version that can be filled, or fill it by hand.", detail="locked")
    acro = d.get("acroform") or {}
    objs, streams = {}, set()
    body = (d.get("qpdf") or [{}, {}])
    body = body[1] if len(body) > 1 and isinstance(body[1], dict) else {}
    for k, v in body.items():
        if k.startswith("obj:") and isinstance(v, dict):
            if "value" in v:
                objs[k[4:]] = v["value"]
            elif isinstance(v.get("stream"), dict):
                objs[k[4:]] = v["stream"].get("dict") or {}
                streams.add(k[4:])
    trailer = (body.get("trailer") or {}).get("value") or {}
    del d, body
    root = trailer.get("/Root")
    cat = objs.get(root) if isinstance(objs.get(root), dict) else {}
    acro_ref = cat.get("/AcroForm") if isinstance(cat.get("/AcroForm"), str) else None
    acro_obj = objs.get(acro_ref) if acro_ref else cat.get("/AcroForm")
    acro_obj = acro_obj if isinstance(acro_obj, dict) else {}
    xfa = "/XFA" in acro_obj
    entries = acro.get("fields") or []

    def get(ref):
        o = objs.get(ref)
        return o if isinstance(o, dict) else {}

    def inherited(ref, key):
        """A field's key from itself or any field above it: the whole /Parent chain (deep trees of the tax
        office's forms), never round a loop."""
        seen = set()
        while isinstance(ref, str) and ref not in seen and len(seen) < 64:
            seen.add(ref)
            o = get(ref)
            if key in o:
                return o[key]
            ref = o.get("/Parent")
        return None

    by_name, order = {}, []
    for e in entries:
        name = e.get("fullname") or ""
        if name not in by_name:
            by_name[name] = []
            order.append(name)
        by_name[name].append(e)
    fields = []
    for name in order:
        group = by_name[name]
        e = group[0]
        obj = e.get("object")
        ref = obj if "/T" in get(obj) else (e.get("parent") or obj)
        ff = e.get("fieldflags") if e.get("fieldflags") else inherited(ref, "/Ff")
        flags = int(ff) if isinstance(ff, (int, float)) else 0
        ft = e.get("fieldtype") or inherited(ref, "/FT")
        widgets = [(g.get("annotation") or {}).get("object") for g in group]
        states = []
        for w in widgets:
            n = (get(w).get("/AP") or {}).get("/N")
            n = (None if n in streams else objs.get(n)) if isinstance(n, str) else n   # (one appearance: no states)
            for k in (n or {}) if isinstance(n, dict) else ():
                if text_of(k) != "Off" and k not in states:
                    states.append(k)
        if ft == "/Tx":
            kind = "text"
        elif ft == "/Btn":
            kind = "radio" if e.get("isradiobutton") else "check" if e.get("ischeckbox") else "button"
            if kind == "check" and len(states) > 1:
                kind = "radio"   # (checkboxes that share a name and have different "on"s: one of them)
        elif ft == "/Ch":
            kind = "choice" if flags & COMBO else "list"
        elif ft == "/Sig":
            kind = "signature"
        else:
            kind = "button"
        options = []
        if kind in ("choice", "list"):
            for o in inherited(ref, "/Opt") or []:
                if isinstance(o, list) and len(o) >= 2:
                    options.append({"value": text_of(o[0]), "shown": text_of(o[1])})
                else:
                    options.append({"value": text_of(o), "shown": text_of(o)})
        elif kind in ("radio", "check"):
            options = [{"value": text_of(s), "shown": text_of(s), "name": s} for s in states]
        raw = inherited(ref, "/V")
        if isinstance(raw, list):
            value = [text_of(x) for x in raw]
        else:
            value = text_of(raw)
            if kind in ("check", "radio") and value == "Off":
                value = None
        tooltip = text_of(get(ref).get("/TU")) or e.get("alternativename")
        label = plain(tooltip if tooltip not in (None, "", name) else short_name(name))
        f = {"name": name, "label": label or short_name(name), "type": kind, "value": value if value not in ("", []) else None,
             "required": bool(flags & REQUIRED), "read_only": bool(flags & READ_ONLY), "page": e.get("pageposfrom1"),
             "ref": ref, "widgets": [w for w in widgets if w], "flags": flags, "options": options}
        if kind == "text":
            ml = inherited(ref, "/MaxLen")
            f["max"] = ml if isinstance(ml, int) and ml > 0 else None
            f["multiline"] = bool(flags & MULTILINE)
        if kind == "choice":
            f["other_allowed"] = bool(flags & EDIT)
        if kind == "list":
            f["several"] = bool(flags & MULTI)
        fields.append(f)
    for i, f in enumerate(fields, 1):
        f["n"] = i
    return {"fields": fields, "xfa": xfa, "acro_ref": acro_ref, "acro": acro_obj, "catalog_ref": root,
            "catalog": cat, "objects": objs, "streams": streams, "has_form": bool(acro.get("hasacroform")),
            "encrypted": bool(enc.get("encrypted"))}


def shown(text, limit=120):
    """Anything of the form's or the file's shown to the person or the model (a label, an option, a state's
    name, a file's name): one line, no control characters (a new line in a name could make a fake line of
    the question)."""
    return plain(text, limit)


def shown_path(p):
    return shown(files.short(p), 300)


def public(f):
    """A field as the assistant sees it: no references, no flags; every text of the form made one line."""
    out = {"n": f["n"], "label": f["label"], "type": f["type"]}
    if f["label"] != f["name"]:
        out["name"] = shown(f["name"], 200)
    if f["value"] is not None:
        out["value"] = [shown(x, 300) for x in f["value"]] if isinstance(f["value"], list) else shown(f["value"], 300)
    if f["options"]:
        out["options"] = [shown(o["shown"]) if o["shown"] == o["value"] else f'{shown(o["shown"])} ({shown(o["value"])})'
                          for o in f["options"]]
    for k in ("required", "read_only", "multiline", "other_allowed", "several"):
        if f.get(k):
            out[k] = True
    if f.get("max"):
        out["max"] = f["max"]
    return out


def counts(fields):
    c = {}
    for f in fields:
        c[f["type"]] = c.get(f["type"], 0) + 1
    return " ".join(f"{k}={v}" for k, v in sorted(c.items()))


# --- which file ----------------------------------------------------------------------------

def newest_pdf():
    """The newest PDF, by its name, in Downloads, Documents, Desktop or the home folder itself: a link is never
    one (it could point anywhere); what is found then goes through the same checks as a file named."""
    best = None
    for d in NEWEST_DIRS:
        folder = os.path.join(files.HOME, d) if d else files.HOME
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for n in names:
            p = os.path.join(folder, n)
            if n.startswith(".") or not n.lower().endswith(".pdf") or os.path.islink(p) or not os.path.isfile(p):
                continue
            t = os.path.getmtime(p)
            if best is None or t > best[0]:
                best = (t, p)
    return best[1] if best else None


def checked(p):
    """The real path of a PDF that may be read, or the failure: the same checks for a file named and for the
    newest one (links followed, then: only the user's places, never a hidden one, a file, at most 100 MB, a PDF)."""
    p = os.path.realpath(p)
    err = files.check(p)
    if err:
        raise FormError(err.code, err.hint, err.data, detail="check")
    if os.path.isdir(p):
        raise FormError("FILES_IS_FOLDER", "Give a PDF file, not a folder.", {"path": shown_path(p)}, detail="folder")
    if not os.path.isfile(p):
        raise FormError("PDF_FORM_NOT_PDF", "It is not a PDF file.", {"path": shown_path(p)}, detail="not a file")
    if os.path.getsize(p) > MAX_BYTES:
        raise FormError("PDF_FORM_TOO_BIG", "The PDF is over 100 MB.", {"path": shown_path(p)}, detail="too big")
    with open(p, "rb") as fh:
        head = fh.read(1024)
    if b"%PDF-" not in head:
        raise FormError("PDF_FORM_NOT_PDF", "It is not a PDF file.", {"path": shown_path(p)}, detail="not pdf")
    return p


def find_pdf(words):
    said = " ".join(words or []).strip()
    if not said:
        p = newest_pdf()
        if not p:
            raise FormError("PDF_FORM_NO_FILE", "No PDF in Downloads, Documents, Desktop or the home folder. Ask the "
                            "user which file, or find it: osyr files find <words>.", detail="no file")
        return checked(p), True
    p = files.resolve(said)
    if not os.path.exists(p) and "/" not in said:
        same = files.by_name(said) or files.by_name(said + ".pdf")
        same = [x for x in same if x.lower().endswith(".pdf")] or same
        if len(same) > 1:
            raise FormError("FILES_SEVERAL", "Several files have that name: ask the user which one, then give its path.",
                            {"files": [shown_path(x) for x in same[:10]]}, detail="several")
        if same:
            p = same[0]
    return checked(p), False


def no_fields(form, path):
    """The failure for a PDF that has nothing to fill, or None."""
    fillable = [f for f in form["fields"] if f["type"] not in ("signature", "button")]
    if fillable:
        return None
    if form["xfa"]:
        return FormError("PDF_FORM_XFA_ONLY", "This form is made with XFA (Adobe's own forms) and has no boxes OSYR "
                         "can fill. Tell the user plainly; they can fill it in Adobe Reader or on the office's "
                         "website, or print it and fill it by hand.", {"path": shown_path(path)}, detail="xfa only")
    return FormError("PDF_FORM_NO_FIELDS", "This PDF has no boxes to fill (it is a flat or scanned form). Tell the "
                     "user plainly that it cannot be filled here: they can print it and fill it by hand, or ask the "
                     "office for a fillable version. Do not try to write on it another way.",
                     {"path": shown_path(path),
                      "signature_boxes": sum(1 for f in form["fields"] if f["type"] == "signature")}, detail="flat")


# --- osyr pdf form fields ------------------------------------------------------------------

def guarded(fn):
    """Every way out: the private folder removed (and with it the copy being written and qpdf's JSON); a
    failure of the form's as its result, with its trace."""
    def run(args):
        previous = signal.getsignal(signal.SIGTERM)

        def stop(signum, frame):
            raise SystemExit(143)   # (so that the folder is removed and qpdf killed: 'finally' below)
        try:
            signal.signal(signal.SIGTERM, stop)
        except ValueError:
            pass   # (not the main thread)
        Work.start()
        try:
            return fn(args)
        except FormError as e:
            e.result.trace = e.detail   # (cli.main writes the line: the code, the seconds and this)
            return e.result
        finally:
            Work.end()
            try:
                signal.signal(signal.SIGTERM, previous)
            except ValueError:
                pass
    run.__name__ = fn.__name__
    return run


@guarded
def fields_cmd(args):
    path, newest = find_pdf(args.file)
    form = read_form(path)
    refusal = no_fields(form, path)
    if refusal:
        raise refusal
    fields = form["fields"]
    start = max(0, (args.start or 1) - 1)
    listed = [public(f) for f in fields[start:start + FIELDS_SHOWN]]
    nxt = start + FIELDS_SHOWN + 1 if start + FIELDS_SHOWN < len(fields) else None
    # (no text of the form or of the file's name in the hint: what is OSYR's instruction stays OSYR's own)
    hint = ("Propose values only from what the user said in this conversation, what you remember about them and "
            "their contacts; ask the user for every other value, all together in one short question. Never "
            "guess an ID number, a tax or bank number (IBAN), an amount or a date other than today's (today's date "
            "you may write; the user sees it with the rest). A signature box is the user's. "
            "Then: pdf form fill <the file in data.file> --lang <the user's language: en es ca fr de it pt> with the "
            "values as JSON in 'text', {\"<n>\": \"value\"} (checkbox: true or false; radio and lists: one of the "
            "options). The user reads every value before it is saved.")
    if newest:
        hint = "This is the newest PDF (data.file): check with the user that it is the right form. " + hint
    if nxt:
        hint += f" More fields: pdf form fields <the same file> --from {nxt}"
    if form["xfa"]:
        hint += " The form also has an XFA part: the new file keeps only the PDF boxes (they show in every viewer)."
    detail = (f"fields={len(fields)} {counts(fields)} filled={sum(1 for f in fields if f['value'] is not None)} "
              f"xfa={int(form['xfa'])} encrypted={int(form['encrypted'])} newest={int(newest)}")
    data = {"file": shown_path(path), "total": len(fields), "from": start + 1, "next": nxt, "fields": listed,
            "xfa": form["xfa"], "newest": newest}
    lines = [f"{shown_path(path)}: {len(fields)} fields"]
    for f in listed:
        extra = []
        if f.get("options"):
            extra.append(" / ".join(f["options"]))
        if f.get("required"):
            extra.append("required")
        if f.get("read_only"):
            extra.append("read-only")
        if f.get("max"):
            extra.append(f"max {f['max']}")
        val = f" = {f['value']}" if "value" in f else ""
        lines.append(f"  {f['n']:>3}. {f['label']} [{f['type']}{'; ' + '; '.join(extra) if extra else ''}]{val}")
    r = Result(True, "OK", data, hint, text="\n".join(lines))
    r.trace = detail   # (counts and kinds only: never a label, a value or the file's name)
    return r


# --- osyr pdf form fill --------------------------------------------------------------------

def parse_values(raw):
    if raw is None or not str(raw).strip():
        raise FormError("PDF_FORM_NO_VALUES", "Give the values as JSON: {\"<field number or name>\": \"value\"}. "
                        "Run pdf form fields first.", detail="no values")
    try:
        v = json.loads(raw)
    except ValueError as e:
        raise FormError("PDF_FORM_BAD_JSON", "The values are not valid JSON: {\"1\": \"Ana\", \"7\": true}.",
                        {"error": str(e)[:120]}, detail="bad json")
    if isinstance(v, list):   # [{"n": 1, "value": ...}] or [{"name": ..., "value": ...}]
        out = {}
        for item in v:
            if isinstance(item, dict) and "value" in item and ("n" in item or "name" in item or "label" in item):
                out[str(item.get("n", item.get("name", item.get("label"))))] = item["value"]
            else:
                raise FormError("PDF_FORM_BAD_JSON", "Give the values as one JSON object: {\"1\": \"Ana\"}.",
                                detail="bad shape")
        v = out
    if not isinstance(v, dict) or not v:
        raise FormError("PDF_FORM_BAD_JSON", "Give the values as one JSON object: {\"1\": \"Ana\", \"7\": true}.",
                        detail="bad shape")
    return v


def match_field(key, fields):
    """The field a key names: its number, its full name, its short name or its label (one only)."""
    k = str(key).strip()
    if re.fullmatch(r"\d+", k) and 1 <= int(k) <= len(fields):
        return fields[int(k) - 1]
    for test in (lambda f: f["name"] == k, lambda f: fold(f["name"]) == fold(k),
                 lambda f: fold(short_name(f["name"])) == fold(k), lambda f: fold(f["label"]) == fold(k)):
        hit = [f for f in fields if test(f)]
        if len(hit) == 1:
            return hit[0]
        if len(hit) > 1:
            return None
    return None


def one_of(names):
    return "one of: " + ", ".join(shown(x, 60) for x in names[:30])


def check_value(f, v):
    """(value to write, None) or (None, why): the value as the field takes it."""
    kind = f["type"]
    if kind == "signature":
        return None, "a signature box: the user signs it themselves"
    if kind == "button":
        return None, "a push button, not a box to fill"
    if f["read_only"]:
        return None, "read-only (for the office's use)"
    if kind == "check":
        if isinstance(v, bool):
            on = v
        elif isinstance(v, (int, float)) and v in (0, 1):
            on = bool(v)
        elif isinstance(v, str) and fold(v) in {fold(x) for x in YES}:
            on = True
        elif v is None or (isinstance(v, str) and fold(v) in {fold(x) for x in NO}):
            on = False
        elif isinstance(v, str) and f["options"] and fold(v) == fold(f["options"][0]["value"]):
            on = True
        else:
            return None, "a checkbox: true or false"
        if on and not f["options"]:
            return None, "this checkbox has no 'on' state to set"
        return ("check", f["options"][0]["name"] if on else None), None
    if kind == "radio":
        if v is None or v == "" or v is False:
            return ("radio", None), None
        hit = [o for o in f["options"] if fold(o["value"]) == fold(v)]
        if not hit and isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= len(f["options"]):
            hit = [f["options"][v - 1]]
        if len(hit) != 1:
            return None, one_of([o["value"] for o in f["options"]])
        return ("radio", hit[0]["name"]), None
    if kind in ("choice", "list"):
        many = v if isinstance(v, list) else [v]
        if kind == "list" and len(many) > 1 and not f.get("several"):
            return None, "only one option"
        chosen = []
        for one in many:
            if one is None or one == "":
                continue
            hit = [o for o in f["options"] if fold(o["value"]) == fold(one)] or \
                  [o for o in f["options"] if fold(o["shown"]) == fold(one)]
            if hit:
                chosen.append(hit[0]["value"])
            elif f.get("other_allowed") and isinstance(one, (str, int, float)) and len(str(one)) <= VALUE_MAX:
                chosen.append(plain(one, VALUE_MAX))
            else:
                return None, one_of([o["shown"] for o in f["options"]])
        if not chosen:
            return ("text", None), None
        return ("text", chosen if len(chosen) > 1 else chosen[0]), None
    # text
    if v is None:
        return ("text", None), None
    if isinstance(v, bool) or isinstance(v, (dict, list)):
        return None, "a text"
    s = str(v)
    if isinstance(v, float) and v.is_integer():
        s = str(int(v))
    s = "".join(c for c in s if unicodedata.category(c) not in ("Cc", "Cf") or c == "\n")
    if not f.get("multiline"):
        s = " ".join(s.split("\n"))
    s = s.strip()
    if len(s) > VALUE_MAX:
        return None, f"at most {VALUE_MAX} characters"
    if f.get("max") and len(s) > f["max"]:
        return None, f"at most {f['max']} characters"
    return ("text", s or None), None


def shown_value(f, w, lang):
    """A value as the person reads it in the question: one line (a value's own lines joined with ⏎)."""
    kind, val = w
    t = WORDS[lang]
    if f["type"] == "check":
        return t["yes"] if val else t["no"]
    if f["type"] == "radio":
        return shown(text_of(val)) if val else "—"
    if f["type"] in ("choice", "list"):
        vals = val if isinstance(val, list) else [val]
        out = []
        for x in vals:
            o = next((o for o in f["options"] if o["value"] == x), None)
            out.append(shown(o["shown"] if o else x))
        return ", ".join(out)
    return " ⏎ ".join(shown(line, VALUE_MAX) for line in str(val).split("\n"))


def fits_font(s):
    try:
        str(s).encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


def new_path(path, lang):
    folder = os.path.dirname(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    if not os.access(folder, os.W_OK) or zones.login(folder, files.HOME) or zones.hidden(folder):
        folder = os.path.join(files.HOME, "Documents")
        os.makedirs(folder, exist_ok=True)
    for n in range(1, 100):
        p = os.path.join(folder, f"{stem}-{SUFFIX[lang]}.pdf" if n == 1 else f"{stem}-{SUFFIX[lang]} ({n}).pdf")
        if not os.path.lexists(p):
            return p
    raise FormError("PDF_FORM_NO_NAME", "Too many filled copies of this form beside it.", detail="no name")


def token(path, st, writes, lang, out):
    """What the person said yes to: this file as it was, these values, this language and this new name (if
    the name has to change, they are asked again)."""
    raw = json.dumps([path, st.st_size, int(st.st_mtime), lang, out,
                      sorted((f["n"], json.dumps(w, ensure_ascii=False)) for f, w in writes)], ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def as_json_string(s):
    return "u:" + s


def risky(action, objs, depth=0):
    """Does an action (a dictionary, or a reference to one) run code, open a program or an address, or send
    something? Its /Next actions too."""
    if isinstance(action, str):
        action = objs.get(action)
    if isinstance(action, list):
        return any(risky(a, objs, depth + 1) for a in action[:50]) if depth < 8 else True
    if not isinstance(action, dict) or depth > 8:
        return False
    return action.get("/S") in RISKY_ACTIONS or "/JS" in action or risky(action.get("/Next"), objs, depth + 1)


def without_actions(form, changed):
    """The copy keeps no script and no action that opens or sends something: the document's /OpenAction and
    /AA, its named scripts (/Names /JavaScript), and on every object an /AA and an /A that is one of
    RISKY_ACTIONS. Adds the objects to change to `changed`; returns how many were taken out."""
    objs, removed = form["objects"], 0

    def obj(ref):
        if ref not in changed:
            changed[ref] = json.loads(json.dumps(objs.get(ref) or {}))
        return changed[ref]

    for ref, o in objs.items():
        if ref in form["streams"] or not isinstance(o, dict):
            continue
        drop = [k for k in ("/AA",) if k in o]
        if "/A" in o and risky(o["/A"], objs):
            drop.append("/A")
        if ref == form["catalog_ref"] and "/OpenAction" in o:
            drop.append("/OpenAction")
        if drop:
            c = obj(ref)
            for k in drop:
                c.pop(k, None)
            removed += len(drop)
    cat = objs.get(form["catalog_ref"]) or {}
    names = cat.get("/Names")
    if isinstance(names, str) and isinstance(objs.get(names), dict) and "/JavaScript" in objs[names]:
        obj(names).pop("/JavaScript", None)
        removed += 1
    elif isinstance(names, dict) and "/JavaScript" in names:
        obj(form["catalog_ref"])["/Names"] = {k: v for k, v in names.items() if k != "/JavaScript"}
        removed += 1
    return removed


def updates(form, writes, changed):
    """The objects to change for the values: each field's /V and each button's /AS (into `changed`)."""
    objs = form["objects"]

    def obj(ref):
        if ref not in changed:
            changed[ref] = json.loads(json.dumps(objs.get(ref) or {}))
        return changed[ref]

    for f, (kind, val) in writes:
        o = obj(f["ref"])
        if kind == "text":
            if val is None:
                o.pop("/V", None)
            elif isinstance(val, list):
                o["/V"] = [as_json_string(x) for x in val]
            else:
                o["/V"] = as_json_string(val)
            if f["type"] in ("choice", "list"):
                o.pop("/I", None)   # (the chosen indices of a list: stale once /V changes)
        else:  # check, radio: the state's name, and every widget showing it or Off
            o["/V"] = val or "/Off"
            for w in f["widgets"]:
                wo = obj(w)
                n = (wo.get("/AP") or {}).get("/N")
                n = (None if n in form["streams"] else objs.get(n)) if isinstance(n, str) else n
                wo["/AS"] = val if val and isinstance(n, dict) and val in n else "/Off"
    return changed


def write_update(changed, path, src, dst, *extra):
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
        json.dump({"qpdf": [{"jsonversion": 2}, {f"obj:{r}": {"value": v} for r, v in changed.items()}]}, fh,
                  ensure_ascii=False)
    code, _ = qpdf(src, f"--update-from-json={path}", *extra, "--", dst)
    if code not in (0, 3):
        raise FormError("PDF_FORM_WRITE_FAILED", "The filled copy could not be written. " + REPORT_HINT,
                        detail=f"qpdf exit {code}")


def form_dict(form, changed=None):
    """(the object holding the form's dictionary, its new value with /NeedAppearances and no /XFA)."""
    acro = json.loads(json.dumps(form["acro"]))
    acro.pop("/XFA", None)
    acro["/NeedAppearances"] = True
    if form["acro_ref"]:
        return form["acro_ref"], acro
    cat = json.loads(json.dumps((changed or {}).get(form["catalog_ref"]) or form["catalog"]))
    cat["/AcroForm"] = acro
    return form["catalog_ref"], cat


def write_filled(path, form, writes, out):
    """Writes the filled copy in the private folder, reads it back, and only then copies it to `out`, a name
    that must still be free (never over a file; 0600). Returns (the fields whose letters the form's font may
    not show, how many scripts and actions were left out)."""
    changed = {}
    actions = without_actions(form, changed)
    updates(form, writes, changed)
    ref, value = form_dict(form, changed)
    changed[ref] = value
    upd, tmp, tmp2 = Work.path("update.json"), Work.path("copy.pdf"), Work.path("copy2.pdf")
    write_update(changed, upd, path, tmp, "--generate-appearances")
    missing = [f for f, (k, v) in writes if k == "text" and v is not None
               and not all(fits_font(x) for x in (v if isinstance(v, list) else [v]))]
    if missing:
        # qpdf drew '?' for letters outside the font: viewers redraw the boxes from the values
        again = read_form(tmp)
        r2, v2 = form_dict(again)
        write_update({r2: v2}, upd, tmp, tmp2)
        os.replace(tmp2, tmp)
    # Read back: what the new file says is what the person read
    back = read_form(tmp)
    got_back = {f["name"]: f for f in back["fields"]}
    wrong = 0
    for f, (kind, val) in writes:
        got = (got_back.get(f["name"]) or {}).get("value", "missing")
        want = text_of(val) if kind in ("check", "radio") and val else val
        if got != want:
            wrong += 1
    if wrong or without_actions(back, {}):
        raise FormError("PDF_FORM_WRITE_FAILED", "The filled copy did not come out as it should, so it was not "
                        "saved. " + REPORT_HINT, detail=f"mismatch={wrong}")
    try:
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except FileExistsError:
        raise FormError("PDF_FORM_NAME_TAKEN", "A file with the new name appeared meanwhile; run it again.",
                        detail="name taken")
    try:
        with os.fdopen(fd, "wb") as dst, open(tmp, "rb") as src:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
    except BaseException:
        try:
            os.unlink(out)   # (half a copy is never left: the name is free again)
        except OSError:
            pass
        raise
    return missing, actions


REPORT_HINT = "Tell the user; if it happens again, they can type /report in the chat."


def lang_of(said):
    s = (said or os.environ.get("LANG", "en")[:2]).lower()[:2]
    return s if s in LANGS else "en"


@guarded
def fill_cmd(args):
    path, _ = find_pdf(args.file)
    lang = lang_of(args.lang)
    values = parse_values(args.values)
    form = read_form(path)
    refusal = no_fields(form, path)
    if refusal:
        raise refusal
    fields = form["fields"]
    writes, unknown, bad, seen = [], [], [], set()
    for k, v in values.items():
        f = match_field(k, fields)
        if f is None:
            unknown.append(shown(k, 60))
            continue
        if f["n"] in seen:
            bad.append({"n": f["n"], "label": f["label"], "why": "given twice"})
            continue
        seen.add(f["n"])
        w, why = check_value(f, v)
        if why:
            bad.append({"n": f["n"], "label": f["label"], "why": why})
        else:
            writes.append((f, w))
    if unknown:
        raise FormError("PDF_FORM_UNKNOWN_FIELD", "These are not fields of this form: use the numbers from "
                        "pdf form fields.", {"unknown": unknown[:20]}, detail=f"unknown={len(unknown)}")
    if bad:
        raise FormError("PDF_FORM_BAD_VALUES", "Correct the values in data.fields (ask the user if you do not know "
                        "them) and run pdf form fill again with all the values.", {"fields": bad[:30]},
                        detail=f"bad={len(bad)}")
    st = os.stat(path)
    out = new_path(path, lang)
    tok = token(path, st, writes, lang, out)
    t = WORDS[lang]
    filled = [(f, w) for f, w in writes if w[1] is not None]
    given = {f["n"] for f, _ in writes}
    empty = [f for f in fields if f["n"] not in given and f["value"] is None
             and f["type"] not in ("signature", "button") and not f["read_only"]]
    empty += [f for f, w in writes if w[1] is None]
    empty_required = [f for f in empty if f["required"]]
    font = [f for f, w in filled if w[0] == "text"
            and not all(fits_font(x) for x in (w[1] if isinstance(w[1], list) else [w[1]]))]
    detail = (f"fields={len(fields)} filled={len(filled)} empty={len(empty)} required_empty={len(empty_required)}"
              f" font={len(font)} xfa={int(form['xfa'])} lang={lang}")
    if getattr(args, "confirm", None) != tok:
        lines = [t["ask"].format(form=shown(os.path.basename(path), 200), new=shown_path(out))]
        lines += [f"  {f['label']}: {shown_value(f, w, lang)}" for f, w in filled]
        if empty:
            lines.append(f"{t['empty']} ({len(empty)}): " + ", ".join(
                f["label"] + (f" ({t['required']})" if f["required"] else "") for f in empty[:15])
                + (" …" if len(empty) > 15 else ""))
        if font:
            lines.append(t["font"].format(labels=", ".join(f["label"] for f in font)))
        if without_actions(form, {}):
            lines.append(t["scripts"])
        lines.append(t["never"])
        question = "\n".join(lines)
        r = Result(False, "CONFIRM_REQUIRED",
                   {"file": shown_path(path), "saved_as": shown_path(out), "filled": len(filled),
                    "empty": len(empty), "required_empty": [f["label"] for f in empty_required]},
                   question, confirm=tok, text=question)
        r.trace = detail
        return r
    font, actions = write_filled(path, form, writes, out)
    # (no text of the form in the hint: the labels are in data, marked as the form's by osyr-chat)
    hint = ("Saved as the file in data.saved; the original is unchanged. Tell the user it is not signed or sent: "
            "they sign it and hand it in themselves.")
    if empty_required:
        hint += " Some required boxes are still empty (data.required_empty): tell the user."
    r = Result(True, "FILLED", {"file": shown_path(path), "saved": shown_path(out), "filled": len(filled),
                                "empty": len(empty), "required_empty": [f["label"] for f in empty_required],
                                "xfa_removed": form["xfa"], "actions_removed": actions},
               hint, text=f"{shown_path(out)}: {len(filled)} fields filled.")
    r.trace = detail + f" font_after={len(font)} actions={actions}"
    return r


def register(sub):
    p = sub.add_parser("pdf", help="PDF forms: list a form's boxes and fill them into a new file")
    s = p.add_subparsers(dest="group", required=True)
    form = s.add_parser("form", help="fill in a PDF form (an application with boxes) into a new file beside it")
    a = form.add_subparsers(dest="action", required=True)
    f = a.add_parser("fields", help="the form's boxes: number, label, kind, options, value (no FILE: the newest PDF)")
    f.add_argument("file", nargs="*", help="path or name of the PDF")
    f.add_argument("--from", dest="start", type=int, default=1, help="from this field number")
    f.set_defaults(func=fields_cmd)
    g = a.add_parser("fill", help="fill the boxes into a new file (<name>-filled.pdf); the user checks every value first")
    g.add_argument("file", nargs="+", help="path or name of the PDF")
    g.add_argument("--values", help='JSON: {"<field number>": "value"}; checkbox true/false; radio and lists: an option')
    g.add_argument("--lang", help="the user's language for the new name and the question: en es ca fr de it pt")
    g.add_argument("--confirm", metavar="TOKEN")
    g.set_defaults(func=fill_cmd)
