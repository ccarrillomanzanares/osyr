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
check("private", pr("~/.ssh/id_ed25519").code in ("FILES_PRIVATE", "FILES_NOT_FOUND"))

# the USB printer: by part of its name; it has no duplex and the question says USB
r = pr("Informe.pdf", printer="epson")
check("usb-printer", r.code == "CONFIRM_REQUIRED" and "(usb)" in r.hint, r.as_dict())
check("no-duplex", pr("Informe.pdf", printer="epson", duplex=True).code == "PRINT_NO_DUPLEX")
check("no-colour", pr("Informe.pdf", color="color").code == "PRINT_NO_COLOUR")
check("printer-unknown", pr("Informe.pdf", printer="canon").code == "PRINT_PRINTER_NOT_FOUND")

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
r = scan.page(argparse.Namespace(**sc(name="Factura luz")))
check("scan-never-overwrites", r.ok and os.path.isfile(os.path.join(HOME, "Documents", "Factura luz (2).pdf")), r.as_dict())
r = scan.add(argparse.Namespace(file=["Factura luz.pdf"], **{k: v for k, v in sc().items()
                                                            if k in ("scanner", "dpi", "color")}))
check("scan-add", r.ok and r.data["total_pages"] == 2, r.as_dict())
r = scan.add(argparse.Namespace(file=["Informe.pdf"], scanner=None, dpi=200, color=None))
check("scan-add-only-ours", r.code == "SCAN_NOT_A_SCAN", r.as_dict())
r = scan.page(argparse.Namespace(**sc(format="png", color="grey")))
check("scan-png", r.ok and r.data["files"][0].endswith(".png") and state()["scans"][-1]["mode"] == "Gray", r.as_dict())
check("scan-bad-name", scan.page(argparse.Namespace(**sc(name="../x"))).code == "SCAN_BAD_NAME")
check("scan-bad-dpi", scan.page(argparse.Namespace(**sc(dpi=5000))).code == "SCAN_BAD_DPI")
check("scan-no-feeder", scan.page(argparse.Namespace(**sc(feeder=True))).code == "SCAN_NO_FEEDER")
machine({"scanners": [dict(state()["scanners"][0], feeder=True)], "feeder": 3})
r = scan.page(argparse.Namespace(**sc(feeder=True, name="Contrato")))
check("scan-feeder", r.ok and r.data["pages"] == 3 and r.data["total_pages"] == 3, r.as_dict())
check("scan-feeder-empty", scan.page(argparse.Namespace(**sc(feeder=True))).code == "SCAN_FEEDER_EMPTY")
machine({"scanners": []})
check("scan-none", scan.page(argparse.Namespace(**sc())).code == "SCAN_NO_SCANNER")

# scan read: the vision model is a stand-in here
from osyr import look  # noqa: E402
seen = []
look.describe = lambda q, png, provider=None, usage=None: seen.append(png[:8]) or "Factura de la luz: 42,10 EUR"
r = scan.read(argparse.Namespace(file=["Factura luz.pdf"], page=None))
if shutil.which("pdftoppm"):
    check("scan-read", r.ok and "42,10" in r.data["text"] and r.data["read_by"] == "vision model", r.as_dict())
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

shutil.rmtree(WORK, ignore_errors=True)
print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
sys.exit(1 if FAILED else 0)
