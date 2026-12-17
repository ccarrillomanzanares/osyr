#!/usr/bin/env python3
"""The code guide's builder (scripts/codeguide-build.py, codeguide/README.md): the front matter, the Markdown subset,
the checked links ([[chapter]], {{file:path#symbol}}), translations and their English fallback, the map, and the site
it writes. Chapters are made in a temporary folder (--content); the file links point at real files of this tree."""
import contextlib
import importlib.util
import io
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
spec = importlib.util.spec_from_file_location("codeguide_build", os.path.join(ROOT, "scripts", "codeguide-build.py"))
cg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cg)

COMMIT = "1bdfbf54"
CLI = "board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py"


def chapter(cid, body="Text.", kind="piece", order=10, extra="", short="Short", title=None, files=None, commit=COMMIT):
    files = [CLI] if files is None else files
    fm = [f"id: {cid}", f"title: {title or cid.title()}", f"summary: About {cid}.", f"order: {order}", f"kind: {kind}"]
    if short and kind == "piece":
        fm.append(f"short: {short}")
    if files:
        fm.append("files:")
        fm += [f"  - {f}" for f in files]
    fm.append(f"commit: {commit}")
    return "---\n" + "\n".join(fm) + ("\n" + extra if extra else "") + "\n---\n\n" + body + "\n"


def translation(cid, body="Texto.", title="Título", extra=""):
    return f"---\nid: {cid}\ntitle: {title}\nshort: Corto\nsummary: Sobre {cid}.\ncommit: {COMMIT}\n{extra}---\n\n{body}\n"


BASE = {"en/alpha": chapter("alpha", "## Part {#part}\n\nSee [[beta]]."),
        "en/beta": chapter("beta", "Back to [[alpha#part]].", order=20)}


def run(files, *args, out=None):
    """(exit code, what it printed, output folder) for a content folder made of files {lang/id: text}."""
    with tempfile.TemporaryDirectory() as d:
        content = os.path.join(d, "content")
        for key, text in files.items():
            os.makedirs(os.path.join(content, os.path.dirname(key)), exist_ok=True)
            with open(os.path.join(content, key + ".md"), "w") as f:
                f.write(text)
        target = out or os.path.join(d, "site")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            try:
                rc = cg.main(["--content", content, "--out", target, *args])
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else 1
                print(e)
        pages = {}
        if os.path.isdir(target) and out is None:
            for top, _dirs, names in os.walk(target):
                for n in names:
                    p = os.path.join(top, n)
                    with open(p, encoding="utf-8", errors="replace") as f:
                        pages[os.path.relpath(p, target)] = f.read()
        return rc, buf.getvalue(), pages


def errors(files):
    rc, out, _ = run(files, "--check")
    return rc, [l for l in out.splitlines() if l.startswith("error:")]


def has_error(files, pattern):
    rc, errs = errors(files)
    return rc == 1 and any(re.search(pattern, e) for e in errs)


def with_body(body, **kw):
    return dict(BASE, **{"en/alpha": chapter("alpha", "## Part {#part}\n\n" + body, **kw)})


def render(body):
    """The HTML of alpha's body after a full build."""
    rc, _out, pages = run(with_body(body))
    page = pages.get("en/alpha.html", "")
    m = re.search(r'<div class="body">(.*?)</div></article>', page, re.S)
    return rc, m.group(1) if m else ""


def built(files):
    rc, _out, pages = run(files)
    return rc == 0, pages


# --- cases ------------------------------------------------------------------------------------------------------

def the_real_guide_checks():
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cg.main(["--check"])
    return rc == 0, buf.getvalue()[-400:]


def inline_subset():
    rc, h = render("`a<b>` **bold** *it* [site](https://ccmai.org/) {{file:" + CLI + "}} "
                   "{{file:" + CLI + "#build_parser}} {{dir:scripts}} [[beta]] [[beta|the other]]")
    return rc == 0 and all(x in h for x in (
        "<code>a&lt;b&gt;</code>", "<strong>bold</strong>", "<em>it</em>", 'href="https://ccmai.org/"',
        "<code>/usr/lib/osyr/osyr/cli.py</code>", "(<code>build_parser</code>)",
        f"https://github.com/ccarrillomanzanares/osyr/blob/main/{CLI}",
        "https://github.com/ccarrillomanzanares/osyr/tree/main/scripts",
        '<a class="xref" href="beta.html">Beta</a>', '<a class="xref" href="beta.html">the other</a>'))


def html_is_escaped():
    rc, h = render("<script>alert(1)</script> & done")
    return rc == 0 and "<script>alert" not in h and "&lt;script&gt;" in h and "&amp; done" in h


def blocks_render():
    body = ("- one\n- two\n  - nested\n- three\n\n1. first\n2. second\n\n| A | B |\n| --- | ---: |\n| `x` | 2 |\n\n"
            "```sh\necho <hi>\n```\n\n:::why\nBecause.\n:::\n\n:::note\n- in a note\n:::")
    rc, h = render(body)
    return rc == 0 and all(x in h for x in (
        "<ul><li>one</li><li>two<ul><li>nested</li></ul></li><li>three</li></ul>", "<ol><li>first</li>",
        "<th>A</th>", '<td class="right">2</td>', '<code class="lang-sh">echo &lt;hi&gt;</code>',
        '<aside class="callout why">', "<p>Because.</p>", '<aside class="callout note">', "<li>in a note</li>"))


def ordered_list_start():
    rc, h = render("3. third\n4. fourth")
    return rc == 0 and '<ol start="3">' in h


def headings_and_anchors():
    rc, h = render("### Sub part\n\n#### Deeper {#deep}")
    return rc == 0 and '<h2 id="part">' in h and '<h3 id="sub-part">' in h and '<h4 id="deep">' in h


CASES_ERRORS = [
    ("missing-file", "{{file:no/such/file.py}}", r"not a tracked file"),
    ("file-is-a-dir", "{{file:scripts}}", r"that is a dir"),
    ("dir-is-a-file", "{{dir:" + CLI + "}}", r"that is a file"),
    ("symbol-not-there", "{{file:" + CLI + "#no_such_function}}", r"does not appear"),
    ("symbol-not-defined", "{{file:" + CLI + "#argparse}}", r"not defined there"),
    ("path-escapes", "{{file:../etc/passwd}}", r"not a tracked file"),
    ("unknown-chapter", "[[gamma]]", r"no such chapter"),
    ("anchor-not-explicit", "[[beta#back-to]]", r"no explicit anchor"),
    ("http-link", "[x](http://example.com/)", r"only https://"),
    ("javascript-link", "[x](javascript:alert(1))", r"only https://"),
    ("stray-brackets", "a [[Bad Link]] here", r"starts a chapter link"),
    ("title-heading", "# Title", r"no '# ' heading"),
    ("deep-heading", "##### Five", r"down to '#### '"),
    ("unclosed-fence", "```\ncode", r"not closed"),
    ("unclosed-callout", ":::note\ntext", r"not closed"),
    ("unknown-callout", ":::tip\ntext\n:::", r"unknown block"),
    ("nested-callout", ":::note\n:::why\nx\n:::\n:::", r"inside another"),
    ("table-cells", "| A | B |\n| --- | --- |\n| 1 |", r"has 1 cells, the header 2"),
    ("table-separator", "| A | B |\n| 1 | 2 |", r"separator row"),
    ("quote", "> quoted", r"quotes"),
    ("image", "![x](https://ccmai.org/a.png)", r"images"),
    ("bad-anchor", "## Bad {#Bad_Anchor}", r"lowercase letters"),
    ("twice-anchor", "## Again {#part}", r"used twice"),
]


def error_case(body, pattern):
    return lambda: has_error(with_body(body), pattern)


def front_matter_errors():
    checks = [
        (dict(BASE, **{"en/alpha": BASE["en/alpha"].replace("kind: piece", "kind: piece\ncolour: red")}),
         r"unknown front matter field 'colour'"),
        (dict(BASE, **{"en/alpha": BASE["en/alpha"].replace("id: alpha", "id: other")}), r"id must be the file"),
        (dict(BASE, **{"en/alpha": BASE["en/alpha"].replace("kind: piece", "kind: essay")}), r"kind is one of"),
        (dict(BASE, **{"en/alpha": chapter("alpha", "## Part {#part}", files=[])}), r"lists the files"),
        (dict(BASE, **{"en/alpha": chapter("alpha", "## Part {#part}", files=["nope/x.py"])}), r"files: 'nope/x.py'"),
        (dict(BASE, **{"en/alpha": chapter("alpha", "## Part {#part}", short="")}), r"needs 'short'"),
        (dict(BASE, **{"en/alpha": chapter("alpha", "## Part {#part}", commit="zzz")}), r"hex digits"),
        (dict(BASE, **{"en/alpha": chapter("alpha", "## Part {#part}", commit="0000000")}), r"not a commit"),
        (dict(BASE, **{"en/alpha": chapter("alpha", "## Part {#part}", title="x" * 100)}), r"at most 90"),
        (dict(BASE, **{"en/alpha": chapter("alpha", "## Part {#part}", extra="status: done")}), r"status is"),
        (dict(BASE, **{"en/alpha": chapter("alpha", "## Part {#part}", extra="commands: [nosuch]")}),
         r"'osyr nosuch' is not a command"),
        (dict(BASE, **{"en/alpha": chapter("alpha", "## Part {#part}", kind="journey",
                                           extra="pieces: [nothere]")}), r"not a piece chapter"),
        (dict(BASE, **{"en/alpha": "no front matter\n"}), r"starts with front matter"),
        (dict(BASE, **{"en/alpha": BASE["en/alpha"].replace("See", "a\tb")}), r"tabs"),
    ]
    bad = [p for files, p in checks if not has_error(files, p)]
    return not bad, bad


def translation_rules():
    checks = [
        (dict(BASE, **{"es/gamma": translation("gamma")}), r"no English chapter 'gamma'"),
        (dict(BASE, **{"es/alpha": translation("alpha", "## Parte")}), r"missing \{#part\}"),
        (dict(BASE, **{"es/alpha": translation("alpha", "## Parte {#part}", extra="kind: journey\n")}),
         r"'kind' must be the English"),
        (dict(BASE, **{"xx/alpha": translation("alpha", "## Parte {#part}")}), r"unknown language folder"),
    ]
    bad = [p for files, p in checks if not has_error(files, p)]
    ok_rc, errs = errors(dict(BASE, **{"es/alpha": translation("alpha", "## Parte {#part}\n\nVer [[beta]].")}))
    return not bad and ok_rc == 0, (bad, errs)


def site_with_translation():
    files = dict(BASE, **{"es/alpha": translation("alpha", "## Parte {#part}\n\nVer [[beta]] y [[alpha#part]].")})
    ok, pages = built(files)
    es_alpha, es_beta, en_alpha = pages.get("es/alpha.html", ""), pages.get("es/beta.html", ""), pages.get(
        "en/alpha.html", "")
    sitemap = pages.get("sitemap-fragment.xml", "")
    checks = {
        "es page": '<html lang="es">' in es_alpha and "<h1>Título</h1>" in es_alpha,
        "es links stay in es": 'href="beta.html">Beta</a>' in es_alpha and 'href="alpha.html#part"' in es_alpha,
        "fallback marked": 'class="fallback"' in es_beta and '<article lang="en">' in es_beta,
        "fallback noindex": 'content="noindex"' in es_beta and 'content="noindex"' not in es_alpha,
        "fallback canonical is English": 'href="https://ccmai.org/osyr/code/en/beta.html"' in es_beta,
        "hreflang": 'hreflang="es" href="https://ccmai.org/osyr/code/es/alpha.html"' in en_alpha,
        "no hreflang to a fallback": 'hreflang="es" href="https://ccmai.org/osyr/code/es/beta.html"' not in pages.get(
            "en/beta.html", ""),
        "switch": 'href="../es/alpha.html"' in en_alpha and 'href="../en/alpha.html"' in es_alpha,
        "switch marks the fallback": "Español *</a>" in pages.get("en/beta.html", ""),
        "only languages with chapters": "fr/index.html" not in pages and 'hreflang="fr"' not in en_alpha,
        "sitemap": "es/alpha.html</loc>" in sitemap and "es/beta.html</loc>" not in sitemap,
        "search index": pages.get("es/search.js", "").startswith("window.GUIDE_INDEX=") and "Título" in pages.get(
            "es/search.js", ""),
        "root picks the language": '"en", "es"' in pages.get("index.html", "") and "localStorage" in pages.get(
            "index.html", ""),
        "assets": "assets/guide.css" in pages and "assets/guide.js" in pages,
        "files box": "Files explained here" in en_alpha and "/usr/lib/osyr/osyr/cli.py" in en_alpha,
        "prev/next": 'rel="next"' in en_alpha and 'rel="prev"' in pages.get("en/beta.html", ""),
        "no placeholder left": "@@" not in en_alpha + es_alpha,
    }
    bad = [k for k, v in checks.items() if not v]
    return ok and not bad, bad


def stub_pages():
    files = dict(BASE, **{"en/beta": chapter("beta", "Back to [[alpha#part]].", order=20, extra="status: stub")})
    rc, out, pages = run(files)
    beta = pages.get("en/beta.html", "")
    return (rc == 0 and "not written yet (status: stub)" in out and 'content="noindex"' in beta
            and "en/beta.html</loc>" not in pages.get("sitemap-fragment.xml", ""))


def map_and_journey():
    body = ':::map\nTop | alpha, "plain, with a comma"\nBottom | beta\n:::'
    files = {"en/start": chapter("start", body, kind="overview", order=1),
             "en/alpha": BASE["en/alpha"], "en/beta": BASE["en/beta"],
             "en/trip": chapter("trip", "Steps.", kind="journey", order=300, extra="pieces: [beta]")}
    ok, pages = built(files)
    start, trip = pages.get("en/start.html", ""), pages.get("en/trip.html", "")
    return (ok and '<span class="box plain">plain, with a comma</span>' in start
            and '<a class="box" href="alpha.html"' in start and 'class="map has-hl"' in trip
            and '<a class="box hl" href="beta.html"' in trip and '<a class="box" href="alpha.html"' in trip)


def map_errors():
    files = {"en/start": chapter("start", ":::map\nTop | alpha, nothere\n:::", kind="overview", order=1),
             "en/alpha": BASE["en/alpha"], "en/beta": BASE["en/beta"]}
    return has_error(files, r"map: 'nothere' is not a piece")


def commands_index():
    files = dict(BASE, **{"en/alpha": chapter("alpha", "## Part {#part}\n\n:::commands\n:::",
                                              extra="commands: [people, ai local]")})
    ok, pages = built(files)
    h = pages.get("en/alpha.html", "")
    row = re.search(r"<tr class=\"d1\"><td><code>osyr people add</code></td>.*?</tr>", h)
    return (ok and row is not None and "people.py" in row.group(0) and 'href="alpha.html"' in row.group(0)
            and 'id="cmd-ai"' in h and "osyr ai local get" in h and "Falken applications" in h
            and "<code>osyr notes</code>" in h)


def output_folder_is_guarded():
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "precious.txt"), "w").close()
        rc, out, _ = run(BASE, out=d)
        kept = os.path.exists(os.path.join(d, "precious.txt"))
    return rc != 0 and kept and "not touched" in out


def check_writes_nothing():
    with tempfile.TemporaryDirectory() as d:
        target = os.path.join(d, "site")
        rc, _out, _ = run(BASE, "--check", out=target)
        return rc == 0 and not os.path.exists(target)


def symbols_by_language():
    ok = all(cg.symbol_defined(p, s) is None for p, s in (
        (CLI, "build_parser"), ("board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py", "Homekey.cmd_open"),
        ("package/osyr-pam-home/src/pam_osyr_home.c", "pam_sm_open_session"),
        ("board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty", "close_home")))
    return ok and cg.symbol_defined(CLI, "Parser.nothing") is not None


def shown_paths():
    return (cg.shown_path("board/osyr/rootfs-overlay/etc/pam.d/greetd") == "/etc/pam.d/greetd"
            and cg.shown_path("scripts/publish.sh") == "scripts/publish.sh"
            and cg.shown_path("board/osyr/rootfs-overlay/usr/lib/falken/") == "/usr/lib/falken/")


def stale_ignores_guide_content():
    """A chapter that lists codeguide/ (tests-and-bench) is not warned about for edits of the chapters themselves."""
    pure = cg.not_guide_content(["codeguide/content/en/updates.md", "codeguide/site/page.html", "",
                                 "scripts/codeguide-build.py", "codeguide/content/es/glossary.md"])
    git = cg.Git(ROOT)
    real = git.changed_since(COMMIT, ["codeguide"]) if git.ok else []
    return (pure == ["codeguide/site/page.html", "scripts/codeguide-build.py"]
            and real is not None and not any(p.startswith("codeguide/content/") for p in real)), real


def translation_staleness():
    """The translation check sees a change of the English chapter file itself (codeguide/content/ is not filtered
    there), the English chapter's own file list still ignores the guide's chapters."""
    import subprocess
    import types
    rel = "codeguide/content/en/x.md"
    with tempfile.TemporaryDirectory() as d:
        def git(*a):
            return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                  capture_output=True, text=True, check=True).stdout.strip()

        def commit(text, name=rel):
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            with open(os.path.join(d, name), "w") as f:
                f.write(text)
            git("add", name)
            git("commit", "-q", "-m", "c")
            return git("rev-parse", "--short=8", "HEAD")

        git("init", "-q")
        code = commit("code\n", "src.py")             # a code commit, before the English file exists
        first = commit("one\n")                       # the English text, first version
        git_ = cg.Git(d)
        guide = types.SimpleNamespace(git=git_)

        def stale(tr_commit, en_commit):
            ch = types.SimpleNamespace(meta={"commit": tr_commit})
            src = types.SimpleNamespace(meta={"commit": en_commit}, path=os.path.join(cg.ROOT, rel))
            return cg.Guide.translation_stale(guide, ch, src)

        current = stale(first, first) is False            # translation made against the current English file
        before_file = stale(code, code) is False          # code commit older than the file, English checked there
        second = commit("two\n")                         # English text edited afterwards
        git_ = guide.git = cg.Git(d)
        older = stale(first, second) is True              # translation older than the English edit: warning
        new_again = stale(second, second) is False        # translation updated: none
        # the English chapter's own "files changed since" ignores codeguide/content/, with the filter off it shows
        ignored = git_.changed_since(first, [rel]) == []
        shown = git_.changed_since(first, [rel], with_guide=True) == [rel]
        src2 = commit("x = 2\n", "src.py")
        git_ = cg.Git(d)
        mixed = git_.changed_since(first, ["src.py", rel]) == ["src.py"]
    res = dict(current=current, before_file=before_file, older=older, new_again=new_again, ignored=ignored,
               shown=shown, mixed=mixed)
    return all(res.values()), res


# --- colour themes ---------------------------------------------------------------------------------------------

THEME_NAMES = ("dark", "light", "contrast", "classic")
SITE = os.path.join(ROOT, "codeguide", "site")


def css_palettes():
    """({theme: {variable: colour}} of the four named blocks, the light and contrast blocks of the system's choice)."""
    css = open(os.path.join(SITE, "guide.css"), encoding="utf-8").read()

    def block(selector):
        m = re.search(re.escape(selector) + r"\{([^}]*)\}", css)
        return dict(re.findall(r"--([a-z0-9]+):([^;]+);", m.group(1))) if m else {}
    named = {n: block(f':root[data-theme="{n}"]') for n in THEME_NAMES}
    m0 = re.search(r":root\{\s*color-scheme:dark;([^}]*)\}", css)
    system = {"dark": dict(re.findall(r"--([a-z0-9]+):([^;]+);", m0.group(1))) if m0 else {}}
    # the two @media blocks hold one :root:not([data-theme]) each: light first, then contrast
    both = re.findall(r":root:not\(\[data-theme\]\)\{([^}]*)\}", css)
    system["light"] = dict(re.findall(r"--([a-z0-9]+):([^;]+);", both[0])) if both else {}
    system["contrast"] = dict(re.findall(r"--([a-z0-9]+):([^;]+);", both[1])) if len(both) > 1 else {}
    return named, system, css


def lum(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a, b):
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def theme_contrast_table():
    """[(theme, pair, ratio, needed)] for every text/surface pair; the failures are those below needed."""
    named, _system, _css = css_palettes()
    rows = []
    for name, v in named.items():
        if not v:
            continue
        text_need = 7.0 if name == "contrast" else 4.5
        surfaces = ("panel", "well", "hover", "box", "boxhl")
        for fg in ("text", "bright", "muted", "link", "linkv"):
            for bg in surfaces:
                rows.append((name, f"{fg} on {bg}", ratio(v[fg], v[bg]), text_need))
        rows.append((name, "warn on warnbg", ratio(v["warn"], v["warnbg"]), text_need))
        rows.append((name, "warn on panel", ratio(v["warn"], v["panel"]), text_need))
        rows.append((name, "text on bg", ratio(v["text"], v["bg"]), text_need))
        # lines and focus rings you must see: 3:1 (the classic green's borders are the guide's first look, kept
        # exactly: its decorative lines stay under 3:1 and the focus ring and every text pair are checked)
        for bg in ("panel", "well"):
            rows.append((name, f"focus on {bg}", ratio(v["focus"], v[bg]), 3.0))
            if name != "classic":
                rows.append((name, f"line on {bg}", ratio(v["line"], v[bg]), 3.0))
    return rows


def themes_contrast():
    rows = theme_contrast_table()
    bad = [f"{t}: {p} {r:.2f} < {n}" for t, p, r, n in rows if r < n]
    seen = {t for t, *_ in rows}
    return not bad and seen == set(THEME_NAMES) and len(rows) > 80, bad or sorted(seen)


def themes_in_css():
    named, system, css = css_palettes()
    keys = set(named["dark"])
    checks = {
        "four named blocks, same variables": all(set(named[n]) == keys for n in THEME_NAMES) and len(keys) >= 20,
        "system light equals light": system["light"] == named["light"],
        "system contrast equals contrast": system["contrast"] == named["contrast"],
        "default root equals dark": all(system["dark"].get(k) == named["dark"][k] for k in keys if k != "mono"),
        "the system's light in a media query": "@media (prefers-color-scheme:light)" in css,
        "prefers-contrast more": "@media (prefers-contrast:more)" in css,
        "classic is the old look": named["classic"]["panel"] == "#001100" and named["classic"]["bright"] == "#00ff00"
                                  and named["classic"]["line"] == "#006400" and named["classic"]["text"] == "#22cc22",
        "desktop colours": named["dark"]["panel"] == "#12161e" and named["light"]["panel"] == "#faf9f5"
                           and named["dark"]["text"] == "#e4e8ef" and named["light"]["text"] == "#1f1e1d",
        "print follows no theme": "@media print{" in css and "--panel:#fff" in css,
    }
    # no hard-coded colour outside the palettes and the print block
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    body = re.sub(r":root[^{]*\{[^}]*\}", "", body)
    body = body[:body.index("@media print")] + body[body.index("@media print"):].split("}}", 1)[-1]
    stray = re.findall(r"#[0-9a-fA-F]{3,6}\b|rgba?\(", body)
    checks["no stray colour"] = not stray
    bad = [k for k, v in checks.items() if not v]
    return not bad, bad or stray


def theme_chooser_site():
    files = dict(BASE, **{"es/alpha": translation("alpha", "## Parte {#part}\n\nTexto.")})
    ok, pages = built(files)
    page, es = pages.get("en/alpha.html", ""), pages.get("es/alpha.html", "")
    head = page.split("</head>")[0]
    root = pages.get("index.html", "")
    js = pages.get("assets/guide.js", "")
    script = re.search(r"<script>(\(function\(\)\{try\{var t=localStorage.*?)</script>", head, re.S)
    checks = {
        "head script before the stylesheet": bool(script) and head.index("osyr-code-theme") < head.index("guide.css"),
        "script reads the key and the four names": bool(script) and all(
            f't==="{n}"' in script.group(1) for n in THEME_NAMES),
        "tolerates private mode": bool(script) and "catch(e){}" in script.group(1),
        "color-scheme": '<meta name="color-scheme" content="dark light">' in head,
        "theme-color for both schemes": head.count('<meta name="theme-color"') == 2 and "(prefers-color-scheme: light)" in head,
        "root page has it too": "osyr-code-theme" in root and "color-scheme" in root,
        "chooser hidden until the script": '<div class="theme" hidden>' in page and 'id="theme-pick"' in page,
        "five entries": page.count('<option value="') == 5 and 'value="auto"' in page,
        "accessible name": '<label for="theme-pick" class="vh">Colours</label>' in page,
        "translated": "<option value=\"dark\">Oscuro</option>" in es and ">Colores</label>" in es,
        "chooser after the language switch": page.index('class="langs"') < page.index('class="theme"'),
        "js remembers": "removeItem" in js and "setItem" in js and "data-theme" in js,
        "no inline colour in the logo": 'fill="#00' not in page and 'stroke="#00' not in page,
        "no external resource": not re.search(r'(src|href)="https?://(?!github\.com|ccmai\.org)', page),
    }
    bad = [k for k, v in checks.items() if not v]
    return ok and not bad, bad


def theme_strings():
    import json
    s = json.load(open(os.path.join(SITE, "strings.json"), encoding="utf-8"))
    keys = ("theme_label", "theme_auto", "theme_dark", "theme_light", "theme_contrast", "theme_classic")
    langs = ("en", "es", "ca", "fr", "de", "it", "pt")
    bad = [f"{l}.{k}" for l in langs for k in keys if not s.get(l, {}).get(k, "").strip()]
    labels = [tuple(s[l][k] for k in keys[1:]) for l in langs]
    return not bad and len(set(labels)) == 7, bad or labels


def theme_script_hash():
    """The head script's CSP hash is stable: any change of the script changes it (the deployment lists it if a policy
    is ever added to /osyr/); this just checks the builder's script is one self-contained statement."""
    s = cg.THEME_SCRIPT
    return s.startswith("(function(){") and s.endswith("})();") and "\n" not in s and "http" not in s, s


CASES = [
    ("the-real-guide-checks", the_real_guide_checks),
    ("inline-subset", inline_subset),
    ("html-is-escaped", html_is_escaped),
    ("blocks-render", blocks_render),
    ("ordered-list-start", ordered_list_start),
    ("headings-and-anchors", headings_and_anchors),
    *((f"error-{name}", error_case(body, pat)) for name, body, pat in CASES_ERRORS),
    ("front-matter-errors", front_matter_errors),
    ("translation-rules", translation_rules),
    ("site-with-translation", site_with_translation),
    ("stub-pages", stub_pages),
    ("map-and-journey", map_and_journey),
    ("map-errors", map_errors),
    ("commands-index", commands_index),
    ("output-folder-is-guarded", output_folder_is_guarded),
    ("check-writes-nothing", check_writes_nothing),
    ("symbols-by-language", symbols_by_language),
    ("shown-paths", shown_paths),
    ("stale-ignores-guide-content", stale_ignores_guide_content),
    ("translation-staleness", translation_staleness),
    ("themes-contrast", themes_contrast),
    ("themes-in-css", themes_in_css),
    ("theme-chooser-site", theme_chooser_site),
    ("theme-strings", theme_strings),
    ("theme-script-hash", theme_script_hash),
]

if __name__ == "__main__":
    bad = []
    for name, f in CASES:
        r = f()
        ok, detail = (r if isinstance(r, tuple) else (r, None))
        if not ok:
            bad.append(name)
            print("FAIL", name, detail if detail is not None else "")
    print(f"{len(CASES) - len(bad)}/{len(CASES)} passed")
    sys.exit(1 if bad else 0)
