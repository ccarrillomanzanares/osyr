"""OSYR — the other browser's engine: Mozilla's own Firefox ESR, unchanged, downloaded from Mozilla, checked and
installed outside the A/B image (docs/BROWSER-ENGINE-STUDY.md, phase A; docs/SECURITY.md "17. The other browser").

People never see the name of this module: OSYR calls the program "the other browser" (decided 20 Dec 2026: our own
name, no Mozilla marks in OSYR's texts). This is the developers' side, so it says what it is.

Who runs it: osyr-firefox-update@.service, as its own account (osyr-firefox, uid 971), never root and never a
person. The account owns the one folder it writes, BASE (/home/.osyr/firefox): the people's programs and the
assistant's box run as the people and cannot change a file of it; the image stays read-only; one copy serves every
person of the computer. Two ways in:

    osyr-firefox-update run --by person   first use (the launcher, `osyr update other-browser now`): installs or
                                          updates; skips the network when a check succeeded less than 10 min ago;
                                          a network failure is tried once more, then said
    osyr-firefox-update run --by timer    daily (osyr-firefox-update.timer): updates an installed copy; does
                                          nothing on a computer where nobody asked for it yet. A network failure
                                          is tried again in the same run for about 10 minutes (RETRY_PAUSES)
    osyr-firefox-update rollback          the administrator's: back to the version before, and that newer
                                          version is held (not installed again; a later one is)
    osyr-firefox-update status            the state file, as JSON

The trust chain, in order; a step that fails stops everything and is written to the state file (and the journal):
  1. HTTPS to Mozilla's own two hosts only (product-details.mozilla.org for the version number,
     archive.mozilla.org for the files), certificates checked; a redirect elsewhere is refused.
  2. The release's SHA512SUMS must carry a valid OpenPGP signature (SHA512SUMS.asc) made by a key whose primary
     fingerprint is PINNED below. Mozilla's signing subkeys change about every two years: the release folder's KEY
     file is imported each time on top of the copy in the image, and gpg accepts a subkey only when the pinned
     primary key certifies it; revocations in either copy stand. A new primary key would stop every update
     (SIG_KEY_UNKNOWN, told to the person) until an OSYR update brings the new fingerprint.
  3. The tarball's SHA-512 must be the one SHA512SUMS lists for exactly that version and language, before a byte
     of it is unpacked.
  4. No downgrade: the version must be at least the one installed and at least the image's floor (FLOOR_FILE).
  5. Unpacked by this code (never tar): regular files and folders only, under firefox/, no '..', no absolute
     path, no links, devices or fifos, no setuid; sizes capped. Then application.ini must name the same version.
  6. Installed beside the running one, switched with one rename of a symbolic link (current), the one before kept
     (previous) for a rollback. An interrupted run leaves the old version in place; the next run tidies up.
"""
import errno
import fcntl
import hashlib
import json
import lzma
import os
import re
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("OSYR_FIREFOX_BASE", "/home/.osyr/firefox")
SHARE = os.environ.get("OSYR_FIREFOX_SHARE", "/usr/share/osyr/firefox")
KEY_FILE = os.path.join(SHARE, "mozilla-release-key.asc")       # Mozilla's KEY file, as of the image's build
FLOOR_FILE = os.path.join(SHARE, "min-version")                  # the lowest version this image accepts
POLICIES = os.environ.get("OSYR_FIREFOX_POLICIES", "/etc/firefox/policies/policies.json")
LOOK = os.environ.get("OSYR_LOGIN_LOOK", "/var/lib/osyr/login-look.conf")   # the computer's language
GPG = "/usr/bin/gpg"
# "Mozilla Software Releases <release@mozilla.com>", rsa4096 of 2015-07-17: the key that signs Firefox's releases
# (archive.mozilla.org/pub/firefox/releases/<version>/KEY). Changing it is a security change: docs/SECURITY.md 17.
PINNED = "14F26682D0916CDD81E37B6D61B7B526D98F0353"

VERSIONS_URL = "https://product-details.mozilla.org/1.0/firefox_versions.json"
RELEASES = "https://archive.mozilla.org/pub/firefox/releases/"
HOSTS = ("product-details.mozilla.org", "archive.mozilla.org")
AGENT = "osyr-update/1"

# Caps: what Mozilla serves is a few times smaller (versions 1 kB, sums 0.9 MB, KEY 32 kB, tarball 85 MB, unpacked
# 310 MB in 53 files, Dec 2026)
LIMITS = {"versions": 64 << 10, "sums": 8 << 20, "asc": 16 << 10, "key": 1 << 20, "tarball": 300 << 20}
MAX_FILE, MAX_TOTAL, MAX_ENTRIES, MAX_DEPTH = 400 << 20, 1200 << 20, 20000, 16
NEED_FREE = 1500 << 20
RECENT = 600            # seconds: a person's run within this of a good check does not ask the network again
# The installed release's signature older than this: three or more newer ESR releases should exist, so the checks that
# say "this is the latest" are not to be believed (a network that answers for Mozilla's version list can freeze the
# browser at an old version with every check succeeding). ESR releases came every 14 days in 2026 (153.1 to 153.9;
# twice 7, once 28 days): 56 days is the age at which, with releases every two weeks, three newer ones should be out,
# and leaves room for one 28-day gap. docs/SECURITY.md 17.
STALE_DAYS = 56
TIMEOUT = 60            # seconds per network read
# A check that failed for want of a network is tried again by the same run: the daily timer catches up the moment the
# computer starts or wakes, before the Wi-Fi resolves names. The pauses (10 minutes in all) and, for a person who
# asked and is waiting, one short one; no new try starts later than RETRY_WINDOW after the first began.
RETRY_PAUSES = {"timer": (20, 40, 80, 160, 300), "person": (5,)}
RETRY_WINDOW = 660
NO_NETWORK = {errno.ENETDOWN, errno.ENETUNREACH, errno.EHOSTDOWN, errno.EHOSTUNREACH, errno.EADDRNOTAVAIL,
              errno.ETIMEDOUT}
REQUIRED = ("firefox/firefox", "firefox/libxul.so", "firefox/application.ini")
# The computer's language (the login screen's) → Mozilla's build of that language
LOCALES = {"es": "es-ES", "en": "en-US", "fr": "fr", "ca": "ca", "de": "de", "it": "it", "pt": "pt-PT"}

VERSION = re.compile(r"(\d{1,4})\.(\d{1,3})(?:\.(\d{1,3}))?esr")
VERSION_DIR = re.compile(r"\d{1,4}\.\d{1,3}(?:\.\d{1,3})?esr")
SUM_LINE = re.compile(r"([0-9a-f]{128})  ([\x20-\x7e]{1,300})")   # (the Mac names have spaces)
NAME_PART = re.compile(r"[A-Za-z0-9._+@-]{1,255}")


class UpdateError(Exception):
    def __init__(self, code, detail="", network=False):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, str(detail)[:300]
        self.network = network      # the network was not there (network_down): tried again, told later


def parse_version(text):
    """'153.9.0esr' → (153, 9, 0); anything else is refused."""
    m = VERSION.fullmatch(text) if isinstance(text, str) else None
    if not m:
        raise UpdateError("BAD_VERSION", repr(text)[:60])
    return tuple(int(x or 0) for x in m.groups())


def floor():
    """The image's lowest version. A missing or unreadable file stops the run (FLOOR_MISSING): never 0.0.0."""
    try:
        with open(FLOOR_FILE, encoding="ascii") as f:
            text = f.read(64).strip()
    except (OSError, UnicodeDecodeError) as e:
        raise UpdateError("FLOOR_MISSING", type(e).__name__)
    try:
        return parse_version(text)
    except UpdateError:
        raise UpdateError("FLOOR_MISSING", "not a version")


# --- the network ----------------------------------------------------------------------------------------------

def allowed_url(url):
    p = urllib.parse.urlsplit(url)
    return p.scheme == "https" and p.hostname in HOSTS and p.port in (None, 443) and not p.username and not p.password


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed_url(newurl):
            raise UpdateError("BAD_HOST", f"redirected to {urllib.parse.urlsplit(newurl).hostname}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Redirects())


def network_down(e):
    """Whether a failed request says only that the network is not there: no name resolution, no route, a timeout, a
    connection refused, reset or cut. A certificate that is refused, any other TLS fault, an HTTP answer and a fault
    of this computer (a full disk) are not: they are told at once."""
    if isinstance(e, urllib.error.HTTPError):
        return False
    if isinstance(e, urllib.error.URLError):
        e = e.reason
    if isinstance(e, ssl.SSLError):
        return isinstance(e, ssl.SSLEOFError) or "timed out" in str(e)
    if isinstance(e, (socket.gaierror, TimeoutError, ConnectionError)):
        return True
    return isinstance(e, OSError) and e.errno in NO_NETWORK


def fetch(url, limit, out=None):
    """The body of an HTTPS address of Mozilla's (bytes), or, with out (a file open for writing), written there;
    then the SHA-512 of what was written is returned. More than limit bytes is refused."""
    if not allowed_url(url):
        raise UpdateError("BAD_HOST", url[:120])
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    try:
        with _OPENER.open(req, timeout=TIMEOUT) as r:
            length = r.headers.get("Content-Length")
            if length is not None and (not length.isdigit() or int(length) > limit):
                raise UpdateError("TOO_BIG", f"{url.rsplit('/', 1)[-1]}: {length}")
            h, n, chunks = hashlib.sha512(), 0, []
            while True:
                b = r.read(1 << 16)
                if not b:
                    break
                n += len(b)
                if n > limit:
                    raise UpdateError("TOO_BIG", url.rsplit("/", 1)[-1])
                if out is None:
                    chunks.append(b)
                else:
                    out.write(b)
                    h.update(b)
            if length is not None and n != int(length):
                raise UpdateError("TRUNCATED", f"{n} of {length} bytes")
    except UpdateError:
        raise
    except urllib.error.HTTPError as e:
        raise UpdateError("NOT_FOUND" if e.code == 404 else "NET_FAILED", f"HTTP {e.code} {url.rsplit('/', 1)[-1]}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise UpdateError("NET_FAILED", f"{type(e).__name__}: {e}", network=network_down(e))
    return b"".join(chunks) if out is None else h.hexdigest()


def latest(get):
    """The ESR version Mozilla offers now."""
    try:
        data = json.loads(get(VERSIONS_URL, LIMITS["versions"]))
        v = data["FIREFOX_ESR"]
    except (ValueError, KeyError, TypeError) as e:
        raise UpdateError("BAD_VERSION_LIST", type(e).__name__)
    parse_version(v)
    return v


# --- the signature --------------------------------------------------------------------------------------------

def gpg(home, *args, stdin=None, timeout=60):
    try:
        # (--no-options: no gpg.conf; never a key fetched from the network; the trust model plays no part, the pinned
        # primary key is checked in VALIDSIG; the keyring is the homedir's pubring.kbx: see verify_signature)
        return subprocess.run([GPG, "--homedir", home, "--batch", "--no-autostart", "--no-tty", "--no-greeting",
                               "--no-options", "--no-auto-key-retrieve", "--no-auto-key-locate",
                               "--trust-model", "always", "--status-fd", "1", *args], input=stdin, capture_output=True, timeout=timeout,
                              env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as e:
        raise UpdateError("GPG_FAILED", f"{type(e).__name__}: {e}")


def primary_keys(home):
    p = gpg(home, "--with-colons", "--fingerprint", "--list-keys")
    out, want = [], False
    for line in p.stdout.decode(errors="replace").splitlines():
        f = line.split(":")
        if f[0] == "pub":
            want = True
        elif f[0] == "fpr" and want:
            out.append(f[9])
            want = False
        elif f[0] == "sub":
            want = False
    return out


def verify_signature(sums, asc, fresh_key, work, pinned=PINNED, key_file=None):
    """Raises unless asc is a good signature over sums by a key certified by the pinned primary key. Returns the
    signature's time (seconds since 1970). fresh_key: Mozilla's KEY file of the release (bytes) or None."""
    key_file = key_file or KEY_FILE
    home = tempfile.mkdtemp(prefix="gnupg-", dir=work)
    os.chmod(home, 0o700)
    # An empty common.conf: GnuPG 2.4.1 and later (the image has 2.5) may write "use-keyboxd" into the common.conf of
    # a new home, and keyboxd is a daemon that --no-autostart does not start: imports would fail. With the file there
    # gpg keeps the classic pubring.kbx in the home.
    with open(os.path.join(home, "common.conf"), "w") as f:
        f.write("# OSYR: the classic keyring in this folder, no keyboxd\n")
    try:
        try:
            with open(key_file, "rb") as f:
                known = f.read(LIMITS["key"] + 1)
        except OSError as e:
            raise UpdateError("KEY_FILE_BAD", f"{type(e).__name__}")
        gpg(home, "--import", stdin=known)
        if primary_keys(home) != [pinned]:
            raise UpdateError("KEY_FILE_BAD", "the image's key file is not the pinned key alone")
        if fresh_key:
            gpg(home, "--import", stdin=fresh_key)   # (new subkeys bound by the pinned key; other keys are ignored below)
        if not asc or b"BEGIN PGP SIGNATURE" not in asc:
            raise UpdateError("SIG_MISSING")
        s, a = os.path.join(home, "SHA512SUMS"), os.path.join(home, "SHA512SUMS.asc")
        for path, data in ((s, sums), (a, asc)):
            with open(path, "wb") as f:
                f.write(data)
        p = gpg(home, "--verify", "--", a, s, timeout=120)
        status = [line.split() for line in p.stdout.decode(errors="replace").splitlines()
                  if line.startswith("[GNUPG:] ")]
        kinds = [x[1] for x in status if len(x) > 1]
        bad = {"BADSIG", "ERRSIG", "EXPSIG", "EXPKEYSIG", "REVKEYSIG", "NO_PUBKEY", "NODATA", "BADARMOR"} & set(kinds)
        valid = [x for x in status if len(x) > 2 and x[1] == "VALIDSIG"]
        if "NO_PUBKEY" in kinds or (valid and valid[0][-1] != pinned):
            raise UpdateError("SIG_KEY_UNKNOWN", "signed by a key the pinned Mozilla key does not certify")
        if bad or p.returncode != 0 or kinds.count("NEWSIG") != 1 or len(valid) != 1 or kinds.count("GOODSIG") != 1:
            raise UpdateError("SIG_BAD", ",".join(sorted(bad)) or f"gpg exit {p.returncode}")
        try:
            return int(valid[0][4])
        except (IndexError, ValueError):
            raise UpdateError("SIG_BAD", "no signature time")
    finally:
        shutil.rmtree(home, ignore_errors=True)


def listed_sum(sums, version, locale):
    """The SHA-512 SHA512SUMS lists for linux-x86_64/<locale>/firefox-<version>.tar.xz (exactly one line)."""
    want = f"linux-x86_64/{locale}/firefox-{version}.tar.xz"
    try:
        text = sums.decode("ascii")
    except UnicodeDecodeError:
        raise UpdateError("SUMS_BAD", "not ASCII")
    found = []
    for line in text.splitlines():
        m = SUM_LINE.fullmatch(line)
        if not m:
            raise UpdateError("SUMS_BAD", line[:80])
        if m.group(2) == want:
            found.append(m.group(1))
    if len(found) != 1:
        raise UpdateError("SUMS_BAD", f"{len(found)} lines for {want}")
    return found[0]


# --- unpacking ------------------------------------------------------------------------------------------------

def member_parts(name):
    """The parts of an archive member's name, or UNSAFE_ARCHIVE."""
    if not name or "\\" in name or "\0" in name or name.startswith("/"):
        raise UpdateError("UNSAFE_ARCHIVE", f"name {name[:80]!r}")
    parts = name.rstrip("/").split("/")
    if parts[0] != "firefox" or len(parts) > MAX_DEPTH \
            or any(p in ("", ".", "..") or not NAME_PART.fullmatch(p) for p in parts):
        raise UpdateError("UNSAFE_ARCHIVE", f"name {name[:80]!r}")
    return parts


def unpack(archive, dest):
    """Unpacks a .tar.xz into dest (an empty folder of ours): folders and regular files only. Returns the count."""
    seen, total, count = set(), 0, 0
    try:
        with tarfile.open(archive, mode="r|xz") as t:
            for m in t:
                count += 1
                if count > MAX_ENTRIES:
                    raise UpdateError("UNSAFE_ARCHIVE", "too many entries")
                parts = member_parts(m.name)
                rel = "/".join(parts)
                if rel in seen:
                    raise UpdateError("UNSAFE_ARCHIVE", f"twice: {rel[:80]}")
                seen.add(rel)
                if m.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE) or m.mode & 0o7000:
                    raise UpdateError("UNSAFE_ARCHIVE", f"{rel[:80]}: type {m.type!r} mode {oct(m.mode)}")
                parent = dest
                for p in parts[:-1]:          # (every folder is one we made: no link can be on the way)
                    parent = os.path.join(parent, p)
                    _mkdir(parent)
                path = os.path.join(parent, parts[-1])
                if m.type == tarfile.DIRTYPE:
                    _mkdir(path)
                    continue
                if m.size > MAX_FILE or total + m.size > MAX_TOTAL:
                    raise UpdateError("UNSAFE_ARCHIVE", f"{rel[:80]}: too big")
                total += m.size
                src = t.extractfile(m)
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o755 if m.mode & 0o111 else 0o644)
                with os.fdopen(fd, "wb") as out:
                    left = m.size
                    while left:
                        b = src.read(min(left, 1 << 16))
                        if not b:
                            raise UpdateError("UNSAFE_ARCHIVE", f"{rel[:80]}: cut short")
                        out.write(b)
                        left -= len(b)
                    out.flush()
                    os.fsync(out.fileno())
    except UpdateError:
        raise
    except (tarfile.TarError, lzma.LZMAError, EOFError) as e:
        raise UpdateError("UNSAFE_ARCHIVE", f"{type(e).__name__}: {e}")
    except OSError as e:
        raise UpdateError("NO_SPACE" if e.errno == errno.ENOSPC else "UNSAFE_ARCHIVE", f"{type(e).__name__}: {e}")
    return count


def _mkdir(path):
    try:
        os.mkdir(path, 0o755)
    except FileExistsError:
        st = os.lstat(path)
        if not stat.S_ISDIR(st.st_mode):
            raise UpdateError("UNSAFE_ARCHIVE", f"{os.path.basename(path)[:80]} is a file and a folder")


def check_tree(top, version):
    """The unpacked tree is whole and is the version that was asked for."""
    for rel in REQUIRED:
        p = os.path.join(top, rel)
        if not os.path.isfile(p) or os.path.islink(p):
            raise UpdateError("TREE_BAD", f"no {rel}")
    if not os.access(os.path.join(top, "firefox/firefox"), os.X_OK):
        raise UpdateError("TREE_BAD", "the program is not executable")
    try:
        with open(os.path.join(top, "firefox/application.ini"), encoding="utf-8") as f:
            ini = f.read(64 << 10)
    except (OSError, UnicodeDecodeError) as e:
        raise UpdateError("TREE_BAD", type(e).__name__)
    m = re.search(r"^Version=([0-9.]+)\s*$", ini, re.M)
    want = ".".join(str(x) for x in parse_version(version))
    have = m and ".".join(str(int(x)) for x in (m.group(1).split(".") + ["0"])[:3])
    if have != want:
        raise UpdateError("TREE_BAD", f"application.ini says {m and m.group(1)}, not {want}")
    for d, dirs, files in os.walk(top):
        for n in dirs + files:
            st = os.lstat(os.path.join(d, n))
            if stat.S_ISLNK(st.st_mode) or st.st_mode & 0o7022:
                raise UpdateError("TREE_BAD", f"{n}: mode {oct(st.st_mode)}")


def put_policies(top, policies=None):
    """The image's policy file, copied into the engine's distribution folder too (the image's /etc copy wins on
    Linux when it exists; this one covers a build that does not read /etc). Written whole, then renamed."""
    policies = policies or POLICIES
    with open(policies, "rb") as f:
        data = f.read(256 << 10)
    json.loads(data)
    dist = os.path.join(top, "firefox", "distribution")
    _mkdir(dist)
    tmp = os.path.join(dist, ".policies.json.new")
    with open(tmp, "wb") as f:
        f.write(data)
        os.fchmod(f.fileno(), 0o644)
    os.replace(tmp, os.path.join(dist, "policies.json"))


# --- the folder and the switch --------------------------------------------------------------------------------

def target(base, name):
    """The version a link (current, previous) points to, or None. Only 'versions/<version>' counts."""
    try:
        t = os.readlink(os.path.join(base, name))
    except OSError:
        return None
    m = re.fullmatch(r"versions/(" + VERSION_DIR.pattern + r")", t)
    if not m or not os.path.isdir(os.path.join(base, t)) or os.path.islink(os.path.join(base, t)):
        return None
    return m.group(1)


def set_link(base, name, version):
    """Points base/name to versions/<version> with one rename (never a moment without it)."""
    tmp = os.path.join(base, f".{name}.new")
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    os.symlink(f"versions/{version}", tmp)
    os.replace(tmp, os.path.join(base, name))
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def tidy(base):
    """Leftovers of an interrupted run, and versions neither current nor previous."""
    keep = {target(base, "current"), target(base, "previous")} - {None}
    shutil.rmtree(os.path.join(base, ".work"), ignore_errors=True)
    for n in (".current.new", ".previous.new", ".state.json.new"):
        try:
            os.unlink(os.path.join(base, n))
        except FileNotFoundError:
            pass
    vd = os.path.join(base, "versions")
    for n in (os.listdir(vd) if os.path.isdir(vd) else []):
        if n not in keep:
            p = os.path.join(vd, n)
            if os.path.islink(p) or not os.path.isdir(p):
                os.unlink(p)
            else:
                shutil.rmtree(p, ignore_errors=True)


TIMES = ("last_ok", "last_try", "signed_at", "installed_at", "rolled_back_at", "trying")
NAMES = ("version", "available", "held", "previous", "locale")


def read_state(base=None):
    """state.json, with every value checked: a garbled value is dropped, never trusted (times are whole numbers,
    versions are versions); a garbled file is an empty state."""
    try:
        with open(os.path.join(base or BASE, "state.json"), encoding="utf-8") as f:
            st = json.loads(f.read(64 << 10))
    except (OSError, ValueError):
        st = {}
    if not isinstance(st, dict):
        st = {}
    for k in TIMES:
        if k in st and not (type(st[k]) is int and 0 <= st[k] < 1 << 40):
            del st[k]
    for k in NAMES:
        if k in st and not (isinstance(st[k], str) and (VERSION_DIR.fullmatch(st[k]) if k != "locale"
                                                         else st[k] in LOCALES.values())):
            del st[k]
    # net_fails: timer runs in a row that ended without a network (0 at each good check); garbled = not there = loud
    if "net_fails" in st and not (type(st["net_fails"]) is int and 0 <= st["net_fails"] < 1 << 31):
        del st["net_fails"]
    if "wanted" in st and type(st["wanted"]) is not bool:
        del st["wanted"]
    signed = st.get("signed")
    st["signed"] = {v: t for v, t in signed.items() if isinstance(v, str) and VERSION_DIR.fullmatch(v)
                    and type(t) is int and 0 <= t < 1 << 40} if isinstance(signed, dict) else {}
    err = st.get("error")
    if err is not None and not (isinstance(err, dict) and isinstance(err.get("code"), str)):
        st["error"] = {"code": "STATE_BAD", "detail": "", "at": None}
    return st


def signed_time(st, version):
    """When Mozilla signed the release of `version` (from this code's own install), or None."""
    t = st.get("signed", {}).get(version)
    return t if type(t) is int else None


def write_state(base, st):
    tmp = os.path.join(base, ".state.json.new")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1, sort_keys=True)
        f.write("\n")
        os.fchmod(f.fileno(), 0o644)
    os.replace(tmp, os.path.join(base, "state.json"))


def locale():
    try:
        with open(LOOK, encoding="utf-8") as f:
            for line in f.read(8 << 10).splitlines():
                if line.startswith("LANG="):
                    return LOCALES.get(line[5:].strip(), "en-US")
    except (OSError, UnicodeDecodeError):
        pass
    return "en-US"


def now():
    return int(time.time())


# --- the run --------------------------------------------------------------------------------------------------

def signed_sums(folder, get, work, pinned=PINNED, key_file=None):
    """A release folder's SHA512SUMS, checked; and the time Mozilla signed it."""
    sums = get(folder + "SHA512SUMS", LIMITS["sums"])
    try:
        asc = get(folder + "SHA512SUMS.asc", LIMITS["asc"])
    except UpdateError as e:
        raise UpdateError("SIG_MISSING", e.detail) if e.code == "NOT_FOUND" else e
    try:
        fresh = get(folder + "KEY", LIMITS["key"])
    except UpdateError as e:
        if e.code != "NOT_FOUND":
            raise
        fresh = None
    return sums, verify_signature(sums, asc, fresh, work, pinned, key_file)


def signed_again(base, version, get, pinned=PINNED, key_file=None):
    """When the installed version's record of its signature is lost (a garbled state.json): its release's signature
    is checked again, which gives the time back (the installed files were checked against that release when they
    were installed)."""
    work = os.path.join(base, ".work")
    os.makedirs(work, mode=0o755, exist_ok=True)
    try:
        return signed_sums(RELEASES + version + "/", get, work, pinned, key_file)[1]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def install(base, version, loc, get, pinned=PINNED, key_file=None, policies=None):
    """Download, check and unpack one version beside the running one, and switch to it. Returns the signature time."""
    work = os.path.join(base, ".work")
    os.makedirs(work, mode=0o755, exist_ok=True)
    st = os.statvfs(work)
    if st.f_bavail * st.f_frsize < NEED_FREE:
        raise UpdateError("NO_SPACE", f"{st.f_bavail * st.f_frsize >> 20} MB free")
    folder = RELEASES + version + "/"
    sums, signed = signed_sums(folder, get, work, pinned, key_file)
    want = listed_sum(sums, version, loc)
    archive = os.path.join(work, "download.tar.xz")
    with open(archive, "wb") as out:
        got = get(folder + f"linux-x86_64/{loc}/firefox-{version}.tar.xz", LIMITS["tarball"], out=out)
        out.flush()
        os.fsync(out.fileno())
    if got != want:
        raise UpdateError("HASH_MISMATCH", f"{got[:16]}... is not {want[:16]}...")
    top = os.path.join(work, "unpack")
    os.mkdir(top, 0o755)
    unpack(archive, top)
    os.unlink(archive)
    check_tree(top, version)
    put_policies(top, policies)
    os.makedirs(os.path.join(base, "versions"), mode=0o755, exist_ok=True)
    dest = os.path.join(base, "versions", version)
    if os.path.lexists(dest):
        shutil.rmtree(dest) if os.path.isdir(dest) and not os.path.islink(dest) else os.unlink(dest)
    os.rename(top, dest)
    old = target(base, "current")
    if old and old != version:
        set_link(base, "previous", old)     # (first the way back, then the switch: a cut between leaves both valid)
    set_link(base, "current", version)
    return signed


def run(by, get=fetch, base=None, pinned=PINNED, key_file=None, policies=None, loc=None, sleep=time.sleep,
        clock=time.monotonic):
    """A check, and an install when there is something newer; tried again when the network is not there
    (RETRY_PAUSES). The lock is free during the pauses: a person's run is never refused because this one waits.
    Each try is said in the journal. Returns the state written."""
    base = base or BASE
    if by not in ("person", "timer"):
        raise UpdateError("USAGE", by)
    pauses, start, good = RETRY_PAUSES[by], clock(), None
    for n in range(len(pauses) + 1):
        pause = pauses[n] if n < len(pauses) and clock() - start + pauses[n] <= RETRY_WINDOW else None
        if n:
            st = read_state(base)
            if st.get("last_ok") != good:
                return st       # (another run checked well meanwhile: nothing is left to try)
        else:
            good = read_state(base).get("last_ok")
        try:
            # (a network failure is recorded as one only after the last try: until then nobody is told)
            st, failed = check_once(by, get, base, pinned, key_file, policies, loc, more=pause is not None)
        except UpdateError as e:
            if n and e.code == "BUSY":
                return read_state(base)     # (the other run is checking now)
            raise
        if failed is None:
            if n:
                log(f"check try {n + 1}: done")
            return st
        again = failed.network and pause is not None
        log(f"check try {n + 1}: {failed.code} {failed.detail}" + (f"; again in {pause} s" if again else ""))
        if not again:
            return st
        sleep(pause)


def log(text):
    """A line in the journal (stderr: stdout is the answer); codes, versions and the network's own words."""
    print(f"osyr-firefox-update: {text}", file=sys.stderr, flush=True)


def check_once(by, get, base, pinned, key_file, policies, loc, more=False):
    """One try under the lock: (the state, the failure or None). With more (another try will follow a network
    failure) such a failure is not written: the state keeps the last result, and a timer's says it is still trying."""
    lock = open(os.path.join(base, ".lock"), "a")
    failed = None
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise UpdateError("BUSY", "another run is at work")
        st = read_state(base)
        current = target(base, "current")
        if by == "timer" and not current and not st.get("wanted"):
            return st, None      # nobody asked for it on this computer: the timer downloads nothing
        if by == "person":
            st["wanted"] = True
            if current and st.get("last_ok") and 0 <= now() - st["last_ok"] < RECENT:
                write_state(base, st)
                return st, None
        st["last_try"] = now()
        st.pop("trying", None)
        before = st.get("error")
        try:
            tidy(base)
            v = latest(get)
            have = parse_version(current) if current else None
            if parse_version(v) < floor():
                raise UpdateError("BELOW_FLOOR", f"{v} is older than this OSYR accepts")
            if have and parse_version(v) < have:
                raise UpdateError("VERSION_OLDER", f"Mozilla offers {v}, {current} is installed")
            st["available"] = v
            if v == st.get("held"):
                pass   # (an administrator went back from this one: wait for a later version)
            elif v != current:
                lang = loc or locale()
                st["signed"][v] = install(base, v, lang, get, pinned, key_file, policies)
                st.update(version=v, locale=lang, installed_at=now(), previous=target(base, "previous"))
                st.pop("held", None)
                tidy(base)
            elif current:
                put_policies(os.path.join(base, "versions", current), policies)   # (the image's may be newer)
                if signed_time(st, current) is None:
                    st["signed"][current] = signed_again(base, current, get, pinned, key_file)
            st["last_ok"] = now()
            st["net_fails"] = 0
            st.pop("error", None)
        except UpdateError as e:
            failed = e
            # "network": every failure since the last good check was the network's. Any other failure keeps it off
            # until a good check, so a later try without a network never makes the desktop keep quiet about it.
            st["error"] = {"code": e.code, "detail": e.detail, "at": now()}
            if e.network and (before is None or before.get("network") is True):
                st["error"]["network"] = True
            shutil.rmtree(os.path.join(base, ".work"), ignore_errors=True)
        except Exception as e:  # (a fault of ours is still a failed update the person must hear about)
            failed = UpdateError("CRASH", f"{type(e).__name__}: {e}")
            st["error"] = {"code": "CRASH", "detail": f"{type(e).__name__}: {e}"[:300], "at": now()}
            shutil.rmtree(os.path.join(base, ".work"), ignore_errors=True)
        st["version"] = target(base, "current")
        keep = {st["version"], target(base, "previous")}
        st["signed"] = {k: t for k, t in st["signed"].items() if k in keep}
        st["signed_at"] = signed_time(st, st["version"])
        if st["signed_at"] is None:
            st.pop("signed_at")
        if failed and failed.network and more:
            if by == "person":
                return st, failed       # (nothing written: the launcher reads the state meanwhile)
            st["trying"] = now()
            st.pop("error", None)
            if before is not None:
                st["error"] = before
        elif failed and failed.network and by == "timer" and "net_fails" in st:
            st["net_fails"] += 1        # (a missing count stays missing, which is loud, until a good check)
        write_state(base, st)
        return st, failed
    finally:
        lock.close()


def rollback(base=None):
    base = base or BASE
    lock = open(os.path.join(base, ".lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise UpdateError("BUSY", "another run is at work")
    try:
        cur, prev = target(base, "current"), target(base, "previous")
        if not cur or not prev or cur == prev:
            raise UpdateError("NO_PREVIOUS", "there is no version to go back to")
        set_link(base, "current", prev)
        set_link(base, "previous", cur)
        st = read_state(base)
        st.update(version=prev, previous=cur, held=cur, rolled_back_at=now())
        st.pop("signed_at", None)
        if signed_time(st, prev) is not None:
            st["signed_at"] = signed_time(st, prev)
        write_state(base, st)
        return st
    finally:
        lock.close()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    out = {"ok": True}
    try:
        if argv[:1] == ["run"] and len(argv) == 3 and argv[1] == "--by":
            st = run(argv[2])
            out = {"ok": "error" not in st, "state": st}
        elif argv == ["rollback"]:
            out = {"ok": True, "state": rollback()}
        elif argv == ["status"]:
            out = {"ok": True, "state": read_state()}
        else:
            out = {"ok": False, "code": "USAGE", "detail": "run --by person|timer | rollback | status"}
    except UpdateError as e:
        out = {"ok": False, "code": e.code, "detail": e.detail}
    print(json.dumps(out, sort_keys=True))
    return 0 if out.get("ok") else 1
