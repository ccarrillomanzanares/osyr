#!/usr/bin/env python3
"""OSYR — the build check of OSYR Browser (docs/FIREFOX-MAIN-PLAN.md 1.8), run by board/osyr/post-build.sh.

Usage: check-osyr-browser.py <target folder> <readelf program> <unpacked osyr-browser folder> <built XPI>

Fails (exit 1) if the password vault's PKCS#11 module is not set up as docs/FIREFOX-MAIN-PLAN.md stage 4b has it
(the module, the policy that loads it, the question before each certificate, and a browser series for which where the
module is loaded was checked), or if /usr/lib/osyr-browser is not exactly the unpacked package plus Falken's XPI, if a program or library
of the browser needs a library or a symbol version the image does not have, if a library it loads only when it runs is
missing, or if the browser, the extension, release.json, the policy file and the native messaging manifest are not
there or do not agree.
"""
import configparser
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import zipfile

APP = "usr/lib/osyr-browser"
EXT_ID = "falken-browser@osyr.org"
XPI = f"browser/extensions/{EXT_ID}.xpi"
LIBDIRS = ("usr/lib", "lib")
# Loaded at run time, so no program names them as needed: without them it starts with no picture or no sound, or
# plays no H.264 video (the libavcodec versions libxul of ESR 153 asks for). One of each group must be there.
LOADED = (("libEGL.so.1",), ("libpulse.so.0",), tuple(f"libavcodec.so.{n}" for n in range(63, 52, -1)))
# The program loads the libraries of dependentlibs.list by their full path before libxul, so a library of the browser
# that needs one of them finds it already loaded, with no RUNPATH. libxul does the same with this one before
# libmozavcodec.so, and it is not in the list.
ALSO_PRELOADED = ("libmozavutil.so",)
ELF64_X86 = (2, 62)     # EI_CLASS 64-bit, e_machine x86-64

# The certificate bridge (docs/FIREFOX-MAIN-PLAN.md, stage 4b)
VAULT_MODULE = "usr/lib/osyr/libosyr-vault-pkcs11.so"
# The browser series whose source and build were checked for it: third-party PKCS#11 modules are loaded in the main
# process, the one the vault takes for the browser (security.utility_pkcs11_module_process.enabled: false, and only a
# Nightly build has the other path), and security.default_personal_cert is "Ask Every Time". Those defaults are
# compiled into libxul, not readable here: a new series stops the build until it is looked at again.
BRIDGE_CHECKED_SERIES = "153"
BRIDGE_DEFAULT_PREFS = "etc/osyr-browser/defaults/pref/osyr.js"
BRIDGE_DEFAULT_LINES = (
    ('pref("security.client_auth_certificate_default_remember_setting", 0);',
     "the certificate dialog's remember box is not off by default"),
    ('pref("security.utility_pkcs11_module_process.enabled", false, locked);',
     "the PKCS#11 modules are not locked into the main process"))


class Readelf(Exception):
    pass


def elf_kind(path):
    """(class, machine) of an ELF file; None for anything else."""
    if os.path.islink(path) or not os.path.isfile(path):
        return None
    with open(path, "rb") as fh:
        head = fh.read(20)
    if len(head) < 20 or head[:4] != b"\x7fELF":
        return None
    return head[4], int.from_bytes(head[18:20], "little" if head[5] == 1 else "big")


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


def walk(folder, errors):
    """os.walk that does not pass over a folder it cannot read."""
    def failed(e):
        errors.append(f"cannot read {e.filename}: {e.strerror}")
    return os.walk(folder, onerror=failed)


def elf_info(readelf, path):
    """(needed libraries, {library: versions needed from it}, versions this file defines, search path)."""
    try:
        out = subprocess.run([readelf, "-W", "-d", "-V", path], capture_output=True, text=True, check=True,
                             env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        raise Readelf(f"{readelf} failed on {path}: {e}") from e
    needed, wanted, defined, rpath, runpath, section, lib = [], {}, set(), [], [], None, None
    for line in out.splitlines():
        m = re.search(r"\(NEEDED\).*\[(.+)\]", line)
        if m:
            needed.append(m.group(1))
        m = re.search(r"\((RPATH|RUNPATH)\).*\[(.*)\]", line)
        if m:
            (rpath if m.group(1) == "RPATH" else runpath).extend(p for p in m.group(2).split(":") if p)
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
    # (as the loader: DT_RPATH counts only where there is no DT_RUNPATH)
    return needed, wanted, defined, runpath or rpath


def search_path(entries, folder):
    """The folders of the image a file's RPATH or RUNPATH names ($ORIGIN is the file's own folder), then the
    loader's own."""
    out = []
    for entry in entries:
        p = entry.replace("${ORIGIN}", "$ORIGIN").replace("$ORIGIN", "/" + folder)
        if p.startswith("/") and "$" not in p:
            out.append(p.strip("/"))
    return out + list(LIBDIRS)


def find_lib(target, name, folders):
    """The first file of this name and of the right kind (the loader passes over another architecture's)."""
    for folder in folders:
        p = inside(target, f"{folder}/{name}")
        if elf_kind(p) == ELF64_X86:
            return p
    return None


def libraries(target, readelf):
    errors, cache = [], {}
    app = os.path.join(target, APP)
    elfs = sorted(os.path.join(d, f) for d, _, files in walk(app, errors) for f in files
                  if elf_kind(os.path.join(d, f)))
    if not elfs:
        return errors + [f"no program in /{APP}"]
    try:
        with open(os.path.join(app, "dependentlibs.list"), encoding="utf-8") as fh:
            preloaded = set(fh.read().split()) | set(ALSO_PRELOADED)
    except OSError:
        errors.append(f"/{APP}/dependentlibs.list is missing")
        preloaded = set()
    try:
        for path in elfs:
            name = os.path.relpath(path, app)
            if elf_kind(path) != ELF64_X86:
                errors.append(f"{name} is not a 64-bit x86-64 program or library")
                continue
            needed, wanted, _, entries = elf_info(readelf, path)
            folders = search_path(entries, os.path.dirname(f"{APP}/{name}"))
            for lib in needed:
                found = find_lib(target, lib, folders)
                if not found and ".so" in os.path.basename(name) and lib in preloaded:
                    found = find_lib(target, lib, (APP,))
                if not found:
                    errors.append(f"{name} needs {lib}: not in the image, or not where it is looked for")
                    continue
                if lib not in wanted:
                    continue
                if found not in cache:
                    cache[found] = elf_info(readelf, found)[2]
                missing = sorted(wanted[lib] - cache[found])
                if missing:
                    errors.append(f"{name} needs {', '.join(missing)} of {lib}: the image's is older")
    except Readelf as e:
        errors.append(str(e))
    for group in LOADED:
        if not find_lib_of(target, group):
            errors.append(f"the browser loads {' or '.join(group[:3])} when it runs: not in the image")
    return errors


def find_lib_of(target, group):
    return any(find_lib(target, lib, LIBDIRS) for lib in group)


def listing(folder, errors):
    """{path: (kind, mode, content)} of everything in a folder; links are not followed."""
    out = {}
    for d, dirs, files in walk(folder, errors):
        for f in dirs + files:
            path = os.path.join(d, f)
            st = os.lstat(path)
            mode = stat.S_IMODE(st.st_mode)
            if stat.S_ISLNK(st.st_mode):
                out[os.path.relpath(path, folder)] = ("link", 0, os.readlink(path))
            elif stat.S_ISDIR(st.st_mode):
                out[os.path.relpath(path, folder)] = ("folder", mode, "")
            elif stat.S_ISREG(st.st_mode):
                with open(path, "rb") as fh:
                    out[os.path.relpath(path, folder)] = ("file", mode, hashlib.file_digest(fh, "sha256").hexdigest())
            else:
                out[os.path.relpath(path, folder)] = ("other", mode, "")
    return out


def same_files(target, package, built_xpi):
    """The image's browser folder is the unpacked package, byte for byte, plus our one XPI as its package built it."""
    errors = []
    have = listing(os.path.join(target, APP), errors)
    want = {}
    for path, (kind, mode, content) in listing(package, errors).items():
        if kind != "link":     # (the modes post-build.sh gives: u=rwX,go=rX)
            mode = 0o755 if kind == "folder" or mode & 0o111 else 0o644
        want[path] = (kind, mode, content)
    if not want:
        errors.append(f"nothing in the unpacked package {package}")
    try:
        with open(built_xpi, "rb") as fh:
            want[XPI] = ("file", 0o644, hashlib.file_digest(fh, "sha256").hexdigest())
    except OSError as e:
        errors.append(f"the XPI the extension's package built cannot be read: {e}")
    for folder in ("browser", os.path.dirname(XPI)):
        want.setdefault(folder, ("folder", 0o755, ""))
    errors += [f"/{APP}/{p}: not part of the package" for p in sorted(set(have) - set(want))]
    errors += [f"/{APP}/{p}: missing" for p in sorted(set(want) - set(have))]
    for p in sorted(set(want) & set(have)):
        if have[p] != want[p]:
            what = "contents" if have[p][0] == want[p][0] and have[p][2] != want[p][2] else "kind or mode"
            errors.append(f"/{APP}/{p}: not the package's ({what} differ)")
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


def certificate_bridge(target, version, policies):
    errors = []
    if version and version.split(".")[0] != BRIDGE_CHECKED_SERIES:
        errors.append(f"the certificate bridge was checked for the {BRIDGE_CHECKED_SERIES} series, the browser is "
                      f"{version}: check where PKCS#11 modules load and the default of security.default_personal_cert "
                      "(docs/FIREFOX-MAIN-PLAN.md 4b), then raise BRIDGE_CHECKED_SERIES")
    if elf_kind(inside(target, VAULT_MODULE)) != ELF64_X86:
        errors.append(f"/{VAULT_MODULE}: the vault's PKCS#11 module is not in the image")
    devices = policies.get("SecurityDevices")
    if devices != {"Add": {"OSYR vault": "/" + VAULT_MODULE}}:
        errors.append(f"policies.json: SecurityDevices does not add the vault's module and only that: {devices!r}")
    prefs = policies.get("Preferences", {})
    if prefs.get("security.default_personal_cert") != {"Value": "Ask Every Time", "Status": "locked"}:
        errors.append('policies.json: security.default_personal_cert is not locked to "Ask Every Time"')
    if "security.utility_pkcs11_module_process.enabled" in prefs:
        errors.append("policies.json names security.utility_pkcs11_module_process.enabled: the policy engine refuses "
                      "it, and a series where it does something needs the bridge looked at again")
    try:
        with open(inside(target, BRIDGE_DEFAULT_PREFS), encoding="utf-8") as fh:
            defaults = fh.read()
    except OSError:
        defaults = ""
    # Whole lines, outside comments: a commented line is not a setting
    lines = {line.strip() for line in re.sub(r"/\*.*?\*/", "", defaults, flags=re.S).splitlines()}
    for line, what in BRIDGE_DEFAULT_LINES:
        if line not in lines:
            errors.append(f"/{BRIDGE_DEFAULT_PREFS}: {what}")
    return errors


def parts(target):
    errors = []
    for f in ("osyr-browser", "osyr-browser-bin", "libxul.so", "omni.ja", "browser/omni.ja"):
        if not os.path.isfile(os.path.join(target, APP, f)):
            errors.append(f"/{APP}/{f} is missing")
    if os.path.lexists(os.path.join(target, "usr/bin/osyr-browser")):
        errors.append("/usr/bin/osyr-browser is there: the browser is started only by its launcher")
    if os.path.lexists(os.path.join(target, "usr/share/osyr/firefox")):
        errors.append("/usr/share/osyr/firefox is there: the extension is in the browser's folder only")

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

    xpi = f"{APP}/{XPI}"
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
        if policies.get("Preferences", {}).get("xpinstall.signatures.required") is not None:
            errors.append("policies.json sets xpinstall.signatures.required")

    errors += certificate_bridge(target, version, policies)

    host = "usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json"
    manifest = read_json(target, host, errors)
    if manifest:
        if EXT_ID not in manifest.get("allowed_extensions", []):
            errors.append(f"/{host} does not allow {EXT_ID}")
        if not os.path.isfile(inside(target, str(manifest.get("path", "")))):
            errors.append(f"/{host}: its program {manifest.get('path')} is not in the image")
    return errors


def main(argv):
    if len(argv) != 5:
        raise SystemExit(__doc__)
    target, readelf, package, built_xpi = argv[1:]
    errors = same_files(target, package, built_xpi) + parts(target) + libraries(target, readelf)
    for e in errors:
        print(f"check-osyr-browser: ERROR: {e}", file=sys.stderr)
    if not errors:
        print("check-osyr-browser: the folder is the package plus our XPI; the browser, the extension and release.json "
              "agree; no library is missing")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
