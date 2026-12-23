"""The vault: one age file of the person's passwords (docs/PASSWORDS-PLAN.md).

    ~/.local/share/osyr/passwords/vault.age      mode 0600, in a folder of 0700 (zones.py hides it from the
                                                  assistant and from the program box)
    ~/.local/share/osyr/passwords/vault.age.old  the version before the last change
    ~/.local/share/osyr/passwords/vault.lock     taken (flock) by whoever reads and writes the file

Inside, JSON: {"version": 1, "entries": [entry, ...], "certificates": [certificate, ...]}, each entry
    {"id", "site" (a name to show), "origin" ("https://host[:port]", the only page it is filled on; "" for none),
     "user", "password", "notes", "otp", "group", "created", "changed"}
and each certificate (a personal digital certificate, from a .p12 file: docs/PASSWORDS-PLAN.md, section 6)
    {"id", "name", "serial_number", "issuer", "issuer_organization", "not_before", "not_after", "sha256",
     "client_auth", "certificate" (PEM), "chain" ([PEM, ...]: the authorities that issued it, in order), "key" (PEM,
     unencrypted PKCS#8: the file around it is the encryption), "added"}
"certificates" is left out until the first one is added (a vault without it reads as before, and an older OSYR
keeps it as it is: it rewrites the whole content).

    ~/.local/share/osyr/passwords/certificates.on   empty; there while the vault holds a certificate, so that the
                                                  browser asks the person only then, with the vault locked or not

Who holds the key: `Session` (the file key and the header of age's file; see agefile.py). The command line makes
one from the master password typed in its terminal; the vault's own process (daemon.py) keeps one while unlocked.
"""
import contextlib
import fcntl
import json
import os
import re
import secrets
import stat
import string
import time
import urllib.parse

from . import agefile, ossl

VERSION = 1
MASTER_MIN = 10          # characters of a master password
GEN_LENGTH = 20
GEN_MIN, GEN_MAX = 8, 128
FIELD_MAX = 4096         # UTF-16 units (units()) of a site, user, password or otp
NOTES_MAX = 64 * 1024
ENTRIES_MAX = 20000
CERTIFICATES_MAX = 50
PEM_MAX = 64 * 1024      # characters of a certificate's or a key's PEM


class VaultError(Exception):
    """code: NO_VAULT, VAULT_EXISTS, WRONG_PASSWORD, DAMAGED, UNSAFE_VAULT, NOT_FOUND, BAD_ENTRY, TOO_HARD."""

    def __init__(self, code, hint=None):
        super().__init__(code)
        self.code, self.hint = code, hint


# --- Where ------------------------------------------------------------------------------------------------------

def folder():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "osyr", "passwords")


def path():
    return os.path.join(folder(), "vault.age")


def exists():
    return os.path.lexists(path())


def private_folder(d, make=True):
    """A real folder of this user's that nobody else can enter (made 0700 if missing), or UNSAFE_VAULT."""
    if make:
        os.makedirs(os.path.dirname(d), mode=0o700, exist_ok=True)
        try:
            os.mkdir(d, 0o700)
        except FileExistsError:
            pass
    st = os.lstat(d)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise VaultError("UNSAFE_VAULT", f"{d} is not a folder of this user's: the vault is not used.")
    if stat.S_IMODE(st.st_mode) & 0o077:
        os.chmod(d, 0o700)
    return d


@contextlib.contextmanager
def locked():
    """The vault's lock, for a read-change-write that nobody else interleaves with."""
    private_folder(folder())
    fd = os.open(os.path.join(folder(), "vault.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def read_file():
    """The vault file's bytes: a regular file of this user's, 0600 (a wider mode is narrowed), never a link."""
    try:
        fd = os.open(path(), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        raise VaultError("NO_VAULT", "There is no vault yet: osyr passwords add (or import) makes one.")
    except OSError as e:
        raise VaultError("UNSAFE_VAULT", f"The vault file cannot be opened ({e.strerror}).")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            raise VaultError("UNSAFE_VAULT", "The vault file is not a file of this user's.")
        if stat.S_IMODE(st.st_mode) & 0o077:
            os.fchmod(fd, 0o600)
        chunks = []
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks)
    finally:
        os.close(fd)


def write_file(data):
    """Writes the vault whole, never in place: a new file (0600) beside it, flushed, then renamed over it; the
    version before is kept as vault.age.old."""
    d = private_folder(folder())
    tmp = os.path.join(d, f".vault.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            view = view[n:]
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        os.unlink(tmp)
        raise
    os.close(fd)
    if os.path.isfile(path()) and not os.path.islink(path()):
        old = os.path.join(d, "vault.age.old")
        try:
            os.unlink(old)
        except FileNotFoundError:
            pass
        os.link(path(), old)
    os.replace(tmp, path())
    dfd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


# --- The key ----------------------------------------------------------------------------------------------------

class Session:
    """The file key (a bytearray of 16) and the header of the vault's age file: what writes the vault again
    without the master password. close() zeroes the key."""

    def __init__(self, file_key, header):
        self.file_key, self.header = file_key, header

    def close(self):
        ossl.zero(self.file_key)

    def load(self):
        """The vault's content, read now from the file (the file of another session's master password, after a
        change of it elsewhere, does not open: DAMAGED... is told as WRONG_PASSWORD)."""
        data = read_file()
        if not data.startswith(self.header):
            raise VaultError("WRONG_PASSWORD", "The vault was changed with another master password: lock it and "
                                               "unlock it again.")
        try:
            plain = agefile.open_payload(self.file_key, data[len(self.header):])
        except agefile.AgeError:
            raise VaultError("DAMAGED", "The vault file is damaged. The version before the last change is "
                                        "vault.age.old in the same folder.")
        try:
            return parse(plain)
        finally:
            ossl.zero(plain)

    def save(self, content):
        plain = dump(content)
        try:
            write_file(self.header + agefile.seal_payload(self.file_key, plain))
        finally:
            ossl.zero(plain)

    def change(self, fn):
        """Reads, changes (fn(content) returns what to answer) and writes, under the lock."""
        with locked():
            content = self.load()
            out = fn(content)
            self.save(content)
            return out


def parse(plain):
    try:
        content = json.loads(bytes(plain).decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise VaultError("DAMAGED", "The vault's content cannot be read.")
    if not isinstance(content, dict) or not isinstance(content.get("entries"), list):
        raise VaultError("DAMAGED", "The vault's content cannot be read.")
    if content.get("version") != VERSION:
        raise VaultError("DAMAGED", "The vault was written by a newer OSYR.")
    return content


def dump(content):
    return bytearray(json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def open_with(password):
    """A Session from the master password (a bytearray); WRONG_PASSWORD, DAMAGED, NO_VAULT..."""
    data = read_file()
    try:
        file_key, header = agefile.open_header(data, password)
    except agefile.AgeError as e:
        if e.code == "WRONG_PASSWORD":
            raise VaultError("WRONG_PASSWORD", "That is not the vault's master password.")
        if e.code == "TOO_HARD":
            raise VaultError("TOO_HARD", "The vault file asks for more memory than OSYR gives it.")
        raise VaultError("DAMAGED", "The vault file is damaged. The version before the last change is "
                                    "vault.age.old in the same folder.")
    s = Session(file_key, header)
    try:
        s.load()  # the payload opens too
    except VaultError:
        s.close()
        raise
    return s


def create(password, log_n=agefile.LOG_N):
    """A new, empty vault with this master password; VAULT_EXISTS when there is one."""
    with locked():
        if exists():
            raise VaultError("VAULT_EXISTS", "There is a vault already.")
        file_key, header = agefile.new_header(password, log_n)
        s = Session(file_key, header)
        s.save({"version": VERSION, "entries": []})
        return s


def rekey(session, new_password, log_n=agefile.LOG_N):
    """The same content under a new master password (a new salt and a new file key); the new Session."""
    with locked():
        content = session.load()
        file_key, header = agefile.new_header(new_password, log_n)
        s = Session(file_key, header)
        s.save(content)
    session.close()
    return s


def check_master(password):
    """None if this new master password will do, else why not."""
    try:
        text = bytes(password).decode("utf-8")
    except UnicodeDecodeError:
        return "It is not text."
    if len(text) < MASTER_MIN:
        return f"At least {MASTER_MIN} characters."
    if len(set(text)) < 4:
        return "Too few different characters."
    return None


# --- Entries ----------------------------------------------------------------------------------------------------

def origin(url):
    """The origin a site's pages have in the browser ("https://host" or "https://host:port"), from an address or
    a bare name; "" when there is none. Only http(s); the host in lower case and in its ASCII (punycode) form, as
    the browser's location.origin gives it."""
    u = str(url or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "https://" + u
    try:
        p = urllib.parse.urlsplit(u)
        host = p.hostname or ""
        port = p.port
    except ValueError:
        return ""
    if p.scheme.lower() not in ("http", "https") or not host or any(c in host for c in " \\/@"):
        return ""
    host = ascii_host(host)
    if not host:
        return ""
    scheme = p.scheme.lower()
    if port and not (scheme == "https" and port == 443) and not (scheme == "http" and port == 80):
        return f"{scheme}://{host.lower()}:{port}"
    return f"{scheme}://{host.lower()}"


def ascii_host(host):
    """The host as the browser puts it in location.origin, or "" when that is not certain. An ASCII name is
    itself (a punycode one, xn--..., included). A name with other letters is taken only when Python's encoding
    (IDNA 2003) gives back exactly that name: IDNA 2003 maps some letters that WebKit (UTS 46, IDNA 2008) keeps,
    such as ß and ς ("faß.de" would become fass.de, another site), and those are refused: give the address as
    the browser shows it."""
    import unicodedata
    h = host.lower().rstrip(".")
    if h.isascii():
        return h
    h = unicodedata.normalize("NFC", h)
    try:
        enc = h.encode("idna").decode("ascii")
        back = enc.encode("ascii").decode("idna")
    except UnicodeError:
        return ""
    return enc if back == h else ""


def site_name(text):
    o = origin(text)
    if o:
        host = o.split("://", 1)[1]
        return host[4:] if host.startswith("www.") else host
    return " ".join(str(text or "").split())[:200]


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def units(v):
    """The length of a string in UTF-16 units, as JavaScript counts it (the other browser's extension checks the same
    limits: docs/OTHER-BROWSER-PHASE-B.md 11.3)."""
    return len(v.encode("utf-16-le", "surrogatepass")) // 2


def clean(value, limit=FIELD_MAX):
    v = str(value or "")
    if units(v) > limit or "\x00" in v:
        raise VaultError("BAD_ENTRY", "A value is too long.")
    return v


def new_entry(site, user, password, notes="", otp="", group="", url=None, origin_from_site=True):
    """origin_from_site: the site given is an address too (osyr passwords add bank.example); an import takes the
    origin from its address column only, never from a title."""
    s = clean(site, 1000).strip()
    if not s and not url:
        raise VaultError("BAD_ENTRY", "Say which site it is for.")
    t = now()
    where = origin(url) if url else origin(s) if origin_from_site else ""
    return {"id": secrets.token_hex(6), "site": site_name(s or url), "origin": where,
            "user": clean(user).strip(), "password": clean(password), "notes": clean(notes, NOTES_MAX),
            "otp": clean(otp), "group": clean(group, 200), "created": t, "changed": t}


def public(e):
    """What may be shown or given to anyone who asks the vault: never the password, the notes or the code."""
    return {"id": e["id"], "site": e.get("site", ""), "origin": e.get("origin", ""), "user": e.get("user", "")}


def find(content, words):
    """Entries whose id is words, or whose site, origin or user name holds every word."""
    w = str(words or "").strip().casefold()
    out = []
    for e in content["entries"]:
        if w and e["id"] == w:
            return [e]
        hay = " ".join((e.get("site", ""), e.get("origin", ""), e.get("user", ""))).casefold()
        if all(x in hay for x in w.split()):
            out.append(e)
    return out


def for_origin(content, page_origin):
    """The entries filled on a page: exactly its origin, nothing else (not a parent domain, not http for https)."""
    return [e for e in content["entries"] if e.get("origin") and e["origin"] == page_origin]


_SECOND_LEVEL = {"co", "com", "org", "net", "gov", "ac", "edu", "or", "ne", "go"}


def registrable(host):
    """The name a site is registered under, roughly ("shop.example.co.uk" -> "example.co.uk"): the last two labels, three
    when the second to last is a common second-level word under a two-letter country. A look for near matches only,
    never a security decision (a fill still needs exactly the origin)."""
    labels = host.lower().rstrip(".").split(".")
    if len(labels) <= 2:
        return ".".join(labels)
    n = 3 if len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL else 2
    return ".".join(labels[-n:])


def near_sites(content, page_origin, limit=5):
    """(names, count): entries saved for another ADDRESS that could be the same service. names: the site names of those
    with the same host as the page, give or take a leading www. (another scheme or port: "shop.example" for the page
    "www.shop.example"), as `list` shows them; never a user name or anything else. count: those AND the entries of other
    hosts under the same registered domain ("a.example.com" for "b.example.com"), which are only counted, never named:
    without a public-suffix list on the image, "victim.github.io" and "evil.github.io" look alike, and naming one on the
    other's page would push the person to type a saved password there. Nothing here is a decision about a fill (a fill
    still needs exactly the origin)."""
    def plain(host):
        return host.split(":")[0][4:] if host.startswith("www.") else host.split(":")[0]
    page_host = page_origin.split("://", 1)[-1].split(":")[0]
    want = registrable(page_host)
    names, count = set(), 0
    for e in content["entries"]:
        o = e.get("origin") or ""
        if not o or o == page_origin or "://" not in o:
            continue
        scheme, host = o.split("://", 1)
        if registrable(host.split(":")[0]) != want:
            continue
        count += 1
        if plain(host) == plain(page_host):
            names.add(clean_site(host if scheme == "https" else f"{scheme}://{host}"))
    return sorted(names)[:limit], count


def clean_site(text):
    """A site name safe to show in a notice: only the characters of an address, at most 80 (the entries may come from an
    import: a control character, a line end or markup would otherwise reach the notice daemon)."""
    return re.sub(r"[^A-Za-z0-9.:/_-]", "", str(text))[:80]


def add(content, entry):
    if len(content["entries"]) >= ENTRIES_MAX:
        raise VaultError("BAD_ENTRY", "The vault is full.")
    content["entries"].append(entry)
    return entry


def generate(length=GEN_LENGTH, symbols=True):
    """A random password from secrets: letters, digits and (unless asked not to) symbols, at least one of each."""
    if not GEN_MIN <= length <= GEN_MAX:
        raise VaultError("BAD_ENTRY", f"A length from {GEN_MIN} to {GEN_MAX}.")
    classes = [string.ascii_lowercase, string.ascii_uppercase, string.digits]
    if symbols:
        classes.append("!#$%&()*+,-./:;<=>?@[]^_{|}~")
    alphabet = "".join(classes)
    while True:
        p = "".join(secrets.choice(alphabet) for _ in range(length))
        if all(any(c in cls for c in p) for cls in classes):
            return p


# --- Personal certificates (docs/PASSWORDS-PLAN.md, section 6) ---------------------------------------------------

def certificates(content):
    """The vault's certificates (a list, [] when there are none)."""
    found = content.get("certificates")
    return [c for c in found if isinstance(c, dict) and c.get("id")] if isinstance(found, list) else []


def new_certificate(cert_pem, chain, key_pem, facts):
    """An entry from a certificate read from a .p12 (pkcs12.read): its PEMs and its public facts."""
    if not isinstance(chain, list) or len(chain) > 10:
        raise VaultError("BAD_ENTRY", "Too many authorities in the certificate's chain.")
    for pem in [cert_pem, key_pem] + chain:
        if not isinstance(pem, str) or not pem.startswith("-----BEGIN ") or len(pem) > PEM_MAX or "\x00" in pem:
            raise VaultError("BAD_ENTRY", "The certificate cannot be read.")
    if "PRIVATE KEY-----" not in key_pem or "ENCRYPTED" in key_pem.split("\n", 1)[0]:
        raise VaultError("BAD_ENTRY", "The certificate's key cannot be read.")
    f = facts if isinstance(facts, dict) else {}
    sha = str(f.get("sha256") or "")
    if len(sha) != 64:
        raise VaultError("BAD_ENTRY", "The certificate cannot be read.")
    return {"id": sha[:12], "name": clean(f.get("name"), 400), "serial_number": clean(f.get("serial_number"), 200),
            "issuer": clean(f.get("issuer"), 400), "issuer_organization": clean(f.get("issuer_organization"), 400),
            "not_before": clean(f.get("not_before"), 40), "not_after": clean(f.get("not_after"), 40), "sha256": sha,
            "client_auth": bool(f.get("client_auth")), "certificate": cert_pem, "chain": list(chain), "key": key_pem,
            "added": now()}


def public_certificate(c, now_utc=None):
    """What may be shown about a certificate: never its key (nor its PEMs)."""
    state = "valid"
    t = now_utc or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if c.get("not_after") and c["not_after"] < t:
        state = "expired"
    elif c.get("not_before") and c["not_before"] > t:
        state = "not_yet"
    return {"id": c["id"], "name": c.get("name", ""), "serial_number": c.get("serial_number", ""),
            "issuer": c.get("issuer", ""), "not_before": c.get("not_before", ""), "not_after": c.get("not_after", ""),
            "client_auth": bool(c.get("client_auth")), "state": state}


def add_certificate(content, c):
    have = certificates(content)
    if any(x.get("sha256") == c["sha256"] for x in have):
        raise VaultError("CERTIFICATE_EXISTS", "That certificate is in the vault already.")
    if len(have) >= CERTIFICATES_MAX:
        raise VaultError("BAD_ENTRY", "The vault has as many certificates as it keeps.")
    content["certificates"] = have + [c]
    return c


def remove_certificate(content, cid):
    have = certificates(content)
    for i, c in enumerate(have):
        if c["id"] == str(cid or ""):
            gone = have.pop(i)
            content["certificates"] = have
            return gone
    raise VaultError("NOT_FOUND", "No certificate has that id: osyr passwords certificate list.")


def certificate_pem(c):
    """What the browser's engine is given for a certificate the person allowed: the certificate, the authorities
    that issued it (in order) and the key, PEM, in a bytearray the caller zeroes."""
    return bytearray("".join([c["certificate"]] + list(c.get("chain") or []) + [c["key"]]).encode("ascii"))


def certificates_marker():
    return os.path.join(folder(), "certificates.on")


def has_certificates():
    """Whether the vault holds a certificate, without opening it (the marker certificates.on)."""
    try:
        st = os.lstat(certificates_marker())
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid()


def note_certificates(content):
    """The marker follows the vault: there while it holds a certificate, gone when it holds none. Never fails."""
    try:
        if certificates(content):
            if not has_certificates():
                fd = os.open(certificates_marker(), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
                os.close(fd)
        else:
            os.unlink(certificates_marker())
    except OSError:
        pass
