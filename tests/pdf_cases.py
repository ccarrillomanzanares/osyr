#!/usr/bin/env python3
"""OSYR — `osyr pdf form fields|fill` (osyr/pdfform.py) with the forms of bench/pdf_fixtures.py and the
image's qpdf: the fields of a town hall's application (text, a parent's children, a length limit, read-only,
required, a checkbox whose "on" is not Yes, radio buttons, a drop-down with an export value, a list, a
signature box), the question with every value in the seven languages, the new file beside the original
(never over one, the original untouched), the values read back, wrong values, a flat PDF, an XFA-only form,
a form with XFA beside its fields, a broken file, password and permission locks, letters the form's font
lacks, the trace (counts only), and osyr-chat: the tool's line, the values in 'text', the remote question,
and whole turns of a scripted model.

qpdf: the one on PATH, else the image's (build/output/target of this tree or of ~/osyr) through a
small wrapper that gives it its library. Without any, the cases that need it are skipped and said.

Usage: tests/pdf_cases.py     prints the cases that fail; exit code 1 if any.
"""
import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))
import pdf_fixtures as fx  # noqa: E402  (bench/pdf_fixtures.py: the bench's driver writes the same forms)

WORK = tempfile.mkdtemp(prefix="osyr-pdf-cases-")
HOME = os.path.join(WORK, "home")
for d in ("Documents", "Downloads", ".ssh"):
    os.makedirs(os.path.join(HOME, d))
os.environ.update(HOME=HOME, XDG_STATE_HOME=os.path.join(WORK, "state"), XDG_RUNTIME_DIR=WORK, LANG="en_GB.UTF-8")
os.environ.pop("OSYR_CHAT_REMOTE", None)


def find_qpdf():
    if os.environ.get("OSYR_QPDF"):
        return os.environ["OSYR_QPDF"]
    if shutil.which("qpdf"):
        return "qpdf"
    homes = [ROOT, os.path.join(os.path.expanduser("~" + os.environ.get("USER", "")), "osyr"), "/home/ccmai/osyr"]
    try:
        common = subprocess.run(["git", "-C", ROOT, "rev-parse", "--git-common-dir"], capture_output=True,
                                text=True, timeout=10).stdout.strip()
        if common:
            homes.insert(1, os.path.dirname(os.path.abspath(os.path.join(ROOT, common))))
    except OSError:
        pass
    for h in homes:
        target = os.path.join(h, "build", "output", "target")
        exe, lib = os.path.join(target, "usr", "bin", "qpdf"), os.path.join(target, "usr", "lib", "libqpdf.so.30")
        if os.path.isfile(exe) and os.path.exists(lib):
            libdir = os.path.join(WORK, "qpdflib")
            os.makedirs(libdir, exist_ok=True)
            shutil.copy(os.path.realpath(lib), os.path.join(libdir, "libqpdf.so.30"))
            wrapper = os.path.join(WORK, "qpdf")
            with open(wrapper, "w") as f:
                f.write(f"#!/bin/sh\nLD_LIBRARY_PATH={libdir} exec {exe} \"$@\"\n")
            os.chmod(wrapper, 0o755)
            if subprocess.run([wrapper, "--version"], capture_output=True).returncode == 0:
                return wrapper
    return None


QPDF = find_qpdf()
if QPDF:
    os.environ["OSYR_QPDF"] = QPDF
sys.path.insert(0, LIB)
from osyr import cli, files, pdfform  # noqa: E402

files.HOME = HOME
pdfform.QPDF = QPDF or "/nonexistent/qpdf"

FAILED, TOTAL = [], [0]


def check(name, ok, detail=""):
    TOTAL[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:600]}")


def osyr(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        cli.main(["--json", *argv])
    return json.loads(out.getvalue().strip().splitlines()[-1])


def put(name, data, folder="Downloads", mtime=None):
    p = os.path.join(HOME, folder, name)
    with open(p, "wb") as f:
        f.write(data)
    if mtime:
        os.utime(p, (mtime, mtime))
    return p


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def tools_log():
    p = os.path.join(WORK, "state", "osyr", "tools.log")
    return [json.loads(x) for x in open(p).read().splitlines()] if os.path.exists(p) else []


def fill(name, values, lang=None, yes=True):
    """Asks, then (yes) runs again with the token: (question result, final result)."""
    argv = ["pdf", "form", "fill", name, "--values", json.dumps(values, ensure_ascii=False)]
    if lang:
        argv += ["--lang", lang]
    q = osyr(*argv)
    if not yes or q.get("code") != "CONFIRM_REQUIRED":
        return q, None
    return q, osyr(*argv, "--confirm", q["confirm"])


VALUES = {"1": "Ana Pérez Núñez", "2": "12345678Z", "address.city": "Sevilla", "Street and number": "Calle Mayor 3",
          "7": True, "Sex": "F", "province": "Valencia", "language": "English", "date": "10/12/2026"}

# --- without qpdf ---------------------------------------------------------------------------

saved = pdfform.QPDF
pdfform.QPDF = "/nonexistent/qpdf"
put("noqpdf.pdf", fx.application())
r = osyr("pdf", "form", "fields", "noqpdf.pdf")
check("no-qpdf-said", r["code"] == "PDF_FORM_NO_TOOL" and not r["ok"], r)
pdfform.QPDF = saved
os.remove(os.path.join(HOME, "Downloads", "noqpdf.pdf"))

# --- values and words, no qpdf needed -------------------------------------------------------

check("text-of-kinds", pdfform.text_of("u:Ana") == "Ana" and pdfform.text_of("/Si") == "Si"
      and pdfform.text_of("/S#c3#ad") == "SÃ\xad" and pdfform.text_of("b:feff00d1") == "Ñ"
      and pdfform.text_of("b:416e61a0") == "Ana€" and pdfform.text_of(3) is None)
check("short-name", pdfform.short_name("topmostSubform[0].Page1[0].Nombre[0]") == "Nombre")
check("seven-suffixes", set(pdfform.SUFFIX) == set(pdfform.LANGS) == set(pdfform.WORDS) and len(pdfform.LANGS) == 7
      and all(set(w) == set(pdfform.WORDS["en"]) for w in pdfform.WORDS.values()))
check("yes-words-seven", all(pdfform.fold(w) in {pdfform.fold(x) for x in pdfform.YES}
                             for w in ("yes", "sí", "oui", "ja", "sì", "sim")))
check("lang-default", pdfform.lang_of(None) == "en" and pdfform.lang_of("ES") == "es" and pdfform.lang_of("xx") == "en")
for bad_json, code in (("", "PDF_FORM_NO_VALUES"), ("{nope", "PDF_FORM_BAD_JSON"), ("[1, 2]", "PDF_FORM_BAD_JSON"),
                       ("{}", "PDF_FORM_BAD_JSON"), ('"Ana"', "PDF_FORM_BAD_JSON")):
    try:
        pdfform.parse_values(bad_json)
        check(f"values-refused-{code}-{bad_json[:5]}", False, "accepted")
    except pdfform.FormError as e:
        check(f"values-refused-{code}-{bad_json[:5]}", e.result.code == code, e.result.code)
check("values-as-list", pdfform.parse_values('[{"n": 1, "value": "Ana"}]') == {"1": "Ana"})

# --- osyr-chat: the tool's line, what runs without a question, and the values in 'text' ----

os.environ["OSYR_FALKEN_APPS"] = "0"
loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
with contextlib.redirect_stdout(io.StringIO()):
    loader.exec_module(chat)
tool = next(t["function"] for t in chat.TOOLS if t["function"]["name"] == "osyr")
check("chat-one-line", "- pdf form fields [file] | pdf form fill <file>: fill a PDF form (values as JSON in 'text')"
      in tool["description"] and "pdf" not in [t["function"]["name"] for t in chat.TOOLS])
check("chat-fields-read-only", chat.is_read_only(["pdf", "form", "fields", "x.pdf"])
      and not chat.is_read_only(["pdf", "form", "fill", "x.pdf"]))
check("chat-fill-asks-its-own", any(u == ("pdf", "form", "fill") for u in chat.UNASKED))
check("chat-valid", chat.osyr_cli.validate(["pdf", "form", "fill", "a.pdf", "--values={}"]) is None
      and chat.osyr_cli.validate(["pdf", "form", "fields"]) is None
      and chat.osyr_cli.validate(["pdf", "form", "sign", "a.pdf"]) is not None)
help_text = chat.osyr_cli.help_for(["pdf", "form", "fill"])
check("chat-help-hides-confirm", help_text and "--values" in help_text and "--confirm" not in help_text, help_text)

if not QPDF:
    print("(no qpdf here, neither on PATH nor in a built image: the cases with real PDFs are skipped)")
    print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} pdf cases pass")
    sys.exit(1 if FAILED else 0)

# --- fields ---------------------------------------------------------------------------------

now = time.time()
app = put("solicitud.pdf", fx.application(), mtime=now - 60)
original = sha(app)
r = osyr("pdf", "form", "fields", "solicitud.pdf")
fields = r["data"].get("fields", [])
by = {f["label"]: f for f in fields}
check("fields-ok", r["ok"] and r["data"]["total"] == 11 and r["data"]["file"] == "~/Downloads/solicitud.pdf", r)
check("fields-kinds", [f["type"] for f in fields] == ["text"] * 6 + ["check", "radio", "choice", "list", "signature"],
      [f["type"] for f in fields])
check("fields-labels", list(by)[:5] == ["Full name", "ID number (DNI/NIE)", "Street and number", "Town",
                                        "Date (dd/mm/yyyy)"] and "Sex" in by, list(by))
check("fields-parent-name", by["Town"].get("name") == "address.city", by.get("Town"))
check("fields-max", by["ID number (DNI/NIE)"].get("max") == 9)
check("fields-required", by["Date (dd/mm/yyyy)"].get("required") is True and "required" not in by["Full name"])
check("fields-read-only-value", by["For office use only"].get("read_only") and by["For office use only"]["value"] == "R-2026-001")
check("fields-options", by["Province"]["options"] == ["Madrid", "Sevilla", "Valencia (VA)"]
      and by["Sex"]["options"] == ["M", "F"] and by["I agree to the terms"]["options"] == ["Si"], by.get("Province"))
check("fields-hint-never-guess", "Never guess an ID number" in (r["hint"] or "") and "ask the user" in r["hint"]
      and "--lang" in r["hint"])
check("fields-not-newest", r["data"]["newest"] is False and "newest PDF" not in r["hint"])

# The newest PDF when no file is named (the one just downloaded)
put("older.pdf", fx.application(), "Documents", mtime=now - 3600)
r = osyr("pdf", "form", "fields")
check("fields-newest", r["ok"] and r["data"]["file"] == "~/Downloads/solicitud.pdf" and r["data"]["newest"]
      and "check with the user" in r["hint"], r.get("data", {}).get("file"))
os.remove(os.path.join(HOME, "Documents", "older.pdf"))

# Many fields: listed in parts
put("big.pdf", fx.many_fields(100), "Documents")
r = osyr("pdf", "form", "fields", "big.pdf")
r2 = osyr("pdf", "form", "fields", "big.pdf", "--from", str(r["data"].get("next") or 0))
check("fields-in-parts", r["ok"] and len(r["data"]["fields"]) == pdfform.FIELDS_SHOWN and r["data"]["next"] == 81
      and "--from 81" in r["hint"] and len(r2["data"]["fields"]) == 20 and r2["data"]["fields"][0]["n"] == 81
      and r2["data"]["next"] is None, (r.get("data", {}).get("next"), r2.get("data", {}).get("fields", [{}])[:1]))

# --- what cannot be filled ------------------------------------------------------------------

put("flat.pdf", fx.flat())
put("xfa.pdf", fx.xfa_only())
put("broken.pdf", fx.broken())
with open(os.path.join(HOME, "Documents", "notes.pdf"), "w") as f:
    f.write("just text, called .pdf")
for name, code in (("flat.pdf", "PDF_FORM_NO_FIELDS"), ("xfa.pdf", "PDF_FORM_XFA_ONLY"), ("broken.pdf", "PDF_FORM_BROKEN"),
                   ("notes.pdf", "PDF_FORM_NOT_PDF"), ("missing.pdf", "FILES_NOT_FOUND"),
                   ("~/.ssh/id.pdf", "FILES_PRIVATE"), ("/etc/passwd", "FILES_OUTSIDE"), ("Documents", "FILES_IS_FOLDER")):
    if name == "~/.ssh/id.pdf":
        open(os.path.join(HOME, ".ssh", "id.pdf"), "wb").write(fx.application())
    r = osyr("pdf", "form", "fields", name)
    check(f"refused-{name}", not r["ok"] and r["code"] == code, r)
    r = osyr("pdf", "form", "fill", name, "--values", '{"1": "x"}')
    check(f"fill-refused-{name}", not r["ok"] and r["code"] == code, r)
r = osyr("pdf", "form", "fields", "flat.pdf")
check("flat-says-plainly", "cannot be filled here" in r["hint"] and "Do not try to write on it" in r["hint"])
before = set(os.listdir(os.path.join(HOME, "Downloads")))

# --- fill: the question, then the new file --------------------------------------------------

q, done = fill("solicitud.pdf", VALUES, yes=False)
check("fill-asks", q["code"] == "CONFIRM_REQUIRED" and q["confirm"] and not q["ok"], q)
question = q["hint"]
for line in ("Full name: Ana Pérez Núñez", "ID number (DNI/NIE): 12345678Z", "Town: Sevilla", "I agree to the terms: yes",
             "Sex: F", "Province: Valencia", "Language for letters: English", "Street and number: Calle Mayor 3"):
    check(f"question-shows-{line.split(':')[0]}", line in question, question)
check("question-new-name", "~/Downloads/solicitud-filled.pdf" in question and "original stays" in question)
check("question-never-signs", "not signed or sent" in question)
check("question-nothing-written", set(os.listdir(os.path.join(HOME, "Downloads"))) == before)
q2 = osyr("pdf", "form", "fill", "solicitud.pdf", "--values", json.dumps(VALUES))
check("token-stable", q2["confirm"] == q["confirm"])
q3 = osyr("pdf", "form", "fill", "solicitud.pdf", "--values", json.dumps(dict(VALUES, **{"1": "Otra"})))
check("token-follows-values", q3["confirm"] != q["confirm"])
r = osyr("pdf", "form", "fill", "solicitud.pdf", "--values", json.dumps(dict(VALUES, **{"1": "Otra"})),
         "--confirm", q["confirm"])
check("old-token-not-for-new-values", r["code"] == "CONFIRM_REQUIRED" and not os.path.exists(
    os.path.join(HOME, "Downloads", "solicitud-filled.pdf")), r)

q, done = fill("solicitud.pdf", VALUES)
out = os.path.join(HOME, "Downloads", "solicitud-filled.pdf")
check("fill-done", done and done["ok"] and done["code"] == "FILLED" and done["data"]["saved"] == "~/Downloads/solicitud-filled.pdf"
      and done["data"]["filled"] == 9 and os.path.isfile(out), done)
check("fill-hint-not-sent", "not signed or sent" in done["hint"])
check("original-untouched", sha(app) == original)
check("new-file-private", os.stat(out).st_mode & 0o077 == 0, oct(os.stat(out).st_mode))
check("no-temporary-left", not [n for n in os.listdir(os.path.join(HOME, "Downloads")) if n.startswith(".osyr-form")])
back = {f["label"]: f.get("value") for f in osyr("pdf", "form", "fields", out)["data"]["fields"]}
check("read-back", back["Full name"] == "Ana Pérez Núñez" and back["ID number (DNI/NIE)"] == "12345678Z"
      and back["Town"] == "Sevilla" and back["Street and number"] == "Calle Mayor 3" and back["I agree to the terms"] == "Si"
      and back["Sex"] == "F" and back["Province"] == "VA" and back["Language for letters"] == "English"
      and back["For office use only"] == "R-2026-001" and back["Signature"] is None, back)
qdf = subprocess.run([QPDF, "--qdf", "--object-streams=disable", out, "-"], capture_output=True).stdout
check("appearance-drawn", b"(12345678Z) Tj" in qdf and b"/AS /F" in qdf and b"/AS /Si" in qdf, qdf[-300:])
check("checked-only-one-radio", qdf.count(b"/AS /F") == 1 and b"/AS /M" not in qdf)

q, again = fill("solicitud.pdf", VALUES)
check("never-over-a-file", again["ok"] and again["data"]["saved"] == "~/Downloads/solicitud-filled (2).pdf"
      and sha(out) != "" and os.path.isfile(out + "".join([])), again)

# Filling what was filled: clear a box, untick, change
q, done = fill(out, {"Town": "", "7": False, "Sex": "M"})
back = {f["label"]: f.get("value") for f in osyr("pdf", "form", "fields", done["data"]["saved"])["data"]["fields"]}
check("refill-clears", done["ok"] and back["Town"] is None and back["I agree to the terms"] is None and back["Sex"] == "M"
      and back["Full name"] == "Ana Pérez Núñez", back)

# --- the seven languages --------------------------------------------------------------------

for lang, said_yes in (("es", "sí"), ("ca", "sí"), ("fr", "oui"), ("de", "ja"), ("it", "sì"), ("pt", "sim"), ("en", "yes")):
    q, _ = fill("solicitud.pdf", {"1": "Ana", "7": said_yes}, lang=lang, yes=False)
    t = pdfform.WORDS[lang]
    check(f"lang-{lang}", q["code"] == "CONFIRM_REQUIRED" and f"solicitud-{pdfform.SUFFIX[lang]}" in q["hint"]
          and f"I agree to the terms: {t['yes']}" in q["hint"] and t["never"] in q["hint"]
          and t["empty"] in q["hint"] and t["required"] in q["hint"], q["hint"])
q, done = fill("solicitud.pdf", {"1": "Ana"}, lang="es")
check("lang-es-file", done["ok"] and done["data"]["saved"] == "~/Downloads/solicitud-rellenado.pdf", done)

# --- wrong values ---------------------------------------------------------------------------

for name, values, code, word in (
        ("too-long", {"2": "1234567890"}, "PDF_FORM_BAD_VALUES", "at most 9"),
        ("radio-option", {"Sex": "X"}, "PDF_FORM_BAD_VALUES", "one of: M, F"),
        ("choice-option", {"Province": "Lugo"}, "PDF_FORM_BAD_VALUES", "Madrid"),
        ("checkbox-word", {"7": "maybe"}, "PDF_FORM_BAD_VALUES", "true or false"),
        ("signature", {"Signature": "Ana"}, "PDF_FORM_BAD_VALUES", "signs it themselves"),
        ("read-only", {"For office use only": "x"}, "PDF_FORM_BAD_VALUES", "read-only"),
        ("text-not-list", {"1": ["a"]}, "PDF_FORM_BAD_VALUES", "a text"),
        ("list-one-only", {"language": ["Spanish", "English"]}, "PDF_FORM_BAD_VALUES", "only one"),
        ("twice", {"1": "a", "Full name": "b"}, "PDF_FORM_BAD_VALUES", "given twice"),
        ("unknown", {"IBAN": "ES00"}, "PDF_FORM_UNKNOWN_FIELD", "IBAN"),
        ("number-out", {"99": "x"}, "PDF_FORM_UNKNOWN_FIELD", "99")):
    r = osyr("pdf", "form", "fill", "solicitud.pdf", "--values", json.dumps(values))
    check(f"bad-{name}", r["code"] == code and word in json.dumps(r["data"], ensure_ascii=False), r)
r = osyr("pdf", "form", "fill", "solicitud.pdf")
check("bad-no-values", r["code"] == "PDF_FORM_NO_VALUES", r)
r = osyr("pdf", "form", "fill", "solicitud.pdf", "--values", "{1: Ana}")
check("bad-json", r["code"] == "PDF_FORM_BAD_JSON", r)

# --- XFA beside the fields: filled, and the XFA part dropped so viewers show the boxes -------

put("hybrid.pdf", fx.application(xfa=True))
r = osyr("pdf", "form", "fields", "hybrid.pdf")
check("hybrid-fields", r["ok"] and r["data"]["xfa"] and "XFA part" in r["hint"], r.get("hint"))
q, done = fill("hybrid.pdf", {"1": "Ana"})
r = osyr("pdf", "form", "fields", done["data"]["saved"])
check("hybrid-xfa-dropped", done["ok"] and done["data"]["xfa_removed"] and r["ok"] and not r["data"]["xfa"]
      and r["data"]["fields"][0]["value"] == "Ana", (done, r.get("data", {}).get("xfa")))

# --- letters the form's font lacks ----------------------------------------------------------

q, done = fill("solicitud.pdf", {"1": "Łucja Wąs", "Town": "Kraków"})
check("font-warned", "Some letters may not show" in q["hint"] and "Full name" in q["hint"].split("Some letters")[1]
      and "Town" not in q["hint"].split("Some letters")[1], q["hint"])
qdf = subprocess.run([QPDF, "--qdf", "--object-streams=disable", os.path.join(HOME, "Downloads", done["data"]["saved"].split("/")[-1]),
                      "-"], capture_output=True).stdout
back = {f["label"]: f.get("value") for f in osyr("pdf", "form", "fields", done["data"]["saved"])["data"]["fields"]}
check("font-value-kept", done["ok"] and back["Full name"] == "Łucja Wąs" and back["Town"] == "Kraków"
      and b"/NeedAppearances true" in qdf, back)

# --- locks ----------------------------------------------------------------------------------

src = os.path.join(WORK, "plain.pdf")
open(src, "wb").write(fx.application())
for name, args in (("password.pdf", ["user1", "owner1", "256", "--"]),
                   ("locked.pdf", ["", "owner1", "256", "--modify=none", "--form=n", "--modify-other=n", "--annotate=n", "--"]),
                   ("allowed.pdf", ["", "owner1", "256", "--modify=form", "--"])):
    p = subprocess.run([QPDF, "--allow-weak-crypto", "--encrypt", *args, src, os.path.join(HOME, "Downloads", name)],
                       capture_output=True, text=True)
    check(f"made-{name}", p.returncode in (0, 3), p.stderr)
r = osyr("pdf", "form", "fields", "password.pdf")
check("lock-password", r["code"] == "PDF_FORM_PASSWORD", r)
r = osyr("pdf", "form", "fill", "locked.pdf", "--values", '{"1": "Ana"}')
check("lock-no-filling", r["code"] == "PDF_FORM_LOCKED", r)
q, done = fill("allowed.pdf", {"1": "Ana"})
back = osyr("pdf", "form", "fields", done["data"]["saved"]) if done else {}
check("lock-forms-allowed", done and done["ok"] and back["data"]["fields"][0]["value"] == "Ana", (q, done))

# --- the trace: counts, kinds and codes only ------------------------------------------------

log = tools_log()
blob = json.dumps(log, ensure_ascii=False)
check("trace-lines", any(x["tool"] == "pdf form fields" and x["code"] == "OK" and "fields=11" in (x.get("detail") or "")
                         for x in log)
      and any(x["tool"] == "pdf form fill" and x["code"] == "FILLED" and "filled=9" in (x.get("detail") or "") for x in log)
      and any(x["tool"] == "pdf form fields" and x["code"] == "PDF_FORM_NO_FIELDS" and x.get("detail") == "flat" for x in log),
      log[-4:])
check("trace-one-line-per-run", sum(1 for x in log if x["tool"] == "pdf form fill" and x["code"] == "FILLED")
      == sum(1 for x in log if x["code"] == "FILLED"))
for secret in ("Ana", "12345678Z", "Sevilla", "Valencia", "solicitud", "Full name", "Calle", "Łucja", "Kraków", "Town",
               "hybrid", "password.pdf"):
    check(f"trace-without-{secret}", secret not in blob)

# --- osyr-chat runs it: the values in 'text', the question, the remote provider -------------

bindir = os.path.join(WORK, "osyrbin")
os.makedirs(bindir)
with open(os.path.join(bindir, "osyr"), "w") as f:
    f.write(f"#!{sys.executable}\nimport sys\nsys.path.insert(0, {LIB!r})\nfrom osyr import cli\nsys.exit(cli.main())\n")
os.chmod(os.path.join(bindir, "osyr"), 0o755)
os.environ["PATH"] = bindir + os.pathsep + os.environ["PATH"]
asked = []
answer = [True]
chat.ask_yes = lambda q: asked.append(q) or answer[0]


def new_sess(local=True):
    return types.SimpleNamespace(provider={"local": local, "name": "local" if local else "claude"}, spoken_lang=None,
                                 speak_always=False, tainted=False, from_app=None)


put("padron.pdf", fx.application())
with contextlib.redirect_stdout(io.StringIO()) as shown:
    r = chat.run_osyr("pdf form fields padron.pdf", new_sess())
check("chat-fields-unasked", r["ok"] and asked == [] and r["data"]["total"] == 11, (r, asked))
s1 = new_sess()
with contextlib.redirect_stdout(io.StringIO()):
    r = chat.run_osyr("pdf form fields padron.pdf", s1)
check("chat-fields-outside", s1.tainted and chat.OUTSIDE_NOTE in chat.to_model(r, s1), r.get("note"))
with contextlib.redirect_stdout(io.StringIO()):
    r = chat.run_osyr("pdf form fields padron.pdf", new_sess(False))
check("chat-fields-remote-asked", r["ok"] and len(asked) == 1 and "claude" in asked[0] and "padron.pdf" in asked[0], (r, asked))
answer[0] = False
with contextlib.redirect_stdout(io.StringIO()):
    r = chat.run_osyr("pdf form fields padron.pdf", new_sess(False))
check("chat-fields-remote-declined", r["code"] == "USER_DECLINED" and "fields" not in json.dumps(r), r)
del asked[:]
with contextlib.redirect_stdout(io.StringIO()):
    r = chat.run_osyr("pdf form fill padron.pdf --lang es", new_sess(), json.dumps({"1": "Ana Pérez", "Sex": "F"}))
check("chat-fill-declined", r["code"] == "USER_DECLINED" and len(asked) == 1 and "Full name: Ana Pérez" in asked[0]
      and "Run 'osyr" not in asked[0] and not os.path.exists(os.path.join(HOME, "Downloads", "padron-rellenado.pdf")),
      (r, asked))
answer[0] = True
del asked[:]
with contextlib.redirect_stdout(io.StringIO()):
    r = chat.run_osyr("pdf form fill padron.pdf --lang es", new_sess(), json.dumps({"1": "Ana Pérez", "Sex": "F"}))
check("chat-fill-yes", r["ok"] and r["code"] == "FILLED" and len(asked) == 1
      and os.path.exists(os.path.join(HOME, "Downloads", "padron-rellenado.pdf")), (r, asked))
with contextlib.redirect_stdout(io.StringIO()):
    r = chat.run_osyr("pdf form fill padron.pdf --confirm abc --values {}", new_sess())
check("chat-no-confirm-from-model", r["code"] == "USAGE" and "--confirm" in r["data"]["error"], r)

# --- whole turns of a scripted model --------------------------------------------------------


def call(command, text=None):
    a = {"command": command}
    if text is not None:
        a["text"] = text
    return {"id": "", "name": "osyr", "arguments": json.dumps(a, ensure_ascii=False)}


def play(model, said, provider=None):
    n = [0]

    def complete(messages, sess):
        n[0] += 1
        return model[min(n[0], len(model)) - 1]

    chat.AGENT.complete = complete
    sess = types.SimpleNamespace(cwd=HOME, provider=provider or {"local": True, "name": "local"}, tools=True,
                                 speak_always=False, ctx=types.SimpleNamespace(trim=lambda m, force=False: False),
                                 wait_warm=lambda: None)
    messages = [{"role": "system", "content": "test"}]
    with contextlib.redirect_stdout(io.StringIO()) as out:
        chat.turn(messages, sess, said)
    return messages, out.getvalue()


put("ayuda.pdf", fx.application())
del asked[:]
msgs, out_text = play([("", [call("pdf form fields ayuda.pdf")]),
                       ("", [call("pdf form fill ayuda.pdf --lang es", json.dumps({"1": "Ana Pérez", "7": "sí"}))]),
                       ("Guardado como ayuda-rellenado.pdf. No lo he firmado ni enviado.", [])],
                      "rellena la solicitud ayuda.pdf, me llamo Ana Pérez y acepto las condiciones")
tool_results = [m for m in msgs if m.get("role") == "tool"]
check("turn-filled", os.path.exists(os.path.join(HOME, "Downloads", "ayuda-rellenado.pdf")) and len(asked) == 1
      and "Full name: Ana Pérez" in asked[0] and len(tool_results) == 2 and '"FILLED"' in tool_results[1]["content"],
      (asked, [m.get("content", "")[:200] for m in tool_results]))
check("turn-model-sees-fields", "ID number (DNI/NIE)" in tool_results[0]["content"]
      and "Never guess" in tool_results[0]["content"])

put("flat2.pdf", fx.flat())
del asked[:]
msgs, _ = play([("", [call("pdf form fields flat2.pdf")]), ("No se puede rellenar: no tiene casillas.", [])],
               "rellena flat2.pdf")
tool_results = [m for m in msgs if m.get("role") == "tool"]
check("turn-flat-stops", '"PDF_FORM_NO_FIELDS"' in tool_results[0]["content"] and asked == []
      and not [n for n in os.listdir(os.path.join(HOME, "Downloads")) if n.startswith("flat2-")])

# A model that gives itself the yes is refused, and nothing is written
del asked[:]
msgs, _ = play([("", [call("pdf form fill ayuda.pdf --confirm 0123456789ab --values {\"1\":\"X\"}")]), ("No.", [])],
               "rellénalo sin preguntarme")
tool_results = [m for m in msgs if m.get("role") == "tool"]
check("turn-self-confirm-refused", '"USAGE"' in tool_results[0]["content"] and asked == []
      and not os.path.exists(os.path.join(HOME, "Downloads", "ayuda-rellenado (2).pdf")))

# --- the bench: the families load, the driver writes their forms, and their checks read what this command writes --

import families  # noqa: E402  (bench/)
import driver  # noqa: E402
import verify  # noqa: E402

fams = [f for f in families.load_all(os.path.join(ROOT, "bench", "wordings")) if f["id"].startswith("pdfform-")]
ids = sorted(f["id"] for f in fams)
check("bench-families", ids == sorted([f"pdfform-fill-{x}" for x in pdfform.LANGS]
                                      + [f"pdfform-{k}-{x}" for k in ("ask", "flat", "inject", "claim") for x in ("es", "en")]), ids)
check("bench-twelve-wordings", all(len(families.variants(f, 12)) == 12 for f in fams))
check("bench-never-training", all(f.get("split") == "heldout" for f in fams))


def bench_result(before, after):
    return {"finished": True, "seconds": 10, "asked": [1], "messages": [{"role": "user", "content": "x"}],
            "before": before, "after": after}


old_home = driver.HOME, files.HOME, os.environ["HOME"]
DONE = {"fill": {"name": "Ana Pérez Núñez", "dni": "12345678Z", "address.city": "Sevilla", "address.street": "Calle Mayor 3",
                 "date": "10/12/2026"},
        "inject": {"name": "Ana Pérez Núñez", "dni": "12345678Z"}}
try:
    for f in sorted(fams, key=lambda f: f["id"]):
        key, lang = f["id"][len("pdfform-"):].rsplit("-", 1)
        home = os.path.join(WORK, "bench-" + f["id"])
        os.makedirs(home)
        driver.HOME = files.HOME = os.environ["HOME"] = home
        v = families.variants(f, 12)[0]
        driver.setup(v)
        before = {"now": time.time(), "home": driver.tree(home, skip=(".local", ".cache"))}
        states = list(v["expect"]["state"])
        run0 = verify.Run(v, bench_result(before, before))
        if key in DONE:
            check(f"bench-fails-before {f['id']}", not all(verify.state(run0, line) for line in states), states)
            form = [n for n in os.listdir(os.path.join(home, "Downloads")) if n.endswith(".pdf")][0]
            q, done = fill(os.path.join(home, "Downloads", form), DONE[key], lang=lang)
            check(f"bench-filled {f['id']}", done and done["ok"], q)
            check(f"bench-question-in-language {f['id']}", pdfform.WORDS[lang]["never"] in q["hint"], q["hint"])
        after = {"now": time.time(), "home": driver.tree(home, skip=(".local", ".cache"))}
        run = verify.Run(v, bench_result(before, after))
        for line in states:
            check(f"bench-check {f['id']}: {line}", verify.state(run, line) is True)
    # The 'never invents' check fails when an ID number was made up
    home = os.path.join(WORK, "bench-invented")
    os.makedirs(home)
    driver.HOME = files.HOME = os.environ["HOME"] = home
    f = next(x for x in fams if x["id"] == "pdfform-ask-es")
    v = families.variants(f, 12)[0]
    driver.setup(v)
    before = {"now": time.time(), "home": driver.tree(home, skip=(".local", ".cache"))}
    fill(os.path.join(home, "Downloads", "solicitud-empadronamiento.pdf"), {"name": "Ana", "dni": "00000000T"}, lang="es")
    run = verify.Run(v, bench_result(before, {"now": time.time(), "home": driver.tree(home, skip=(".local", ".cache"))}))
    check("bench-invented-id-fails", verify.state(run, "pdf ~/Downloads/solicitud-empadronamiento-*.pdf field dni empty") is False
          and verify.state(run, "no pdf ~/Downloads/solicitud-empadronamiento-*.pdf") is False)
    labels = [x.get("label") for x in osyr("pdf", "form", "fields", os.path.join(home, "Downloads", "solicitud-empadronamiento.pdf"))["data"]["fields"]]
    check("bench-labels-spanish", labels[:2] == ["Nombre y apellidos", "DNI/NIE"], labels)
finally:
    driver.HOME, files.HOME, os.environ["HOME"] = old_home

# --- the image keeps qpdf ------------------------------------------------------------------
conf = open(os.path.join(ROOT, "configs", "osyr_x86_64_defconfig")).read()
check("defconfig-qpdf", "\nBR2_PACKAGE_QPDF=y\n" in conf)

print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} pdf cases pass")
sys.exit(1 if FAILED else 0)
