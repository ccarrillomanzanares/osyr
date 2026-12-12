"""osyr print — printers, printing a file, the queue.

Driverless only (decided 8 Dec 2026): IPP Everywhere and AirPrint printers, on the network
(found by Avahi) or by USB (ipp-usb makes them look like printers on this computer's own
loopback). There are no printer drivers in OSYR. CUPS makes a queue for a printer the first
time it is used and forgets it when idle, so nothing has to be set up and nothing is kept in
/etc: `lpstat -e` lists every printer it can reach, `lp -d` prints on one. The user's choice of
a default printer is kept by CUPS in ~/.cups/lpoptions (`lpoptions -d`).

Printing spends paper and ink, so `print file` never prints without the person's yes: without
the right --confirm it answers CONFIRM_REQUIRED with what it will do (the printer, the file, the
pages, the copies, the sheets of paper), and the token is bound to all of it and to the file as
it is now (its size and time): a yes for one thing does not print another.

What can be printed as it is: PDF, pictures (JPEG, PNG, GIF, TIFF, BMP, PNM) and plain text
(Markdown notes too). Office files are made into a PDF first by their application.

Traces (tools.log): only the command's words and result code (cli.py), and here counts and
codes: the kind of file, pages, copies, how many printers; never a file's name, a printer's
name or what a document says.
"""
import argparse
import hashlib
import math
import os
import re
import shlex
import shutil
import subprocess
import unicodedata

from . import files, trace
from .result import Result, fail

TIMEOUT = 40           # lpstat -e looks for printers on the network for a few seconds
MAX_BYTES = 200 << 20
MAX_COPIES = 99
LINES_PER_PAGE = 60    # plain text as cups-filters' texttopdf lays it out on A4 or Letter, about
CHARS_PER_LINE = 80

PDF = {".pdf"}
IMAGES = {".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff", ".bmp", ".pnm", ".ppm", ".pgm", ".pbm"}
TEXT = files.TEXT_EXT
# Made into a PDF by their own application first: what each one is called
NEEDS_PDF = {".odt": "documents", ".docx": "documents", ".doc": "documents", ".rtf": "documents",
             ".ods": "sheets", ".xlsx": "sheets", ".xls": "sheets",
             ".odp": "slides", ".pptx": "slides", ".ppt": "slides",
             ".drawio": "diagrams"}
CONVERT_HINT = {"documents": "documents export <name> pdf", "sheets": "sheets pdf <name>",
                "slides": "slides export <name>", "diagrams": "diagrams export <name> pdf"}

# What a printer says is wrong (printer-state-reasons), in plain words
REASONS = {"media-empty": "out of paper", "media-needed": "out of paper", "media-jam": "paper jam",
           "toner-empty": "out of toner", "marker-supply-empty": "out of ink or toner",
           "door-open": "a cover is open", "cover-open": "a cover is open", "offline": "offline",
           "offline-report": "offline", "shutdown": "turned off", "paused": "paused",
           "toner-low": "toner low", "marker-supply-low": "ink or toner low", "media-low": "paper low"}
BLOCKING = {"media-empty", "media-needed", "media-jam", "toner-empty", "marker-supply-empty",
            "door-open", "cover-open", "offline", "offline-report", "shutdown"}


class PrintError(Exception):
    def __init__(self, result):
        super().__init__(result.code)
        self.result = result


def run(*argv, timeout=TIMEOUT):
    """(exit status, stdout, stderr) of a CUPS program; PrintError when it is missing or hangs."""
    if not shutil.which(argv[0]):
        raise PrintError(fail("PRINT_UNAVAILABLE", "This OSYR has no printing yet: update it (osyr update).",
                              text="Printing is not installed on this OSYR."))
    try:
        p = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, env=dict(os.environ, LC_ALL="C", LANG="C"))
    except subprocess.TimeoutExpired:
        trace.record("print " + argv[0], "timeout", "PRINT_TIMEOUT", timeout)
        raise PrintError(fail("PRINT_TIMEOUT", "The printing service did not answer. Try again in a minute.",
                              text="The printing service did not answer."))
    if p.returncode != 0:
        trace.record("print " + argv[0], "fail", f"EXIT_{p.returncode}")
        if re.search(r"scheduler is not running|connection refused|no such file", p.stderr, re.I):
            raise PrintError(fail("PRINT_NO_SERVICE", "The printing service (CUPS) is not running. To report "
                                  "it, the user types /report in the chat.", text="The printing service is not running."))
    return p.returncode, p.stdout, p.stderr


def fold(text):
    text = unicodedata.normalize("NFKD", str(text or "")).lower()
    return "".join(c for c in text if not unicodedata.combining(c))


def plain(text, limit=80):
    """A printer's name or words as they may be shown: they come from the printer itself."""
    out = "".join(c for c in str(text or "") if c.isprintable())
    return " ".join(out.split())[:limit]


# --- printers ---------------------------------------------------------------

def default_name():
    rc, out, _ = run("lpstat", "-d")
    m = re.search(r"destination:\s*(\S+)", out)
    return m.group(1) if rc == 0 and m else None


def names():
    """The printers CUPS can print to. Only CUPS saying it has none counts as none: any other error is
    one (PRINT_FAILED), so a broken service is not taken for a missing printer."""
    rc, out, err = run("lpstat", "-e")
    if rc != 0 and not re.search(r"no destinations", err, re.I):
        raise PrintError(fail("PRINT_FAILED", "The printing service gave an error. To report it, the user types "
                              "/report in the chat.", {"exit": rc}, text="The printing service gave an error."))
    return [line.strip() for line in out.splitlines() if line.strip()]


def attributes(name):
    """The printer's attributes as `lpoptions -p` gives them ({} when it does not answer)."""
    rc, out, _ = run("lpoptions", "-p", name)
    if rc != 0:
        return {}
    try:
        words = shlex.split(out)
    except ValueError:
        words = out.split()
    return dict(w.split("=", 1) for w in words if "=" in w)


def options(name):
    """{'color': bool or None, 'duplex': bool or None} from the printer's own choices (lpoptions -l)."""
    rc, out, _ = run("lpoptions", "-p", name, "-l")
    color = duplex = None
    if rc != 0:
        return {"color": None, "duplex": None}
    for line in out.splitlines():
        key, _, choices = line.partition(":")
        key = key.split("/", 1)[0].strip()
        choices = choices.replace("*", "").split()
        if key in ("ColorModel", "print-color-mode", "ColorMode"):
            color = any(c.lower() in ("rgb", "cmyk", "color", "colour", "auto") for c in choices)
        if key in ("Duplex", "sides"):
            duplex = any("duplex" in c.lower() or c.startswith("two-sided") for c in choices)
    return {"color": color, "duplex": duplex}


def where(name, attrs):
    """usb only when CUPS reaches the printer on this computer itself (ipp-usb serves it on the loopback):
    the device-uri's host. Never from its name or info, which the printer chooses."""
    uri = attrs.get("device-uri", "")
    m = re.match(r"[a-z]+://(\[[^\]]*\]|[^/:?]*)", uri, re.I)
    host = (m.group(1) if m else "").strip("[]").lower()
    return "usb" if host in ("localhost", "127.0.0.1", "::1") else "network"


def describe(name, attrs, default):
    reasons = [r for r in attrs.get("printer-state-reasons", "none").split(",") if r and r != "none"]
    problems = []
    for r in reasons:
        base = re.sub(r"-(error|warning|report)$", "", r)
        word = REASONS.get(r) or REASONS.get(base)
        if word and word not in problems:
            problems.append(word)
    state = {"3": "idle", "4": "printing", "5": "stopped"}.get(attrs.get("printer-state", ""), "unknown")
    blocked = state == "stopped" or any(re.sub(r"-(error|report)$", "", r) in BLOCKING for r in reasons)
    return {"name": name, "model": plain(attrs.get("printer-make-and-model") or attrs.get("printer-info") or name),
            "where": where(name, attrs), "default": name == default, "state": state,
            "problems": problems, "ready": not blocked}


def printers():
    """[printer] as describe() gives them; PrintError when there is none."""
    found = names()
    if not found:
        raise PrintError(fail("PRINT_NO_PRINTER",
                              "No printer found. Tell the user to turn it on and connect it to the same network, "
                              "or by USB cable. Only printers that need no driver work (IPP Everywhere, AirPrint: "
                              "almost all printers made since 2015).", {"printers": []},
                              text="No printer found. Turn it on and connect it to this network or by USB."))
    default = default_name()
    return [describe(n, attributes(n), default) for n in found[:20]]


def pick(all_printers, wanted):
    """(printer, None) or (None, failure). Without a name: the default, or the only one."""
    if not wanted:
        mine = [p for p in all_printers if p["default"]]
        if mine:
            return mine[0], None
        if len(all_printers) == 1:
            return dict(all_printers[0], lone=True), None
        return None, fail("PRINT_WHICH", "Ask the user which printer, then add --printer <name>.",
                          {"printers": [short(p) for p in all_printers]},
                          text="Which printer? " + ", ".join(p["model"] for p in all_printers))
    w = fold(wanted)
    for fits in (lambda p: fold(p["name"]) == w,
                 lambda p: w in fold(p["name"]) or w in fold(p["model"]),
                 lambda p: all(t in fold(p["name"] + " " + p["model"]) for t in w.split())):
        found = [p for p in all_printers if fits(p)]
        if len(found) == 1:
            return found[0], None
        if found:
            return None, fail("PRINT_AMBIGUOUS", "Several printers fit: ask the user which one.",
                              {"printers": [short(p) for p in found]})
    return None, fail("PRINT_PRINTER_NOT_FOUND", "Run: osyr print list", {"printer": plain(wanted),
                      "printers": [short(p) for p in all_printers]})


def short(p):
    return {k: p[k] for k in ("name", "model", "where", "default", "ready", "problems")}


# (12 Dec 2026: --two-sided and --grey were in no text the model gets; "two copies, double-sided" went to lp)
PRINT_OPTIONS_HINT = ("To print: osyr print file FILE [--pages 2-4] [--copies 2] [--two-sided] [--grey] (one job, "
                      "never print twice).")


def list_(args):
    try:
        found = printers()
    except PrintError as e:
        return e.result
    lines = [f'{"*" if p["default"] else " "} {p["model"]}  ({p["where"]}, {p["name"]})'
             + (f'  {", ".join(p["problems"])}' if p["problems"] else "") for p in found]
    trace.record("print list", "ok", "OK", None, f"printers={len(found)} usb={sum(p['where'] == 'usb' for p in found)}")
    return Result(True, "OK", {"printers": [short(p) for p in found]},
                  ("" if any(p["default"] for p in found) or len(found) == 1 else
                   "No default printer: name one with --printer, or set it with osyr print default <name>. ")
                  # (12 Dec 2026, pilot 5: print-range, scan-and-print. The models did not know these options:
                  # they ran lp or qpdf in the shell, or printed twice for two copies)
                  + PRINT_OPTIONS_HINT,
                  text="\n".join(lines))


def set_default(args):
    try:
        p, err = pick(printers(), args.printer)
        if err:
            return err
        rc, _, _ = run("lpoptions", "-d", p["name"])
    except PrintError as e:
        return e.result
    if rc != 0:
        return fail("PRINT_FAILED", None, {"printer": p["name"]}, text="Could not set the default printer.")
    return Result(True, "OK", {"printer": short(dict(p, default=True))}, text=f'Default printer: {p["model"]}.')


# --- the document -------------------------------------------------------------

def find_document(what):
    """(absolute path, None) or (None, failure): a path, a file's name anywhere in the home folder,
    or a note's title (the Notes application keeps each note as ~/Notes/<id>.md, '# Title' first)."""
    p = files.resolve(what)
    if not os.path.exists(p) and "/" not in what:
        same = files.by_name(what)
        if not same:
            same = notes_titled(what)
        same = list(dict.fromkeys(os.path.realpath(x) for x in same))
        if len(same) == 1:
            p = same[0]
        elif same:
            return None, fail("PRINT_SEVERAL_FILES", "Several files fit: ask the user which one, then give its path.",
                              {"files": [files.short(x) for x in same[:10]]})
    p = os.path.realpath(p)   # (what is checked, asked about and printed is what a link points at)
    err = files.check(p)
    if err:
        return None, err
    if os.path.isdir(p):
        return None, fail("PRINT_IS_FOLDER", "Print a file, not a folder: osyr files list " + files.short(p))
    return p, None


def notes_titled(words):
    folder = os.environ.get("NOTES_DIR") or os.path.join(files.HOME, "Notes")
    want, out = fold(words).strip(), []
    try:
        entries = sorted(os.listdir(folder))
    except OSError:
        return []
    for n in entries:
        if not n.endswith(".md") or n.startswith("."):
            continue
        path = os.path.join(folder, n)
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                first = f.readline()
        except OSError:
            continue
        title = first[2:].strip() if first.startswith("# ") else n[:-3]
        if want and (fold(title) == want or want in fold(title) or want == fold(n[:-3])):
            out.append(path)
    return out


def kind_of(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in PDF:
        return "pdf"
    if ext in IMAGES:
        return "image"
    if ext in NEEDS_PDF:
        return "office"
    if ext in TEXT:
        return "text"
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return "unknown"
    if head.startswith(b"%PDF"):
        return "pdf"
    if b"\0" not in head:
        try:
            head.decode("utf-8")
            return "text"
        except UnicodeDecodeError:
            pass
    return "unknown"


def count_pages(path, kind):
    """(pages, exact): a PDF's own count (pdfinfo), one for a picture, an estimate for text."""
    if kind == "image":
        return 1, True
    if kind == "pdf":
        n = pdf_page_count(path)
        return n, n is not None
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read(MAX_BYTES)
    lines = sum(max(1, math.ceil(len(line) / CHARS_PER_LINE)) for line in text.split("\n"))
    return max(1, math.ceil(lines / LINES_PER_PAGE)), False


def pdf_page_count(path):
    """A PDF's pages: poppler's pdfinfo (in the image), else the largest /Count of its page tree."""
    if shutil.which("pdfinfo"):
        try:
            p = subprocess.run(["pdfinfo", path], capture_output=True, text=True, timeout=30,
                               stdin=subprocess.DEVNULL)
            m = re.search(r"^Pages:\s+(\d+)", p.stdout, re.M)
            if m:
                return int(m.group(1))
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_BYTES)
        counts = [int(c) for c in re.findall(rb"/Type\s*/Pages\b[^>]*?/Count\s+(\d+)", data)
                  + re.findall(rb"/Count\s+(\d+)[^>]*?/Type\s*/Pages\b", data)]
        return max(counts) if counts else None
    except OSError:
        return None


def shown_name(path):
    """How the question names the file: a note by its title, anything else by its file name."""
    folder = os.environ.get("NOTES_DIR") or os.path.join(files.HOME, "Notes")
    if os.path.dirname(path) == os.path.realpath(folder) and path.endswith(".md"):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                first = f.readline()
            if first.startswith("# "):
                return "the note " + plain(first[2:], 60)
        except OSError:
            pass
    return '"' + plain(files.short(path), 120) + '"'


PAGES = re.compile(r"\d+(-\d+)?(,\d+(-\d+)?)*")


def chosen_pages(spec, total):
    """How many pages a list such as '1-3,5' takes; PrintError when it does not fit the document."""
    spec = spec.replace(" ", "")
    if not PAGES.fullmatch(spec):
        raise PrintError(fail("PRINT_BAD_PAGES", "Pages are given as 1-3,5.", {"pages": spec[:40]}))
    n = 0
    for part in spec.split(","):
        a, _, b = part.partition("-")
        a, b = int(a), int(b or a)
        if a < 1 or b < a or (total and b > total):
            raise PrintError(fail("PRINT_BAD_PAGES", f"The document has {total} pages." if total else
                                  "Pages are given as 1-3,5.", {"pages": spec, "total": total}))
        n += b - a + 1
    return n


def confirm_token(printer, path, st, settings):
    raw = "\0".join(["print", printer["name"], path, str(st.st_size), str(int(st.st_mtime)),
                     *[f"{k}={settings[k]}" for k in sorted(settings)]])
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def print_file(args):
    try:
        return _print_file(args)
    except PrintError as e:
        return e.result


def _print_file(args):
    path, err = find_document(" ".join(args.file))
    if err:
        return err
    st = os.stat(path)
    if st.st_size > MAX_BYTES:
        return fail("PRINT_TOO_BIG", "The file is over 200 MB.", {"file": files.short(path)})
    kind = kind_of(path)
    if kind == "office":
        app = NEEDS_PDF[os.path.splitext(path)[1].lower()]
        return fail("PRINT_NEEDS_PDF", f"Make a PDF of it first ({CONVERT_HINT[app]}), then print that PDF.",
                    {"file": files.short(path), "application": app})
    if kind == "unknown":
        return fail("PRINT_UNSUPPORTED", "Only PDF, pictures (JPEG, PNG...) and text files can be printed. "
                    "A picture in another format: convert it to PNG first (photos convert).", {"file": files.short(path)})
    if not 1 <= args.copies <= MAX_COPIES:
        return fail("PRINT_BAD_COPIES", f"Copies: 1 to {MAX_COPIES}.", {"copies": args.copies})
    total, exact = count_pages(path, kind)
    pages = chosen_pages(args.pages, total) if args.pages else total
    if args.pages and kind == "image" and pages != 1:
        return fail("PRINT_BAD_PAGES", "A picture is one page.", {"pages": args.pages})

    found = printers()
    printer, err = pick(found, args.printer)
    if err:
        return err
    if not printer["ready"]:
        why = ", ".join(printer["problems"]) or "stopped"
        return fail("PRINT_PRINTER_NOT_READY", f"Tell the user the printer is {why}; print again when it is ready.",
                    {"printer": short(printer)}, text=f'{printer["model"]}: {why}.')
    can = options(printer["name"])
    if args.duplex and can["duplex"] is False:
        return fail("PRINT_NO_DUPLEX", "This printer prints on one side only: ask the user whether to print one-sided.",
                    {"printer": short(printer)})
    if args.color == "color" and can["color"] is False:
        return fail("PRINT_NO_COLOUR", "This printer prints in black and white only: ask the user whether that will do.",
                    {"printer": short(printer)})

    settings = {"copies": args.copies, "pages": args.pages or "", "color": args.color or "",
                "sides": "two" if args.duplex else "one" if args.one_sided else ""}
    sheets = None
    if pages:
        sheets = (math.ceil(pages / 2) if args.duplex else pages) * args.copies
    token = confirm_token(printer, path, st, settings)
    if getattr(args, "confirm", None) != token:
        what = (plural(pages, "page") if pages else "all its pages") if exact or not pages else f"about {plural(pages, 'page')}"
        bits = [what]
        if args.copies > 1:
            bits.append(f"{args.copies} copies")
        if args.duplex:
            bits.append("both sides")
        elif args.one_sided:
            bits.append("one side")
        if args.color:
            bits.append("black and white" if args.color == "grey" else "in colour")
        paper = f" That is {'about ' if not exact else ''}{plural(sheets, 'sheet')} of paper." if sheets else ""
        lone = " the only printer found," if printer.get("lone") else ""
        question = (f'Print {shown_name(path)} on{lone} {printer["model"]} ({printer["where"]}, {printer["name"]})? '
                    f'{", ".join(bits)}.{paper}')
        trace.record("print file", "ask", "CONFIRM_REQUIRED", None,
                     f"kind={kind} pages={pages or 0} copies={args.copies} printers={len(found)}")
        return Result(False, "CONFIRM_REQUIRED",
                      {"file": files.short(path), "printer": short(printer), "pages": pages, "exact": exact,
                       "copies": args.copies, "sheets": sheets, "duplex": bool(args.duplex), "color": args.color},
                      question, confirm=token, text=question)

    # (-t: the job's name, which the printer may show and keep, is not the file's)
    argv = ["lp", "-d", printer["name"], "-n", str(args.copies), "-t", "OSYR"]
    if args.pages:
        argv += ["-P", args.pages.replace(" ", "")]
    if args.duplex:
        argv += ["-o", "sides=two-sided-long-edge"]
    elif args.one_sided:
        argv += ["-o", "sides=one-sided"]
    if args.color:
        argv += ["-o", "print-color-mode=" + ("monochrome" if args.color == "grey" else "color")]
    rc, out, err = run(*argv, "--", path, timeout=120)
    m = re.search(r"request id is (\S+)", out)
    if rc != 0 or not m:
        return fail("PRINT_FAILED", "Run: osyr print list (is the printer on and ready?)",
                    {"printer": printer["name"], "error": plain(err, 200)},
                    text=f'Could not print on {printer["model"]}.')
    job = m.group(1)
    trace.record("print file", "ok", "PRINTED", None, f"kind={kind} pages={pages or 0} copies={args.copies} "
                 f"sheets={sheets or 0} where={printer['where']}")
    return Result(True, "PRINTED", {"job": job, "printer": short(printer), "pages": pages, "copies": args.copies,
                                    "sheets": sheets},
                  f"It is printing. To stop it: osyr print cancel {job}",
                  text=f'Sent to {printer["model"]} (job {job}).')


# --- the queue --------------------------------------------------------------

def jobs():
    rc, out, _ = run("lpstat", "-o")
    out_jobs = []
    for line in out.splitlines() if rc == 0 else []:
        parts = line.split()
        if not parts or "-" not in parts[0]:
            continue
        printer, _, number = parts[0].rpartition("-")
        if not number.isdigit():
            continue
        out_jobs.append({"job": parts[0], "printer": printer, "number": int(number),
                         "user": parts[1] if len(parts) > 1 else "",
                         "size": int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None,
                         "when": " ".join(parts[3:])})
    return out_jobs


def queue(args):
    try:
        waiting = jobs()
    except PrintError as e:
        return e.result
    trace.record("print queue", "ok", "OK", None, f"jobs={len(waiting)}")
    if not waiting:
        return Result(True, "OK", {"jobs": []}, text="Nothing is waiting to print.")
    lines = [f'{j["job"]}  {j["when"]}' for j in waiting]
    return Result(True, "OK", {"jobs": waiting}, "To stop one: osyr print cancel <job>", text="\n".join(lines))


def cancel(args):
    try:
        waiting = jobs()
        if args.job == "all":
            if not waiting:
                return Result(True, "OK", {"cancelled": []}, text="Nothing was waiting to print.")
            rc, _, err = run("cancel", "-u", os.environ.get("USER") or "osyr")
            done = [j["job"] for j in waiting]
        else:
            want = args.job.strip()
            mine = [j for j in waiting if j["job"] == want or str(j["number"]) == want]
            if not mine:
                return fail("PRINT_NO_JOB", "Run: osyr print queue", {"job": plain(want, 40),
                            "jobs": [j["job"] for j in waiting]})
            rc, _, err = run("cancel", mine[0]["job"])
            done = [mine[0]["job"]]
    except PrintError as e:
        return e.result
    if rc != 0:
        return fail("PRINT_CANCEL_FAILED", "It may have finished already: osyr print queue",
                    {"error": plain(err, 200)})
    trace.record("print cancel", "ok", "OK", None, f"jobs={len(done)}")
    return Result(True, "OK", {"cancelled": done}, text="Cancelled: " + ", ".join(done))


class Words(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, " ".join(values) if isinstance(values, list) else values)


def register(sub):
    p = sub.add_parser("print", help="printers: list them, print a file (osyr print file FILE --pages 2-4 --copies 2), "
                       "the queue")
    s = p.add_subparsers(dest="action", required=True)
    s.add_parser("list", help="printers found (network and USB) and which is the default").set_defaults(func=list_)
    f = s.add_parser("file", help="print a file (asks first: it shows the printer, pages and paper)")
    f.add_argument("file", nargs="+", help="its path, its name, or a note's title")
    f.add_argument("--printer", nargs="+", action=Words, help="name or part of it (default: the default printer)")
    f.add_argument("--copies", type=int, default=1, help="how many copies, in one job (e.g. 2)")
    f.add_argument("--pages", help="only these pages, e.g. 2-4 or 1-3,5")
    colour = f.add_mutually_exclusive_group()
    colour.add_argument("--grey", "--gray", "--bw", "--mono", dest="color", action="store_const", const="grey",
                        help="black and white")
    colour.add_argument("--colour", "--color", dest="color", action="store_const", const="color")
    sides = f.add_mutually_exclusive_group()
    sides.add_argument("--duplex", "--two-sided", "--both-sides", dest="duplex", action="store_true",
                       help="on both sides of the paper")
    sides.add_argument("--one-sided", dest="one_sided", action="store_true")
    f.add_argument("--confirm", metavar="TOKEN")  # the chat's yes, never the model's
    f.set_defaults(func=print_file)
    s.add_parser("queue", help="what is waiting to print").set_defaults(func=queue)
    c = s.add_parser("cancel", help="stop a print job (its id from osyr print queue), or 'all'")
    c.add_argument("job")
    c.set_defaults(func=cancel)
    d = s.add_parser("default", help="the printer used when none is named")
    d.add_argument("printer", nargs="+", action=Words)
    d.set_defaults(func=set_default)
