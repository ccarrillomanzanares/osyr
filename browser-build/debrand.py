#!/usr/bin/env python3
"""Takes Mozilla's marks out of the unpacked source and of the translations, before the build. Standard library only.

    python3 -I debrand.py <source tree> <l10n directory> <locale>...

Artwork: every file of artwork.txt gets OSYR's mark (same file name and size).
Text: in the .ftl and .properties files of en-US and of each locale, only in message values, "Firefox" becomes
"OSYR Browser", and the names Mozilla gives to features ("Firefox View", "Firefox Suggest"...) lose the brand.
What stays on purpose: KEEP below (those really mean Mozilla's Firefox or another Mozilla product).
"""
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import gen_branding  # noqa: E402

NAME = "OSYR Browser"

# Feature names (toolkit/branding/brandings.ftl): our neutral ones, in every language
TERMS = {
    "-monitor-brand-name": "Monitor",
    "-mozmonitor-brand-name": "Monitor",
    "-send-brand-name": "Send",
    "-screenshots-brand-name": "Screenshots",
    "-profiler-brand-name": "Profiler",
    "-translations-brand-name": "Translations",
    "-focus-brand-name": "Focus",
    "-relay-brand-name": "Relay",
    "-mozilla-vpn-brand-name": "VPN",
    "-firefox-suggest-brand-name": "Suggest",
    "-firefox-home-brand-name": "Home",
    "-firefoxview-brand-name": "Tab View",
    "-firefoxlabs-brand-name": "Labs",
}
# Messages where "Firefox" means the real Firefox: importing from it, getting it on a phone, debugging it remotely
KEEP = re.compile(r"^(migration-wizard-migrator-display-name-firefox|sync-mobile-promo|sync-connect-another-device|"
                  r"about-debugging-setup)")
# Files that name the brand in every language of ESR 153: none of them may come out with nothing replaced
# (paths as below the locale's folder; en-US without its locales/en-US part)
EXPECTED = (
    "browser/browser/appExtensionFields.ftl", "browser/browser/policies/policies-descriptions.ftl",
    "browser/browser/preferences/preferences.ftl", "browser/browser/profile/default-bookmarks.ftl",
    "browser/chrome/overrides/appstrings.properties", "devtools/client/memory.properties",
    "devtools/client/responsive.properties", "dom/chrome/appstrings.properties",
    "toolkit/toolkit/about/aboutAddons.ftl", "toolkit/toolkit/branding/brandings.ftl",
)
ENTRY = re.compile(r"^(-?[A-Za-z][\w.-]*)([ \t]*[=:][ \t]*)(.*)$", re.S)
BRAND = re.compile(r"(?<![\w/.@-])(?:Mozilla[ \u00a0])?Firefox(?![\w@]|\.\w|-\w*\.\w)")


def debrand_text(text, used=None):
    out, key, count = [], "", 0
    for line in text.split("\n"):
        if line.startswith("#"):
            out.append(line)
            continue
        m = ENTRY.match(line)
        if m and not line[0].isspace():
            key, head, value = m[1], m[1] + m[2], m[3]
        else:
            head, value = "", line
        if key in TERMS and head:
            value, count = TERMS[key], count + 1
            if used is not None:
                used.add(key)
        elif not KEEP.match(key):
            value, n = BRAND.subn(NAME, value)
            count += n
        out.append(head + value)
    return "\n".join(out), count


def left_over(text):
    """The messages of a debranded file that still say Firefox and are not in KEEP."""
    key, found = "", []
    for line in text.split("\n"):
        if line.startswith("#"):
            continue
        m = ENTRY.match(line)
        value = line
        if m and not line[0].isspace():
            key, value = m[1], m[3]
        if re.search(r"\bFirefox\b", value) and not KEEP.match(key):
            found.append(key)
    return found


def locale_dirs(src, l10n, locales):
    """(language, folder, prefix of its files' names in EXPECTED)"""
    for top in ("browser", "toolkit", "devtools", "dom", "netwerk", "security"):
        for folder, _, _ in os.walk(os.path.join(src, top)):
            if folder.endswith(os.path.join("locales", "en-US")) and os.sep + "test" not in folder \
                    and os.sep + "branding" + os.sep not in folder:
                yield "en-US", folder, os.path.relpath(folder, src)[:-len(os.path.join("locales", "en-US"))]
    for locale in locales:
        yield locale, os.path.join(l10n, locale), ""


def debrand_strings(src, l10n, locales):
    """Replaces the brand in every language. Stops on anything unexpected: a new release must be looked at."""
    files = changed = 0
    used = {lang: set() for lang in ["en-US", *locales]}
    replaced = {lang: set() for lang in used}
    problems = []
    for lang, top, prefix in locale_dirs(src, l10n, locales):
        if not os.path.isdir(top):
            raise SystemExit("debrand: missing translations folder " + top)
        for folder, _, names in os.walk(top):
            for name in names:
                if not name.endswith((".ftl", ".properties")):
                    continue
                path = os.path.join(folder, name)
                with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
                    old = f.read()
                new, n = debrand_text(old, used[lang])
                if n:
                    replaced[lang].add(os.path.normpath(os.path.join(prefix, os.path.relpath(path, top))))
                left = left_over(new)
                if left:
                    problems.append("%s still says Firefox in %s" % (path, left))
                if new != old:
                    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
                        f.write(new)
                    files += 1
                    changed += n
    for lang in used:
        if set(TERMS) - used[lang]:
            problems.append("%s: feature names of TERMS not found: %s" % (lang, sorted(set(TERMS) - used[lang])))
        if set(EXPECTED) - replaced[lang]:
            problems.append("%s: nothing replaced in %s" % (lang, sorted(set(EXPECTED) - replaced[lang])))
    if problems:
        raise SystemExit("debrand: this source is not the one the rules were written for:\n  " + "\n  ".join(problems))
    print("debrand: %d strings changed in %d files" % (changed, files))


def placeholder(path, data):
    if path.endswith(".svg"):
        text = data.decode("utf-8", "replace")
        tag = re.search(r"<svg\b[^>]*>", text)
        tag = tag[0] if tag else ""
        view = re.search(r'viewBox\s*=\s*["\']([^"\']+)', tag)
        size = [re.search(r'\s%s\s*=\s*["\']([^"\']+)' % k, tag) for k in ("width", "height")]
        size = (size[0][1], size[1][1]) if all(size) else None
        if view:
            box = tuple(float(v) for v in re.split(r"[\s,]+", view[1].strip()))
        else:
            number = lambda s: float(re.match(r"[\d.]+", s)[0]) if re.match(r"[\d.]+", s) else 100.0
            box = (0, 0, number(size[0]), number(size[1])) if size else (0, 0, 100, 116)
        return gen_branding.mark_svg(box, size)
    width = height = 64
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        width, height = struct.unpack(">II", data[16:24])
    elif data[:3] == b"GIF":
        width, height = struct.unpack("<HH", data[6:10])
    shrink = min(1.0, 512 / max(width, height))  # (the drawing is slow in Python and nothing shows it larger)
    # A PNG also under a .gif or .webp name: the image is recognised by its content
    return gen_branding.png(max(1, int(width * shrink)), max(1, int(height * shrink)))


def debrand_art(src):
    done = 0
    with open(os.path.join(HERE, "artwork.txt"), encoding="utf-8") as f:
        for rel in (line.strip() for line in f):
            if not rel or rel.startswith("#"):
                continue
            path = os.path.join(src, rel)
            if not os.path.isfile(path):
                raise SystemExit("debrand: %s is not in this source (see artwork.txt)" % rel)
            with open(path, "rb") as g:
                data = g.read()
            with open(path, "wb") as g:
                g.write(placeholder(path, data))
            done += 1
    print("debrand: %d artwork files replaced" % done)


if __name__ == "__main__":
    source, l10n_dir, *wanted = sys.argv[1:]
    debrand_art(source)
    debrand_strings(source, l10n_dir, wanted)
