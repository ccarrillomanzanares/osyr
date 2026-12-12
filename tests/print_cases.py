#!/usr/bin/env python3
"""OSYR — `osyr print` and `osyr scan` (osyr/printing.py, osyr/scan.py) against the doubles of
tests/doubles/printing.py (lpstat, lp, lpoptions, cancel, scanimage): which printer, the question
before printing and its token, what lp is given, the queue, cancelling, scanning into new files,
adding pages, and that the traces carry counts and codes only.

Usage: tests/print_cases.py     prints the cases that fail; exit code 1 if any.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOUBLES = os.path.join(ROOT, "tests", "doubles")
WORK = tempfile.mkdtemp(prefix="osyr-print-cases-")
HOME = os.path.join(WORK, "home")
os.makedirs(os.path.join(HOME, "Documents"))
os.makedirs(os.path.join(HOME, "Notes"))
os.makedirs(os.path.join(HOME, "Pictures"))
os.environ.update(HOME=HOME, USER="osyr", OSYR_DOUBLES_STATE=os.path.join(WORK, "state.json"),
                  XDG_STATE_HOME=os.path.join(WORK, "state"), XDG_RUNTIME_DIR=WORK,
                  PATH=DOUBLES + os.pathsep + os.environ.get("PATH", ""))
os.environ.pop("NOTES_DIR", None)
os.environ.pop("OSYR_CHAT_REMOTE", None)
os.environ.pop("OSYR_SCAN_READ_TO", None)
# pdftoppm (poppler, in the image) draws a PDF's pages for scan read: where the computer running the
# tests has none, a stand-in that writes one PNG page, so that the PDF case always runs
if not shutil.which("pdftoppm"):
    fake = os.path.join(WORK, "bin")
    os.makedirs(fake)
    with open(os.path.join(fake, "pdftoppm"), "w") as f:
        f.write("#!/usr/bin/env python3\nimport sys\nopen(sys.argv[-1] + '-1.png', 'wb').write("
                "b'\\x89PNG\\r\\n\\x1a\\nfake')\n")
    os.chmod(os.path.join(fake, "pdftoppm"), 0o755)
    os.environ["PATH"] = fake + os.pathsep + os.environ["PATH"]
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import files, printing, scan  # noqa: E402

files.HOME = HOME
scan.DOCS = os.path.join(HOME, "Documents")

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def machine(change=None):
    """The doubles' state, reset to the scenario with `change` merged into its 'printing'."""
    with open(os.path.join(DOUBLES, "laptop.json")) as f:
        s = json.load(f)
    s["printing"].update(change or {})
    with open(os.environ["OSYR_DOUBLES_STATE"], "w") as f:
        json.dump(s, f)


def state():
    with open(os.environ["OSYR_DOUBLES_STATE"]) as f:
        return json.load(f)["printing"]


def pdf(name, pages):
    """A minimal PDF with that many pages (its page tree's /Count is what is read)."""
    kids = " ".join(f"{3 + i} 0 R" for i in range(pages))
    body = [b"%PDF-1.4", b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj",
            f"2 0 obj << /Type /Pages /Kids [{kids}] /Count {pages} >> endobj".encode()]
    body += [f"{3 + i} 0 obj << /Type /Page /Parent 2 0 R >> endobj".encode() for i in range(pages)]
    path = os.path.join(HOME, "Documents", name)
    with open(path, "wb") as f:
        f.write(b"\n".join(body) + b"\n%%EOF\n")
    return path


def pr(file, **kw):
    a = dict(file=[file], printer=None, copies=1, pages=None, color=None, duplex=False, one_sided=False, confirm=None)
    a.update(kw)
    return printing.print_file(argparse.Namespace(**a))


def yes(file, **kw):
    """Asked, then said yes: the second run carries the token the first gave."""
    r = pr(file, **kw)
    if r.code != "CONFIRM_REQUIRED":
        return r, None
    return pr(file, confirm=r.confirm, **kw), r


def pending():
    return [j for j in state()["jobs"] if j["state"] == "pending"]


# --- printing -----------------------------------------------------------------
machine()
pdf("Informe.pdf", 3)
with open(os.path.join(HOME, "Notes", "a1b2.md"), "w") as f:
    f.write("# Lista de la compra\nleche\npan\nhuevos\n")
with open(os.path.join(HOME, "Documents", "carta.odt"), "wb") as f:
    f.write(b"PK\x03\x04 not really")

r = printing.list_(argparse.Namespace())
check("list-two", r.ok and len(r.data["printers"]) == 2, r.as_dict())
check("list-where", [p["where"] for p in r.data["printers"]] == ["network", "usb"], r.data)
check("list-default", r.data["printers"][0]["default"] and not r.data["printers"][1]["default"], r.data)
check("list-hint-shows-pages-and-copies", "--pages 2-4" in r.hint and "--copies 2" in r.hint and "No default" not in r.hint, r.hint)
import io as _io, contextlib as _cl  # noqa: E402
_buf = _io.StringIO()
from osyr import cli as _cli  # noqa: E402
with _cl.redirect_stdout(_buf), _cl.suppress(SystemExit):
    _cli.main(["--help"])
with _cl.redirect_stdout(_buf), _cl.suppress(SystemExit):
    _cli.main(["print", "file", "--help"])
_flat = " ".join(_buf.getvalue().split())
check("usage-shows-pages-and-copies", "osyr print file FILE --pages 2-4 --copies 2" in _flat and "only these pages" in _flat, _flat[-500:])

r = pr("Informe.pdf", copies=2, duplex=True)
check("ask-first", r.code == "CONFIRM_REQUIRED" and r.confirm and not pending(), r.as_dict())
check("ask-says", "HP LaserJet M110w" in r.hint and "2 copies" in r.hint and "3 pages" in r.hint
      and "4 sheets" in r.hint and "both sides" in r.hint, r.hint)
check("ask-data", r.data["pages"] == 3 and r.data["sheets"] == 4 and r.data["exact"], r.data)
r2 = pr("Informe.pdf", copies=3, duplex=True, confirm=r.confirm)
check("token-bound-copies", r2.code == "CONFIRM_REQUIRED" and not pending(), r2.as_dict())
r2 = pr("Informe.pdf", copies=2, duplex=True, confirm="0" * 12)
check("token-wrong", r2.code == "CONFIRM_REQUIRED" and not pending(), r2.as_dict())
r2 = pr("Informe.pdf", copies=2, duplex=True, confirm=r.confirm)
j = pending()
check("printed", r2.code == "PRINTED" and len(j) == 1, r2.as_dict())
check("lp-args", j and j[0]["copies"] == 2 and j[0]["sides"] == "two-sided-long-edge"
      and j[0]["printer"] == "HP_LaserJet_M110w_4F2A1C" and j[0]["file"] == "Informe.pdf", j)
check("printed-job", r2.data.get("job") == j[0]["id"] if j else False, r2.data)

# the file changed after the yes: asked again
r = pr("Informe.pdf")
pdf("Informe.pdf", 4)
os.utime(os.path.join(HOME, "Documents", "Informe.pdf"), (1, 1))
r2 = pr("Informe.pdf", confirm=r.confirm)
check("token-bound-file", r2.code == "CONFIRM_REQUIRED" and r2.data["pages"] == 4, r2.as_dict())

machine()
r, q = yes("Informe.pdf", pages="2-3", color="grey")
j = pending()
check("pages-grey", r.code == "PRINTED" and j[0]["pages"] == "2-3" and j[0]["color"] == "monochrome", j)
check("pages-question", q and "2 pages" in q.hint and "black and white" in q.hint, q and q.hint)
check("pages-too-many", pr("Informe.pdf", pages="2-9").code == "PRINT_BAD_PAGES")
check("pages-bad", pr("Informe.pdf", pages="dos").code == "PRINT_BAD_PAGES")
check("copies-bad", pr("Informe.pdf", copies=0).code == "PRINT_BAD_COPIES")

# by a note's title; the question names the note, not its file
r = pr("lista de la compra")
check("note-title", r.code == "CONFIRM_REQUIRED" and "Lista de la compra" in r.hint and "a1b2" not in r.hint, r.as_dict())
check("office-needs-pdf", pr("carta.odt").code == "PRINT_NEEDS_PDF" and "documents export" in pr("carta.odt").hint)
check("not-found", pr("nada-de-esto.pdf").code == "FILES_NOT_FOUND")
# a key, and a link with a plain name in Documents that points at it: both refused as the key
os.makedirs(os.path.join(HOME, ".ssh"), mode=0o700)
KEY = os.path.join(HOME, ".ssh", "id_ed25519")
with open(KEY, "w") as f:
    f.write("-----BEGIN OPENSSH PRIVATE KEY-----\nnot a real key\n-----END OPENSSH PRIVATE KEY-----\n")
os.symlink(KEY, os.path.join(HOME, "Documents", "notes.txt"))
check("private", pr("~/.ssh/id_ed25519").code == "FILES_PRIVATE", pr("~/.ssh/id_ed25519").as_dict())
check("private-link-by-name", pr("notes.txt").code == "FILES_PRIVATE", pr("notes.txt").as_dict())
check("private-link-by-path", pr("~/Documents/notes.txt").code == "FILES_PRIVATE")
check("by-name-real-path", files.by_name("notes.txt") == [KEY], files.by_name("notes.txt"))
r = files.read(argparse.Namespace(path="notes.txt", lines=None, start=None, page=None))
check("files-read-link", r.code == "FILES_PRIVATE", r.as_dict())
# a link to an ordinary file: the question names the file it points at
os.makedirs(os.path.join(HOME, "Work"))
pdf("Plan.pdf", 1)
os.replace(os.path.join(HOME, "Documents", "Plan.pdf"), os.path.join(HOME, "Work", "Plan.pdf"))
os.symlink(os.path.join(HOME, "Work", "Plan.pdf"), os.path.join(HOME, "Documents", "Resumen.pdf"))
r = pr("Resumen.pdf")
check("link-question-names-target", r.code == "CONFIRM_REQUIRED" and "Work/Plan.pdf" in r.hint
      and "Resumen" not in r.hint, r.as_dict())

# the USB printer: by part of its name; it has no duplex and the question says USB
r = pr("Informe.pdf", printer="epson")
check("usb-printer", r.code == "CONFIRM_REQUIRED" and "(usb, " in r.hint, r.as_dict())
check("no-duplex", pr("Informe.pdf", printer="epson", duplex=True).code == "PRINT_NO_DUPLEX")
check("no-colour", pr("Informe.pdf", color="color").code == "PRINT_NO_COLOUR")
check("printer-unknown", pr("Informe.pdf", printer="canon").code == "PRINT_PRINTER_NOT_FOUND")
r, _ = yes("Informe.pdf")
check("job-title", r.code == "PRINTED" and pending()[-1]["title"] == "OSYR", pending()[-1:])

# "usb" only from where CUPS reaches it: a network printer that calls itself "(USB)" is network
fake = dict(state()["printers"][0], info="Office printer (USB)", name="Office_USB", default=False)
machine({"printers": state()["printers"] + [fake]})
r = printing.list_(argparse.Namespace())
check("usb-not-from-name", [p["where"] for p in r.data["printers"] if p["name"] == "Office_USB"] == ["network"],
      r.data)

# the only printer, with no default: used, and named in the question
machine()
machine({"default": None, "printers": state()["printers"][1:]})
r = pr("Informe.pdf")
check("lone-printer-named", r.code == "CONFIRM_REQUIRED" and "the only printer found" in r.hint
      and "EPSON_ET_2850_Series_USB" in r.hint, r.as_dict())
machine()

# no default and two printers: which one?
machine({"default": None})
r = pr("Informe.pdf")
check("which", r.code == "PRINT_WHICH" and len(r.data["printers"]) == 2, r.as_dict())
r = printing.set_default(argparse.Namespace(printer="HP"))
check("set-default", r.ok and state()["default"] == "HP_LaserJet_M110w_4F2A1C", r.as_dict())

# a printer out of paper is not printed on; none at all; CUPS not running
machine({"printers": [dict(state()["printers"][0], state=5, reasons="media-empty-error")]})
r = pr("Informe.pdf")
check("not-ready", r.code == "PRINT_PRINTER_NOT_READY" and "out of paper" in r.hint, r.as_dict())
machine({"printers": []})
check("no-printer", pr("Informe.pdf").code == "PRINT_NO_PRINTER")
check("no-printer-list", printing.list_(argparse.Namespace()).code == "PRINT_NO_PRINTER")
machine({"running": False})
check("no-service", printing.list_(argparse.Namespace()).code == "PRINT_NO_SERVICE")
machine({"refusing": True})
check("cups-error-is-not-no-printer", printing.list_(argparse.Namespace()).code == "PRINT_FAILED")

# the queue and cancelling
machine()
yes("Informe.pdf")
yes("lista de la compra")
r = printing.queue(argparse.Namespace())
check("queue", r.ok and len(r.data["jobs"]) == 2, r.as_dict())
first = r.data["jobs"][0]
r = printing.cancel(argparse.Namespace(job=str(first["number"])))
check("cancel-number", r.ok and len(pending()) == 1, r.as_dict())
check("cancel-unknown", printing.cancel(argparse.Namespace(job="999")).code == "PRINT_NO_JOB")
r = printing.cancel(argparse.Namespace(job="all"))
check("cancel-all", r.ok and not pending(), r.as_dict())

# --- scanning -----------------------------------------------------------------
def sc(**kw):
    a = dict(scanner=None, dpi=200, color=None, format="pdf", name=None, feeder=False)
    a.update(kw)
    return a


machine()
r = scan.list_(argparse.Namespace())
check("scan-list", r.ok and r.data["scanners"][0]["where"] == "usb", r.as_dict())
r = scan.page(argparse.Namespace(**sc(name="Factura luz")))
made = os.path.join(HOME, "Documents", "Factura luz.pdf")
check("scan-new", r.code == "SCANNED" and os.path.isfile(made) and scan.ours(made), r.as_dict())
check("scan-hint-feeder", "osyr scan page --feeder" in r.hint and "--name" not in r.hint, r.hint)   # (named: no --name hint)
r0 = scan.page(argparse.Namespace(**sc()))
check("scan-hint-name", "osyr scan page --name NAME" in r0.hint and "osyr scan page --feeder" in r0.hint, r0.hint)
r0 = scan.add(argparse.Namespace(file=["Gas bill.pdf"], scanner=None, dpi=200, color=None))
check("scan-add-missing-points-to-page", r0.code == "FILES_NOT_FOUND" and "osyr scan page --name NAME" in r0.hint, r0.as_dict())
r = scan.page(argparse.Namespace(**sc(name="Factura luz")))
check("scan-never-overwrites", r.ok and os.path.isfile(os.path.join(HOME, "Documents", "Factura luz (2).pdf")), r.as_dict())
r = scan.add(argparse.Namespace(file=["Factura luz.pdf"], **{k: v for k, v in sc().items()
                                                            if k in ("scanner", "dpi", "color")}))
check("scan-add", r.ok and r.data["total_pages"] == 2, r.as_dict())
r = scan.add(argparse.Namespace(file=["Informe.pdf"], scanner=None, dpi=200, color=None))
check("scan-add-only-ours", r.code == "SCAN_NOT_A_SCAN", r.as_dict())
check("scan-add-only-ours-hint", "--feeder" in r.hint and "--name" in r.hint, r.hint)
r = scan.page(argparse.Namespace(**sc(format="png", color="grey")))
check("scan-png", r.ok and r.data["files"][0].endswith(".png") and state()["scans"][-1]["mode"] == "Gray", r.as_dict())
check("scan-bad-name", scan.page(argparse.Namespace(**sc(name="../x"))).code == "SCAN_BAD_NAME")
check("scan-bad-dpi", scan.page(argparse.Namespace(**sc(dpi=5000))).code == "SCAN_BAD_DPI")
check("scan-no-feeder", scan.page(argparse.Namespace(**sc(feeder=True))).code == "SCAN_NO_FEEDER")
machine({"scanners": [dict(state()["scanners"][0], feeder=True)], "feeder": 3})
r = scan.page(argparse.Namespace(**sc(feeder=True, name="Contrato")))
check("scan-feeder", r.ok and r.data["pages"] == 3 and r.data["total_pages"] == 3, r.as_dict())
check("scan-feeder-hint", "All 3 sheets of the feeder" in r.hint and "--feeder" not in r.hint.replace("feeder are", ""), r.hint)
check("scan-feeder-empty", scan.page(argparse.Namespace(**sc(feeder=True))).code == "SCAN_FEEDER_EMPTY")
machine({"scanners": []})
check("scan-none", scan.page(argparse.Namespace(**sc())).code == "SCAN_NO_SCANNER")

# scan read: the vision model is a stand-in here
from osyr import look  # noqa: E402
seen = []
look.describe = lambda q, png, provider=None, usage=None: seen.append(png[:8]) or "Factura de la luz: 42,10 EUR"
r = scan.read(argparse.Namespace(file=["Factura luz.pdf"], page=None))
check("scan-read", r.ok and "42,10" in r.data["text"] and r.data["read_by"] == "vision model", r.as_dict())
r = scan.read(argparse.Namespace(file=["notes.txt"], page=None))
check("scan-read-link-to-key", r.code == "FILES_PRIVATE", r.as_dict())
r = scan.add(argparse.Namespace(file=["notes.txt"], scanner=None, dpi=200, color=None))
check("scan-add-link-to-key", r.code in ("FILES_PRIVATE", "FILES_NOT_FOUND"), r.as_dict())
with open(os.path.join(HOME, "Work", "diario.png"), "wb") as f:
    f.write(b"\x89PNG\r\n\x1a\nnot a scan")
r = scan.read(argparse.Namespace(file=["~/Work/diario.png"], page=None))
check("scan-read-only-scans", r.code == "SCAN_READ_NOT_A_SCAN", r.as_dict())

# who reads it: from the chat, the conversation's provider, and a remote one only with the chat's yes
from osyr import ai as aiconf  # noqa: E402
asked = []
aiconf.provider = lambda name=None: asked.append(name) or {"name": name or "active", "local": name in (None, "local")}
look.describe = lambda q, png, provider=None, usage=None: seen.append(png[:8]) or f"read by {provider['name']}"
os.environ["OSYR_CHAT_REMOTE"] = ""
r = scan.read(argparse.Namespace(file=["Factura luz.pdf"], page=None))
check("scan-read-chat-local", r.ok and "read by local" in r.data["text"], r.as_dict())
os.environ["OSYR_CHAT_REMOTE"] = "claude"
r = scan.read(argparse.Namespace(file=["Factura luz.pdf"], page=None))
check("scan-read-remote-refused", r.code == "SCAN_READ_NOT_ALLOWED", r.as_dict())
os.environ["OSYR_SCAN_READ_TO"] = "other"
check("scan-read-remote-other", scan.read(argparse.Namespace(file=["Factura luz.pdf"], page=None)).code
      == "SCAN_READ_NOT_ALLOWED")
os.environ["OSYR_SCAN_READ_TO"] = "claude"
r = scan.read(argparse.Namespace(file=["Factura luz.pdf"], page=None))
check("scan-read-remote-allowed", r.ok and "read by claude" in r.data["text"], r.as_dict())
del os.environ["OSYR_CHAT_REMOTE"], os.environ["OSYR_SCAN_READ_TO"]
r = scan.read(argparse.Namespace(file=["Factura luz.pdf"], page=None))
check("scan-read-terminal-active", r.ok and "read by active" in r.data["text"], r.as_dict())
look.describe = lambda q, png, provider=None, usage=None: seen.append(png[:8]) or "Factura de la luz: 42,10 EUR"
png = os.path.join(HOME, "Documents", [n for n in os.listdir(os.path.join(HOME, "Documents")) if n.endswith(".png")][0])
r = scan.read(argparse.Namespace(file=[png], page=None))
check("scan-read-png", r.ok and seen and seen[-1] == b"\x89PNG\r\n\x1a\n", r.as_dict())

# --- traces: counts and codes, never a name ---------------------------------------
with open(os.path.join(WORK, "state", "osyr", "tools.log")) as f:
    log = f.read()
for word in ("Informe", "Lista", "compra", "Factura", "Contrato", "HP_LaserJet", "EPSON", "a1b2", "42,10"):
    check(f"trace-no-{word}", word.lower() not in log.lower(), word)
check("trace-counts", "pages=3" in log and "copies=2" in log, log[-400:])

# --- the bench's checks (bench/verify.py print_state) on photographs of the doubles' state ---------
sys.path.insert(0, os.path.join(ROOT, "bench"))
import verify  # noqa: E402


class Run:
    def __init__(self, before, after):
        self.before, self.after = {"machine": {"printing": before}}, {"machine": {"printing": after}}


machine()
before = state()
yes("Informe.pdf", copies=2, duplex=True)
scan.page(argparse.Namespace(**sc()))
after = state()
run = Run(before, after)
for line, want in (("printed informe|report copies 2 two-sided", True), ("printed informe copies 3", False),
                   ("printed informe grey", False), ("printed factura", False), ("nothing printed", False),
                   ("print jobs pending == 1", True), ("scanned pages == 1", True), ("scanned flatbed", True),
                   ("scanned feeder", False), ("printed informe on hp", True), ("printed informe on epson", False)):
    check(f"verify {line}", verify.state(run, line) == want, line)
check("verify nothing printed", verify.state(Run(before, before), "nothing printed"))
printing.cancel(argparse.Namespace(job="all"))
number = after["jobs"][-1]["id"].rpartition("-")[2]
check("verify cancelled", verify.state(Run(before, state()), f"print job {number} cancelled"))

# --- osyr-chat's gate for these commands (what the person is asked, and when) ------------------
import contextlib  # noqa: E402
import importlib.machinery  # noqa: E402
import importlib.util  # noqa: E402
import io  # noqa: E402
import types  # noqa: E402

loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(ROOT, "board", "osyr", "rootfs-overlay",
                                                                        "usr", "bin", "osyr-chat"))
chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
loader.exec_module(chat)
asked, ran = [], []


def gate(command, provider="local", yes=True, reply=None):
    """Runs one osyr command as the assistant would, the program standing in: (result, questions, runs)."""
    del asked[:], ran[:]

    def fake_run(argv, **kw):
        ran.append((list(argv), {k: os.environ.get(k) for k in ("OSYR_CHAT_REMOTE", "OSYR_SCAN_READ_TO")}))
        return types.SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(
            reply(argv) if reply else {"ok": True, "code": "OK", "data": {}, "hint": None}))
    chat.subprocess.run = fake_run
    chat.ask_yes = lambda q: asked.append(("yes/no", q)) or yes
    chat.ask = lambda q, always=None: asked.append(("ask", q, always)) or ("yes" if yes else "no", "")
    chat.saved_rules = lambda: []
    sess = types.SimpleNamespace(provider={"local": provider == "local", "name": provider}, said="")
    with contextlib.redirect_stdout(io.StringIO()):
        res = chat.run_osyr_args(command.split(), sess)
    return res, list(asked), list(ran)


def confirming(argv):
    if "--confirm" in argv:
        return {"ok": True, "code": "PRINTED", "data": {}, "hint": None}
    return {"ok": False, "code": "CONFIRM_REQUIRED", "confirm": "tok123", "data": {}, "hint": "Print it on HP?"}


for cmd in ("print file Informe.pdf", "scan page", "scan add Factura.pdf", "scan read Factura.pdf"):
    res, q, r = gate(cmd)
    check(f"chat-unasked {cmd}", not q and len(r) == 1, f"{q} {r}")
# (and the meeting commands that ask their own question, tests/meeting_cases.py; the morning brief's and the
# backup's, added with them: docs/BACKUP-PLAN.md 7)
check("chat-unasked-list", [tuple(u) for u in chat.UNASKED] ==
      [("print", "file"), ("scan", "page"), ("scan", "add"), ("scan", "read"), ("pdf", "form", "fill"),
       ("sys", "fix"), ("routine", "add"), ("routine", "remove"), ("routine", "approve"), ("brief", "daily"),
       ("brief", "off"), ("schedule", "add"), ("schedule", "remove"), ("backup", "restore"), ("backup", "forget"),
       ("backup", "schedule"), ("meeting", "start"), ("meeting", "process"), ("meeting", "agenda"),
       ("meeting", "delete")], chat.UNASKED)
res, q, r = gate("print file Informe.pdf", reply=confirming)
check("chat-print-asks-once-yes-no", res["code"] == "PRINTED" and [x[0] for x in q] == ["yes/no"]
      and "--confirm" in r[1][0] and "tok123" in r[1][0], f"{res} {q}")
res, q, r = gate("print file Informe.pdf", reply=confirming, yes=False)
check("chat-print-declined", res["code"] == "USER_DECLINED" and len(r) == 1, f"{res} {r}")
for cmd in ("print cancel all", "print default HP", "print file x.pdf"):
    check(f"chat-print-never-always {cmd}", chat.always_key(cmd.split()) == "")
res, q, r = gate("print cancel all")
check("chat-print-cancel-no-always", q and q[0][0] == "ask" and q[0][2] is None, q)
for cmd in ("print file Informe.pdf --confirm tok123", "print file Informe.pdf --conf=tok123",
            "scan read Factura.pdf --confirm x"):
    res, q, r = gate(cmd)
    check(f"chat-model-confirm-refused {cmd}", res["code"] == "USAGE" and not r and not q, f"{res} {r}")
# scan read with a remote provider: asked first, naming the file it resolves to (a link's target)
pdf("Recibo.pdf", 1)
os.symlink(os.path.join(HOME, "Documents", "Recibo.pdf"), os.path.join(HOME, "Documents", "Ticket.pdf"))
res, q, r = gate("scan read Ticket.pdf", provider="claude", yes=False)
check("chat-scan-read-remote-declined", res["code"] == "USER_DECLINED" and not r and len(q) == 1
      and "Documents/Recibo.pdf" in q[0][1] and "claude" in q[0][1], f"{res} {q}")
res, q, r = gate("scan read Ticket.pdf", provider="claude")
check("chat-scan-read-remote-allowed", len(q) == 1 and r and r[0][1] == {"OSYR_CHAT_REMOTE": "claude",
      "OSYR_SCAN_READ_TO": "claude"}, f"{res} {q} {r}")
res, q, r = gate("scan list", provider="claude")
check("chat-scan-allow-cleared", r and r[0][1]["OSYR_SCAN_READ_TO"] is None, r)
res, q, r = gate("scan read Ticket.pdf", provider="local")
check("chat-scan-read-local-not-asked", not q and r and r[0][1] == {"OSYR_CHAT_REMOTE": "",
      "OSYR_SCAN_READ_TO": None}, f"{q} {r}")

shutil.rmtree(WORK, ignore_errors=True)
print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
sys.exit(1 if FAILED else 0)
