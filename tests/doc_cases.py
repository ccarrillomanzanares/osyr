#!/usr/bin/env python3
"""OSYR — 'osyr doc changes': the system says which version it is and what each one brought.

Usage: tests/doc_cases.py     prints the cases that fail; exit code 1 if any.
The list the system carries (usr/share/osyr/changes.md) must be what scripts/changes-md.py
makes of web/changelog.html today: write the changelog entry, run the script, commit both.
"""
import os
import re
import subprocess
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIPPED = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
os.environ["OSYR_CHANGES"] = os.path.join(SHIPPED, "share", "osyr", "changes.md")
os.environ["OSYR_HELP"] = os.path.join(SHIPPED, "share", "osyr", "help.md")
sys.path.insert(0, os.path.join(SHIPPED, "lib", "osyr"))
from osyr import doc  # noqa: E402


def main():
    failed, names = [], []

    def check(name, ok, detail=""):
        names.append(name)
        if not ok:
            failed.append(name)
            print(f"FAIL {name}: {detail}")

    def ask(*words):
        return doc.doc(types.SimpleNamespace(words=list(words)))

    sync = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "scripts", "changes-md.py"), "--check"])
    check("changes-file-is-the-changelog", sync.returncode == 0, "run scripts/changes-md.py and commit the file")
    page = open(os.path.join(ROOT, "web", "changelog.html"), encoding="utf-8").read()
    newest, before = re.findall(r"<h2>(v[0-9.]+) ", page)[:2]
    # The GitHub front page must name the release the notes end with (it said v0.60.0 while v0.66.0 was out, 19 Dec 2026)
    readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    status = re.search(r"## Status\s+(.*?)(?=\n### Recent versions)", readme, re.S)
    first = re.search(r"### Recent versions\s+- \*\*(v[0-9.]+)\*\*", readme)
    check("readme-status-names-the-newest-version", bool(status) and f"**{newest}**" in status.group(1)[:80],
          f"README.md Status paragraph must start with the version {newest}")
    check("readme-recent-versions-starts-with-the-newest", bool(first) and first.group(1) == newest,
          f"README.md first Recent versions entry is {first.group(1) if first else None}, the release notes end with {newest}")
    r = ask("changes")
    check("says-the-installed-version", r.ok and r.data["installed"] == newest and r.data["version"] == newest
          and r.text.startswith(f"This is OSYR {newest}."), r.text[:80])
    check("fits-the-model", len(r.data["text"]) <= doc.MAX_CHARS + 40, len(r.data["text"]))
    check("no-markup-left", "<" not in r.data["text"].replace("<=", ""), r.data["text"][:200])
    r = ask("version")
    check("version-is-the-same-question", r.ok and r.data["installed"] == newest)
    r = ask("changes", before)
    check("an-earlier-version", r.ok and r.data["version"] == before and r.data["installed"] == newest, r.data.get("version"))
    r = ask("changes", "v0.0.1")
    check("unknown-version-says-so", r.code == "DOC_NOT_FOUND" and newest in r.data["known"], r.code)
    r = ask("updates")
    check("help-topics-still-work", r.ok and "sections" in r.data)
    # A word of everyday speech in a title must not win the search: "your day in one answer" in the morning brief's
    # title made `osyr doc every day` and "run a script every day" answer with the brief (12 Dec 2026)
    for words in (("every", "day"), ("run", "a", "script", "every", "day")):
        r = ask(*words)
        check("every-day-is-the-schedule-" + str(len(words)), r.ok and r.data["sections"][0]["topic"].startswith("Running something on a schedule"),
              [x["topic"] for x in r.data.get("sections", [])])
    r = ask("morning", "brief")
    check("the-brief-is-still-found", r.ok and r.data["sections"][0]["topic"] == "The morning brief", [x["topic"] for x in r.data.get("sections", [])])
    r = ask("which", "version", "changes")
    check("help-names-the-command", "osyr doc changes" in open(os.environ["OSYR_HELP"]).read())
    os.environ["OSYR_CHANGES"] = "/nonexistent"
    doc.CHANGES = "/nonexistent"
    check("no-list-says-where", ask("changes").code == "DOC_MISSING")
    print(f"{len(names) - len(failed)}/{len(names)} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
