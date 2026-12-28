#!/usr/bin/env python3
"""OSYR — the build check of OSYR Browser (docs/FIREFOX-MAIN-PLAN.md 1.8), run by board/osyr/post-build.sh.

Usage: check-osyr-browser.py <target folder> <readelf program>

Fails (exit 1) if a program or library of the browser needs a library or a symbol version the image does not have,
if a library it loads only when it runs is missing, or if the browser, Falken's extension, release.json, the policy
file and the native messaging manifest are not there or do not agree.
"""
import configparser
import json
import os
import re
import subprocess
import sys
import zipfile

APP = "usr/lib/osyr-browser"
EXT_ID = "falken-browser@osyr.org"
LIBDIRS = ("usr/lib", "lib")
# Loaded at run time, so no program names them as needed: without them it starts with no picture or no sound, or
# plays no H.264 video (the libavcodec versions libxul of ESR 153 asks for). One of each group must be there.
LOADED = (("libEGL.so.1",), ("libpulse.so.0",), tuple(f"libavcodec.so.{n}" for n in range(63, 52, -1)))


def is_elf(path):
    if os.path.islink(path) or not os.path.isfile(path):
        return False
    with open(path, "rb") as fh:
        return fh.read(4) == b"\x7fELF"


def inside(target, path):
    """A path of the image as a path here: symbolic links are followed inside the target, never out into the host."""
    done, todo, hops = [], [p for p in path.split("/") if p], 0
    while todo:
        part = todo.pop(0)
        if part == ".":
            continue
        if part == "..":
            done = done[:-1]
            continue
        here = os.path.join(target, *done, part)
        if os.path.islink(here) and hops < 40:
            hops += 1
            link = os.readlink(here)
            if link.startswith("/"):
                done = []
            todo = [p for p in link.split("/") if p] + todo
            continue
        done.append(part)
    return os.path.join(target, *done)


def find_lib(target, name, own):
    for folder in (own,) + LIBDIRS:
        p = inside(target, f"{folder}/{name}")
        if os.path.isfile(p):
            return p
    return None


def elf_info(readelf, path):
    """(needed libraries, {library: versions needed from it}, versions this file defines)."""
    out = subprocess.run([readelf, "-W", "-d", "-V", path], capture_output=True, text=True, check=True,
                         env={**os.environ, "LC_ALL": "C"}).stdout
    needed, wanted, defined, section, lib = [], {}, set(), None, None
    for line in out.splitlines():
        m = re.search(r"\(NEEDED\).*\[(.+)\]", line)
        if m:
            needed.append(m.group(1))
        if line.startswith("Version "):
            section = "need" if line.startswith("Version needs") else "def" if line.startswith("Version def") else None
            continue
        if section == "need":
            m = re.search(r"\bFile: (\S+)", line)
            if m:
                lib = m.group(1)
            m = re.search(r"\bName: (\S+)\s+Flags: (\S+)", line)
            if m and lib and "WEAK" not in m.group(2):
                wanted.setdefault(lib, set()).add(m.group(1))
        elif section == "def":
            m = re.search(r"\bName: (\S+)", line)
            if m:
                defined.add(m.group(1))
    return needed, wanted, defined


def libraries(target, readelf):
    errors, cache = [], {}
    app = os.path.join(target, APP)
    elfs = sorted(os.path.join(d, f) for d, _, files in os.walk(app) for f in files if is_elf(os.path.join(d, f)))
    if not elfs:
        return [f"no program in /{APP}"]
    for path in elfs:
        name = os.path.relpath(path, app)
        needed, wanted, _ = elf_info(readelf, path)
        for lib in needed:
            found = find_lib(target, lib, APP)
            if not found:
                errors.append(f"{name} needs {lib}: not in the image")
                continue
            if lib not in wanted:
                continue
            if found not in cache:
                cache[found] = elf_info(readelf, found)[2]
            missing = sorted(wanted[lib] - cache[found])
            if missing:
                errors.append(f"{name} needs {', '.join(missing)} of {lib}: the image's is older")
    for group in LOADED:
        if not any(find_lib(target, lib, APP) for lib in group):
            errors.append(f"the browser loads {' or '.join(group[:3])} when it runs: not in the image")
    return errors


def read_json(target, path, errors):
    try:
        with open(inside(target, path), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as e:
        errors.append(f"/{path}: {e.__class__.__name__}: missing or not JSON")
        return {}


def read_ini(target, path, section, errors):
    c = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        with open(inside(target, path), encoding="utf-8") as fh:
            c.read_file(fh)
        return c[section]
    except (OSError, KeyError, configparser.Error):
        errors.append(f"/{path}: missing, or no [{section}]")
        return {}


def parts(target):
    errors = []
    for f in ("osyr-browser", "osyr-browser-bin", "libxul.so", "omni.ja", "browser/omni.ja"):
        if not os.path.isfile(os.path.join(target, APP, f)):
            errors.append(f"/{APP}/{f} is missing")
    link = os.path.join(target, "usr/bin/osyr-browser")
    if not (os.path.islink(link) and os.readlink(link) == "../lib/osyr-browser/osyr-browser"):
        errors.append("/usr/bin/osyr-browser is not the link to ../lib/osyr-browser/osyr-browser")

    release = read_json(target, "usr/share/osyr/browser/release.json", errors)
    app = read_ini(target, f"{APP}/application.ini", "App", errors)
    dist = read_ini(target, f"{APP}/distribution/distribution.ini", "Global", errors)
    version = str(release.get("version", ""))
    if release:
        if not re.fullmatch(r"\d+(\.\d+){1,2}esr", version):
            errors.append(f"release.json: not an ESR version: {version!r}")
        if not re.fullmatch(r"[0-9a-f]{128}", str(release.get("mozilla_source_sha512", ""))):
            errors.append("release.json: no SHA-512 of Mozilla's source")
        if not re.fullmatch(r"[0-9a-f]{40}", str(release.get("recipe_commit", ""))):
            errors.append("release.json: recipe_commit is not a clean commit")
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", str(release.get("mozilla_signature_date", ""))):
            errors.append("release.json: no date of Mozilla's signature")
        if app and (app.get("version") != version[:-3] or app.get("buildid") != release.get("build_id")):
            errors.append(f"release.json says {version} build {release.get('build_id')}, the program is "
                          f"{app.get('version')} build {app.get('buildid')}")
        if dist and dist.get("version") != f"{version}-{release.get('release')}":
            errors.append(f"release.json says {version}-{release.get('release')}, distribution.ini says "
                          f"{dist.get('version')}")

    xpi = f"{APP}/browser/extensions/{EXT_ID}.xpi"
    try:
        with zipfile.ZipFile(os.path.join(target, xpi)) as z:
            gecko = json.loads(z.read("manifest.json"))["browser_specific_settings"]["gecko"]
        if gecko.get("id") != EXT_ID:
            errors.append(f"/{xpi}: its id is {gecko.get('id')!r}")
        low = int(str(gecko.get("strict_min_version", "0")).split(".")[0])
        if version[:1].isdigit() and low > int(version.split(".")[0]):
            errors.append(f"/{xpi}: needs version {low}, the browser is {version}")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
        errors.append(f"/{xpi}: {e.__class__.__name__}: missing or not an extension")

    policies = read_json(target, "etc/osyr-browser/policies/policies.json", errors).get("policies", {})
    if policies:
        if policies.get("DisableDeveloperTools") is not True:
            errors.append("policies.json: DisableDeveloperTools is not true (this file replaces the package's own)")
        if EXT_ID in policies.get("ExtensionSettings", {}):
            errors.append(f"policies.json names {EXT_ID}: a copy installed by policy is unsigned and refused")
        pref = policies.get("Preferences", {}).get("xpinstall.signatures.required")
        if pref is not None:
            errors.append("policies.json sets xpinstall.signatures.required")

    host = "usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json"
    manifest = read_json(target, host, errors)
    if manifest:
        if EXT_ID not in manifest.get("allowed_extensions", []):
            errors.append(f"/{host} does not allow {EXT_ID}")
        if not os.path.isfile(inside(target, str(manifest.get("path", "")))):
            errors.append(f"/{host}: its program {manifest.get('path')} is not in the image")
    return errors


def main(argv):
    if len(argv) != 3:
        raise SystemExit(__doc__)
    target, readelf = argv[1:]
    errors = parts(target) + libraries(target, readelf)
    for e in errors:
        print(f"check-osyr-browser: ERROR: {e}", file=sys.stderr)
    if not errors:
        print("check-osyr-browser: the browser, its extension and release.json agree; no library is missing")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
