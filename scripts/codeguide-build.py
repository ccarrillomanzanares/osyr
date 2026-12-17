#!/usr/bin/env python3
"""OSYR — builds the code guide (codeguide/: what the code of OSYR does and why), a static site in seven languages.

    scripts/codeguide-build.py [--out DIR] [--base-url URL] [--check] [--strict] [--stats] [--coverage]

Reads codeguide/content/<lang>/<id>.md (the format is in codeguide/README.md), checks every chapter and writes plain
HTML pages to DIR (default build/codeguide): one folder per language that has at least one chapter, an index.html
that picks the reader's language, the assets, a search index per language and sitemap-fragment.xml. A chapter not
translated yet is shown in English inside the other languages, marked as such (and left out of the sitemap).

--check     validate only (front matter, Markdown subset, cross-links, file paths, the CLI index); writes nothing
--strict    warnings count as errors (exit 1)
--stats     words per chapter and language
--coverage  the tracked files of the code that no chapter lists in its files

Python's standard library only; no network. The `osyr` command index is read from the CLI's own parser
(board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py: build_parser), run in a separate `python3 -I`. git is used
when present (the commits chapters were checked against, files changed since); without it those checks are skipped.
Exit 0 when there is no error, 1 otherwise, 2 for bad arguments.
"""
import argparse
import html
import json
import hashlib
import os
import re
import shutil
import subprocess
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUIDE = os.path.join(ROOT, "codeguide")
CONTENT = os.path.join(GUIDE, "content")
DEFAULT_CONTENT = CONTENT
SITE = os.path.join(GUIDE, "site")
OVERLAY = "board/osyr/rootfs-overlay/"
LIBDIR = OVERLAY + "usr/lib/osyr/"
REPO_URL = "https://github.com/ccarrillomanzanares/osyr"
BASE_URL = "https://ccmai.org/osyr/code/"
LANGS = (("en", "English"), ("es", "Español"), ("ca", "Català"), ("fr", "Français"), ("de", "Deutsch"),
         ("it", "Italiano"), ("pt", "Português"))
LANG_CODES = tuple(c for c, _ in LANGS)
THEMES = ("dark", "light", "contrast", "classic")        # the desktop's own names (theme.py)
THEME_KEY = "osyr-code-theme"                            # localStorage: absent or "auto" = follow the system
THEME_COLOURS = {"dark": "#0c0f14", "light": "#f0eee6", "contrast": "#000000", "classic": "#000000"}   # theme-color
# The head script: puts the reader's saved theme on <html> before the first paint (no flash). Inline like the root
# page's language script; ccmai.org sends no Content-Security-Policy for /osyr/ (only call.ccmai.org has one).
THEME_SCRIPT = (
    '(function(){try{var t=localStorage.getItem("%s");if(%s){document.documentElement.setAttribute("data-theme",t);'
    'var m=document.querySelectorAll(\'meta[name="theme-color"]\');for(var i=m.length-1;i>0;i--)m[i].remove();'
    'm[0].setAttribute("content",({%s})[t]);m[0].removeAttribute("media")}}catch(e){}})();'
    % (THEME_KEY, "||".join(f't==="{n}"' for n in THEMES),
       ",".join(f'{n}:"{c}"' for n, c in THEME_COLOURS.items())))
THEME_HEAD = (f'<meta name="color-scheme" content="dark light">\n'
              f'<meta name="theme-color" content="{THEME_COLOURS["light"]}" media="(prefers-color-scheme: light)">\n'
              f'<meta name="theme-color" content="{THEME_COLOURS["dark"]}" media="(prefers-color-scheme: dark)">\n'
              f'<script>{THEME_SCRIPT}</script>')
KINDS = ("overview", "piece", "journey", "reference")
FIELDS = ("id", "title", "short", "summary", "order", "kind", "status", "files", "commands", "pieces", "commit")
STATUSES = ("stub",)          # a chapter not written yet: its front matter is the plan, its page says so
SAME_AS_ENGLISH = ("order", "kind", "status", "files", "commands", "pieces")   # a translation may omit them; if given, equal
ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
ANCHOR_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
COMMIT_RE = re.compile(r"[0-9a-f]{7,40}\Z")
MARKER = ".codeguide-output"     # left in the output folder: only such a folder is ever emptied
MAX_TITLE, MAX_SHORT, MAX_SUMMARY = 90, 28, 320


# --- problems ---------------------------------------------------------------------------------------------------

class Problems:
    def __init__(self):
        self.errors, self.warnings = [], []

    @staticmethod
    def _where(path, line):
        rel = os.path.relpath(path, ROOT) if path else "codeguide"
        return f"{rel}:{line}" if line else rel

    def error(self, path, line, msg):
        self.errors.append(f"{self._where(path, line)}: {msg}")

    def warn(self, path, line, msg):
        self.warnings.append(f"{self._where(path, line)}: {msg}")


# --- git ----------------------------------------------------------------------------------------------------------

class Git:
    """What the builder asks git; every answer None when git or the repository is not there."""

    def __init__(self, root):
        self.root = root
        self.ok = self._run("rev-parse", "--git-dir") is not None
        self._dates = {}
        files = self._run("ls-files", "-z") if self.ok else None
        self.tracked = set(files.split("\0")) - {""} if files is not None else None
        self.dirs = set()
        for f in self.tracked or ():
            parts = f.split("/")
            for i in range(1, len(parts)):
                self.dirs.add("/".join(parts[:i]))

    def _run(self, *args):
        try:
            p = subprocess.run(["git", "-C", self.root, *args], capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return p.stdout if p.returncode == 0 else None

    def head(self):
        out = self._run("rev-parse", "--short=8", "HEAD") if self.ok else None
        return out.strip() if out else None

    def commit_date(self, commit):
        """YYYY-MM-DD of a commit, or None when git does not know it."""
        if not self.ok:
            return None
        if commit not in self._dates:
            out = self._run("show", "-s", "--format=%cs", commit + "^{commit}", "--")
            self._dates[commit] = out.strip() if out else None
        return self._dates[commit]

    def changed_since(self, commit, paths, with_guide=False):
        """The paths (of these) that differ between commit and the working tree, or None. The guide's own chapters
        (GUIDE_CONTENT) do not count unless with_guide: a chapter that lists codeguide/ explains the builder, not
        the text, and would otherwise be warned about at every edit of any chapter. The translation check asks for
        them (with_guide=True): the English chapter file is exactly what it compares against."""
        if not self.ok or not paths:
            return None
        out = self._run("diff", "--name-only", commit, "--", *paths)
        if out is None:
            return None
        return [p for p in out.splitlines() if p] if with_guide else not_guide_content(out.splitlines())

    def has_file(self, commit, rel):
        """True when the commit holds this file (None when git cannot say)."""
        if not self.ok:
            return None
        return self._run("cat-file", "-e", f"{commit}:{rel}") is not None

    def is_ancestor(self, older, newer):
        """True when older is newer or one of its ancestors (None when git cannot say)."""
        if not self.ok:
            return None
        try:
            p = subprocess.run(["git", "-C", self.root, "merge-base", "--is-ancestor", older, newer],
                               capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return p.returncode == 0 if p.returncode in (0, 1) else None


# The chapters themselves: left out of "files changed since" (Git.changed_since)
GUIDE_CONTENT = "codeguide/content/"


def not_guide_content(paths):
    """The paths that are not the guide's own chapters (GUIDE_CONTENT), empty lines dropped."""
    return [p for p in paths if p and not p.startswith(GUIDE_CONTENT)]


def path_kind(git, rel):
    """'file', 'dir' or None for a repo-relative path. Only tracked files count when git knows the tree."""
    rel = rel.rstrip("/")
    if not rel or rel.startswith("/") or ".." in rel.split("/") or "\\" in rel:
        return None
    if git.tracked is not None:
        if rel in git.tracked:
            return "file"
        if rel in git.dirs:
            return "dir"
        return None
    full = os.path.join(ROOT, rel)
    if os.path.isfile(full):
        return "file"
    if os.path.isdir(full):
        return "dir"
    return None


def shown_path(rel):
    """How a path is written in the guide: a file of the image's overlay as it is on a running OSYR (/usr/...)."""
    rel = rel.rstrip("/") + ("/" if rel.endswith("/") else "")
    return "/" + rel[len(OVERLAY):] if rel.startswith(OVERLAY) else rel


def github_url(rel, kind):
    return f"{REPO_URL}/{'tree' if kind == 'dir' else 'blob'}/main/{rel.rstrip('/')}"


def symbol_defined(rel, symbol):
    """None when every dotted part of symbol is a word of the file and the last one looks defined there, else why not."""
    try:
        with open(os.path.join(ROOT, rel), encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError as e:
        return f"cannot read it ({e.strerror})"
    parts = symbol.split(".")
    for part in parts:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", part):
            return f"'{part}' is not a name"
        if not re.search(r"(?<![\w-])" + re.escape(part) + r"(?![\w-])", text):
            return f"'{part}' does not appear in it"
    last = re.escape(parts[-1])
    ext = os.path.splitext(rel)[1]
    head = text.split("\n", 1)[0]
    if ext == ".py" or "python" in head:
        pat = rf"^\s*(async\s+def|def|class)\s+{last}\b|^{last}\s*[:=]|^\s+{last}\s*=|^\s*{last}\s*:"
    elif ext == ".go":
        pat = rf"^func\s+(\([^)]*\)\s*)?{last}\b|^\s*(type|var|const)\s+{last}\b|^\s+{last}\s+\S"
    elif ext in (".c", ".h", ".cpp", ".cc", ".hpp"):
        pat = rf"\b{last}\s*\(|#define\s+{last}\b|\b{last}\s*[;=\[]"
    elif ext in (".sh", "") and head.startswith("#!") and ("sh" in head):
        pat = rf"^\s*{last}\s*\(\)|^\s*{last}=|^\s*function\s+{last}\b"
    elif ext in (".js", ".mjs"):
        pat = rf"\bfunction\s+{last}\b|\b(const|let|var|class)\s+{last}\b|^\s*{last}\s*\("
    else:
        return None
    if not re.search(pat, text, re.M):
        return f"'{parts[-1]}' appears but is not defined there"
    return None


# --- front matter -------------------------------------------------------------------------------------------------

def unquote(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return v


def parse_meta(lines, path, first_line, probs):
    meta, lines_of, current = {}, {}, None
    for i, line in enumerate(lines):
        ln = first_line + i
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"([a-z]+):\s*(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2).strip()
            if key not in FIELDS:
                probs.error(path, ln, f"unknown front matter field '{key}' (known: {', '.join(FIELDS)})")
                current = None
                continue
            if key in meta:
                probs.error(path, ln, f"'{key}' given twice")
            lines_of[key] = ln
            if val == "":
                meta[key], current = [], key
            elif val.startswith("["):
                if not val.endswith("]"):
                    probs.error(path, ln, f"'{key}': a list in brackets must close on the same line")
                inner = val[1:-1].strip()
                meta[key], current = ([unquote(x) for x in inner.split(",")] if inner else []), None
            else:
                meta[key], current = unquote(val), None
            continue
        m = re.match(r"\s*-\s+(.*)$", line)
        if m and current is not None:
            meta[current].append(unquote(m.group(1)))
            continue
        probs.error(path, ln, f"front matter line not understood: {line.strip()[:60]}")
    return meta, lines_of


# --- the Markdown subset -------------------------------------------------------------------------------------------

LIST_RE = re.compile(r"( *)(-|\d+\.) +(.*)$")
HEAD_RE = re.compile(r"(#{1,6}) +(.*?)\s*$")
SEP_RE = re.compile(r"\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def slug(text):
    t = unicodedata.normalize("NFKD", text)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"`|\[\[|\]\]|\{\{[^}]*\}\}", "", t)
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-") or "section"


def starts_block(line):
    return (line.startswith("```") or line.startswith(":::") or bool(HEAD_RE.match(line)) or line.startswith("|")
            or (bool(LIST_RE.match(line)) and not line.startswith(" ")))


def split_cells(line):
    """The cells of a table row: split on | outside code spans; \\| is a literal bar."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    cells, cur, code = [], "", False
    i = 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            cur += "|"
            i += 2
            continue
        if c == "`":
            code = not code
        if c == "|" and not code:
            cells.append(cur.strip())
            cur = ""
        else:
            cur += c
        i += 1
    cells.append(cur.strip())
    return cells


class Doc:
    """A parsed chapter body: blocks plus its headings and anchors."""

    def __init__(self):
        self.blocks = []
        self.headings = []        # (level, text, anchor, explicit)
        self.anchors = set()
        self.explicit = set()


def parse_body(lines, first_line, path, probs):
    doc = Doc()
    doc.blocks = parse_blocks(lines, first_line, path, probs, doc, False)
    return doc


def parse_blocks(lines, first, path, probs, doc, in_callout):
    out, i, n = [], 0, len(lines)
    while i < n:
        line, ln = lines[i], first + i
        if not line.strip():
            i += 1
            continue
        if line.startswith("```"):
            lang = line[3:].strip()
            j = i + 1
            while j < n and lines[j].strip() != "```":
                j += 1
            if j >= n:
                probs.error(path, ln, "code block not closed (```)")
            out.append(("code", lang, "\n".join(lines[i + 1:j]), ln))
            i = j + 1
            continue
        if line.startswith(":::"):
            name = line[3:].strip()
            if not name:
                probs.error(path, ln, "':::' closes nothing")
                i += 1
                continue
            if in_callout:
                probs.error(path, ln, "a ::: block inside another is not supported")
            j = i + 1
            while j < n and lines[j].strip() != ":::":
                j += 1
            if j >= n:
                probs.error(path, ln, f"':::{name}' not closed (a line with ::: alone)")
            inner = lines[i + 1:j]
            word = name.split()[0]
            if word in ("note", "why"):
                if name != word:
                    probs.error(path, ln, f"':::{word}' takes nothing after it")
                out.append(("callout", word, parse_blocks(inner, ln + 1, path, probs, doc, True), ln))
            elif word == "map":
                if name != "map":
                    probs.error(path, ln, "':::map' takes nothing after it")
                out.append(("map", [(ln + 1 + k, l) for k, l in enumerate(inner)], ln))
            elif word == "commands":
                if name != "commands" or any(l.strip() for l in inner):
                    probs.error(path, ln, "':::commands' is written alone and closed at once (the table is generated)")
                out.append(("commands", ln))
            else:
                probs.error(path, ln, f"unknown block ':::{name}' (known: note, why, map, commands)")
            i = j + 1
            continue
        m = HEAD_RE.match(line)
        if m:
            level, text = len(m.group(1)), m.group(2)
            if level == 1:
                probs.error(path, ln, "no '# ' heading: the title comes from the front matter; start at '## '")
            elif level > 4:
                probs.error(path, ln, "headings go down to '#### ' only")
            if in_callout:
                probs.error(path, ln, "no headings inside a ::: block")
            explicit = None
            am = re.search(r"\s*\{#([^}]*)\}$", text)
            if am:
                explicit, text = am.group(1), text[:am.start()]
                if not ANCHOR_RE.match(explicit):
                    probs.error(path, ln, f"anchor '{{#{explicit}}}': lowercase letters, digits and dashes only")
            anchor = explicit or slug(text)
            if anchor in doc.anchors:
                if explicit:
                    probs.error(path, ln, f"anchor '{anchor}' used twice in this chapter")
                k = 2
                while f"{anchor}-{k}" in doc.anchors:
                    k += 1
                anchor = f"{anchor}-{k}"
            doc.anchors.add(anchor)
            if explicit:
                doc.explicit.add(anchor)
            doc.headings.append((max(2, min(level, 4)), text, anchor, bool(explicit)))
            out.append(("h", max(2, min(level, 4)), text, anchor, ln))
            i += 1
            continue
        if line.startswith("|"):
            j = i
            while j < n and lines[j].startswith("|"):
                j += 1
            rows = lines[i:j]
            if len(rows) < 2 or not SEP_RE.match(rows[1]):
                probs.error(path, ln, "a table needs a header row and a separator row (| --- | --- |)")
                out.append(("p", " ".join(r.strip() for r in rows), ln))
            else:
                head = split_cells(rows[0])
                aligns = []
                for c in split_cells(rows[1]):
                    c = c.strip()
                    aligns.append("center" if c.startswith(":") and c.endswith(":") else
                                  "right" if c.endswith(":") else "")
                body = []
                for k, r in enumerate(rows[2:]):
                    cells = split_cells(r)
                    if len(cells) != len(head):
                        probs.error(path, ln + 2 + k, f"this row has {len(cells)} cells, the header {len(head)}")
                    body.append((cells + [""] * len(head))[:len(head)])
                out.append(("table", head, aligns, body, ln))
            i = j
            continue
        m = LIST_RE.match(line)
        if m:
            if m.group(1):
                probs.warn(path, ln, "a list should start at the left margin")
            j = i + 1
            while j < n:
                l2 = lines[j]
                if not l2.strip():
                    k = j + 1
                    while k < n and not lines[k].strip():
                        k += 1
                    nxt = LIST_RE.match(lines[k]) if k < n else None
                    if k < n and (lines[k].startswith(" ") or
                                  (nxt and not nxt.group(1) and (nxt.group(2) == "-") == (m.group(2) == "-"))):
                        j = k
                        continue
                    break
                if l2.startswith(" ") or LIST_RE.match(l2) or not starts_block(l2):
                    j += 1
                    continue
                break
            out.append(parse_list([(first + k, lines[k]) for k in range(i, j)], len(m.group(1)), path, probs))
            i = j
            continue
        if line.startswith(">"):
            probs.error(path, ln, "quotes ('>') are not part of the subset: use :::note")
        elif line.startswith("!["):
            probs.error(path, ln, "images are not part of the subset")
        elif re.match(r"(\*\s*\*\s*\*|-\s*-\s*-|_\s*_\s*_)[\s*_-]*$", line):
            probs.error(path, ln, "horizontal rules are not part of the subset: use a heading")
        j = i + 1
        while j < n and lines[j].strip() and not starts_block(lines[j]):
            j += 1
        out.append(("p", " ".join(l.strip() for l in lines[i:j]), ln))
        i = j
    return out


def parse_list(entries, base, path, probs):
    """entries: (line number, text) of one list. Items with their text and an optional nested list."""
    items, ordered, start = [], None, 1
    for ln, line in entries:
        if not line.strip():
            continue
        m = LIST_RE.match(line)
        if m and len(m.group(1)) == base:
            kind = m.group(2) != "-"
            if ordered is None:
                ordered = kind
                if kind:
                    start = int(m.group(2)[:-1])
            elif kind != ordered:
                probs.error(path, ln, "a list mixes '-' and numbered items")
            items.append({"line": ln, "text": [m.group(3)], "rest": []})
        elif items:
            items[-1]["rest"].append((ln, line))
        else:
            probs.error(path, ln, "list item expected")
    out = []
    for it in items:
        sub, text = None, it["text"]
        rest = it["rest"]
        for k, (ln, line) in enumerate(rest):
            m = LIST_RE.match(line)
            if m and len(m.group(1)) > base:
                after = rest[k:]
                deeper = len(m.group(1))
                for ln2, l2 in after:
                    if l2.strip() and len(l2) - len(l2.lstrip(" ")) < deeper:
                        probs.error(path, ln2, "text after a nested list, inside the same item, is not supported")
                        break
                sub = parse_list(after, deeper, path, probs)
                break
            text.append(line.strip())
        out.append((" ".join(t for t in text if t), it["line"], sub))
    return ("ol" if ordered else "ul", out, start, entries[0][0])


# --- the site ------------------------------------------------------------------------------------------------------

class Chapter:
    def __init__(self, lang, cid, path):
        self.lang, self.id, self.path = lang, cid, path
        self.meta, self.lines_of, self.doc = {}, {}, None
        self.body_first = 1

    def line(self, key):
        return self.lines_of.get(key, 1)


class Guide:
    def __init__(self, probs, git):
        self.probs, self.git = probs, git
        self.chapters = {lang: {} for lang in LANG_CODES}   # lang -> id -> Chapter
        self.strings = {}
        self.commands = None        # the CLI's parser, walked: [{cmd, help, module, hidden}]
        self.apps = []              # Falken applications: (name, description)

    # -- reading

    def load(self):
        try:
            with open(os.path.join(SITE, "strings.json"), encoding="utf-8") as f:
                self.strings = json.load(f)
        except (OSError, ValueError) as e:
            self.probs.error(os.path.join(SITE, "strings.json"), 0, f"cannot read the interface strings: {e}")
            self.strings = {}
        en = self.strings.get("en", {})
        for lang in LANG_CODES:
            missing = [k for k in en if k not in self.strings.get(lang, {})]
            if lang != "en" and missing:
                self.probs.warn(os.path.join(SITE, "strings.json"), 0,
                                f"{lang}: {len(missing)} interface strings in English ({', '.join(missing[:5])})")
        if not os.path.isdir(CONTENT):
            self.probs.error(CONTENT, 0, "no content folder")
            return
        for lang in sorted(os.listdir(CONTENT)):
            folder = os.path.join(CONTENT, lang)
            if not os.path.isdir(folder):
                continue
            if lang not in LANG_CODES:
                self.probs.error(folder, 0, f"unknown language folder (known: {', '.join(LANG_CODES)})")
                continue
            for name in sorted(os.listdir(folder)):
                path = os.path.join(folder, name)
                if not name.endswith(".md"):
                    self.probs.warn(path, 0, "not a chapter (only .md files are read)")
                    continue
                self.read_chapter(lang, path)

    def read_chapter(self, lang, path):
        cid = os.path.basename(path)[:-3]
        ch = Chapter(lang, cid, path)
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeError) as e:
            self.probs.error(path, 0, f"cannot read: {e}")
            return
        if "\t" in text:
            self.probs.error(path, 0, "tabs are not allowed: indent with spaces")
        if "\r" in text:
            self.probs.error(path, 0, "Windows line ends (CR): save with Unix line ends")
        lines = text.split("\n")
        if not lines or lines[0].strip() != "---":
            self.probs.error(path, 1, "a chapter starts with front matter: a line '---'")
            return
        try:
            end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
        except StopIteration:
            self.probs.error(path, 1, "front matter not closed (a second line '---')")
            return
        ch.meta, ch.lines_of = parse_meta(lines[1:end], path, 2, self.probs)
        ch.body_first = end + 2
        ch.doc = parse_body(lines[end + 1:], end + 2, path, self.probs)
        if not ID_RE.match(cid):
            self.probs.error(path, 0, "file name: lowercase words with dashes (kebab-case), then .md")
        if ch.meta.get("id") != cid:
            self.probs.error(path, ch.line("id"), f"id must be the file's name without .md ('{cid}')")
        self.chapters[lang][cid] = ch

    # -- checking

    def english(self, cid):
        return self.chapters["en"].get(cid)

    def ordered(self):
        """English chapters in reading order: kind, then order, then id."""
        return sorted(self.chapters["en"].values(),
                      key=lambda c: (KINDS.index(c.meta.get("kind")) if c.meta.get("kind") in KINDS else 9,
                                     self.order(c), c.id))

    @staticmethod
    def order(ch):
        try:
            return int(ch.meta.get("order", 9999))
        except (TypeError, ValueError):
            return 9999

    def check(self):
        p = self.probs
        en = self.chapters["en"]
        if not en:
            p.error(CONTENT, 0, "no English chapter (codeguide/content/en/*.md): English is the source")
        seen_orders = {}
        for ch in en.values():
            m = ch.meta
            for key in ("id", "title", "summary", "order", "kind", "commit"):
                if key not in m or m[key] in ("", []):
                    p.error(ch.path, 1, f"front matter needs '{key}'")
            self.check_text_fields(ch)
            kind = m.get("kind")
            if kind and kind not in KINDS:
                p.error(ch.path, ch.line("kind"), f"kind is one of {', '.join(KINDS)}")
            try:
                o = int(m.get("order", "x"))
                if o in seen_orders:
                    p.warn(ch.path, ch.line("order"), f"order {o} is also {seen_orders[o]}'s")
                seen_orders[o] = ch.id
            except (TypeError, ValueError):
                p.error(ch.path, ch.line("order"), "order is a whole number")
            if m.get("status") and m["status"] not in STATUSES:
                p.error(ch.path, ch.line("status"), f"status is left out, or one of {', '.join(STATUSES)}")
            elif m.get("status") == "stub":
                p.warn(ch.path, ch.line("status"), "not written yet (status: stub)")
            if kind == "piece" and not m.get("short"):
                p.error(ch.path, 1, "a piece needs 'short' (its label on the map, at most "
                                    f"{MAX_SHORT} characters)")
            for key in ("files", "commands", "pieces"):
                if key in m and not isinstance(m[key], list):
                    p.error(ch.path, ch.line(key), f"'{key}' is a list")
                    m[key] = [m[key]]
            files = m.get("files", [])
            if kind in ("piece", "journey") and not files:
                p.error(ch.path, ch.line("files"), "a piece or a journey lists the files it explains ('files')")
            for f in files:
                if path_kind(self.git, f) is None:
                    p.error(ch.path, ch.line("files"), f"files: '{f}' is not a tracked file or folder of the "
                                                         "repository (repo-relative path, no leading /)")
            if "pieces" in m and kind != "journey":
                p.error(ch.path, ch.line("pieces"), "'pieces' is for journeys")
            for pid in m.get("pieces", []):
                t = en.get(pid)
                if t is None or t.meta.get("kind") != "piece":
                    p.error(ch.path, ch.line("pieces"), f"pieces: '{pid}' is not a piece chapter")
            self.check_commit(ch)
        for lang in LANG_CODES[1:]:
            for ch in self.chapters[lang].values():
                src = en.get(ch.id)
                if src is None:
                    p.error(ch.path, 0, f"no English chapter '{ch.id}': every translation has an English source")
                    continue
                for key in ("id", "title", "summary", "commit"):
                    if not ch.meta.get(key):
                        p.error(ch.path, 1, f"front matter needs '{key}'")
                if src.meta.get("short") and not ch.meta.get("short"):
                    p.error(ch.path, 1, "front matter needs 'short' (the English chapter has one)")
                self.check_text_fields(ch)
                for key in SAME_AS_ENGLISH:
                    if key in ch.meta and ch.meta[key] != src.meta.get(key):
                        p.error(ch.path, ch.line(key), f"'{key}' must be the English chapter's (or left out)")
                if ch.doc.explicit != src.doc.explicit:
                    gone = sorted(src.doc.explicit - ch.doc.explicit)
                    extra = sorted(ch.doc.explicit - src.doc.explicit)
                    p.error(ch.path, 0, "explicit anchors must be the English chapter's"
                                        + (f"; missing {{#{'}, {#'.join(gone)}}}" if gone else "")
                                        + (f"; not in English {{#{'}, {#'.join(extra)}}}" if extra else ""))
                if self.check_commit(ch) and src.meta.get("commit") and self.git.ok:
                    if self.translation_stale(ch, src):
                        p.warn(ch.path, ch.line("commit"), f"the English text changed since {ch.meta['commit']}: "
                                                           "the translation may be out of date")
        self.check_map()

    def translation_stale(self, ch, src):
        """True when the English text changed after the translation's `commit`. If that commit already holds the
        English file, the file is compared with the working tree (guide chapters not filtered). Usually it is the
        code commit the English text was checked against, before the file existed: then the translation is current
        when the English chapter's own `commit` is that commit or one of its ancestors."""
        tc, rel = ch.meta["commit"], os.path.relpath(src.path, ROOT)
        if self.git.has_file(tc, rel):
            return bool(self.git.changed_since(tc, [rel], with_guide=True))
        ec = src.meta["commit"]
        return COMMIT_RE.match(str(ec)) is not None and self.git.is_ancestor(ec, tc) is False

    def check_text_fields(self, ch):
        m = ch.meta
        for key, most in (("title", MAX_TITLE), ("short", MAX_SHORT), ("summary", MAX_SUMMARY)):
            v = m.get(key)
            if isinstance(v, list):
                self.probs.error(ch.path, ch.line(key), f"'{key}' is text, not a list")
                m[key] = " ".join(v)
            elif v and len(v) > most:
                self.probs.error(ch.path, ch.line(key), f"'{key}' is {len(v)} characters (at most {most})")

    def check_commit(self, ch):
        c = ch.meta.get("commit", "")
        if not COMMIT_RE.match(str(c)):
            self.probs.error(ch.path, ch.line("commit"), "commit: 7 to 40 lowercase hex digits")
            return False
        if self.git.ok and self.git.commit_date(c) is None:
            self.probs.error(ch.path, ch.line("commit"), f"commit {c} is not a commit of this repository")
            return False
        return True

    def stale(self):
        """Pieces and journeys whose files changed since the commit they were checked against."""
        if not self.git.ok:
            return
        for ch in self.ordered():
            c, files = ch.meta.get("commit"), [f.rstrip("/") for f in ch.meta.get("files", [])]
            if not c or not files or self.git.commit_date(c) is None:
                continue
            changed = self.git.changed_since(c, files)
            if changed:
                more = f" and {len(changed) - 4} more" if len(changed) > 4 else ""
                self.probs.warn(ch.path, ch.line("commit"), f"{len(changed)} of its files changed since {c}: "
                                f"{', '.join(changed[:4])}{more} (check the text, then update commit)")

    # -- the map

    def map_source(self, lang):
        """The ':::map' block that defines the layers: (chapter, [(line, text)]) in this language, else English."""
        for lg in (lang, "en"):
            for ch in self.chapters[lg].values():
                for b in walk(ch.doc.blocks):
                    if b[0] == "map" and any(t.strip() for _, t in b[1]):
                        return ch, b[1]
        return None, None

    def map_layers(self, lang):
        ch, lines = self.map_source(lang)
        layers = []
        for ln, text in lines or ():
            if not text.strip():
                continue
            name, sep, items = text.partition("|")
            if not sep:
                self.probs.error(ch.path, ln, "a map line is 'Layer name | id, id, \"plain box\"'")
                continue
            boxes = []
            for item in re.findall(r'\s*("[^"]*"|[^,"]+)\s*,?', items):
                item = item.strip()
                if not item:
                    continue
                boxes.append(("text", item[1:-1]) if item.startswith('"') else ("id", item))
            layers.append((name.strip(), boxes, ln))
        return ch, layers

    def check_map(self):
        en_ch, en_layers = self.map_layers("en")
        if en_ch is None:
            self.probs.warn(CONTENT, 0, "no ':::map' with layers in English: no system map")
            return
        placed = set()
        for _name, boxes, ln in en_layers:
            for kind, v in boxes:
                if kind == "id":
                    t = self.english(v)
                    if t is None or t.meta.get("kind") != "piece":
                        self.probs.error(en_ch.path, ln, f"map: '{v}' is not a piece chapter (quote plain text)")
                    placed.add(v)
        for ch in self.chapters["en"].values():
            if ch.meta.get("kind") == "piece" and ch.id not in placed:
                self.probs.warn(ch.path, 0, "this piece is on no layer of the map")
        shape = [[v for k, v in boxes if k == "id"] for _n, boxes, _l in en_layers]
        for lang in LANG_CODES[1:]:
            ch, layers = self.map_layers(lang)
            if ch is None or ch.lang != lang:
                continue
            if [[v for k, v in boxes if k == "id"] for _n, boxes, _l in layers] != shape:
                self.probs.error(ch.path, layers[0][2] if layers else 0,
                                 "map: the same layers and ids as the English map, in the same order")

    # -- the CLI index

    def load_commands(self):
        code = r"""
import argparse, json, sys
sys.path.insert(0, sys.argv[1])
from osyr import cli
HIDDEN = cli.HIDDEN_STEP
rows = []
def walk(p, prefix):
    for a in p._actions:
        if isinstance(a, argparse._SubParsersAction):
            helps = {c.dest: c.help for c in a._choices_actions}
            for name, sp in a.choices.items():
                h = helps.get(name)
                f = sp.get_default("func")
                rows.append({"cmd": " ".join(prefix + [name]), "help": "" if h in (None, argparse.SUPPRESS) else h,
                             "module": f.__module__ if f else "",
                             "hidden": h == argparse.SUPPRESS or str(h or "").startswith(HIDDEN)})
                walk(sp, prefix + [name])
walk(cli.build_parser(), [])
print(json.dumps(rows))
"""
        lib = os.path.join(ROOT, LIBDIR)
        try:
            p = subprocess.run([sys.executable, "-I", "-B", "-", lib], input=code, capture_output=True, text=True,
                               timeout=120, cwd=ROOT, env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                                                           "HOME": "/nonexistent", "LANG": "C.UTF-8"})
            rows = json.loads(p.stdout) if p.returncode == 0 else None
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            rows, p = None, None
            why = str(e)
        if rows is None:
            why = (p.stderr.strip().splitlines() or ["no output"])[-1] if p else why
            self.probs.error(os.path.join(ROOT, LIBDIR, "osyr/cli.py"), 0,
                             f"cannot read the osyr command parser: {why}")
            self.commands = []
        else:
            self.commands = rows
        spaces = {r["cmd"] for r in self.commands}
        # (a space's module: the one most of its commands come from)
        for r in self.commands:
            if not r["module"]:
                mods = [x["module"] for x in self.commands if x["cmd"].startswith(r["cmd"] + " ") and x["module"]]
                r["module"] = max(set(mods), key=mods.count) if mods else ""
            r["file"] = module_file(r["module"])
        for ch in self.chapters["en"].values():
            for c in ch.meta.get("commands", []):
                if c not in spaces:
                    self.probs.error(ch.path, ch.line("commands"), f"commands: 'osyr {c}' is not a command")
        apps = os.path.join(ROOT, OVERLAY, "usr/lib/falken/apps")
        try:
            for name in sorted(os.listdir(apps)):
                if name.endswith(".json"):
                    with open(os.path.join(apps, name), encoding="utf-8") as f:
                        d = json.load(f)
                    self.apps.append((name[:-5], str(d.get("description", ""))))
        except (OSError, ValueError) as e:
            self.probs.warn(apps, 0, f"Falken applications not read: {e}")

    def chapter_of_command(self, cmd):
        best, best_len = None, -1
        for ch in self.chapters["en"].values():
            for c in ch.meta.get("commands", []):
                if (cmd == c or cmd.startswith(c + " ")) and len(c) > best_len:
                    best, best_len = ch.id, len(c)
        return best

    def check_commands_covered(self):
        tops = [r["cmd"] for r in self.commands or () if " " not in r["cmd"]]
        lost = [t for t in tops if self.chapter_of_command(t) is None]
        if lost and self.chapters["en"]:
            self.probs.warn(CONTENT, 0, f"{len(lost)} osyr commands are explained by no chapter ('commands'): "
                                        + ", ".join(lost))


def module_file(module):
    if not module.startswith("osyr"):
        return ""
    base = LIBDIR + module.replace(".", "/")
    for cand in (base + ".py", base + "/__init__.py"):
        if os.path.isfile(os.path.join(ROOT, cand)):
            return cand
    return ""


def walk(blocks):
    for b in blocks:
        yield b
        if b[0] == "callout":
            yield from walk(b[2])


# --- rendering ----------------------------------------------------------------------------------------------------

def esc(s):
    return html.escape(s, quote=True)


INLINE_RE = re.compile(
    r"`([^`]+)`"                                              # 1 code
    r"|\{\{(file|dir):([^}|#]+)(?:#([^}|]+))?(?:\|([^}]*))?\}\}"  # 2 kind 3 path 4 symbol 5 text
    r"|\[\[([a-z0-9-]+)(?:#([a-z0-9-]+))?(?:\|([^\]]*))?\]\]"   # 6 id 7 anchor 8 text
    r"|\[([^\]]+)\]\(([^)\s]+)\)"                             # 9 text 10 url
    r"|\*\*(.+?)\*\*"                                         # 11 strong
    r"|(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])"             # 12 em
)


class Renderer:
    """Renders one chapter (or a fallback copy) in one language; reports problems against the source file."""

    def __init__(self, guide, lang, ch, src_lang):
        self.g, self.lang, self.ch, self.src_lang = guide, lang, ch, src_lang
        self.s = guide.strings.get(lang, {})
        self.s_en = guide.strings.get("en", {})
        self.line = 0
        self.uses = set()       # chapter ids linked from here

    def t(self, key, **kw):
        text = self.s.get(key) or self.s_en.get(key) or key
        return text.format(**kw) if kw else text

    def err(self, msg):
        self.g.probs.error(self.ch.path, self.line, msg)

    # inline

    def inline(self, text):
        out, pos = [], 0
        for m in INLINE_RE.finditer(text):
            out.append(self.plain(text[pos:m.start()]))
            pos = m.end()
            if m.group(1) is not None:
                out.append(f"<code>{esc(m.group(1))}</code>")
            elif m.group(2):
                out.append(self.file_link(m.group(2), m.group(3).strip(), m.group(4), m.group(5)))
            elif m.group(6):
                out.append(self.xref(m.group(6), m.group(7), m.group(8)))
            elif m.group(9) is not None:
                url = m.group(10)
                if not re.match(r"https://[^\s\"'<>]+$", url):
                    self.err(f"link '{url}': only https:// addresses (chapters: [[id]], files: {{{{file:path}}}})")
                out.append(f'<a href="{esc(url)}" rel="noopener">{self.inline(m.group(9))}</a>')
            elif m.group(11) is not None:
                out.append(f"<strong>{self.inline(m.group(11))}</strong>")
            else:
                out.append(f"<em>{self.inline(m.group(12))}</em>")
        out.append(self.plain(text[pos:]))
        return "".join(out)

    def plain(self, s):
        for bad, why in (("{{", "'{{' starts a file link: {{file:path}} or {{dir:path}}"),
                         ("[[", "'[[' starts a chapter link: [[id]], [[id#anchor]] or [[id|text]]")):
            if bad in s:
                self.err(why)
        return esc(s)

    def file_link(self, kind, rel, symbol, text):
        found = path_kind(self.g.git, rel)
        if found is None:
            self.err(f"{{{{{kind}:{rel}}}}}: not a tracked {'file' if kind == 'file' else 'folder'} of the "
                     "repository (repo-relative path)")
        elif found != kind:
            self.err(f"{{{{{kind}:{rel}}}}}: that is a {found}: write {{{{{found}:{rel}}}}}")
        if symbol:
            if kind != "file":
                self.err("a #symbol goes with {{file:...}} only")
            elif found == "file":
                why = symbol_defined(rel, symbol)
                if why:
                    self.err(f"{{{{file:{rel}#{symbol}}}}}: {why}")
        shown = shown_path(rel + ("/" if kind == "dir" else ""))
        label = esc(text) if text else f"<code>{esc(shown)}</code>" + (f" (<code>{esc(symbol)}</code>)" if symbol else "")
        title = f' title="{esc(rel)}"' if shown != rel else ""
        return f'<a class="file" href="{esc(github_url(rel, kind))}"{title}>{label}</a>'

    def xref(self, cid, anchor, text):
        target = self.g.english(cid)
        self.uses.add(cid)
        if target is None:
            self.err(f"[[{cid}]]: no such chapter")
            return esc(text or cid)
        if anchor:
            if anchor not in target.doc.explicit:
                self.err(f"[[{cid}#{anchor}]]: the chapter has no explicit anchor {{#{anchor}}} "
                         "(a linked heading carries one, so that it is the same in every language)")
        local = self.g.chapters[self.lang].get(cid) or target
        label = text if text else (local.meta.get("title") or cid)
        href = f"{cid}.html" + (f"#{anchor}" if anchor else "")
        return f'<a class="xref" href="{href}">{self.inline(label) if text else esc(label)}</a>'

    # blocks

    def blocks(self, blocks):
        out = []
        for b in blocks:
            kind = b[0]
            self.line = b[-1]
            if kind == "h":
                _, level, text, anchor, _ln = b
                out.append(f'<h{level} id="{anchor}">{self.inline(text)}'
                           f'<a class="anchor" href="#{anchor}" aria-hidden="true" tabindex="-1">#</a></h{level}>')
            elif kind == "p":
                out.append(f"<p>{self.inline(b[1])}</p>")
            elif kind == "code":
                lang = b[1]
                cls = f' class="lang-{esc(lang)}"' if lang else ""
                out.append(f'<pre tabindex="0"><code{cls}>{esc(b[2])}</code></pre>')
            elif kind in ("ul", "ol"):
                out.append(self.list_html(b))
            elif kind == "table":
                _, head, aligns, rows, _ln = b
                def cell(tag, c, a):
                    style = f' class="{a}"' if a else ""
                    return f"<{tag}{style}>{self.inline(c)}</{tag}>"
                th = "".join(cell("th", c, aligns[i] if i < len(aligns) else "") for i, c in enumerate(head))
                trs = "".join("<tr>" + "".join(cell("td", c, aligns[i] if i < len(aligns) else "")
                                               for i, c in enumerate(r)) + "</tr>" for r in rows)
                out.append(f'<div class="table" tabindex="0"><table><thead><tr>{th}</tr></thead>'
                           f"<tbody>{trs}</tbody></table></div>")
            elif kind == "callout":
                title = self.t("why_title" if b[1] == "why" else "note_title")
                out.append(f'<aside class="callout {b[1]}"><p class="callout-title">{esc(title)}</p>'
                           f"{self.blocks(b[2])}</aside>")
            elif kind == "map":
                out.append(self.g.map_html(self.lang, highlight=None))
            elif kind == "commands":
                out.append(self.g.commands_html(self.lang))
        return "\n".join(out)

    def list_html(self, b):
        tag, items, start, _ln = b
        attr = f' start="{start}"' if tag == "ol" and start != 1 else ""
        parts = []
        for text, ln, sub in items:
            self.line = ln
            inner = self.inline(text)
            if sub:
                inner += self.list_html(sub)
            parts.append(f"<li>{inner}</li>")
        return f"<{tag}{attr}>{''.join(parts)}</{tag}>"


def words_of(ch):
    n = 0
    for b in walk(ch.doc.blocks):
        if b[0] == "p":
            n += len(b[1].split())
        elif b[0] in ("ul", "ol"):
            stack = [b]
            while stack:
                x = stack.pop()
                for text, _ln, sub in x[1]:
                    n += len(text.split())
                    if sub:
                        stack.append(sub)
        elif b[0] == "table":
            n += sum(len(c.split()) for r in [b[1]] + b[3] for c in r)
    return n


class Site:
    """Writes the pages."""

    def __init__(self, guide, out, base_url):
        self.g, self.out, self.base = guide, out, base_url.rstrip("/") + "/"
        with open(os.path.join(SITE, "page.html"), encoding="utf-8") as f:
            self.template = f.read()
        self.head = guide.git.head() or "unknown"
        self.langs = [c for c in LANG_CODES if c == "en" or guide.chapters[c]]

    def t(self, lang, key, **kw):
        s = self.g.strings.get(lang, {}).get(key) or self.g.strings.get("en", {}).get(key) or key
        return s.format(**kw) if kw else s

    def write(self, rel, text):
        path = os.path.join(self.out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if rel.endswith(".html"):
            # The style and the script carry their content's hash in the address, so a browser (or a cache in
            # between) that kept the old ones for hours never shows a new page with an old script.
            for name, tag in self.asset_tags().items():
                text = text.replace(name + '"', name + "?v=" + tag + '"')
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def asset_tags(self):
        if not hasattr(self, "_asset_tags"):
            self._asset_tags = {}
            for name in ("guide.css", "guide.js"):
                with open(os.path.join(SITE, name), "rb") as f:
                    self._asset_tags[name] = hashlib.sha256(f.read()).hexdigest()[:10]
        return self._asset_tags

    def build(self):
        prepare_out(self.out)
        for name in ("guide.css", "guide.js"):
            shutil.copy(os.path.join(SITE, name), os.path.join(self.out, "assets", name))
        order = self.g.ordered()
        sitemap = []
        for lang in self.langs:
            index = []
            for k, en_ch in enumerate(order):
                ch = self.g.chapters[lang].get(en_ch.id)
                page, entry = self.chapter_page(lang, en_ch, ch, order, k)
                self.write(f"{lang}/{en_ch.id}.html", page)
                index.append(entry)
                if ch is not None and en_ch.meta.get("status") != "stub":
                    sitemap.append((lang, en_ch.id))
            self.write(f"{lang}/index.html", self.contents_page(lang, order))
            sitemap.append((lang, "index"))
            self.write(f"{lang}/search.js", "window.GUIDE_INDEX=" + json.dumps(index, ensure_ascii=False,
                                                                               separators=(",", ":")) + ";\n")
        self.write("index.html", self.root_page())
        self.write("sitemap-fragment.xml", self.sitemap(sitemap))
        print(f"codeguide: {len(order)} chapters, languages {', '.join(self.langs)}, in {self.out}")

    # pieces of a page

    def lang_switch(self, lang, cid):
        links = []
        for code, name in LANGS:
            if code not in self.langs:
                continue
            real = cid == "index" or self.g.chapters[code].get(cid) is not None or code == "en"
            cur = ' aria-current="true"' if code == lang else ""
            mark = "" if real else f' title="{esc(self.t(code, "fallback_short"))}"'
            links.append(f'<li><a href="../{code}/{cid}.html" hreflang="{code}" lang="{code}" '
                         f'data-lang="{code}"{cur}{mark}>{esc(name)}{"" if real else " *"}</a></li>')
        return (f'<nav class="langs" aria-label="{esc(self.t(lang, "language"))}"><ul>{"".join(links)}</ul></nav>')

    def theme_switch(self, lang):
        """The colour chooser: hidden until guide.js runs (it does nothing without it); CSS alone follows the system."""
        opts = "".join(f'<option value="{n}">{esc(self.t(lang, "theme_" + n))}</option>' for n in ("auto",) + THEMES)
        return (f'<div class="theme" hidden><label for="theme-pick" class="vh">{esc(self.t(lang, "theme_label"))}</label>'
                f'<select id="theme-pick" data-key="{THEME_KEY}">{opts}</select></div>')

    def sidebar(self, lang, order, current):
        groups = []
        for kind in KINDS:
            items = []
            for en_ch in order:
                if en_ch.meta.get("kind") != kind:
                    continue
                ch = self.g.chapters[lang].get(en_ch.id)
                title = (ch or en_ch).meta.get("title", en_ch.id)
                cur = ' aria-current="page"' if en_ch.id == current else ""
                tag = "" if ch or lang == "en" else ' <span class="en" lang="en">EN</span>'
                items.append(f'<li><a href="{en_ch.id}.html"{cur}>{esc(title)}</a>{tag}</li>')
            if items:
                groups.append(f'<h2>{esc(self.t(lang, "sec_" + kind))}</h2><ul>{"".join(items)}</ul>')
        return (f'<nav class="side" id="contents" aria-label="{esc(self.t(lang, "contents"))}">'
                f'<p class="side-home"><a href="index.html">{esc(self.t(lang, "contents"))}</a></p>'
                + "".join(groups) + "</nav>")

    def fill(self, lang, **v):
        page = self.template
        values = {
            "LANG": lang, "ASSETS": "../assets/", "SITE_NAME": esc(self.t(lang, "site_name")),
            "SKIP": esc(self.t(lang, "skip")), "CONTENTS_JUMP": esc(self.t(lang, "contents_jump")),
            "SEARCH_LABEL": esc(self.t(lang, "search_label")),
            "SEARCH_PLACEHOLDER": esc(self.t(lang, "search_placeholder")),
            "JS_STRINGS": esc(json.dumps({k: self.t(lang, k) for k in ("search_none", "search_count")},
                                         ensure_ascii=False)),
            "OSYR_HOME": esc(self.t(lang, "back_to_osyr")), "REPO": esc(self.t(lang, "repo")),
            "REPO_URL": REPO_URL, "BUILT": esc(self.t(lang, "built", commit=self.head)),
            "THEME_HEAD": THEME_HEAD, "THEME_SWITCH": self.theme_switch(lang),
            "ROBOTS": "", "ALTERNATES": "", "PREVNEXT": "", "FILES": "", "CHECKED": "", "ON_PAGE": "",
        }
        values.update(v)
        for k, val in values.items():
            page = page.replace(f"@@{k}@@", val)
        left = re.findall(r"@@[A-Z_]+@@", page)
        if left:
            raise SystemExit(f"codeguide: template placeholders not filled: {left}")
        return page

    def alternates(self, cid):
        out = []
        for code in self.langs:
            if code == "en" or cid == "index" or self.g.chapters[code].get(cid):
                out.append(f'<link rel="alternate" hreflang="{code}" href="{self.base}{code}/{cid}.html">')
        out.append(f'<link rel="alternate" hreflang="x-default" href="{self.base}en/{cid}.html">')
        return "\n".join(out)

    def chapter_page(self, lang, en_ch, ch, order, k):
        real = ch is not None
        stub = en_ch.meta.get("status") == "stub"
        src = ch if real else en_ch
        r = Renderer(self.g, lang, src, src.lang)
        body = r.blocks(src.doc.blocks)
        title = src.meta.get("title", en_ch.id)
        summary = src.meta.get("summary", "")
        kind = en_ch.meta.get("kind", "")
        intro = ""
        if not real:
            intro += (f'<p class="fallback" lang="{lang}">'
                      f'{esc(self.t(lang, "fallback", language=dict(LANGS)[lang]))}</p>')
        if stub:
            intro += f'<p class="fallback">{esc(self.t(lang, "stub_note"))}</p>'
        if kind == "journey" and en_ch.meta.get("pieces"):
            intro += (f'<h2 class="map-title">{esc(self.t(lang, "journey_pieces"))}</h2>'
                      + self.g.map_html(lang, highlight=set(en_ch.meta["pieces"])))
        files = en_ch.meta.get("files", [])
        files_html = ""
        if files:
            lis = []
            for f in files:
                kindp = path_kind(self.g.git, f) or "file"
                shown = shown_path(f.rstrip("/") + ("/" if kindp == "dir" else ""))
                extra = f' <span class="repo-path">{esc(f)}</span>' if shown != f else ""
                lis.append(f'<li><a href="{esc(github_url(f, kindp))}"><code>{esc(shown)}</code></a>{extra}</li>')
            files_html = (f'<section class="files" aria-labelledby="files-h"><h2 id="files-h">'
                          f'{esc(self.t(lang, "files_here"))}</h2><ul>{"".join(lis)}</ul></section>')
        commit = en_ch.meta.get("commit", "")
        date = self.g.git.commit_date(commit) if commit else None
        checked = esc(self.t(lang, "checked", commit=commit[:8], date=date or "?")) if commit else ""
        prev_ch = order[k - 1] if k > 0 else None
        next_ch = order[k + 1] if k + 1 < len(order) else None
        pn = []
        for c, key, cls in ((prev_ch, "prev", "prev"), (next_ch, "next", "next")):
            if c is None:
                continue
            t = (self.g.chapters[lang].get(c.id) or c).meta.get("title", c.id)
            pn.append(f'<a class="{cls}" href="{c.id}.html" rel="{key}"><span>{esc(self.t(lang, key))}</span>'
                      f"{esc(t)}</a>")
        on_page = [h for h in src.doc.headings if h[0] == 2]
        toc = ""
        if len(on_page) >= 3:
            lis = "".join(f'<li><a href="#{a}">{r.inline(t)}</a></li>' for _l, t, a, _e in on_page)
            toc = (f'<nav class="toc" aria-label="{esc(self.t(lang, "on_page"))}"><h2>'
                   f'{esc(self.t(lang, "on_page"))}</h2><ol>{lis}</ol></nav>')
        kind_label = esc(self.t(lang, "kind_" + kind)) if kind else ""
        art_lang = "" if real else ' lang="en"'
        article = (f'<article{art_lang}><header class="art-head"><p class="kind">{kind_label}</p>'
                   f'<h1>{esc(title)}</h1><p class="summary">{esc(summary)}</p></header>'
                   f'{intro}{toc}<div class="body">{body}</div></article>')
        page = self.fill(
            lang,
            TITLE=esc(f"{title} · {self.t(lang, 'site_name')}"), DESCRIPTION=esc(summary),
            CANONICAL=f"{self.base}{lang if real else 'en'}/{en_ch.id}.html",
            ALTERNATES=self.alternates(en_ch.id) if real else "",
            ROBOTS='<meta name="robots" content="noindex">' if not real or stub else "",
            TERM_PATH=esc(f"/osyr/code/{lang}/{en_ch.id}"), LANG_SWITCH=self.lang_switch(lang, en_ch.id),
            SIDEBAR=self.sidebar(lang, order, en_ch.id), MAIN=article, FILES=files_html,
            PREVNEXT=f'<nav class="prevnext" aria-label="{esc(self.t(lang, "prevnext"))}">{"".join(pn)}</nav>'
            if pn else "",
            CHECKED=checked)
        entry = {"u": f"{en_ch.id}.html", "t": title, "s": summary, "k": kind,
                 "h": [re.sub(r"`|\{\{[^}]*\}\}|\[\[|\]\]", "", t) for _l, t, _a, _e in src.doc.headings]}
        return page, entry

    def contents_page(self, lang, order):
        groups = []
        for kind in KINDS:
            items = []
            for en_ch in order:
                if en_ch.meta.get("kind") != kind:
                    continue
                ch = self.g.chapters[lang].get(en_ch.id)
                src = ch or en_ch
                tag = "" if ch or lang == "en" else ' <span class="en" lang="en">EN</span>'
                items.append(f'<li><a href="{en_ch.id}.html">{esc(src.meta.get("title", en_ch.id))}</a>{tag}'
                             f'<p{"" if ch or lang == "en" else " lang=en"}>{esc(src.meta.get("summary", ""))}</p></li>')
            if items:
                groups.append(f'<section><h2>{esc(self.t(lang, "sec_" + kind))}</h2><ul class="cards">'
                              f'{"".join(items)}</ul></section>')
        article = (f'<article><header class="art-head"><h1>{esc(self.t(lang, "index_title"))}</h1>'
                   f'<p class="summary">{esc(self.t(lang, "index_intro"))}</p></header>'
                   f'<div class="body">{"".join(groups)}</div></article>')
        return self.fill(lang, TITLE=esc(self.t(lang, "site_name")), DESCRIPTION=esc(self.t(lang, "index_intro")),
                         CANONICAL=f"{self.base}{lang}/index.html", ALTERNATES=self.alternates("index"),
                         TERM_PATH=esc(f"/osyr/code/{lang}/"), LANG_SWITCH=self.lang_switch(lang, "index"),
                         SIDEBAR=self.sidebar(lang, order, "index"), MAIN=article)

    def root_page(self):
        links = "".join(f'<li><a href="{c}/index.html" hreflang="{c}" lang="{c}" data-lang="{c}">{esc(n)}</a></li>'
                        for c, n in LANGS if c in self.langs)
        alts = "\n".join(f'<link rel="alternate" hreflang="{c}" href="{self.base}{c}/index.html">'
                         for c in self.langs)
        langs = json.dumps(self.langs)
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{esc(self.t("en", "site_name"))} · OSYR</title>
<meta name="description" content="{esc(self.t("en", "index_intro"))}">
<link rel="canonical" href="{self.base}">
{alts}
<link rel="alternate" hreflang="x-default" href="{self.base}en/index.html">
{THEME_HEAD}
<link rel="stylesheet" href="assets/guide.css">
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 116'%3E%3Cpolygon points='50,4 92,30 92,86 50,112 8,86 8,30' fill='%23001100' stroke='%2300ff00' stroke-width='8'/%3E%3Ccircle cx='50' cy='58' r='16' fill='%2300ff00' opacity='0.9'/%3E%3C/svg%3E">
<script>
(function(){{var have={langs},want=[];try{{var s=localStorage.getItem("osyr-code-lang");if(s)want.push(s)}}catch(e){{}}
(navigator.languages||[navigator.language||"en"]).forEach(function(l){{want.push(String(l).slice(0,2).toLowerCase())}});
for(var i=0;i<want.length;i++){{if(have.indexOf(want[i])>=0){{location.replace(want[i]+"/index.html");return}}}}
location.replace("en/index.html")}})();
</script>
</head>
<body class="root">
<main class="screen root-screen">
<div class="term-bar"><span class="term-title">osyr@ccmai — /osyr/code</span></div>
<div class="root-body">
<h1>&gt; {esc(self.t("en", "site_name"))}</h1>
<p>{esc(self.t("en", "choose_language"))}</p>
<ul class="root-langs">{links}</ul>
</div>
</main>
<script src="assets/guide.js"></script>
</body>
</html>
"""

    def sitemap(self, pages):
        out = ["<!-- OSYR code guide: <url> entries for the main sitemap of ccmai.org (its <urlset> must declare",
               '     xmlns:xhtml="http://www.w3.org/1999/xhtml"). Only real translations are listed. -->']
        for lang, cid in pages:
            alts = "".join(f'<xhtml:link rel="alternate" hreflang="{c}" href="{self.base}{c}/{cid}.html"/>'
                           for c in self.langs if c == "en" or cid == "index" or self.g.chapters[c].get(cid))
            out.append(f"<url><loc>{self.base}{lang}/{cid}.html</loc>{alts}</url>")
        return "\n".join(out) + "\n"


def prepare_out(out):
    """An empty output folder: a new one, or one this builder made before (its marker file inside)."""
    if os.path.exists(out):
        if not os.path.isdir(out):
            raise SystemExit(f"codeguide: {out} is not a folder")
        if os.listdir(out) and not os.path.exists(os.path.join(out, MARKER)):
            raise SystemExit(f"codeguide: {out} is not empty and was not made by this builder: not touched")
        for name in os.listdir(out):
            p = os.path.join(out, name)
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
            else:
                os.unlink(p)
    os.makedirs(os.path.join(out, "assets"), exist_ok=True)
    with open(os.path.join(out, MARKER), "w") as f:
        f.write("made by scripts/codeguide-build.py: emptied at every build\n")


# --- the map and the command index, as HTML ------------------------------------------------------------------------

def _map_html(self, lang, highlight=None):
    _ch, layers = self.map_layers(lang)
    if not layers:
        return ""
    s = self.strings.get(lang, {})
    s_en = self.strings.get("en", {})
    label = s.get("map_label") or s_en.get("map_label", "Map")
    rows = []
    for name, boxes, _ln in layers:
        lis = []
        for kind, v in boxes:
            if kind == "text":
                lis.append(f'<li><span class="box plain">{esc(v)}</span></li>')
                continue
            en_ch = self.english(v)
            if en_ch is None:
                continue
            ch = self.chapters[lang].get(v) or en_ch
            short = ch.meta.get("short") or en_ch.meta.get("short") or v
            hl = " hl" if highlight and v in highlight else ""
            lis.append(f'<li><a class="box{hl}" href="{v}.html" data-sum="{esc(ch.meta.get("summary", ""))}">'
                       f"{esc(short)}</a></li>")
        rows.append(f'<li class="layer"><span class="layer-name">{esc(name)}</span><ul class="boxes">'
                    f'{"".join(lis)}</ul></li>')
    cls = "map has-hl" if highlight else "map"
    hint = s.get("map_hint") or s_en.get("map_hint", "")
    return (f'<figure class="{cls}" aria-label="{esc(label)}"><ol class="layers">{"".join(rows)}</ol>'
            f'<figcaption class="map-cap">{esc(hint)}</figcaption></figure>')


def _commands_html(self, lang):
    s = lambda k: self.strings.get(lang, {}).get(k) or self.strings.get("en", {}).get(k, k)  # noqa: E731
    rows = self.commands or []
    tops = [r for r in rows if " " not in r["cmd"]]
    jump = " ".join(f'<a href="#cmd-{esc(r["cmd"])}"><code>{esc(r["cmd"])}</code></a>' for r in tops)
    out = [f'<p class="cmd-jump">{jump}</p>']
    help_lang = "" if lang == "en" else ' lang="en"'
    for top in tops:
        group = [top] + [r for r in rows if r["cmd"].startswith(top["cmd"] + " ")]
        trs = []
        for r in group:
            depth = r["cmd"].count(" ")
            what = esc(r["help"]) if r["help"] else ""
            if r["hidden"]:
                what = f'<span class="internal">{esc(s("cmd_internal"))}</span> ' + what
            mod = (f'<a href="{esc(github_url(r["file"], "file"))}"><code>{esc(shown_path(r["file"]))}</code></a>'
                   if r["file"] else "")
            cid = self.chapter_of_command(r["cmd"])
            chap = ""
            if cid:
                t = (self.chapters[lang].get(cid) or self.english(cid)).meta.get("title", cid)
                chap = f'<a href="{cid}.html">{esc(t)}</a>'
            trs.append(f'<tr class="d{depth}"><td><code>osyr {esc(r["cmd"])}</code></td><td{help_lang}>{what}</td>'
                       f"<td>{mod}</td><td>{chap}</td></tr>")
        out.append(f'<h2 id="cmd-{esc(top["cmd"])}"><code>osyr {esc(top["cmd"])}</code></h2>'
                   f'<div class="table" tabindex="0"><table class="cmds"><thead><tr><th>{esc(s("cmd_command"))}</th>'
                   f'<th>{esc(s("cmd_what"))}</th><th>{esc(s("cmd_module"))}</th><th>{esc(s("cmd_chapter"))}</th>'
                   f'</tr></thead><tbody>{"".join(trs)}</tbody></table></div>')
    if self.apps:
        cid = "falken-apps" if self.english("falken-apps") else None
        trs = "".join(f'<tr><td><code>osyr {esc(n)}</code></td><td{help_lang}>{esc(d[:160])}</td></tr>'
                      for n, d in self.apps)
        more = (f' <a href="{cid}.html">{esc((self.chapters[lang].get(cid) or self.english(cid)).meta["title"])}</a>'
                if cid else "")
        out.append(f'<h2 id="cmd-apps">{esc(s("cmd_apps"))}</h2><p>{esc(s("cmd_apps_intro"))}{more}</p>'
                   f'<div class="table" tabindex="0"><table class="cmds"><thead><tr><th>{esc(s("cmd_command"))}</th>'
                   f'<th>{esc(s("cmd_what"))}</th></tr></thead><tbody>{trs}</tbody></table></div>')
    return "\n".join(out)


Guide.map_html = _map_html
Guide.commands_html = _commands_html


# --- reports -------------------------------------------------------------------------------------------------------

def report_translations(g):
    en = g.ordered()
    if not en:
        return
    print("translations (chapters per language):")
    for code, name in LANGS[1:]:
        have = [c.id for c in en if c.id in g.chapters[code]]
        missing = len(en) - len(have)
        print(f"  {code} {name:10} {len(have):3} of {len(en)}" + (f"  ({missing} in English)" if missing else ""))


def report_stats(g):
    print(f"{'chapter':34} " + " ".join(f"{c:>6}" for c in LANG_CODES))
    for en_ch in g.ordered():
        cells = []
        for code in LANG_CODES:
            ch = g.chapters[code].get(en_ch.id)
            cells.append(f"{words_of(ch):6}" if ch else f"{'-':>6}")
        print(f"{en_ch.id:34} " + " ".join(cells))


CODE_DIRS = (OVERLAY + "usr/bin/", OVERLAY + "usr/lib/osyr/", OVERLAY + "etc/systemd/", OVERLAY + "etc/pam.d/",
             OVERLAY + "usr/lib/systemd/", "package/", "scripts/", "sfu/", "board/osyr/", "configs/")


def report_coverage(g):
    if g.git.tracked is None:
        print("coverage: needs git")
        return
    listed = set()
    for ch in g.chapters["en"].values():
        for f in ch.meta.get("files", []):
            listed.add(f.rstrip("/"))
    def covered(path):
        parts = path.split("/")
        return any("/".join(parts[:i]) in listed for i in range(1, len(parts) + 1))
    code = sorted(f for f in g.git.tracked if f.startswith(CODE_DIRS) and "__pycache__" not in f
                  and not f.startswith(OVERLAY + "usr/lib/falken/apps/") and not f.endswith(".md"))
    lost = [f for f in code if not covered(f)]
    print(f"coverage: {len(code) - len(lost)} of {len(code)} code files are listed by a chapter")
    for f in lost:
        print("  not listed:", f)


# --- main ----------------------------------------------------------------------------------------------------------

def main(argv=None):
    global CONTENT
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "codeguide"))
    ap.add_argument("--base-url", default=BASE_URL)
    ap.add_argument("--content", default=DEFAULT_CONTENT, help=argparse.SUPPRESS)   # (tests: another content folder)
    ap.add_argument("--check", action="store_true", help="validate only; write nothing")
    ap.add_argument("--strict", action="store_true", help="warnings count as errors")
    ap.add_argument("--stats", action="store_true", help="words per chapter and language")
    ap.add_argument("--coverage", action="store_true", help="code files no chapter lists")
    o = ap.parse_args(argv)
    CONTENT = os.path.abspath(o.content)
    probs = Problems()
    g = Guide(probs, Git(ROOT))
    if not g.git.ok:
        probs.warn(None, 0, "git not available: tracked files, commits and changes are not checked")
    g.load()
    g.check()
    g.load_commands()
    g.check_commands_covered()
    g.stale()
    # Every page rendered once in its own language (and every fallback copy), so that every link is checked
    for lang in LANG_CODES:
        for ch in g.chapters[lang].values():
            Renderer(g, lang, ch, lang).blocks(ch.doc.blocks)
    for w in probs.warnings:
        print("warning:", w)
    for e in probs.errors:
        print("error:", e)
    report_translations(g)
    if o.stats:
        report_stats(g)
    if o.coverage:
        report_coverage(g)
    bad = bool(probs.errors) or (o.strict and bool(probs.warnings))
    print(f"codeguide: {len(probs.errors)} errors, {len(probs.warnings)} warnings")
    if bad:
        return 1
    if not o.check:
        before = len(probs.errors)
        Site(g, os.path.abspath(o.out), o.base_url).build()
        if len(probs.errors) > before:
            for e in probs.errors[before:]:
                print("error:", e)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
