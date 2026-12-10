#!/usr/bin/env python3
"""Pin the private-call page's files by hash (docs/CALLS-PLAN.md 7.3, review finding 8).

Writes into call.html, between <!-- pin:start ... --> and <!-- pin:end -->:
  - an import map whose "integrity" gives the SHA-384 of every .js file of the page (call.js, callcrypto.js and
    the vendored noble files): the browser refuses a module whose bytes differ (Chromium 127+, Firefox 138+,
    Safari 18+). Module WORKERS have no import map: transform-worker.js and what it imports are not covered;
  - the SHA-384 of i18n.json (call.js passes it to fetch) and of call.css (on its <link>);
and writes csp.txt, the Content-Security-Policy HTTP header, with the SHA-256 of that inline import map (the only
inline script; script-src allows nothing else inline), and the same header into scripts/osyr-call-apache.conf.

Usage: scripts/call-page-pin.py            rewrite call.html and csp.txt
       scripts/call-page-pin.py --check    exit 1 if they are not up to date (the page test runs this)
"""
import base64
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "share", "osyr", "call")
CSP = ("default-src 'none'; script-src 'self' {map}; worker-src 'self'; style-src 'self'; connect-src 'self'; "
       "img-src 'self'; media-src 'self' blob:; font-src 'none'; object-src 'none'; frame-src 'none'; "
       "manifest-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
APACHE = os.path.join(ROOT, "scripts", "osyr-call-apache.conf")
CSP_LINE = re.compile(r'(Header always set Content-Security-Policy ")[^"]*(")')
BLOCK = re.compile(r"<!-- pin:start[^>]*-->.*<!-- pin:end -->", re.S)


def sri(path, algo="sha384"):
    return f"{algo}-" + base64.b64encode(hashlib.new(algo, open(path, "rb").read()).digest()).decode()


def build():
    files = []
    for d, _, names in os.walk(PAGE):
        for n in names:
            if n.endswith(".js"):
                files.append(os.path.relpath(os.path.join(d, n), PAGE).replace(os.sep, "/"))
    integrity = {"./" + f: sri(os.path.join(PAGE, f)) for f in sorted(files)}
    imap = json.dumps({"imports": {}, "integrity": integrity}, indent=1, sort_keys=True)
    block = ("<!-- pin:start (written by scripts/call-page-pin.py: do not edit by hand) -->\n"
             f'<script type="importmap">\n{imap}\n</script>\n'
             f'<meta name="osyr-i18n-integrity" content="{sri(os.path.join(PAGE, "i18n.json"))}">\n'
             f'<link rel="stylesheet" href="call.css" integrity="{sri(os.path.join(PAGE, "call.css"))}">\n'
             "<!-- pin:end -->")
    map_hash = "'sha256-" + base64.b64encode(hashlib.sha256(f"\n{imap}\n".encode()).digest()).decode() + "'"
    html = open(os.path.join(PAGE, "call.html")).read()
    if not BLOCK.search(html):
        sys.exit("call.html has no pin block")
    csp = CSP.format(map=map_hash)
    conf = open(APACHE).read()
    if len(CSP_LINE.findall(conf)) != 1:
        sys.exit("osyr-call-apache.conf: expected one Content-Security-Policy line")
    return BLOCK.sub(lambda _: block, html), csp + "\n", CSP_LINE.sub(lambda m: m.group(1) + csp + m.group(2), conf)


def main():
    html, csp, conf = build()
    paths = {os.path.join(PAGE, "call.html"): html, os.path.join(PAGE, "csp.txt"): csp, APACHE: conf}
    if sys.argv[1:] == ["--check"]:
        stale = [p for p, v in paths.items() if open(p).read() != v]
        for p in stale:
            print("not up to date (run scripts/call-page-pin.py):", os.path.relpath(p, ROOT))
        return 1 if stale else 0
    for p, v in paths.items():
        with open(p, "w") as f:
            f.write(v)
    print("pinned call.html, csp.txt and the CSP of osyr-call-apache.conf")
    return 0


if __name__ == "__main__":
    sys.exit(main())
