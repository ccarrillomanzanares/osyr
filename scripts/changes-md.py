#!/usr/bin/env python3
"""The list of changes the system carries: web/changelog.html as plain text.

Usage: scripts/changes-md.py            writes board/osyr/rootfs-overlay/usr/share/osyr/changes.md
       scripts/changes-md.py --check    exit code 1 if that file is not what the changelog gives

'osyr doc changes' reads the file: the first entry is the version of the code installed, so the
assistant can say which version this is and what it brought. Run it after writing a changelog
entry (tests/doc_cases.py fails while the two differ). The newest KEEP versions are kept.
"""
import html
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "web", "changelog.html")
OUT = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "share", "osyr", "changes.md")
KEEP = 6


def plain(fragment):
    text = re.sub(r"<code>(.*?)</code>", r"`\1`", fragment, flags=re.S)
    text = re.sub(r"<[^>]+>", "", text)
    return " ".join(html.unescape(text).split())


def render():
    page = open(SOURCE, encoding="utf-8").read()
    out = ["# OSYR: what each version brought", ""]
    for block in re.findall(r'<div class="ver-block">(.*?)</div>', page, re.S)[:KEEP]:
        for tag, body in re.findall(r"<(h2|h3|li)[^>]*>(.*?)(?=</\1>|<li|</ul>)", block, re.S):
            text = plain(body)
            if not text:
                continue
            out += ["", f"## {text}"] if tag == "h2" else [f"### {text}"] if tag == "h3" else [f"- {text}"]
    return "\n".join(out).strip() + "\n"


if __name__ == "__main__":
    text = render()
    if "--check" in sys.argv:
        sys.exit(0 if os.path.exists(OUT) and open(OUT, encoding="utf-8").read() == text else 1)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"{OUT}: {text.count(chr(10) + '## ')} versions, {len(text)} characters")
