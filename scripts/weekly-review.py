#!/usr/bin/env python3
"""OSYR — the weekly review of the OS base's packages (docs/WEEKLY-BUILD.md).

Lists every package of the image with its version and, where it can be known, the newest version of the same stable
line and the known CVEs; and what OSYR pins outside Buildroot's own packages: Buildroot's point release on its stable
branch, the kernel's patch level, the packages in package/, OSYR Browser, the models and Python wheels. It sorts the
updates into SAFE (applied by scripts/weekly-build.py on Sunday night) and NEEDS A PERSON (only reported).

SAFE is only:
  - Buildroot: a newer point release of the SAME stable series (2026.08.1 -> 2026.08.3), whose git tag is signed by a
    key in scripts/weekly/trusted-signers.txt (checked with gpgv against the keyring a person set up), whose tree still
    takes our defconfig without losing an option, and that changes no licence and no hash of an unchanged version of
    a package in the image. Buildroot itself then checks every download against the .hash files of that signed tree.
  - The kernel: a newer patch level of the SAME series (6.18.10 -> 6.18.70), not end of life, whose sha256 comes from
    kernel.org's sha256sums.asc with a good signature of a pinned key. weekly-build.py writes that sha256 into
    board/osyr/hashes/, so Buildroot refuses any other file (today the kernel download is not checked at all: a custom
    version has no hash in Buildroot).
  - OSYR Browser (package/osyr-browser): Mozilla's current Firefox ESR when it is newer and of the SAME series (major
    number), or the same version when browser-build/ changed since the commit the pinned .json names. Mozilla's
    signature is not checked here: browser-build/build.sh checks it before it compiles anything.
Everything else (a new series, a package of package/ with a newer version, a check that could not be done) is reported.

How it reads the package list: Buildroot's own 'make show-info' with our defconfig, in a scratch output folder of its
own (the state folder), so the build folder is only read, never written. Versions: release-monitoring.org (the same
service and lookups as Buildroot's pkg-stats, which cannot run here: it needs aiohttp) and 'git ls-remote --tags' for
package/. CVEs: Buildroot's own matcher (support/scripts/cve.py) over the NVD mirror Buildroot uses
(fkie-cad/nvd-json-data-feeds, a shallow clone in the state folder; skipped, and said, when the disk is too full).

Everything that comes from the network is data: checked against strict patterns before it is used, never evaluated,
never given to a shell (every command is an argument list).

Usage: scripts/weekly-review.py [--offline] [--no-cve] [--json FILE] [--text FILE] [--state DIR] [--tree DIR]
                                [--buildroot DIR] [--show-info FILE] [--mail-on-change]
Exit: 0 when the review ran (whatever it found), 2 when it could not read the package list.
"""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.environ.get("OSYR_WEEKLY_STATE", os.path.expanduser("~/.local/state/osyr-weekly"))
DEFCONFIG = "osyr_x86_64_defconfig"
BR_URL = "https://gitlab.com/buildroot.org/buildroot.git"
KERNEL_RELEASES = "https://www.kernel.org/releases.json"
KERNEL_SUMS = "https://www.kernel.org/pub/linux/kernel/v{major}.x/sha256sums.asc"
RM_DISTRO = "https://release-monitoring.org/api/project/Buildroot/{name}"
RM_GUESS = "https://release-monitoring.org/api/projects/?pattern={name}"
FIREFOX_VERSIONS = "https://product-details.mozilla.org/1.0/firefox_versions.json"
NVD_URL = "https://github.com/fkie-cad/nvd-json-data-feeds/"
AGENT = "osyr-weekly-review/1"
SIGNERS = os.path.join(ROOT, "scripts", "weekly", "trusted-signers.txt")
KEYRING = os.environ.get("OSYR_WEEKLY_KEYRING", os.path.expanduser("~/.config/osyr-weekly/trusted.gpg"))
NVD_MIN_FREE_GB = float(os.environ.get("OSYR_WEEKLY_NVD_MIN_FREE_GB", "50"))
MAX_BODY = 8 << 20   # no answer we read is bigger than this (releases.json 10 kB, sums 0.3 MB)

# Strict shapes for what the network says (anything else is ignored and reported)
RE_BR_TAG = re.compile(r"^(\d{4})\.(\d{2})(?:\.(\d{1,3}))?$")
RE_KERNEL = re.compile(r"^(\d{1,2})\.(\d{1,3})(?:\.(\d{1,4}))?$")
RE_SHA256 = re.compile(r"^[0-9a-f]{64}$")
RE_FPR = re.compile(r"^[0-9A-F]{40}$")
RE_VERSION = re.compile(r"^v?[0-9A-Za-z][0-9A-Za-z.+~_-]{0,63}$")


# --- versions ------------------------------------------------------------------------------------------------------

def version_key(v):
    """A sort key for version strings: numbers compare as numbers, words below numbers ('1.2rc1' < '1.2.1')."""
    v = v[1:] if v[:1] in ("v", "V") and v[1:2].isdigit() else v
    out = []
    for part in re.split(r"[.\-_+~]", v):
        for num, word in re.findall(r"(\d+)|([A-Za-z]+)", part):
            out.append((1, int(num), "") if num else (0, 0, word.lower()))
    return out


def is_prerelease(v):
    return re.search(r"(alpha|beta|rc|pre|dev|snapshot|git)", v, re.I) is not None


def line_of(v, depth=2):
    """The stable line of a version: its first `depth` numbers ('2.4.69' -> '2.4'); None if it has fewer."""
    nums = re.findall(r"\d+", v[1:] if v[:1] in ("v", "V") else v)
    return ".".join(nums[:depth]) if len(nums) >= depth else None


def newest(versions, current, same_line=False, depth=2):
    """The newest of `versions` above `current` (only those of current's line with same_line), or None. Pre-releases
    never count."""
    cur = version_key(current)
    want = line_of(current, depth) if same_line else None
    dotted = len(re.findall(r"\d+", current)) > 1
    best = None
    for v in versions:
        if not isinstance(v, str) or not RE_VERSION.match(v) or is_prerelease(v):
            continue
        if dotted and len(re.findall(r"\d+", v)) < 2:
            continue   # another numbering (a build number or a commit) is not comparable
        if same_line and (want is None or line_of(v, depth) != want):
            continue
        if version_key(v) > cur and (best is None or version_key(v) > version_key(best)):
            best = v
    return best


# --- Buildroot's stable line ---------------------------------------------------------------------------------------

def br_series(tag):
    m = RE_BR_TAG.match(tag or "")
    return f"{m.group(1)}.{m.group(2)}" if m else None


def br_newer(tags, current):
    """(newest point release of current's series, [newer series' newest tags]) from a list of tag names."""
    series = br_series(current)
    same, others = [], {}
    for t in tags:
        if not RE_BR_TAG.match(t):
            continue
        s = br_series(t)
        if s == series:
            same.append(t)
        elif version_key(s) > version_key(series or "0"):
            if s not in others or version_key(t) > version_key(others[s]):
                others[s] = t
    point = None
    for t in same:
        if version_key(t) > version_key(current) and (point is None or version_key(t) > version_key(point)):
            point = t
    return point, [others[s] for s in sorted(others, key=version_key)]


def parse_ls_remote_tags(text):
    """Tag names from 'git ls-remote --tags' output (the peeled ^{} lines folded)."""
    tags = set()
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[1].startswith("refs/tags/"):
            name = parts[1][len("refs/tags/"):]
            if name.endswith("^{}"):
                name = name[:-3]
            tags.add(name)
    return sorted(tags)


# --- the kernel ----------------------------------------------------------------------------------------------------

def kernel_series(v):
    m = RE_KERNEL.match(v or "")
    return f"{m.group(1)}.{m.group(2)}" if m else None


def kernel_newest(releases, current):
    """From kernel.org's releases.json (already parsed): {'version', 'eol', 'moniker'} of current's series, or None
    when kernel.org lists no release of it (an old series it no longer lists is end of life)."""
    series = kernel_series(current)
    for r in releases.get("releases", []) if isinstance(releases, dict) else []:
        v = r.get("version") if isinstance(r, dict) else None
        if isinstance(v, str) and RE_KERNEL.match(v) and kernel_series(v) == series and r.get("moniker") in (
                "stable", "longterm", "mainline"):
            return {"version": v, "eol": bool(r.get("iseol")), "moniker": r.get("moniker")}
    return None


def kernel_newer_series(releases, current):
    out = []
    for r in releases.get("releases", []) if isinstance(releases, dict) else []:
        v = r.get("version") if isinstance(r, dict) else None
        if isinstance(v, str) and RE_KERNEL.match(v) and r.get("moniker") in ("stable", "longterm") \
                and version_key(kernel_series(v)) > version_key(kernel_series(current) or "0"):
            out.append(v)
    return sorted(out, key=version_key)


def parse_sums(text, filename):
    """The sha256 of `filename` in a (clearsigned) sha256sums list, or None. Only the signed part is read."""
    body = text
    if "-----BEGIN PGP SIGNED MESSAGE-----" in text:
        body = text.split("-----BEGIN PGP SIGNED MESSAGE-----", 1)[1].split("-----BEGIN PGP SIGNATURE-----", 1)[0]
    found = None
    for line in body.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] == filename and RE_SHA256.match(parts[0]):
            if found and found != parts[0]:
                return None   # two different hashes for one file: trust neither
            found = parts[0]
    return found


# --- signatures ----------------------------------------------------------------------------------------------------

def read_signers(path=SIGNERS):
    """{fingerprint: what it may sign} from trusted-signers.txt ('FPR  purpose  # comment')."""
    out = {}
    try:
        with open(path, encoding="ascii") as f:
            for line in f:
                line = line.split("#", 1)[0].split()
                if len(line) >= 2 and RE_FPR.match(line[0]):
                    out[line[0]] = line[1]
    except OSError:
        pass
    return out


def gpgv_signer(status_text):
    """The primary key fingerprint of a good signature from gpgv's --status-fd output, or None. VALIDSIG's last field
    is the primary key's fingerprint (a subkey may sign)."""
    good = "\n[GNUPG:] GOODSIG " in "\n" + status_text
    for line in status_text.splitlines():
        p = line.split()
        if len(p) >= 3 and p[0] == "[GNUPG:]" and p[1] == "VALIDSIG":
            fpr = p[-1] if RE_FPR.match(p[-1]) else p[2]
            return fpr if good and RE_FPR.match(fpr) else None
    return None


def signature_ok(status_text, signers, purpose):
    """(ok, why): a good signature by a key pinned for `purpose`."""
    fpr = gpgv_signer(status_text)
    if not fpr:
        return False, "no good signature (or the signer's key is not in the keyring)"
    if signers.get(fpr) != purpose:
        return False, f"signed by {fpr}, which is not pinned for {purpose} in scripts/weekly/trusted-signers.txt"
    return True, f"good signature by {fpr}"


def keyring_problem(keyring):
    """Why a keyring cannot be used, or None. The path must be absolute: gpgv reads a bare name from its own home."""
    if not os.path.isabs(keyring or ""):
        return f"the keyring path {keyring!r} is not absolute"
    if not os.path.isfile(keyring):
        return f"no keyring at {keyring} (a person sets it up once: docs/WEEKLY-BUILD.md)"
    if not shutil.which("gpgv"):
        return "gpgv is not installed"
    return None


def gpgv_check(sig_path, data_path, keyring=None):
    """(status text, verified text) for a detached signature (data_path) or a clearsigned file (data_path None). The
    verified text is what gpgv itself wrote out (--output) for a clearsigned file, or the data file gpgv checked; it
    is None unless gpgv ended with 0. ('', None) without a usable keyring."""
    keyring = keyring or KEYRING
    if keyring_problem(keyring):
        return "", None
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "verified")
        cmd = ["gpgv", "--status-fd", "1", "--keyring", keyring] + ([] if data_path else ["--output", out]) + \
            [sig_path] + ([data_path] if data_path else [])
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return r.stdout, None
        try:
            with open(data_path or out, encoding="utf-8", errors="replace") as f:
                return r.stdout, f.read()
        except OSError:
            return r.stdout, None


def split_tag(tag_text):
    """(payload, signature) of an annotated tag object ('git cat-file tag'), or (text, None) when unsigned."""
    mark = "-----BEGIN PGP SIGNATURE-----"
    if mark not in tag_text:
        return tag_text, None
    i = tag_text.index(mark)
    return tag_text[:i], tag_text[i:]


def tag_header(payload):
    """{'object', 'type', 'tag'} from the header of a tag object's (signed) text."""
    out = {}
    for line in payload.split("\n\n", 1)[0].splitlines():
        k, _, v = line.partition(" ")
        if k in ("object", "type", "tag") and k not in out:
            out[k] = v.strip()
    return out


def check_tag_payload(payload, tag):
    """(ok, why): the signed text names this very tag and a commit (a signed tag of another release cannot be passed
    off under this name)."""
    h = tag_header(payload)
    if h.get("type") != "commit":
        return False, f"the signed tag points at a {h.get('type') or 'nothing'}, not a commit"
    if h.get("tag") != tag:
        return False, f"the signed tag text says 'tag {h.get('tag')}', not 'tag {tag}'"
    if not re.match(r"^[0-9a-f]{40}$", h.get("object") or ""):
        return False, "the signed tag text has no commit id"
    return True, h["object"]


def tag_object_id(git_dir, tag):
    r = subprocess.run(["git", "--git-dir", git_dir, "rev-parse", "--verify", "-q", f"refs/tags/{tag}"],
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def verify_git_tag(git_dir, tag, signers, keyring=None):
    """(ok, why) for a Buildroot release tag in a git repository: gpgv on the tag object's own signature, and the
    signed text must say 'type commit' and 'tag <tag>'. On success `why` ends with the tag object's id."""
    r = subprocess.run(["git", "--git-dir", git_dir, "cat-file", "tag", f"refs/tags/{tag}"], capture_output=True,
                       text=True)
    if r.returncode != 0:
        return False, f"tag {tag} is not an annotated tag here"
    payload, sig = split_tag(r.stdout)
    if not sig:
        return False, f"tag {tag} is not signed"
    keyring = keyring or KEYRING
    problem = keyring_problem(keyring)
    if problem:
        return False, problem
    with tempfile.TemporaryDirectory() as d:
        p, s = os.path.join(d, "payload"), os.path.join(d, "payload.asc")
        with open(p, "w") as f:
            f.write(payload)
        with open(s, "w") as f:
            f.write(sig)
        status, verified = gpgv_check(s, p, keyring)
    if verified is None:
        return False, "gpgv did not accept the signature"
    ok, why = signature_ok(status, signers, "buildroot")
    if not ok:
        return ok, why
    good, what = check_tag_payload(verified, tag)
    if not good:
        return False, what
    return True, f"{why}; tag object {tag_object_id(git_dir, tag)}"


# --- network (all answers are data) ---------------------------------------------------------------------------------

class HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to another https address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlparse(newurl).scheme != "https":
            raise urllib.error.URLError(f"redirect to a non-https address refused: {newurl[:120]}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(HttpsOnlyRedirect)


class Net:
    def __init__(self, offline=False, timeout=30):
        self.offline, self.timeout, self.errors = offline, timeout, []

    def get(self, url, binary=False):
        if self.offline:
            return None
        if urllib.parse.urlparse(url).scheme != "https":
            self.errors.append(f"{url}: not https")
            return None
        req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "*/*"})
        try:
            with OPENER.open(req, timeout=self.timeout) as r:
                body = r.read(MAX_BODY + 1)
        except (urllib.error.URLError, OSError, ValueError) as e:
            self.errors.append(f"{url}: {getattr(e, 'reason', e)}")
            return None
        if len(body) > MAX_BODY:
            self.errors.append(f"{url}: answer too big")
            return None
        return body if binary else body.decode("utf-8", "replace")

    def json(self, url):
        text = self.get(url)
        if text is None:
            return None
        try:
            return json.loads(text)
        except ValueError:
            self.errors.append(f"{url}: not JSON")
            return None

    def ls_remote_tags(self, url):
        if self.offline:
            return None
        if not re.match(r"^https://[A-Za-z0-9.-]+/[A-Za-z0-9._~/+-]+$", url):
            self.errors.append(f"{url}: not a plain https git address")
            return None
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="/bin/false")
        try:
            r = subprocess.run(["git", "ls-remote", "--tags", "--", url], capture_output=True, text=True,
                               timeout=self.timeout * 2, env=env)
        except subprocess.TimeoutExpired:
            self.errors.append(f"{url}: git ls-remote timed out")
            return None
        if r.returncode != 0:
            self.errors.append(f"{url}: git ls-remote failed ({r.stderr.strip()[-120:]})")
            return None
        return parse_ls_remote_tags(r.stdout)


# --- the package list (Buildroot's show-info in a scratch output folder) --------------------------------------------

def show_info(tree, buildroot, scratch, log=print):
    """Buildroot's 'show-info' for our defconfig, made in `scratch` (never the build folder). {} on failure."""
    os.makedirs(scratch, exist_ok=True)
    base = ["make", "-s", "--no-print-directory", "-C", buildroot, f"O={scratch}", f"BR2_EXTERNAL={tree}"]
    r = subprocess.run(base + [DEFCONFIG], capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        log(f"review: defconfig failed in {scratch}: {r.stderr.strip()[-400:]}")
        return {}
    r = subprocess.run(base + ["show-info"], capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        log(f"review: show-info failed: {r.stderr.strip()[-400:]}")
        return {}
    try:
        return json.loads(r.stdout)
    except ValueError:
        log("review: show-info printed no JSON")
        return {}


def config_symbols(path):
    """The BR2_ symbols set (=y or a value) in a defconfig or .config."""
    out = {}
    try:
        with open(path) as f:
            for line in f:
                m = re.match(r"^(BR2_[A-Za-z0-9_]+)=(.*)$", line.strip())
                if m:
                    out[m.group(1)] = m.group(2)
    except OSError:
        pass
    return out


def lost_options(defconfig_syms, new_config_syms):
    """Our defconfig's symbols that a (new) Buildroot's .config no longer has, or has with another value."""
    lost = []
    for k, v in defconfig_syms.items():
        if k not in new_config_syms:
            lost.append(k)
        elif new_config_syms[k] != v and not (v.startswith('"$(') or "$(" in v):
            lost.append(f"{k} (now {new_config_syms[k]})")
    return sorted(lost)


CONFIG_LOCAL = re.compile(r"^BR2_(DEFCONFIG|EXTERNAL\w*)$")   # (where and from which commit the tree was read)


def config_changes(old_syms, new_syms):
    """Every difference between the old and new Buildroot's full .config for our defconfig: (lost, changed, added).
    Lost: set before, gone now; changed: another value; added: new now (only reported: a new option of the new
    Buildroot is usually there; a package it would add is caught by the package list)."""
    old_syms = {k: v for k, v in old_syms.items() if not CONFIG_LOCAL.match(k)}
    new_syms = {k: v for k, v in new_syms.items() if not CONFIG_LOCAL.match(k)}
    lost = sorted(k for k in old_syms if k not in new_syms)
    changed = sorted(f"{k} ({old_syms[k]} -> {new_syms[k]})" for k in old_syms if k in new_syms and
                     old_syms[k] != new_syms[k])
    added = sorted(f"{k}={new_syms[k]}" for k in new_syms if k not in old_syms)
    return lost, changed, added


def packages_of(info, tree):
    """The real packages of a show-info: [{name, version, type, cpe, ignore_cves, licenses, ours, local, uris}]."""
    out = []
    for name, v in sorted(info.items()):
        if not isinstance(v, dict) or v.get("virtual") or v.get("type") not in ("target", "host"):
            continue
        pdir = v.get("package_dir") or ""
        ours = os.path.isabs(pdir) and os.path.normpath(pdir).startswith(os.path.normpath(tree) + os.sep)
        uris = []
        for d in v.get("downloads") or []:
            uris += [u for u in d.get("uris") or [] if isinstance(u, str)]
        out.append({"name": name, "version": v.get("version"), "type": v.get("type"), "cpe": v.get("cpe-id"),
                    "ignore_cves": v.get("ignore_cves") or [], "licenses": v.get("licenses"), "ours": ours,
                    "local": any(u.startswith("local+") for u in uris) or (ours and not uris), "uris": uris})
    return out


def compare_trees(old_pkgs, new_pkgs):
    """What a newer Buildroot changes in our packages: [{name, from, to, licence_from, licence_to}] plus new/gone."""
    old = {p["name"]: p for p in old_pkgs}
    new = {p["name"]: p for p in new_pkgs}
    changed = []
    for n in sorted(set(old) & set(new)):
        a, b = old[n], new[n]
        if a["version"] != b["version"] or a["licenses"] != b["licenses"]:
            changed.append({"name": n, "from": a["version"], "to": b["version"],
                            "licence_from": a["licenses"], "licence_to": b["licenses"]})
    return changed, sorted(set(new) - set(old)), sorted(set(old) - set(new))


def git_repo_of(uris):
    """A plain https git address to ask for tags, from a package's download addresses (github, gitlab, sr.ht,
    codeberg), or None."""
    for u in uris:
        u = re.sub(r"^[a-z|]+\+(?=https://)", "", u)   # Buildroot's "method+" prefix (git+, https+, https|urlencode+)
        m = re.match(r"^https://(github\.com|gitlab\.com|codeberg\.org)/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+?)(?:\.git)?"
                     r"(?:/|$)", u)
        if m:
            return f"https://{m.group(1)}/{m.group(2)}/{m.group(3)}"
        m = re.match(r"^https://raw\.githubusercontent\.com/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+)/", u)
        if m:
            return f"https://github.com/{m.group(1)}/{m.group(2)}"
        m = re.match(r"^https://git\.sr\.ht/(~[A-Za-z0-9._-]+)/([A-Za-z0-9._-]+)", u)
        if m:
            return f"https://git.sr.ht/{m.group(1)}/{m.group(2)}"
    return None


def tag_versions(tags):
    """Version-like tag names, without a leading 'v' or a project prefix like 'release-'."""
    out = []
    for t in tags or []:
        m = re.match(r"^(?:[A-Za-z]+[-_])?v?(\d+(?:\.\d+)*(?:[-.][A-Za-z0-9]+)?)$", t)
        if m:
            out.append(m.group(1))
    return out


def release_monitoring(net, name):
    """(newest stable, [stable versions]) for a Buildroot package name, by Buildroot's distro mapping then by an exact
    project name, as pkg-stats does; (None, []) when unknown."""
    base = name[5:] if name.startswith("host-") else name
    d = net.json(RM_DISTRO.format(name=urllib.parse.quote(base, safe="")))
    if isinstance(d, dict) and d.get("id") is not None:
        vs = [v for v in d.get("stable_versions") or [] if isinstance(v, str)]
        top = vs[0] if vs else (d.get("version") if isinstance(d.get("version"), str) else None)
        return top, vs
    d = net.json(RM_GUESS.format(name=urllib.parse.quote(base, safe="")))
    if isinstance(d, dict):
        projects = [p for p in d.get("projects") or [] if isinstance(p, dict) and p.get("name") == base
                    and p.get("stable_versions")]
        projects.sort(key=lambda p: p.get("id") or 0)
        if projects:
            vs = [v for v in projects[0]["stable_versions"] if isinstance(v, str)]
            return (vs[0] if vs else None), vs
    return None, []


# --- CVEs (Buildroot's own matcher over the NVD mirror) --------------------------------------------------------------

def free_gb(path):
    while not os.path.exists(path):
        path = os.path.dirname(path)
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize / 1e9


def update_nvd(nvd_dir, offline, log):
    """(ok, why): a shallow clone of the NVD mirror in nvd_dir/git, made or brought up to date."""
    git = os.path.join(nvd_dir, "git")
    if not os.path.isdir(os.path.join(git, ".git")):
        if offline:
            return False, "no NVD copy and no network"
        if free_gb(nvd_dir) < NVD_MIN_FREE_GB:
            return False, (f"no NVD copy yet, and only {free_gb(nvd_dir):.0f} GB free (the copy takes a few GB; "
                           f"OSYR_WEEKLY_NVD_MIN_FREE_GB={NVD_MIN_FREE_GB:.0f})")
        os.makedirs(nvd_dir, exist_ok=True)
        log("review: cloning the NVD mirror (shallow)")
        r = subprocess.run(["git", "clone", "-q", "--depth", "1", "--", NVD_URL, git], capture_output=True, text=True,
                           timeout=3600)
        return (r.returncode == 0), ("cloned" if r.returncode == 0 else f"clone failed: {r.stderr.strip()[-200:]}")
    if offline:
        return True, "not updated (offline): the copy may be old"
    r = subprocess.run(["git", "-C", git, "fetch", "-q", "--depth", "1", "origin"], capture_output=True, text=True,
                       timeout=3600)
    if r.returncode != 0:
        return True, f"update failed, the old copy is used ({r.stderr.strip()[-160:]})"
    r = subprocess.run(["git", "-C", git, "reset", "-q", "--hard", "FETCH_HEAD"], capture_output=True, text=True)
    return True, "updated" if r.returncode == 0 else "update not applied, the old copy is used"


def load_cve_module(buildroot):
    """Buildroot's support/scripts/cve.py (it needs distutils: setuptools provides it on Python 3.12+)."""
    try:
        import setuptools  # noqa: F401  (installs the distutils shim)
    except ImportError:
        pass
    path = os.path.join(buildroot, "support", "scripts")
    sys.path.insert(0, path)
    try:
        import cve  # noqa
        return cve
    finally:
        sys.path.remove(path)


def check_cves(cvemod, nvd_dir, pkgs):
    """{package: {'affects': [...], 'unsure': [...]}} as pkg-stats computes it (CPE product, else the name)."""
    by_product = {}
    for p in pkgs:
        if not p["version"] or p["local"]:
            continue
        product = cvemod.CPE(p["cpe"]).product if p["cpe"] else p["name"]
        by_product.setdefault(product, []).append(p)
    out = {}
    for c in cvemod.CVE.read_nvd_dir(nvd_dir):
        for product in c.affected_products & set(by_product):
            for p in by_product[product]:
                if c.identifier in p["ignore_cves"]:
                    continue
                r = c.affects(p["name"], p["version"], p["cpe"])
                if r == c.CVE_AFFECTS:
                    out.setdefault(p["name"], {"affects": [], "unsure": []})["affects"].append(c.identifier)
                elif r == c.CVE_UNKNOWN:
                    out.setdefault(p["name"], {"affects": [], "unsure": []})["unsure"].append(c.identifier)
    return out


# --- what OSYR pins outside Buildroot --------------------------------------------------------------------------------

def current_pins(tree):
    """Buildroot's version (Makefile BR_VERSION) and the kernel's (defconfig)."""
    br = kernel = None
    try:
        m = re.search(r"^BR_VERSION\s*:=\s*(\S+)\s*$", open(os.path.join(tree, "Makefile")).read(), re.M)
        br = m.group(1) if m else None
    except OSError:
        pass
    syms = config_symbols(os.path.join(tree, "configs", DEFCONFIG))
    kernel = syms.get("BR2_LINUX_KERNEL_CUSTOM_VERSION_VALUE", "").strip('"') or None
    return br, kernel


def model_pins(tree):
    """The models scripts/download-model.sh fetches, with their pinned sha256 when it has one."""
    out = []
    try:
        text = open(os.path.join(tree, "scripts", "download-model.sh")).read()
    except OSError:
        return out
    for m in re.finditer(r'^\s*get\s+"?([^"\s]+)"?\s+(?:\\\n\s*)?"?([^"\s]+)"?(?:[ \t]+"?([0-9a-f]{64}|\$\w+)"?)?',
                         text, re.M):
        out.append({"url": m.group(1), "file": m.group(2), "sha256": m.group(3) if m.group(3) and
                    RE_SHA256.match(m.group(3)) else None})
    m = re.search(r'^PIPER_VOICES="([^"]*)"', text, re.M | re.S)
    for line in (m.group(1).split() if m else []):
        parts = line.split(":")
        if len(parts) >= 4:
            out.append({"url": "piper voice", "file": f"{parts[0]}:{parts[1]}", "sha256": parts[-1] if
                        RE_SHA256.match(parts[-1]) else None})
    return out


def wheel_pins(tree):
    """Python wheels the tree downloads by a pinned name (none today)."""
    out = []
    for d, dirs, files in os.walk(tree):
        if d == tree:   # (never walk the build folder, the models or the guide: millions of files, none of them ours)
            dirs[:] = [x for x in dirs if x not in (".git", "build", "codeguide", "tests", "models", "bench")]
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in files:
            if f.endswith((".mk", ".sh", ".txt", ".hash")):
                try:
                    for m in re.finditer(r"[\w.-]+\.whl", open(os.path.join(d, f), errors="replace").read()):
                        out.append({"file": os.path.relpath(os.path.join(d, f), tree), "wheel": m.group(0)})
                except OSError:
                    pass
    return out


# --- OSYR Browser -----------------------------------------------------------------------------------------------------

SEEN = "browser-seen.json"     # (in the state folder: {Mozilla's version: {first_seen, named}})
RE_ESR = re.compile(r"[0-9]{1,4}(\.[0-9]{1,4}){1,2}esr")   # (always fullmatch)
RE_COMMIT = re.compile(r"^[0-9a-f]{40}$")


def browser_pin(mk_text):
    """(Mozilla's version, our number, the server folder) from osyr-browser.mk's text; None where missing."""
    var = dict(re.findall(r"^OSYR_BROWSER_(MOZILLA_VERSION|RELEASE|SITE) = (\S+)$", mk_text or "", re.M))
    return var.get("MOZILLA_VERSION"), var.get("RELEASE"), var.get("SITE")


def browser_manifest(tree, dl_dir, net):
    """(the pinned release's .json, None) or (None, why): from the download folder, else from the server, and only with
    the sha256 the package pins."""
    pkg = os.path.join(tree, "package", "osyr-browser")
    try:
        with open(os.path.join(pkg, "osyr-browser.mk")) as fh:
            version, number, site = browser_pin(fh.read())
        name = f"osyr-browser-{version}-{number}.json"
        with open(os.path.join(pkg, "osyr-browser.hash")) as fh:
            want = {f[2]: f[1] for f in (line.split() for line in fh) if len(f) == 3 and f[0] == "sha256"}[name]
    except (OSError, KeyError) as e:
        return None, f"package/osyr-browser cannot be read ({type(e).__name__}: {e})"
    try:
        with open(os.path.join(dl_dir, "osyr-browser", name), "rb") as fh:
            body = fh.read(MAX_BODY)
    except OSError:
        body = net.get(f"{site}/{name}", binary=True)
    if body is None:
        return None, f"{name} is neither in the download folder nor on the server"
    if hashlib.sha256(body).hexdigest() != want:
        return None, f"{name} does not have the pinned sha256"
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    return (data, None) if isinstance(data, dict) else (None, f"{name} is not the recipe's .json")


def recipe_changes(tree, commit):
    """(files of browser-build/ that differ between `commit` and HEAD, None) or (None, why). Its .md files and build.sh
    do not count: build.sh only starts the container, what is built is in the rest. A release built from uncommitted
    changes ("+changes") is never the same recipe."""
    commit, dirty = (commit or "").removesuffix("+changes"), (commit or "").endswith("+changes")
    if not RE_COMMIT.match(commit):
        return None, "the pinned .json names no recipe commit"
    r = subprocess.run(["git", "-C", tree, "diff", "--name-only", commit, "HEAD", "--", "browser-build",
                        ":(exclude)browser-build/*.md",
                        ":(exclude)browser-build/build.sh"], capture_output=True, text=True)
    if r.returncode != 0:
        return None, f"the recipe commit {commit[:8]} of the pinned .json is not in this repository"
    return r.stdout.split() + (["(the pinned release was built from uncommitted changes)"] if dirty else []), None


def seen_load(state):
    try:
        with open(os.path.join(state, SEEN)) as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def seen_save(state, data):
    path = os.path.join(state, SEEN)
    with open(path + ".tmp", "w") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    os.replace(path + ".tmp", path)


def browser_state(tree, state, dl_dir, esr, net, not_checked, today=None):
    """What the review knows of OSYR Browser, or None when the tree has no such package."""
    try:
        with open(os.path.join(tree, "package", "osyr-browser", "osyr-browser.mk")) as fh:
            version, number, _ = browser_pin(fh.read())
    except OSError:
        return None
    if not version or not number:
        return None
    b = {"current": f"{version}-{number}", "version": version, "esr": esr if esr and RE_ESR.fullmatch(esr) else None}
    if b["esr"] and version_key(b["esr"]) > version_key(version):
        seen = seen_load(state)
        entry = seen.get(b["esr"])
        if not isinstance(entry, dict):
            entry = seen[b["esr"]] = {"first_seen": (today or datetime.date.today()).isoformat(), "named": False}
            seen_save(state, seen)
        b["first_seen"], b["unnamed"] = entry.get("first_seen"), not entry.get("named")
    try:
        with open(os.path.join(tree, "browser-build", "toolchains.lock")) as fh:
            b["locked"] = (b["esr"] or version) in json.load(fh)
    except (OSError, ValueError, TypeError):
        b["locked"] = False
    if b["esr"] == version:
        data, why = browser_manifest(tree, dl_dir, net)
        changed = None
        if data is not None:
            changed, why = recipe_changes(tree, str(data.get("recipe_commit") or ""))
        if changed is None:
            not_checked.append(f"whether OSYR Browser's recipe changed: {why}")
        b["recipe_changed"] = changed or []
    return b


def classify_browser(b):
    """(safe, needs_person) for OSYR Browser."""
    b = b or {}
    version, esr = b.get("version"), b.get("esr")
    if not version or not esr:
        return [], []
    item = {"kind": "browser", "from": b.get("current"), "to": esr}
    if version_key(esr) > version_key(version):
        if esr.split(".")[0] != version.split(".")[0]:
            return [], [dict(item, why="a new ESR series: the recipe and the person's profile may need work, a person "
                                       "decides (docs/FIREFOX-MAIN-PLAN.md 1.6)")]
        item["due"] = "a new ESR of the same series"
    elif esr == version and b.get("recipe_changed"):
        item["due"] = "browser-build/ changed: " + ", ".join(b["recipe_changed"][:5])
    else:
        return [], []
    if not b.get("locked"):
        item["note"] = (f"browser-build/toolchains.lock has no entry for {esr}: the build waits until a person runs "
                        "UPDATE_LOCK=1 (browser-build/README.md)")
    return [item], []


# --- the decision ---------------------------------------------------------------------------------------------------

def classify(r):
    """(safe, needs_person) from a review dict. Safe items are what weekly-build.py may apply by itself."""
    safe, person = [], []
    br = r.get("buildroot") or {}
    if br.get("point"):
        why = []
        if not br.get("tag_verified"):
            why.append("tag signature: " + (br.get("tag_why") or "not checked"))
        if br.get("defconfig_error"):
            why.append("the new tree did not take our defconfig: " + br["defconfig_error"])
        if br.get("lost_options"):
            why.append("options our defconfig sets that the new Buildroot lacks: " + ", ".join(br["lost_options"]))
        lic = [c["name"] for c in br.get("changes") or [] if c.get("licence_from") != c.get("licence_to")]
        if lic:
            why.append("licence changed: " + ", ".join(lic))
        if br.get("same_version_hash_changes"):
            why.append("hash changed for an unchanged version: " + ", ".join(br["same_version_hash_changes"]))
        if br.get("changes") is None:
            why.append("could not compare the new tree's packages with ours")
        if br.get("gone"):
            why.append("packages that would leave the image: " + ", ".join(br["gone"]))
        down = [f"{c['name']} {c['from']} -> {c['to']}" for c in br.get("changes") or []
                if c.get("from") and c.get("to") and version_key(c["to"]) < version_key(c["from"])]
        if down:
            why.append("versions that would go DOWN: " + ", ".join(down))
        cc = br.get("config_changes") or {}
        for key, label in (("lost", "options the full .config would lose"),
                           ("changed", "options whose value would change")):
            if cc.get(key):
                why.append(f"{label}: " + ", ".join(cc[key][:10]) + (" ..." if len(cc[key]) > 10 else ""))
        added = [n for n in br.get("added") or [] if not n.startswith("host-")]
        if added:
            why.append("packages that would enter the image: " + ", ".join(added))
        item = {"kind": "buildroot", "from": br.get("current"), "to": br["point"]}
        if why:
            person.append(dict(item, why="; ".join(why)))
        else:
            safe.append(item)
    for s in br.get("newer_series") or []:
        person.append({"kind": "buildroot-series", "from": br.get("current"), "to": s,
                       "why": "a new Buildroot series (new package versions, possibly new defaults): a person decides"})
    k = r.get("kernel") or {}
    if k.get("newest") and k["newest"] != k.get("current") and \
            version_key(k["newest"]) > version_key(k.get("current") or "0"):
        why = []
        if k.get("eol"):
            why.append("the series is end of life")
        if not k.get("sha256"):
            why.append("no sha256 for the tarball in kernel.org's signed list")
        if not k.get("sums_verified"):
            why.append("sums signature: " + (k.get("sums_why") or "not checked"))
        item = {"kind": "kernel", "from": k.get("current"), "to": k["newest"], "sha256": k.get("sha256")}
        if why:
            person.append(dict(item, why="; ".join(why)))
        else:
            safe.append(item)
    elif k.get("eol"):
        person.append({"kind": "kernel-series", "from": k.get("current"), "to": None,
                       "why": f"kernel series {kernel_series(k.get('current'))} is end of life on kernel.org"})
    if k.get("missing"):
        person.append({"kind": "kernel-series", "from": k.get("current"), "to": None,
                       "why": "kernel.org no longer lists this series (end of life)"})
    for v in k.get("newer_series") or []:
        person.append({"kind": "kernel-series", "from": k.get("current"), "to": v,
                       "why": "a new kernel series: drivers and config change, a person decides"})
    for p in r.get("ours") or []:
        if p.get("newest") or p.get("newest_same_line"):
            person.append({"kind": "package", "name": p["name"], "from": p.get("version"),
                           "to": p.get("newest_same_line") or p.get("newest"),
                           "why": "a package of OSYR's package/ folder: its .mk, .hash and licence are ours to check"})
    bsafe, bperson = classify_browser(r.get("browser"))
    return safe + bsafe, person + bperson


# --- the report -----------------------------------------------------------------------------------------------------

def render_text(r):
    """The short human text of a review."""
    L = [f"OSYR package review, {r.get('date', '?')} (tree {r.get('tree_commit', '?')[:8]})", ""]
    br, k = r.get("buildroot") or {}, r.get("kernel") or {}
    L.append(f"Buildroot {br.get('current')}: " + (f"{br['point']} is out on the same stable branch"
                                                    if br.get("point") else
                                                    "newest of its stable branch" if br.get("checked") else
                                                    "NOT CHECKED (" + (br.get("why") or "no data") + ")"))
    if br.get("changes"):
        L.append(f"  it updates {len(br['changes'])} packages of the image: " +
                 ", ".join(f"{c['name']} {c['from']}->{c['to']}" for c in br["changes"][:12]) +
                 (" ..." if len(br["changes"]) > 12 else ""))
    if br.get("gone") or br.get("added"):
        L.append(f"  packages it removes: {', '.join(br.get('gone') or []) or 'none'}; adds: "
                 f"{', '.join(br.get('added') or []) or 'none'}")
    cc = br.get("config_changes") or {}
    if any(cc.values()):
        L.append(f"  its .config for our defconfig: {len(cc.get('lost') or [])} options lost, "
                 f"{len(cc.get('changed') or [])} changed, {len(cc.get('added') or [])} added")
    if br.get("not_compared"):
        L.append(f"  not compared: {br['not_compared']}")
    if br.get("newer_series"):
        L.append(f"  newer series: {', '.join(br['newer_series'])}")
    L.append(f"Kernel {k.get('current')}: " + (f"{k['newest']} is the newest of the series" +
                                               (" (END OF LIFE)" if k.get("eol") else "")
                                               if k.get("newest") and k["newest"] != k.get("current") else
                                               "newest of its series" if k.get("checked") else
                                               "NOT CHECKED (" + (k.get("why") or "no data") + ")"))
    safe, person = r.get("safe", []), r.get("needs_person", [])
    L.append("")
    L.append("Safe updates (applied on Sunday night): " + (", ".join(f"{s['kind']} {s['from']} -> {s['to']}"
                                                                     for s in safe) or "none"))
    for s in safe:
        if s["kind"] == "browser":
            L.append(f"  browser: {s.get('due')}" + (f"; {s['note']}" if s.get("note") else ""))
    L.append(f"Needs a person: {len(person)}")
    for p in person[:25]:
        L.append(f"  - {p['kind']} {p.get('name', '')} {p.get('from')} -> {p.get('to')}: {p['why']}".replace("  ", " "))
    if len(person) > 25:
        L.append(f"  ... and {len(person) - 25} more in the JSON")
    pk = r.get("packages") or []
    behind = [p for p in pk if p.get("newest_same_line")]
    L.append("")
    L.append(f"Packages: {len(pk)} ({sum(1 for p in pk if p['type'] == 'target')} in the image, "
             f"{sum(1 for p in pk if p['type'] == 'host')} build tools); upstream has a newer release of the same "
             f"line for {len(behind)}, unknown for {sum(1 for p in pk if p.get('upstream') == 'unknown')}")
    cv = r.get("cves")
    if isinstance(cv, dict):
        hit = sorted(cv.items(), key=lambda x: -len(x[1]["affects"]))
        L.append(f"CVEs: {sum(len(v['affects']) for v in cv.values())} known in {len(cv)} packages" +
                 (": " + ", ".join(f"{n} {len(v['affects'])}" for n, v in hit[:10]) if hit else ""))
    else:
        L.append(f"CVEs: NOT CHECKED ({r.get('cve_why') or 'disabled'})")
    ff = r.get("firefox") or {}
    if ff:
        L.append(f"OSYR Browser (Firefox ESR, our build, package/osyr-browser): {ff.get('ours') or 'unknown'}, "
                 f"current ESR {ff.get('esr') or 'unknown'}")
    L.append(f"Models: {len(r.get('models') or [])} pinned downloads (not checked for updates: models change by a "
             f"person's decision). Python wheels pinned: {len(r.get('wheels') or [])}.")
    if r.get("not_checked"):
        L.append("")
        L.append("Could not be checked:")
        for x in r["not_checked"][:15]:
            L.append(f"  - {x}")
        if len(r["not_checked"]) > 15:
            L.append(f"  ... and {len(r['not_checked']) - 15} more in the JSON")
    return "\n".join(L) + "\n"


# --- the run --------------------------------------------------------------------------------------------------------

def review(tree, buildroot, state, net, cve=True, info_file=None, log=print):
    """The whole review (one at a time per state folder: the daily one and the Sunday build's share the scratch
    folders)."""
    import fcntl
    os.makedirs(state, exist_ok=True)
    with open(os.path.join(state, "review.lock"), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        return _review(tree, buildroot, state, net, cve, info_file, log)


def _review(tree, buildroot, state, net, cve, info_file, log):
    r = {"date": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "tree": tree,
         "not_checked": []}
    c = subprocess.run(["git", "-C", tree, "rev-parse", "HEAD"], capture_output=True, text=True)
    r["tree_commit"] = c.stdout.strip() or "?"
    signers = read_signers(os.path.join(tree, "scripts", "weekly", "trusted-signers.txt"))
    br_v, k_v = current_pins(tree)

    # the package list
    if info_file:
        info = json.load(open(info_file))
    else:
        info = show_info(tree, buildroot, os.path.join(state, "br-config"), log)
    if not info:
        r["error"] = "could not read the package list (Buildroot's show-info)"
        return r
    pkgs = packages_of(info, tree)
    r["packages"] = pkgs

    # Buildroot's stable line
    br = {"current": br_v}
    tags = net.ls_remote_tags(BR_URL)
    if tags is None:
        br["why"] = "no network" if net.offline else "could not list Buildroot's tags"
        r["not_checked"].append("Buildroot's newer releases: " + br["why"])
    else:
        br["checked"] = True
        br["point"], br["newer_series"] = br_newer(tags, br_v)
        if br["point"]:
            br.update(inspect_buildroot(tree, state, br_v, br["point"], signers, pkgs, log))
    r["buildroot"] = br

    # the kernel
    k = {"current": k_v}
    rel = net.json(KERNEL_RELEASES)
    if rel is None:
        k["why"] = "no network" if net.offline else "could not read kernel.org's releases"
        r["not_checked"].append("the kernel's newest patch level: " + k["why"])
    else:
        k["checked"] = True
        n = kernel_newest(rel, k_v)
        k["newer_series"] = kernel_newer_series(rel, k_v)
        if n is None:
            k["missing"] = True
        else:
            k["newest"], k["eol"] = n["version"], n["eol"]
            if version_key(n["version"]) > version_key(k_v or "0"):
                k.update(kernel_sums(net, n["version"], signers, state))
    r["kernel"] = k

    # upstream versions: release-monitoring for Buildroot's packages, git tags for ours
    def upstream(p):
        if p["local"]:
            return p, "local", None, []
        if p["ours"]:
            repo = git_repo_of(p["uris"])
            if not repo:
                return p, "unknown", None, []
            return p, "git tags", repo, tag_versions(net.ls_remote_tags(repo))
        top, vs = release_monitoring(net, p["name"])
        return p, "release-monitoring", None, vs or ([top] if top else [])
    if net.offline:
        for p in pkgs:
            p["upstream"] = "unknown"
        r["not_checked"].append("upstream versions of the packages: no network")
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
            for p, how, repo, vs in ex.map(upstream, pkgs):
                p["upstream"] = how if vs or how == "local" else "unknown"
                if repo:
                    p["repo"] = repo
                cur = p.get("version") or ""
                if vs and cur:
                    p["newest"] = newest(vs, cur)
                    p["newest_same_line"] = newest(vs, cur, same_line=True)
        unknown = [p["name"] for p in pkgs if p.get("upstream") == "unknown"]
        if unknown:
            r["not_checked"].append(f"upstream version unknown for {len(unknown)} packages: " +
                                    ", ".join(unknown[:20]) + (" ..." if len(unknown) > 20 else ""))
    r["ours"] = [p for p in pkgs if p["ours"] and not p["local"]]

    # CVEs
    if not cve:
        r["cve_why"] = "disabled (--no-cve)"
    else:
        nvd = os.path.join(state, "nvd")
        ok, why = update_nvd(nvd, net.offline, log)
        if not ok:
            r["cve_why"] = why
            r["not_checked"].append("CVEs: " + why)
        else:
            try:
                r["cves"] = check_cves(load_cve_module(buildroot), nvd, pkgs)
                r["nvd"] = why
            except Exception as e:   # (Buildroot's module or the data changed shape: said, not hidden)
                r["cve_why"] = f"Buildroot's CVE matcher failed: {type(e).__name__}: {e}"
                r["not_checked"].append("CVEs: " + r["cve_why"])

    # pinned outside Buildroot
    ours = None
    try:
        with open(os.path.join(tree, "package/osyr-browser/osyr-browser.mk")) as fh:
            var = dict(re.findall(r"^OSYR_BROWSER_(MOZILLA_VERSION|RELEASE) = (\S+)$", fh.read(), re.M))
        ours = f"{var['MOZILLA_VERSION']}-{var['RELEASE']}"
    except (OSError, KeyError):
        r["not_checked"].append("OSYR Browser's version: package/osyr-browser cannot be read")
    ffv = net.json(FIREFOX_VERSIONS)
    esr = ffv.get("FIREFOX_ESR") if isinstance(ffv, dict) and isinstance(ffv.get("FIREFOX_ESR"), str) \
        and RE_VERSION.match(ffv["FIREFOX_ESR"]) else None
    r["firefox"] = {"ours": ours, "esr": esr}
    if esr is None:
        r["not_checked"].append("Firefox ESR's current version: " + ("no network" if net.offline else "no answer"))
    dl_dir = os.environ.get("BR2_DL_DIR") or os.path.join(buildroot, "dl")
    b = browser_state(tree, state, dl_dir, esr, net, r["not_checked"])
    if b:
        r["browser"] = b
    r["models"] = model_pins(tree)
    r["wheels"] = wheel_pins(tree)
    r["network_errors"] = net.errors[:50]
    r["safe"], r["needs_person"] = classify(r)
    return r


def inspect_buildroot(tree, state, current, point, signers, pkgs, log):
    """Fetch both tags (shallow) into the state's own git store, check the new tag's signature, unpack the new tree
    and run show-info there: what it would change in our image."""
    out = {}
    git = os.path.join(state, "buildroot.git")
    if not os.path.isdir(git):
        subprocess.run(["git", "init", "-q", "--bare", git], check=True)
    refs = [f"refs/tags/{t}:refs/tags/{t}" for t in (current, point)]
    r = subprocess.run(["git", "--git-dir", git, "fetch", "-q", "--depth", "1", "--no-tags", "--", BR_URL, *refs],
                       capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        out["tag_why"] = f"fetch failed: {r.stderr.strip()[-200:]}"
        out["changes"] = None
        return out
    new_tree = os.path.join(state, f"buildroot-{point}")
    scratch = os.path.join(state, f"br-config-{point}")
    out["tag_verified"], out["tag_why"] = verify_git_tag(git, point, signers)
    if out["tag_verified"]:
        out["tag_object"] = tag_object_id(git, point)
    # a .hash line for the same file name in both trees with another sha256: an archive with the same name is the same
    # version published again (suspicious); a licence file of a package whose version did not change means its
    # licence text changed. Only the packages of our image count.
    out["hash_changes"] = same_version_hash_changes(git, current, point)
    # Nothing of an unverified tree is unpacked or run (its Makefile is code): the comparison waits for a good
    # signature. A tree unpacked by an earlier run is never reused either.
    shutil.rmtree(new_tree, ignore_errors=True)
    shutil.rmtree(scratch, ignore_errors=True)
    if not out["tag_verified"]:
        out["changes"] = None
        out["not_compared"] = "the new tree is not unpacked or run before its tag signature is good"
        return out
    os.makedirs(new_tree)
    a = subprocess.Popen(["git", "--git-dir", git, "archive", out["tag_object"]], stdout=subprocess.PIPE)
    t = subprocess.run(["tar", "-x", "-C", new_tree], stdin=a.stdout)
    a.wait()
    if a.returncode or t.returncode:
        out["defconfig_error"] = "could not unpack the new tree"
        out["changes"] = None
        return out
    info = show_info(tree, new_tree, scratch, log)
    if not info:
        out["defconfig_error"] = "defconfig or show-info failed (see the job log)"
        out["changes"] = None
        return out
    out["lost_options"] = lost_options(config_symbols(os.path.join(tree, "configs", DEFCONFIG)),
                                       config_symbols(os.path.join(scratch, ".config")))
    lost, changed, added = config_changes(config_symbols(os.path.join(state, "br-config", ".config")),
                                          config_symbols(os.path.join(scratch, ".config")))
    out["config_changes"] = {"lost": lost, "changed": changed, "added": added}
    changes, added, gone = compare_trees(pkgs, packages_of(info, tree))
    out["changes"], out["added"], out["gone"] = changes, added, gone
    out["same_version_hash_changes"] = suspicious_hashes(out["hash_changes"], pkgs, changes)
    return out


ARCHIVE = re.compile(r"\.(tar(\.\w+)?|tgz|tbz2|txz|zip|gz|bz2|xz|zst)$")


def suspicious_hashes(hash_changes, pkgs, changes):
    """From [(package folder, file name[, 'changed'|'removed'])]: those of packages in our image where it means a
    published file changed under the same name (an archive), a licence text changed while the version did not, or a
    hash Buildroot checked is gone while the version did not change."""
    names = {p["name"] for p in pkgs} | {p["name"][5:] for p in pkgs if p["name"].startswith("host-")}
    versions = {}
    for p in pkgs:
        if p.get("version"):
            versions.setdefault(p["name"][5:] if p["name"].startswith("host-") else p["name"], set()).add(p["version"])
    bumped = {c["name"] for c in changes if c["from"] != c["to"]}
    bumped |= {n[5:] for n in bumped if n.startswith("host-")}
    out = []
    for item in hash_changes:
        pkg, name = item[0], item[1]
        how = item[2] if len(item) > 2 else "changed"
        if pkg not in names:
            continue
        if how == "removed":
            # (a .hash file lists several versions, as linux.hash does: an archive of a version we do not use may go;
            # the archive of the version we build, or a licence file of an unchanged package, may not)
            ours = not ARCHIVE.search(name) or any(v in name for v in versions.get(pkg, ()))
            if pkg not in bumped and ours:
                out.append(f"{pkg}:{name} (hash removed)")
        elif ARCHIVE.search(name) or pkg not in bumped:
            out.append(f"{pkg}:{name}")
    return sorted(out)


HASH_LINE = re.compile(r"^([+-])(md5|sha1|sha224|sha256|sha384|sha512)\s+([0-9a-fA-F]+)\s+(\S+)")


def parse_hash_diff(text):
    """[(package, file name, 'changed'|'removed')] from 'git diff' of .hash files: any hash type; a file name whose
    hash of some type is different, or whose hash line (or whole .hash file) is gone."""
    old, new = {}, {}
    cur_old = cur_new = None
    for line in text.splitlines():
        if line.startswith("--- "):
            cur_old = line[6:] if line.startswith("--- a/") else None
            continue
        if line.startswith("+++ "):
            cur_new = line[6:] if line.startswith("+++ b/") else None
            continue
        m = HASH_LINE.match(line)
        if not m:
            continue
        f = (cur_new or cur_old) if m.group(1) == "+" else (cur_old or cur_new)
        if f:
            (old if m.group(1) == "-" else new)[(f, m.group(4), m.group(2))] = m.group(3).lower()
    out = set()
    for (f, name, kind), h in old.items():
        if (f, name, kind) in new:
            if new[(f, name, kind)] != h:
                out.add((pkg_of_hash_file(f), name, "changed"))
        elif not any(k[0] == f and k[1] == name for k in new):
            out.add((pkg_of_hash_file(f), name, "removed"))
    return sorted(out)


def same_version_hash_changes(git, a, b):
    """The .hash entries that changed or disappeared between two Buildroot tags (parse_hash_diff)."""
    r = subprocess.run(["git", "--git-dir", git, "diff", "-U0", a, b, "--", "*.hash"], capture_output=True, text=True)
    return parse_hash_diff(r.stdout)


def pkg_of_hash_file(path):
    """package/<pkg>/[<version>/]<pkg>.hash or linux/<version>/linux.hash -> the package's name."""
    return os.path.basename(path)[:-len(".hash")] if path.endswith(".hash") else os.path.basename(os.path.dirname(path))


def kernel_sums(net, version, signers, state):
    """sha256 of linux-<version>.tar.xz from kernel.org's signed list, with the signature checked."""
    out = {"sums_verified": False}
    major = version.split(".")[0]
    text = net.get(KERNEL_SUMS.format(major=major))
    if text is None:
        out["sums_why"] = "could not download sha256sums.asc"
        return out
    problem = keyring_problem(KEYRING)
    if problem:
        out["sums_why"] = problem
        return out
    os.makedirs(state, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=state) as d:
        p = os.path.join(d, "sha256sums.asc")
        with open(p, "w") as f:
            f.write(text)
        status, verified = gpgv_check(p, None)
    if verified is None:
        out["sums_why"] = "gpgv did not accept the signature"
        return out
    out["sums_verified"], out["sums_why"] = signature_ok(status, signers, "kernel")
    # only what gpgv itself says was signed is read
    out["sha256"] = parse_sums(verified, f"linux-{version}.tar.xz") if out["sums_verified"] else None
    return out


def news(prev, cur):
    """What is new in `cur` against the previous review: safe updates and CVE identifiers not seen before; and a new
    Firefox ESR of Mozilla's that no mail has named yet (once)."""
    def safe_keys(r):
        return {(s["kind"], s.get("to")) for s in (r or {}).get("safe") or [] if s["kind"] != "browser"}

    def cve_keys(r):
        c = (r or {}).get("cves")
        return {(n, i) for n, v in c.items() for i in v.get("affects", [])} if isinstance(c, dict) else set()
    out = [f"safe update: {k} -> {t}" for k, t in sorted(safe_keys(cur) - safe_keys(prev))]
    b = (cur or {}).get("browser") or {}
    if b.get("unnamed"):
        out.append(f"Mozilla's Firefox ESR {b['esr']} is out, first seen {b.get('first_seen')} (OSYR Browser has "
                   f"{b.get('current')})")
    if isinstance((prev or {}).get("cves"), dict):   # (the first scan is not "news": everything would be)
        out += [f"CVE {i} in {n}" for n, i in sorted(cve_keys(cur) - cve_keys(prev))]
    return out


def mail_news(items, text, mail=os.environ.get("OSYR_WEEKLY_MAIL", os.path.expanduser("~/lambda-run/mail.py"))):
    if not items or not os.path.isfile(mail):
        return False
    body = "New since the last review:\n" + "\n".join(f"  - {x}" for x in items[:40]) + \
        (f"\n  ... and {len(items) - 40} more" if len(items) > 40 else "") + "\n\n" + text
    r = subprocess.run([sys.executable, mail, "[OSYR] Package review: something new"], input=body, text=True,
                       capture_output=True, timeout=120)
    return r.returncode == 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tree", default=ROOT)
    ap.add_argument("--buildroot", default=None, help="Buildroot source tree (default: TREE/build/buildroot)")
    ap.add_argument("--state", default=STATE)
    ap.add_argument("--json", default=None, help="default: STATE/review.json")
    ap.add_argument("--text", default=None, help="default: STATE/review.txt")
    ap.add_argument("--offline", action="store_true", help="no network: only what is known locally")
    ap.add_argument("--no-cve", action="store_true")
    ap.add_argument("--show-info", default=None, help="a saved 'make show-info' JSON instead of running Buildroot")
    ap.add_argument("--mail-on-change", action="store_true",
                    help="mail when there is a new safe update or a new CVE since the previous review")
    a = ap.parse_args(argv)
    tree = os.path.abspath(a.tree)
    buildroot = os.path.abspath(a.buildroot or os.path.join(tree, "build", "buildroot"))
    os.makedirs(a.state, exist_ok=True)
    r = review(tree, buildroot, a.state, Net(a.offline), cve=not a.no_cve, info_file=a.show_info)
    js, tx = a.json or os.path.join(a.state, "review.json"), a.text or os.path.join(a.state, "review.txt")
    try:
        prev = json.load(open(js))
    except (OSError, ValueError):
        prev = None
    with open(js + ".tmp", "w") as f:
        json.dump(r, f, indent=1, sort_keys=True)
    os.replace(js + ".tmp", js)
    text = render_text(r) if "error" not in r else f"OSYR package review: {r['error']}\n"
    with open(tx, "w") as f:
        f.write(text)
    print(text, end="")
    print(f"(JSON: {js})")
    if a.mail_on_change and "error" not in r:
        items = news(prev, r)
        mailed = mail_news(items, text)
        if mailed and (r.get("browser") or {}).get("unnamed"):
            seen = seen_load(a.state)
            if isinstance(seen.get(r["browser"]["esr"]), dict):
                seen[r["browser"]["esr"]]["named"] = True
                seen_save(a.state, seen)
        print(f"news: {len(items)}" + (" (mailed)" if mailed else ""))
    return 2 if "error" in r else 0


if __name__ == "__main__":
    sys.exit(main())
