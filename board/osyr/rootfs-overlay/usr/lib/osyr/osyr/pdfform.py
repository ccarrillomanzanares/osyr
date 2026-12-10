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
sent: that is the person's. The original is never written; the new file is made under a temporary name
and linked to its final name only if that name is free.

The work is done by qpdf (in the image as part of the printing system, kept on purpose in the
defconfig): its JSON gives the fields and takes the changes (--update-from-json), and
--generate-appearances draws the text into the boxes so that the values show in every viewer and when
printed. After writing, the new file's values are read back and compared with what was asked.

What a form holds is personal: the trace (tools.log) gets counts, kinds and codes only, never a value,
a label or a file's name. With a remote provider osyr-chat asks before sending the fields (their
values may be filled already), as it does for osyr files read.

For the tests: OSYR_QPDF (the qpdf program; default 'qpdf').
"""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import unicodedata

from . import files, zones
from .result import Result, fail

QPDF = os.environ.get("OSYR_QPDF", "qpdf")
TIMEOUT = 60
MAX_BYTES = 100 * 1024 * 1024
FIELDS_SHOWN = 80          # fields per answer ('--from' for the rest)
VALUE_MAX = 2000           # characters of one value
NEWEST_DIRS = ("Downloads", "Documents", "Desktop", "")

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
           "never": "It is not signed or sent: that is yours."},
    "es": {"ask": "¿Relleno {form} y lo guardo como un archivo nuevo, {new} (el original no cambia)? Revisa cada valor:",
           "empty": "Quedan vacíos", "required": "obligatorio", "yes": "sí", "no": "no",
           "font": "Algunas letras pueden no verse en estas casillas (la letra del formulario no las tiene): {labels}",
           "never": "No se firma ni se envía: eso lo haces tú."},
    "ca": {"ask": "Emplenar {form} i desar-lo com un fitxer nou, {new} (l'original no canvia)? Revisa cada valor:",
           "empty": "Queden buits", "required": "obligatori", "yes": "sí", "no": "no",
           "font": "Algunes lletres poden no veure's en aquestes caselles (la lletra del formulari no les té): {labels}",
           "never": "No se signa ni s'envia: això ho fas tu."},
    "fr": {"ask": "Remplir {form} et l'enregistrer comme nouveau fichier, {new} (l'original ne change pas) ? Vérifiez chaque valeur :",
           "empty": "Restent vides", "required": "obligatoire", "yes": "oui", "no": "non",
           "font": "Certaines lettres pourraient ne pas s'afficher dans ces cases (la police du formulaire ne les a pas) : {labels}",
           "never": "Il n'est ni signé ni envoyé : c'est à vous de le faire."},
    "de": {"ask": "{form} ausfüllen und als neue Datei {new} speichern (das Original bleibt unverändert)? Prüfen Sie jeden Wert:",
           "empty": "Bleiben leer", "required": "Pflichtfeld", "yes": "ja", "no": "nein",
           "font": "Manche Buchstaben werden in diesen Feldern vielleicht nicht angezeigt (der Schrift des Formulars fehlen sie): {labels}",
           "never": "Es wird weder unterschrieben noch gesendet: das machen Sie selbst."},
    "it": {"ask": "Compilo {form} e lo salvo come nuovo file, {new} (l'originale non cambia)? Controlla ogni valore:",
           "empty": "Restano vuoti", "required": "obbligatorio", "yes": "sì", "no": "no",
           "font": "Alcune lettere potrebbero non vedersi in queste caselle (il carattere del modulo non le ha): {labels}",
           "never": "Non viene firmato né inviato: lo fai tu."},
    "pt": {"ask": "Preencho {form} e guardo-o como um ficheiro novo, {new} (o original não muda)? Verifique cada valor:",
           "empty": "Ficam vazios", "required": "obrigatório", "yes": "sim", "no": "não",
           "font": "Algumas letras podem não aparecer nestas caixas (a letra do formulário não as tem): {labels}",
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


# --- qpdf ---------------------------------------------------------------------------------

def _nice():
    try:
        os.nice(10)   # (beside the model on a laptop: never in its way)
    except OSError:
        pass


def qpdf(*argv):
    """(exit code, stdout, stderr). 0 is fine and 3 is fine with warnings (a repaired file)."""
    try:
        p = subprocess.run([QPDF, *argv], capture_output=True, text=True, timeout=TIMEOUT,
                           stdin=subprocess.DEVNULL, preexec_fn=_nice)
    except FileNotFoundError:
        raise FormError("PDF_FORM_NO_TOOL", "This OSYR image has no qpdf: forms cannot be filled here.",
                        detail="no qpdf")
    except subprocess.TimeoutExpired:
        raise FormError("PDF_FORM_TIMEOUT", "The PDF took too long to read; it may be very large or damaged.",
                        detail="qpdf timeout")
    return p.returncode, p.stdout, p.stderr


def qpdf_json(path, keys, objects=()):
    argv = ["--json=2", "--json-stream-data=none"] + [f"--json-key={k}" for k in keys]
    argv += [f"--json-object={o}" for o in objects]
    code, out, err = qpdf(*argv, "--", path)
    if code not in (0, 3):
        if "password" in err.lower():
            raise FormError("PDF_FORM_PASSWORD", "The PDF is locked with a password. Ask the user to open it "
                            "with its password and save an unlocked copy, then fill that copy.", detail="password")
        raise FormError("PDF_FORM_BROKEN", "The PDF is damaged or not a PDF: it cannot be read. If it came from the "
                        "Internet, download it again.", detail=f"qpdf exit {code}")
    try:
        return json.loads(out)
    except ValueError:
        raise FormError("PDF_FORM_BROKEN", "The PDF is damaged: it cannot be read.", detail="bad json")


def objects_of(path, refs):
    """{"12 0 R": value} for these objects (references as qpdf writes them)."""
    refs = sorted({r for r in refs if isinstance(r, str) and re.fullmatch(r"\d+ \d+ R", r)})
    if not refs:
        return {}
    out = {}
    for i in range(0, len(refs), 400):   # (a long form: a few calls, never a command line too long)
        part = refs[i:i + 400]
        d = qpdf_json(path, ["qpdf"], [r[:-2].replace(" ", ",") for r in part])
        for k, v in (d.get("qpdf") or [{}, {}])[1].items():
            if k.startswith("obj:"):
                out[k[4:]] = (v or {}).get("value")
    return out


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
    d = qpdf_json(path, ["acroform", "encrypt", "qpdf"], ["trailer"])
    enc = d.get("encrypt") or {}
    if enc.get("encrypted") and not (enc.get("capabilities") or {}).get("modifyforms", True):
        raise FormError("PDF_FORM_LOCKED", "Whoever made this PDF did not allow filling it in. Tell the user; "
                        "they may ask for a version that can be filled, or fill it by hand.", detail="locked")
    acro = d.get("acroform") or {}
    trailer = ((d.get("qpdf") or [{}, {}])[1].get("trailer") or {}).get("value") or {}
    root = trailer.get("/Root")
    cat = objects_of(path, [root]).get(root) or {}
    acro_ref = cat.get("/AcroForm") if isinstance(cat.get("/AcroForm"), str) else None
    acro_obj = objects_of(path, [acro_ref]).get(acro_ref) if acro_ref else cat.get("/AcroForm")
    acro_obj = acro_obj if isinstance(acro_obj, dict) else {}
    xfa = "/XFA" in acro_obj

    entries = acro.get("fields") or []
    refs = set()
    for e in entries:
        refs.update([e.get("object"), e.get("parent"), (e.get("annotation") or {}).get("object")])
    objs = objects_of(path, refs)
    # The parents' parents: /Opt, /MaxLen and /V may be inherited from there
    more = {o.get("/Parent") for o in objs.values() if isinstance(o, dict)
            and isinstance(o.get("/Parent"), str)} - set(objs)
    objs.update(objects_of(path, more))
    # A widget's normal appearances may be an object of its own
    aps = [(o.get("/AP") or {}).get("/N") for o in objs.values() if isinstance(o, dict)
           and isinstance(o.get("/AP"), dict)]
    objs.update(objects_of(path, {a for a in aps if isinstance(a, str)}))

    def get(ref):
        o = objs.get(ref)
        return o if isinstance(o, dict) else {}

    def inherited(ref, key):
        seen = 0
        while ref and seen < 10:
            o = get(ref)
            if key in o:
                return o[key]
            ref, seen = o.get("/Parent"), seen + 1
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
        flags = int(e.get("fieldflags") or 0)
        ft = e.get("fieldtype")
        widgets = [(g.get("annotation") or {}).get("object") for g in group]
        states = []
        for w in widgets:
            n = (get(w).get("/AP") or {}).get("/N")
            n = objs.get(n) if isinstance(n, str) else n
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
            "catalog": cat, "objects": objs, "has_form": bool(acro.get("hasacroform")),
            "encrypted": bool(enc.get("encrypted"))}


def public(f):
    """A field as the assistant sees it: no references, no flags."""
    out = {"n": f["n"], "label": f["label"], "type": f["type"]}
    if f["label"] != f["name"]:
        out["name"] = f["name"]
    if f["value"] is not None:
        out["value"] = f["value"]
    if f["options"]:
        out["options"] = [o["shown"] if o["shown"] == o["value"] else f'{o["shown"]} ({o["value"]})'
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
    best = None
    for d in NEWEST_DIRS:
        folder = os.path.join(files.HOME, d) if d else files.HOME
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for n in names:
            p = os.path.join(folder, n)
            if n.startswith(".") or not n.lower().endswith(".pdf") or not os.path.isfile(p):
                continue
            t = os.path.getmtime(p)
            if best is None or t > best[0]:
                best = (t, p)
    return os.path.realpath(best[1]) if best else None


def find_pdf(words):
    said = " ".join(words or []).strip()
    if not said:
        p = newest_pdf()
        if not p:
            raise FormError("PDF_FORM_NO_FILE", "No PDF in Downloads, Documents or the home folder. Ask the user "
                            "which file, or find it: osyr files find <words>.", detail="no file")
        return p, True
    p = files.resolve(said)
    if not os.path.exists(p) and "/" not in said:
        same = files.by_name(said) or files.by_name(said + ".pdf")
        same = [x for x in same if x.lower().endswith(".pdf")] or same
        if len(same) > 1:
            raise FormError("FILES_SEVERAL", "Several files have that name: ask the user which one, then give its path.",
                            {"files": [files.short(x) for x in same[:10]]}, detail="several")
        if same:
            p = same[0]
    p = os.path.realpath(p)
    err = files.check(p)
    if err:
        raise FormError(err.code, err.hint, err.data, detail="check")
    if os.path.isdir(p):
        raise FormError("FILES_IS_FOLDER", "Give a PDF file, not a folder.", {"path": files.short(p)}, detail="folder")
    if os.path.getsize(p) > MAX_BYTES:
        raise FormError("PDF_FORM_TOO_BIG", "The PDF is over 100 MB.", {"path": files.short(p)}, detail="too big")
    with open(p, "rb") as fh:
        head = fh.read(1024)
    if b"%PDF-" not in head:
        raise FormError("PDF_FORM_NOT_PDF", "It is not a PDF file.", {"path": files.short(p)}, detail="not pdf")
    return p, False


def no_fields(form, path):
    """The failure for a PDF that has nothing to fill, or None."""
    fillable = [f for f in form["fields"] if f["type"] not in ("signature", "button")]
    if fillable:
        return None
    if form["xfa"]:
        return FormError("PDF_FORM_XFA_ONLY", "This form is made with XFA (Adobe's own forms) and has no boxes OSYR "
                         "can fill. Tell the user plainly; they can fill it in Adobe Reader or on the office's "
                         "website, or print it and fill it by hand.", {"path": files.short(path)}, detail="xfa only")
    return FormError("PDF_FORM_NO_FIELDS", "This PDF has no boxes to fill (it is a flat or scanned form). Tell the "
                     "user plainly that it cannot be filled here: they can print it and fill it by hand, or ask the "
                     "office for a fillable version. Do not try to write on it another way.",
                     {"path": files.short(path), "signature_boxes": len(form["fields"])}, detail="flat")


# --- osyr pdf form fields ------------------------------------------------------------------

def guarded(fn):
    def run(args):
        try:
            return fn(args)
        except FormError as e:
            e.result.trace = e.detail   # (cli.main writes the line: the code, the seconds and this)
            return e.result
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
    shown = [public(f) for f in fields[start:start + FIELDS_SHOWN]]
    nxt = start + FIELDS_SHOWN + 1 if start + FIELDS_SHOWN < len(fields) else None
    hint = ("Propose values only from what the user said in this conversation, what you remember about them and "
            "their contacts; ask the user for every other value, all together in one short question. Never "
            "guess an ID number, a tax or bank number (IBAN), a date or an amount. A signature box is the user's. "
            "Then: pdf form fill <file> --lang <the user's language: en es ca fr de it pt> with the values as JSON "
            "in 'text', {\"<n>\": \"value\"} (checkbox: true or false; radio and lists: one of the options). The user "
            "reads every value before it is saved.")
    if newest:
        hint = f"This is the newest PDF ({files.short(path)}): check with the user that it is the right form. " + hint
    if nxt:
        hint += f" More fields: pdf form fields '{files.short(path)}' --from {nxt}"
    if form["xfa"]:
        hint += " The form also has an XFA part: the new file keeps only the PDF boxes (they show in every viewer)."
    detail = (f"fields={len(fields)} {counts(fields)} filled={sum(1 for f in fields if f['value'] is not None)} "
              f"xfa={int(form['xfa'])} encrypted={int(form['encrypted'])} newest={int(newest)}")
    data = {"file": files.short(path), "total": len(fields), "from": start + 1, "next": nxt, "fields": shown,
            "xfa": form["xfa"], "newest": newest}
    lines = [f"{files.short(path)}: {len(fields)} fields"]
    for f in shown:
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
            return None, "one of: " + ", ".join(o["value"] for o in f["options"])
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
                return None, "one of: " + ", ".join(o["shown"] for o in f["options"])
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
    kind, val = w
    t = WORDS[lang]
    if f["type"] == "check":
        return t["yes"] if val else t["no"]
    if f["type"] == "radio":
        return text_of(val) if val else "—"
    if f["type"] in ("choice", "list"):
        vals = val if isinstance(val, list) else [val]
        out = []
        for x in vals:
            o = next((o for o in f["options"] if o["value"] == x), None)
            out.append(o["shown"] if o else x)
        return ", ".join(out)
    return val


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


def token(path, st, writes, lang):
    raw = json.dumps([path, st.st_size, int(st.st_mtime), lang,
                      sorted((f["n"], json.dumps(w, ensure_ascii=False)) for f, w in writes)], ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def as_json_string(s):
    return "u:" + s


def updates(form, writes):
    """{ref: new value} of the objects to change: each field's /V, each button's /AS, and the form's
    dictionary (/NeedAppearances, no /XFA)."""
    objs = form["objects"]
    changed = {}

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
                n = objs.get(n) if isinstance(n, str) else n
                wo["/AS"] = val if val and isinstance(n, dict) and val in n else "/Off"
    return changed


def write_filled(path, form, writes, out):
    """Writes the filled copy at a temporary name beside `out`, checks it, and links it to `out`
    (never over a file). Returns the fields whose letters the form's font may not show."""
    acro = json.loads(json.dumps(form["acro"]))
    acro.pop("/XFA", None)
    acro["/NeedAppearances"] = True
    changed = updates(form, writes)
    if form["acro_ref"]:
        changed[form["acro_ref"]] = acro
    else:
        cat = json.loads(json.dumps(form["catalog"]))
        cat["/AcroForm"] = acro
        changed[form["catalog_ref"]] = cat
    folder = os.path.dirname(out)
    fd, tmp = tempfile.mkstemp(prefix=".osyr-form-", suffix=".pdf", dir=folder)
    os.close(fd)
    work = tempfile.mkdtemp(prefix="osyr-form-")
    try:
        upd = os.path.join(work, "update.json")
        with open(os.open(upd, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as fh:
            json.dump({"qpdf": [{"jsonversion": 2},
                                {f"obj:{r}": {"value": v} for r, v in changed.items()}]}, fh, ensure_ascii=False)
        code, _, err = qpdf(path, f"--update-from-json={upd}", "--generate-appearances", "--", tmp)
        if code not in (0, 3):
            raise FormError("PDF_FORM_WRITE_FAILED", "The filled copy could not be written. " + REPORT_HINT,
                            detail=f"qpdf exit {code}")
        missing = [f for f, (k, v) in writes if k == "text" and v is not None
                   and not all(fits_font(x) for x in (v if isinstance(v, list) else [v]))]
        if missing:
            # qpdf drew '?' for letters outside the font: the viewer redraws the boxes from the values
            tmp2 = tmp + ".2"
            again = qpdf_json(tmp, ["qpdf"], ["trailer"])
            root = ((again.get("qpdf") or [{}, {}])[1].get("trailer") or {}).get("value", {}).get("/Root")
            cat = objects_of(tmp, [root]).get(root) or {}
            a_ref = cat.get("/AcroForm") if isinstance(cat.get("/AcroForm"), str) else None
            if a_ref:
                a = objects_of(tmp, [a_ref]).get(a_ref) or {}
                a["/NeedAppearances"] = True
                body = {f"obj:{a_ref}": {"value": a}}
            else:
                cat["/AcroForm"] = dict(cat.get("/AcroForm") or {}, **{"/NeedAppearances": True})
                body = {f"obj:{root}": {"value": cat}}
            with open(upd, "w", encoding="utf-8") as fh:
                json.dump({"qpdf": [{"jsonversion": 2}, body]}, fh, ensure_ascii=False)
            code, _, _ = qpdf(tmp, f"--update-from-json={upd}", "--", tmp2)
            if code not in (0, 3):
                raise FormError("PDF_FORM_WRITE_FAILED", "The filled copy could not be written. " + REPORT_HINT,
                                detail=f"qpdf exit {code} second")
            os.replace(tmp2, tmp)
        # Read back: what the new file says is what the person read
        check = {f["name"]: f for f in read_form(tmp)["fields"]}
        wrong = 0
        for f, (kind, val) in writes:
            got = (check.get(f["name"]) or {}).get("value", "missing")
            want = text_of(val) if kind in ("check", "radio") and val else val
            if f["type"] == "check" and val:
                want = text_of(val)
            if got != want:
                wrong += 1
        if wrong:
            raise FormError("PDF_FORM_WRITE_FAILED", "The filled copy did not keep every value, so it was not "
                            "saved. " + REPORT_HINT, detail=f"mismatch={wrong}")
        try:
            os.link(tmp, out)   # (fails if the name was taken meanwhile: never over a file)
        except FileExistsError:
            raise FormError("PDF_FORM_NAME_TAKEN", "A file with the new name appeared meanwhile; run it again.",
                            detail="name taken")
        return missing   # (0600, as mkstemp made it: what a form holds is the person's)
    finally:
        for p in (tmp, tmp + ".2"):
            try:
                os.unlink(p)
            except OSError:
                pass
        for n in os.listdir(work):
            os.unlink(os.path.join(work, n))
        os.rmdir(work)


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
            unknown.append(str(k)[:60])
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
        raise FormError("PDF_FORM_BAD_VALUES", "Correct these values (ask the user if you do not know them) and "
                        "run pdf form fill again with all the values.", {"fields": bad[:30]}, detail=f"bad={len(bad)}")
    st = os.stat(path)
    out = new_path(path, lang)
    tok = token(path, st, writes, lang)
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
        lines = [t["ask"].format(form=os.path.basename(path), new=files.short(out))]
        lines += [f"  {f['label']}: {shown_value(f, w, lang)}" for f, w in filled]
        if empty:
            lines.append(f"{t['empty']} ({len(empty)}): " + ", ".join(
                f["label"] + (f" ({t['required']})" if f["required"] else "") for f in empty[:15])
                + (" …" if len(empty) > 15 else ""))
        if font:
            lines.append(t["font"].format(labels=", ".join(f["label"] for f in font)))
        lines.append(t["never"])
        question = "\n".join(lines)
        r = Result(False, "CONFIRM_REQUIRED",
                   {"file": files.short(path), "saved_as": files.short(out), "filled": len(filled),
                    "empty": len(empty), "required_empty": [f["label"] for f in empty_required]},
                   question, confirm=tok, text=question)
        r.trace = detail
        return r
    font = write_filled(path, form, writes, out)
    hint = (f"Saved as {files.short(out)}; the original is unchanged. Tell the user it is not signed or sent: "
            "they sign it and hand it in themselves.")
    if empty_required:
        hint += " Required boxes still empty: " + ", ".join(f["label"] for f in empty_required) + "."
    r = Result(True, "FILLED", {"file": files.short(path), "saved": files.short(out), "filled": len(filled),
                                   "empty": len(empty), "required_empty": [f["label"] for f in empty_required],
                                   "xfa_removed": form["xfa"]},
                  hint, text=f"{files.short(out)}: {len(filled)} fields filled.")
    r.trace = detail + f" font_after={len(font)}"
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
