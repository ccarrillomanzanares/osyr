"""osyr scan — scanners, scanning paper into a new file, reading its text.

Driverless only, like printing (decided 8 Dec 2026): SANE with the sane-airscan backend, which
speaks eSCL (AirScan) and WSD, the protocols of almost every network multifunction printer and
scanner made since about 2015. A USB one is reached the same way through ipp-usb, which shows its
eSCL on this computer's loopback. There are no scanner drivers, and no SANE network daemon
(saned): this computer never offers its scanners to others.

- `scan page` scans one sheet (or, with --feeder, every sheet in the document feeder) into a NEW
  file in ~/Documents: a PDF by default, or PNG. It never writes over a file: a name that exists
  gets " (2)". So it needs no question (the agent's "modify" level: it only adds a file).
- `scan add <file>` scans one more sheet onto the end of a PDF that `scan page` made (and only such
  a PDF: it carries "OSYR scan" as its producer), so a letter of several pages on a flatbed is one
  PDF.
- `scan read <file>` reads the text of a scanned page with the vision model (`osyr ai look`'s own
  code). There is no OCR program in the image: tesseract with Spanish and English would add about
  50 MB (its libraries and the language data), and the vision model is already there. With a
  remote provider, osyr-chat asks before the page leaves the computer.

Traces (tools.log): command words and result codes (cli.py), and here counts only: pages, scanners,
characters read. Never a file's name, a scanner's name or what a page says.
"""
import os
import re
import shutil
import subprocess
import tempfile
import time

from . import files, trace
from .result import Result, fail

DOCS = os.path.join(files.HOME, "Documents")
PRODUCER = "OSYR scan"
DPI = 200            # enough for text and for reading it back; a photo can ask for 300
MAX_DPI = 600
MAX_FEEDER = 50
READ_PAGES = 5
NAME_OK = re.compile(r"[^/\\\0\n\r\t]{1,80}")
READ_QUESTION = ("This is a scanned page. Write out all of its text exactly as it is, keeping its lines "
                 "and paragraphs. Only the text, nothing else. If there is no text, say: no text.")


class ScanError(Exception):
    def __init__(self, result):
        super().__init__(result.code)
        self.result = result


def run(*argv, timeout=60):
    if not shutil.which(argv[0]):
        raise ScanError(fail("SCAN_UNAVAILABLE", "This OSYR has no scanning yet: update it (osyr update).",
                             text="Scanning is not installed on this OSYR."))
    try:
        p = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, LC_ALL="C", LANG="C"))
    except subprocess.TimeoutExpired:
        trace.record("scan " + argv[0], "timeout", "SCAN_TIMEOUT", timeout)
        raise ScanError(fail("SCAN_TIMEOUT", "The scanner did not answer: is it on? Try again.",
                             text="The scanner did not answer."))
    if p.returncode != 0:
        trace.record("scan " + argv[0], "fail", f"EXIT_{p.returncode}")
    return p.returncode, p.stdout, p.stderr


def plain(text, limit=80):
    out = "".join(c for c in str(text or "") if c.isprintable())
    return " ".join(out.split())[:limit]


def fold(text):
    import unicodedata
    text = unicodedata.normalize("NFKD", str(text or "")).lower()
    return "".join(c for c in text if not unicodedata.combining(c))


# --- scanners ---------------------------------------------------------------

def scanners():
    """[{device, model, where}], eSCL before WSD and one entry per machine; ScanError when none."""
    rc, out, _ = run("scanimage", "-L", "-f", "%d|%v|%m|%t%n", timeout=40)
    seen, found = set(), []
    lines = sorted(out.splitlines(), key=lambda l: (not l.startswith("airscan:e"), l))
    for line in lines if rc == 0 else []:
        parts = line.split("|")
        if len(parts) < 3 or not parts[0]:
            continue
        device = parts[0]
        model = plain(" ".join(p for p in parts[1:3] if p and p.lower() not in ("unknown",)) or device)
        key = fold(model)
        if key in seen:
            continue
        seen.add(key)
        usb = "(USB)" in line or re.search(r"localhost|127\.0\.0\.1|\[::1\]", line) is not None
        found.append({"device": device, "model": model, "where": "usb" if usb else "network"})
    if not found:
        raise ScanError(fail("SCAN_NO_SCANNER",
                             "No scanner found. Tell the user to turn it on and connect it to the same network, or by "
                             "USB cable. Only scanners that need no driver work (eSCL/AirScan or WSD: almost every "
                             "multifunction printer made since 2015).", {"scanners": []},
                             text="No scanner found. Turn it on and connect it to this network or by USB."))
    return found


def pick(found, wanted):
    if not wanted:
        if len(found) == 1:
            return found[0]
        raise ScanError(fail("SCAN_WHICH", "Ask the user which scanner, then add --scanner <name>.",
                             {"scanners": [public(s) for s in found]},
                             text="Which scanner? " + ", ".join(s["model"] for s in found)))
    w = fold(wanted)
    mine = [s for s in found if w in fold(s["model"]) or w == fold(s["device"])] or \
        [s for s in found if all(t in fold(s["model"]) for t in w.split())]
    if len(mine) == 1:
        return mine[0]
    if mine:
        raise ScanError(fail("SCAN_AMBIGUOUS", "Several scanners fit: ask the user which one.",
                             {"scanners": [public(s) for s in mine]}))
    raise ScanError(fail("SCAN_SCANNER_NOT_FOUND", "Run: osyr scan list",
                         {"scanner": plain(wanted), "scanners": [public(s) for s in found]}))


def public(s):
    return {"model": s["model"], "where": s["where"]}


def list_(args):
    try:
        found = scanners()
    except ScanError as e:
        return e.result
    trace.record("scan list", "ok", "OK", None, f"scanners={len(found)}")
    return Result(True, "OK", {"scanners": [public(s) for s in found]},
                  text="\n".join(f'  {s["model"]}  ({s["where"]})' for s in found))


# --- scanning ---------------------------------------------------------------

def new_path(name, ext):
    """A new file in ~/Documents: the name asked for, or 'Scan <date time>'; never one that exists."""
    if name:
        base = os.path.splitext(name.strip())[0].strip() if name.strip().lower().endswith(("." + ext,)) else name.strip()
        if not NAME_OK.fullmatch(base) or base.startswith(".") or base in ("..",):
            raise ScanError(fail("SCAN_BAD_NAME", "A plain name, without / and not starting with a dot.",
                                 {"name": plain(name, 40)}))
    else:
        base = time.strftime("Scan %Y-%m-%d %H.%M")
    os.makedirs(DOCS, exist_ok=True)
    path, n = os.path.join(DOCS, f"{base}.{ext}"), 2
    while os.path.lexists(path):
        path, n = os.path.join(DOCS, f"{base} ({n}).{ext}"), n + 1
    return path


def scan_to(device, folder, dpi, color, feeder):
    """Scans into folder as page files (PNG); returns their paths in order. ScanError on failure."""
    argv = ["scanimage", "-d", device, "--format=png", "--resolution", str(dpi),
            "--mode", "Gray" if color == "grey" else "Color"]
    if feeder:
        argv += ["--source", "ADF", f"--batch={folder}/p%03d.png", f"--batch-count={MAX_FEEDER}"]
    else:
        argv += ["-o", os.path.join(folder, "p001.png")]
    rc, _, err = run(*argv, timeout=300 if feeder else 120)
    pages = sorted(os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".png")
                   and os.path.getsize(os.path.join(folder, n)) > 0)
    if pages and (rc == 0 or feeder):   # a feeder that ran out after some pages ends with an error
        return pages
    low = err.lower()
    if "out of documents" in low or "no docs" in low or "feeder" in low and "empty" in low:
        code, hint = "SCAN_FEEDER_EMPTY", "The document feeder is empty: tell the user to put the pages in it."
    elif "busy" in low:
        code, hint = "SCAN_BUSY", "The scanner is busy: try again in a moment."
    elif "jam" in low:
        code, hint = "SCAN_JAM", "Paper jam in the scanner: tell the user to clear it."
    elif "cover" in low:
        code, hint = "SCAN_COVER_OPEN", "The scanner's cover is open: tell the user to close it."
    elif "invalid argument" in low and feeder:
        code, hint = "SCAN_NO_FEEDER", "This scanner has no document feeder: scan page by page (osyr scan add)."
    else:
        code, hint = "SCAN_FAILED", "Is the scanner on and free? Try again; if it fails again: /report."
    raise ScanError(fail(code, hint, {"error": plain(err, 200)}))


def pdf_pages(path):
    from .printing import pdf_page_count
    n = pdf_page_count(path)
    if n is None:
        try:  # (Pillow's own reader, which knows the PDFs it writes)
            from PIL import PdfParser
            n = len(PdfParser.PdfParser(path, mode="rb").pages)
        except Exception:
            n = None
    return n


def write_pdf(pngs, path, dpi, color, append=False):
    from PIL import Image
    images = [Image.open(p).convert("L" if color == "grey" else "RGB") for p in pngs]
    first, rest = images[0], images[1:]
    first.save(path, "PDF", save_all=True, append_images=rest, resolution=float(dpi), append=append,
               producer=PRODUCER, quality=85)


def ours(path):
    """A PDF this command made: its producer says so (Pillow writes it in the file's information)."""
    try:
        with open(path, "rb") as f:
            data = f.read(64 << 20)
    except OSError:
        return False
    # (Pillow writes the information as UTF-16 text after a byte-order mark)
    return data.startswith(b"%PDF") and (b"(" + PRODUCER.encode() + b")" in data
                                         or b"(\xfe\xff" + PRODUCER.encode("utf-16-be") + b")" in data)


def scanned(args, append_to=None):
    if not 50 <= args.dpi <= MAX_DPI:
        return fail("SCAN_BAD_DPI", f"Resolution: 50 to {MAX_DPI} dpi (200 for documents, 300 for photos).",
                    {"dpi": args.dpi})
    try:
        scanner = pick(scanners(), args.scanner)
        fmt = "pdf" if append_to else args.format
        path = append_to or new_path(args.name, fmt)
        work = tempfile.mkdtemp(prefix="osyr-scan-", dir=os.environ.get("XDG_RUNTIME_DIR") or None)
        try:
            pages = scan_to(scanner["device"], work, args.dpi, args.color, getattr(args, "feeder", False))
            out = []
            if fmt == "pdf":
                write_pdf(pages, path, args.dpi, args.color, append=bool(append_to))
                out = [path]
            else:
                for i, p in enumerate(pages):
                    dest = path if i == 0 else new_path(os.path.splitext(os.path.basename(path))[0] + f" - {i + 1}", "png")
                    shutil.copyfile(p, dest)
                    out.append(dest)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    except ScanError as e:
        return e.result
    except (OSError, ValueError, ImportError) as e:
        trace.record("scan write", "fail", "SCAN_WRITE_FAILED", None, type(e).__name__)
        return fail("SCAN_WRITE_FAILED", "Is there room in the home folder? (osyr sys status)",
                    {"error": type(e).__name__})
    total = pdf_pages(path) if fmt == "pdf" else len(out)
    trace.record("scan add" if append_to else "scan page", "ok", "SCANNED", None,
                 f"pages={len(pages)} total={total or 0} format={fmt} where={scanner['where']}")
    shown = [files.short(p) for p in out]
    if append_to:
        text = f"Page added to {shown[0]}: {total} pages now." if total else f"Page added to {shown[0]}."
    else:
        text = f"Scanned {len(pages)} page{'s' if len(pages) != 1 else ''} into {', '.join(shown)}."
    hint = (f"To read its text: osyr scan read '{shown[0]}'. "
            + (f"Another page in the same PDF: osyr scan add '{shown[0]}'" if fmt == "pdf" else ""))
    # (12 Dec 2026, pilot 5: scan-feeder, scan-named. The models never knew the feeder or --name existed: they
    # scanned the glass once and renamed the file with `shell mv`)
    hint = hint.strip()
    hint += "" if hint.endswith(".") else "."
    if not append_to and not getattr(args, "feeder", False):
        hint += " Sheets in the document feeder: osyr scan page --feeder (all of them, one PDF)."
    if not append_to and not getattr(args, "name", None):
        hint += " To choose the name when scanning: osyr scan page --name NAME."
    if getattr(args, "feeder", False):
        hint += f" All {len(pages)} sheet{'s' if len(pages) != 1 else ''} of the feeder are in that one file."
    return Result(True, "SCANNED", {"files": shown, "pages": len(pages), "total_pages": total, "format": fmt,
                                    "scanner": public(scanner)}, hint.strip(), text=text)


def page(args):
    return scanned(args)


def resolve(words, pdf_only=False):
    """(real path, None) or (None, failure): a path or a file's name, links resolved, so that what is
    checked, asked about and used is what a link points at."""
    what = " ".join(words) if isinstance(words, list) else words
    path = files.resolve(what)
    if not os.path.exists(path) and "/" not in what:
        same = [p for p in files.by_name(what) if not pdf_only or p.lower().endswith(".pdf")]
        if len(same) == 1:
            path = same[0]
        elif same:
            return None, fail("SCAN_SEVERAL_FILES", "Several files fit: give its path.",
                              {"files": [files.short(x) for x in same[:10]]})
    path = os.path.realpath(path)
    err = files.check(path)
    return (None, err) if err else (path, None)


def readable(path):
    """scan read reads only scans: what is in ~/Documents, or a PDF this command made."""
    docs = os.path.realpath(DOCS)
    return path.startswith(docs + os.sep) or ours(path)


def add(args):
    path, err = resolve(args.file, pdf_only=True)
    if err:
        if err.code == "FILES_NOT_FOUND":   # (12 Dec 2026: 14 runs wrote `scan add "Gas bill.pdf"` meaning a new file)
            return fail("FILES_NOT_FOUND", "scan add puts one more sheet onto a PDF that already exists. A new file "
                        "with that name: osyr scan page --name NAME", err.data)
        return err
    if not ours(path):
        return fail("SCAN_NOT_A_SCAN", "Pages can only be added to a PDF that osyr scan made. Scan into a new "
                    "file: osyr scan page [--name NAME] [--feeder]", {"file": files.short(path)})
    return scanned(args, append_to=path)


# --- reading the text -------------------------------------------------------

def page_images(path, first, count):
    """[png bytes] of the pages to read: a picture as it is, a PDF's pages drawn by pdftoppm."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".png", ".jpg", ".jpeg"):
        if ext == ".png":
            with open(path, "rb") as f:
                return [f.read()]
        from PIL import Image
        import io
        buf = io.BytesIO()
        Image.open(path).convert("RGB").save(buf, "PNG")
        return [buf.getvalue()]
    if ext != ".pdf":
        raise ScanError(fail("SCAN_READ_UNSUPPORTED", "Only a scanned PDF, PNG or JPEG.", {"file": files.short(path)}))
    if not shutil.which("pdftoppm"):
        raise ScanError(fail("SCAN_UNAVAILABLE", "This OSYR cannot draw PDF pages (no pdftoppm)."))
    work = tempfile.mkdtemp(prefix="osyr-read-", dir=os.environ.get("XDG_RUNTIME_DIR") or None)
    try:
        p = subprocess.run(["pdftoppm", "-r", "150", "-png", "-f", str(first), "-l", str(first + count - 1),
                            path, os.path.join(work, "p")], capture_output=True, timeout=120,
                           stdin=subprocess.DEVNULL)
        if p.returncode != 0:
            raise ScanError(fail("SCAN_READ_FAILED", "The PDF could not be drawn.", {"file": files.short(path)}))
        out = []
        for n in sorted(os.listdir(work)):
            with open(os.path.join(work, n), "rb") as f:
                out.append(f.read())
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


ALLOW_ENV = "OSYR_SCAN_READ_TO"   # set by osyr-chat to the remote provider after the person's yes


def reader():
    """(provider, None) or (None, failure): who reads the page. From the chat, the conversation's own
    provider (memory.REMOTE_ENV: empty for the local model), and a remote one only when the chat says
    the person allowed it for this page (ALLOW_ENV); run by hand in a terminal, the active provider."""
    from . import ai as aiconf
    from .memory import REMOTE_ENV
    remote = os.environ.get(REMOTE_ENV)
    if remote is None:
        return aiconf.provider(), None
    if not remote:
        return aiconf.provider("local"), None
    if os.environ.get(ALLOW_ENV) != remote:
        return None, fail("SCAN_READ_NOT_ALLOWED", "The user did not allow sending the page to the provider.",
                          {"provider": remote})
    return aiconf.provider(remote), None


def read(args):
    from . import look
    path, err = resolve(args.file)
    if err:
        return err
    if not readable(path):
        return fail("SCAN_READ_NOT_A_SCAN", "Only scans are read this way (files in Documents). For other "
                    "files: osyr files read", {"file": files.short(path)})
    provider, err = reader()
    if err:
        return err
    total = pdf_pages(path) if path.lower().endswith(".pdf") else 1
    first = max(1, args.page or 1)
    count = 1 if args.page else min(READ_PAGES, total or 1)
    if total and first > total:
        return fail("SCAN_BAD_PAGE", f"It has {total} pages.", {"pages": total})
    try:
        images = page_images(path, first, count)
    except ScanError as e:
        return e.result
    texts = []
    for i, png in enumerate(images):
        try:
            texts.append(look.describe(READ_QUESTION, png, provider).strip())
        except Exception as e:  # the model or its server: the pages read so far are still given
            trace.record("scan read", "fail", "SCAN_READ_FAILED", None, f"page={i + 1} {type(e).__name__}")
            if not texts:
                return fail("SCAN_READ_FAILED", "The vision model could not read it: osyr ai status",
                            {"error": type(e).__name__})
            break
    trace.record("scan read", "ok", "OK", None, f"pages={len(texts)} chars={sum(len(t) for t in texts)}")
    more = (first + len(texts) - 1) < (total or 0)
    joined = "\n\n".join(f"[page {first + i}]\n{t}" if len(texts) > 1 else t for i, t in enumerate(texts))
    return Result(True, "OK", {"file": files.short(path), "from_page": first, "pages_read": len(texts),
                               "total_pages": total, "text": joined, "read_by": "vision model"},
                  f"More: osyr scan read '{files.short(path)}' --page {first + len(texts)}" if more else None,
                  text=joined)


def register(sub):
    p = sub.add_parser("scan", help="scanners: scan paper into a new PDF or PNG in Documents, read its text")
    s = p.add_subparsers(dest="action", required=True)
    s.add_parser("list", help="scanners found (network and USB)").set_defaults(func=list_)

    def options(c, new):
        c.add_argument("--scanner", help="name or part of it (needed only with more than one)")
        c.add_argument("--dpi", type=int, default=DPI, help="resolution (200 documents, 300 photos)")
        colour = c.add_mutually_exclusive_group()
        colour.add_argument("--grey", "--gray", "--bw", dest="color", action="store_const", const="grey")
        colour.add_argument("--colour", "--color", dest="color", action="store_const", const="color")
        if new:
            c.add_argument("--format", choices=("pdf", "png"), default="pdf")
            c.add_argument("--name", help="the new file's name in Documents (default: Scan <date> <time>)")
            c.add_argument("--feeder", action="store_true", help="every sheet in the document feeder, into one PDF")

    pg = s.add_parser("page", help="scan the sheet on the scanner into a new file in Documents; --name NAME names it, "
                      "--feeder scans every sheet loaded in the document feeder")
    options(pg, True)
    pg.set_defaults(func=page)
    ad = s.add_parser("add", help="scan one more sheet onto the end of a PDF that osyr scan made (a new file, "
                      "with a name or from the feeder: osyr scan page [--name NAME] [--feeder])")
    ad.add_argument("file", nargs="+")
    options(ad, False)
    ad.set_defaults(func=add)
    rd = s.add_parser("read", help="the text of a scanned page, read by the vision model")
    rd.add_argument("file", nargs="+")
    rd.add_argument("--page", type=int, help="only this page (default: the first 5)")
    rd.set_defaults(func=read)
