"""osyr files — find, list and read the user's files (read only), undo the
assistant's last change to a file (osyr/edits.py makes the changes) and handle archives
(osyr/archive.py: list, test, extract, create).

Works in the home folder, on mounted disks and USB sticks, and in /tmp. It
never reads the hidden places (osyr/zones.py: keys and passwords, and what
OSYR keeps for itself), not even on request. It reads in parts so each fits in ~1,000 tokens; PDFs
with pdftotext, if the image includes it.

With a remote AI provider, osyr-chat asks before sending it the contents of
a file (as with the clipboard).
"""
import hashlib
import os
import re
import shutil
import subprocess
import time
import unicodedata

from . import edits, zones
from .result import Result, fail

HOME = os.path.expanduser("~")
REMOTE_ENV = "OSYR_CHAT_REMOTE"  # the remote provider that will read the answer (memory.py); empty: nobody outside
ALLOWED = [HOME, "/run/media", "/media", "/mnt", "/tmp", "/usr/share/osyr"]
CHUNK = 3000          # characters per read
FIND_MAX = 20
LIST_MAX = 60
SCAN_MAX = 20000      # at most this many files checked in a search
CONTENT_MAX_BYTES = 1_000_000
TEXT_EXT = {".txt", ".md", ".csv", ".json", ".conf", ".ini", ".log", ".py", ".sh", ".html", ".htm",
            ".xml", ".yaml", ".yml", ".toml", ".js", ".css", ".c", ".h", ".tex", ".srt", ".ics", ".vcf"}


def resolve(path):
    """Absolute real path (no links); relative ones start from the home folder."""
    q = os.path.expanduser(path or "~")
    return os.path.realpath(q if os.path.isabs(q) else os.path.join(HOME, q))


def check(p):
    """None if it can be read; otherwise, the error."""
    if not any(p == a or p.startswith(a.rstrip("/") + "/") for a in ALLOWED):
        return fail("FILES_OUTSIDE", "Only your folder, external disks and /tmp.", {"path": p})
    kind = zones.hidden(p)
    if kind:
        return fail("FILES_PRIVATE", "That place holds keys and passwords: OSYR never reads it." if kind == "keys" else
                    "OSYR keeps that for itself and never reads it from here. Use the osyr commands "
                    "(osyr memory chats, osyr ai status).", {"path": p})
    if not os.path.exists(p):
        return fail("FILES_NOT_FOUND", "Run: osyr files find <words>", {"path": p})
    if zones.holds_private_key(p):
        return fail("FILES_PRIVATE", "That file is a private key: OSYR never reads it.", {"path": p})
    return None


def short(p):
    return "~" + p[len(HOME):] if p == HOME or p.startswith(HOME + "/") else p


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.0f} TB"


def walk(root):
    """Files under root, skipping hidden and secret folders, nearest first."""
    seen = 0
    for d, dirs, names in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x not in ("__pycache__", "node_modules")
                         and zones.hidden(os.path.join(d, x)) != "keys")
        for n in names:
            if n.startswith("."):
                continue
            seen += 1
            if seen > SCAN_MAX:
                return
            yield os.path.join(d, n)


def folders(root, terms):
    """Folders under root whose name has every word (the search itself walks files only)."""
    out = []
    for d, dirs, _ in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x not in ("__pycache__", "node_modules"))
        out += [short(os.path.join(d, x)) + "/" for x in dirs if all(t in fold(x) for t in terms)]
        if len(out) >= FIND_MAX:
            break
    return out[:FIND_MAX]


def fold(text):
    """Lower case without accents, to compare names ('Música' = 'musica')."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def terms_of(words):
    """Search terms: quoted phrases are split, and words of one or two letters
    ('de', 'la', 'of') are dropped when there are longer ones."""
    terms = [t for w in words for t in re.split(r"[\s,;]+", fold(w)) if t]
    return [t for t in terms if len(t) > 2] or terms


# (Asked in English for a file written in Spanish, a model tried each English word by name and by
# content, then the notes, and ran out of calls before it listed the folder.)
NONE_HINT = ("No file has these words, in its name or inside. The files may be written in another "
             "language than the question: try the word in the user's language, or see what there is with "
             "osyr files list <folder>.")


DOC_OWNER_HINT = ("{name} is a document: to delete it use documents_delete (it goes to the trash, documents_undo "
                  "brings it back), never shell rm (permanent).")


def owner_hint(paths):
    """The hint for files the Documents application owns (an .odt it wrote, in ~/Documents): the files tools have
    no delete, and a model that wants one runs `shell rm`, which cannot be undone (12 Dec 2026, pilot 5,
    docs-delete-restore). Only the mapping that is certain: an .odt under ~/Documents, not in its trash."""
    docs = os.path.join(HOME, "Documents")
    for p in paths:
        p = os.path.realpath(os.path.expanduser(p))
        rel = os.path.relpath(p, docs)
        if p.lower().endswith(".odt") and not rel.startswith("..") and ".trash" not in rel.split(os.sep):
            return DOC_OWNER_HINT.format(name=os.path.basename(p))
    return None


def find(args):
    root = resolve(args.inside)
    err = check(root)
    if err:
        return err
    terms = terms_of(args.words)

    def search(content):
        hits, partial = [], []
        for p in walk(root):
            name = fold(os.path.basename(p))
            matched = sum(t in name for t in terms)
            ok = matched == len(terms)
            if not ok and content and os.path.splitext(name)[1] in TEXT_EXT and not zones.holds_private_key(p):
                try:
                    if os.path.getsize(p) <= CONTENT_MAX_BYTES:
                        body = fold(open(p, encoding="utf-8", errors="ignore").read())
                        ok = all(t in body or t in name for t in terms)
                except OSError:
                    pass
            if ok:
                hits.append(p)
                if len(hits) >= FIND_MAX:
                    break
            elif matched:
                partial.append((matched, p))
        return hits, partial

    # Looking inside the files tells whoever reads the answer which files hold the words: a
    # remote provider gets that only after the person's yes (the chat asks with this text and
    # comes back with --confirm), and never by itself when no name fits
    provider = os.environ.get(REMOTE_ENV) or ""
    if provider and args.content and terms:
        token = hashlib.sha256("\0".join(["files-find", provider, root] + terms).encode()).hexdigest()[:12]
        if getattr(args, "confirm", None) != token:
            question = (f"Look inside the text files and documents of {short(root)} for: {' '.join(terms)}. "
                        f"The names of the files that hold these words, and the passages of your documents "
                        f"that match them, go to {provider}.")
            return Result(False, "CONFIRM_REQUIRED", {"in": short(root)}, question, confirm=token, text=question)
    hits, partial = search(args.content)
    dirs = folders(root, terms) if terms else []
    # No name has any of the words: look inside the files at once (a model asked for the same
    # words again with --content, one more call for every word it tried)
    inside = not provider and not args.content and not hits and not partial and not dirs and bool(terms)
    if inside:
        hits, partial = search(True)
    # Nothing has every word: offer the names that have most of them
    loose = not hits and bool(partial)
    if loose:
        best = max(m for m, _ in partial)
        hits = [p for m, p in partial if m == best][:FIND_MAX]
    found = []
    for p in hits:
        st = os.stat(p)
        found.append({"path": short(p), "size": human(st.st_size),
                      "modified": time.strftime("%Y-%m-%d", time.localtime(st.st_mtime))})
    found.sort(key=lambda h: h["modified"], reverse=True)
    if dirs and loose:      # a folder has every word: the files with only some of them are noise
        found, loose = [], False
    if not found and not dirs and (not provider or args.content):
        # Nothing by name, nor inside the text files: the index of the documents, by what they say
        # (osyr/docsearch.py; PDFs and office files too). A remote provider only after the same yes.
        indexed = by_index(args.words, root)
        if indexed:
            return Result(True, "OK", {"files": indexed, "by_index": True},
                          "No name has these words: these documents say something like it (the snippet "
                          "shows why). To read one: osyr files read <path>.",
                          text="\n".join(f'{h["date"]}  {h["path"]}\n    {h["snippet"]}' for h in indexed))
    if not found and not dirs:
        if provider and not args.content:  # (only the names were looked at)
            return Result(True, "FILES_NONE", {"files": []}, "No file's name has these words. To look "
                          "inside the text files: osyr files find <words> --content (the user is asked).",
                          text="No file's name has these words.")
        return Result(True, "FILES_NONE", {"files": []}, NONE_HINT,
                      text="Nothing found, in the names or inside the files.")
    data = {"files": found, "partial": True} if loose else {"files": found}
    if dirs:
        data["folders"] = dirs
    hint = ("No name has all the words: these have some of them." if loose
            else "No name has these words: they are inside these files." if inside else None)
    until = time.monotonic() + FORM_CHECK_SECONDS   # (one budget for the forms looked at in this answer)
    forms = [h["path"] for h in found[:3] if h["path"].lower().endswith(".pdf")
             and pdf_is_form(resolve(h["path"]), until)]
    if forms:     # (12 Dec 2026: nothing in a find said a PDF was a form to fill in)
        data["forms"] = forms
        hint = ((hint + " ") if hint else "") + f"{forms[0]} is a form with boxes: osyr pdf form fields {forms[0]}"
    own = owner_hint(h["path"] for h in found)
    if own:
        hint = ((hint + " ") if hint else "") + own
    return Result(True, "OK", data, hint,
                  text="\n".join([f'{h["modified"]}  {h["size"]:>7}  {h["path"]}' for h in found] + dirs))


def by_index(words, root=HOME):
    """What the index of the documents finds for these words under root ([] without an index, or when it fails:
    then traced)."""
    from . import docsearch, trace
    if not docsearch.has_fts5():
        return []
    try:
        hits, _ = docsearch.search_index(" ".join(words), limit=20)
        hits = [h for h in hits if h[0]["path"] == root or h[0]["path"].startswith(root.rstrip("/") + "/")][:5]
    except docsearch.NoIndex:
        return []
    except Exception as e:  # noqa: BLE001 (find works without the index: by name and in text files; the fault is traced)
        trace.record("files find index", "crash", "INDEX_BROKEN", None, trace.crash(e))
        return []
    return docsearch.hits_as_data(hits)


def by_name(name):
    """Files in the home folder called like this: accents and case aside and, if none
    is, with '-', '_' and spaces taken as the same ('shopping_list.txt' for
    'shopping-list.txt': people and models say the name, not its spelling). Each as its real path (links
    resolved): a link with a plain name in Documents that points at a key is checked, and shown, as the key."""
    want = fold(name)
    loose = lambda n: re.sub(r"[-_ ]+", "-", fold(n))  # noqa: E731
    out, near = [], []
    for p in walk(HOME):
        base = os.path.basename(p)
        if fold(base) == want:
            out.append(os.path.realpath(p))
            if len(out) >= FIND_MAX:
                break
        elif len(near) < FIND_MAX and loose(base) == loose(name):
            near.append(os.path.realpath(p))
    return list(dict.fromkeys(out or near))


def list_(args):
    p = resolve(args.path)
    err = check(p)
    if err:
        return err
    if not os.path.isdir(p):
        return fail("FILES_NOT_A_FOLDER", f"Run: osyr files read {short(p)}", {"path": short(p)})
    entries = []
    for n in sorted(os.listdir(p), key=lambda n: (not os.path.isdir(os.path.join(p, n)), n.lower())):
        if n.startswith("."):
            continue
        full = os.path.join(p, n)
        entries.append(n + "/" if os.path.isdir(full) else f"{n} ({human(os.path.getsize(full))})")
    more = len(entries) > LIST_MAX
    own = owner_hint(os.path.join(p, n) for n in os.listdir(p) if not n.startswith("."))
    return Result(True, "OK", {"path": short(p), "entries": entries[:LIST_MAX], "more": more}, own,
                  text=f"{short(p)}:\n" + "\n".join("  " + e for e in entries[:LIST_MAX])
                  + ("\n  ..." if more else ""))


ARCHIVE_EXT = (".zip", ".tar", ".tgz", ".gz", ".bz2", ".xz", ".7z", ".rar", ".tbz2", ".txz", ".cbz")
ARCHIVE_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"7z\xbc\xaf\x27\x1c", b"Rar!\x1a\x07", b"\x1f\x8b", b"BZh",
                 b"\xfd7zXZ\x00")
FORM_HINT = ("It is a form with boxes to fill in: use osyr pdf form fields {path} (the person fills it with "
             "osyr pdf form fill; do not write a new document instead).")


def is_archive(p, head=b""):
    """A zip, tar, 7z or rar by its name or its first bytes (12 Dec 2026: a model read a zip as text and got
    'not a text file' with nothing to do next; it then unpacked it in the shell)."""
    return p.lower().endswith(ARCHIVE_EXT) or head.startswith(ARCHIVE_MAGIC)


FORM_CHECK_SECONDS = 20


def pdf_is_form(p, until=None):
    """Does this PDF hold a fillable form (an AcroForm, or an XFA one)? Looked for in the file's own words, and,
    when the objects are packed (nothing readable) or the file is over 8 MB, by qpdf through pdfform, which gets
    FORM_CHECK_SECONDS in all. until: a time.monotonic() shared by every look of one request (find looks at several
    files; a request has 30 s): qpdf stops there too, and is not started when less than a second is left. A failure
    of that second look is traced and counts as 'not a form'."""
    try:
        with open(p, "rb") as f:
            raw = f.read(8_000_000)
            big = bool(f.read(1))   # more than the first 8 MB: what is past them is not seen here, so qpdf looks
    except OSError:
        return False
    if b"/AcroForm" in raw or b"/XFA" in raw:
        return True
    if b"/ObjStm" not in raw and not big:
        return False
    from . import pdfform, trace
    end = time.monotonic() + FORM_CHECK_SECONDS
    if until is not None:
        end = min(end, until)
    if end - time.monotonic() < 1:
        return False
    try:
        pdfform.Work.start()
        pdfform.Work.until = end
        try:
            form = pdfform.read_form(p)
        finally:
            pdfform.Work.end()
        return any(f["type"] not in ("signature", "button") for f in form["fields"]) or bool(form["xfa"])
    except Exception as e:  # noqa: BLE001 (reading goes on without the hint; the fault is traced)
        trace.record("files form check", "fail", "FORM_CHECK_FAILED", None, trace.crash(e))
        return False


def text_of(p):
    ext = os.path.splitext(p)[1].lower()
    if ext == ".pdf":
        if not shutil.which("pdftotext"):
            return None, fail("FILES_PDF_UNSUPPORTED", "This OSYR image cannot read PDF files yet.")
        r = subprocess.run(["pdftotext", "-layout", p, "-"], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return None, fail("FILES_UNREADABLE", None, {"error": r.stderr.strip()[-200:]})
        return r.stdout, None
    with open(p, "rb") as f:
        raw = f.read(4_000_000)
    if is_archive(p, raw[:16]):
        return None, fail("FILES_BINARY", f"It is an archive, not text: osyr files archive list {short(p)}",
                          {"path": short(p), "archive": True})
    if b"\0" in raw[:4096]:
        return None, fail("FILES_BINARY", "It is not a text file (image, program, archive...).",
                          {"path": short(p)})
    return raw.decode("utf-8", errors="replace"), None


def read(args):
    p = resolve(args.path)
    if not os.path.exists(p) and "/" not in args.path:
        # Only a name ('nota.txt') that is not in the home folder itself: look for it
        same = by_name(args.path)
        if len(same) == 1:
            p = same[0]
        elif same:
            return fail("FILES_SEVERAL", "Several files have that name: read one by its path.",
                        {"files": [short(x) for x in same]})
    p = os.path.realpath(p)   # (a link is checked, read and named as what it points at)
    err = check(p)
    if err:
        return err
    if os.path.isdir(p):
        return fail("FILES_IS_FOLDER", f"Run: osyr files list {short(p)}", {"path": short(p)})
    text, err = text_of(p)
    if err:
        return err
    start = max(0, args.start)
    part = text[start:start + CHUNK]
    nxt = start + len(part) if start + len(part) < len(text) else None
    data = {"path": short(p), "from": start, "next": nxt, "total": len(text), "text": part}
    hint = f"More: osyr files read '{short(p)}' --from {nxt}" if nxt else None
    if p.lower().endswith(".pdf") and pdf_is_form(p):   # (12 Dec 2026: the form's static text looked like a letter)
        data["form"] = True
        hint = FORM_HINT.format(path=f"'{short(p)}'") + (" " + hint if hint else "")
    return Result(True, "OK", data, hint, text=part)


def undo(args):
    r = edits.undo()
    d = r["data"]
    text = (f"{d['path']}: " + ("put back as it was" if d.get("restored") else "deleted (it was new)")) if r["ok"] else None
    return Result(r["ok"], r["code"], d, r.get("hint"), text=text)


def register(sub):
    p = sub.add_parser("files", help="find, list and read your files; archives (zip, tar, 7z, rar)")
    s = p.add_subparsers(dest="action", required=True)
    f = s.add_parser("find", help="files whose name has these words")
    f.add_argument("words", nargs="+")
    f.add_argument("--in", dest="inside", default="~", help="folder to search (your folder by default)")
    f.add_argument("--content", action="store_true", help="also look inside text files")
    f.add_argument("--confirm", metavar="TOKEN")
    f.set_defaults(func=find)
    ls = s.add_parser("list", help="what is in a folder")
    ls.add_argument("path", nargs="?", default="~")
    ls.set_defaults(func=list_)
    r = s.add_parser("read", help="read a text or PDF file, in parts")
    r.add_argument("path")
    r.add_argument("--from", dest="start", type=int, default=0)
    r.set_defaults(func=read)
    u = s.add_parser("undo", help="put back the previous version of the last file the assistant changed")
    u.set_defaults(func=undo)
    from . import archive, docsearch  # (here: the modules read this one)
    archive.register(s)
    docsearch.register(s)
