"""KeePass KDBX 4.x, read and write, in pure Python on top of ossl.py (docs/PASSWORDS-PLAN.md).

  read(data, password, keyfile=None) -> list of entry dicts
        keys: title, url, username, password, notes, group ("Root/Internet": the groups joined by "/", the
        root group's name first), otp ("" unless an "otp" or "TOTP Seed" field exists). Entries in the Recycle
        Bin and old versions (History) are left out.
  write(entries, password) -> bytes     a KDBX 4.0 file: AES-256-CBC, Argon2id (64 MiB, 3 passes, 2 lanes), gzip
        and a ChaCha20 inner stream. One root group "OSYR"; an entry's "group" ("Internet", "Web/News", or the
        same with the leading "OSYR/") makes the subgroups; the default is the root. A character that XML 1.0 cannot
        hold (for instance a control character) raises ValueError: the vault never changes a password silently.

Every failure is a KdbxError whose .code is one of NOT_KDBX, WRONG_PASSWORD, DAMAGED or UNSUPPORTED. The message
never holds a password or any entry content. The password is a bytearray, as in ossl.py.

Format notes (checked against KeePassXC's reader and writer): the header and every block are authenticated with
HMAC-SHA-256 (the 64-byte keys come from SHA-512); the Argon2 result is the transformed key as it is, the AES-KDF
result goes through one SHA-256. The password is optional when a key file is given and the password is empty.

What is zeroed: the composite key, the transformed key, the cipher and HMAC keys, the inner stream key, the
decrypted payload and the joined protected values, all held in bytearrays and zeroed when done. What Python cannot
zero: every str (the entries that come back, the XML tree's text, the values given to write), the immutable bytes
that hashlib, hmac and ossl.py hand back (digests, the plain bytes of a decrypted block), and the caller's own
input. They wait for the garbage collector.

Limits (so that a hostile file cannot make this run for hours or fill the memory): Argon2 memory up to 1 GiB, 100
passes, 64 lanes; AES-KDF up to 50,000,000 rounds; the unpacked XML up to 256 MiB; more is UNSUPPORTED. Not
supported: KDBX 3.x and older, Twofish, the Salsa20 inner stream, a Windows user account in the key. (KDBX4 does not
say whether a key file is needed: a missing key file is a WRONG_PASSWORD.) Attachments are ignored. The XML is
refused if it holds a DOCTYPE or an ENTITY declaration.
"""
import base64
import binascii
import gzip
import hashlib
import hmac
import os
import re
import struct
import time
import xml.etree.ElementTree as ET
import zlib

from . import ossl

NOT_KDBX, WRONG_PASSWORD, DAMAGED, UNSUPPORTED = "NOT_KDBX", "WRONG_PASSWORD", "DAMAGED", "UNSUPPORTED"

_SIG1 = bytes.fromhex("03d9a29a")
_SIG2 = bytes.fromhex("67fb4bb5")
_SIG2_OLD = (bytes.fromhex("65fb4bb5"), bytes.fromhex("66fb4bb5"))  # KeePass 1.x and the 2.x pre-releases
_CIPHER_AES = bytes.fromhex("31c1f2e6bf714350be5805216afc5aff")
_CIPHER_CHACHA = bytes.fromhex("d6038a2b8b6f4cb5a524339a31dbb59a")
_KDF_AES = (bytes.fromhex("c9d9f39a628a4460bf740d08c18a4fea"), bytes.fromhex("7c02bb8279a74ac0927d114a00648238"))
_KDF_ARGON2D = bytes.fromhex("ef636ddf8c29444b91f7a9a403e30a0c")
_KDF_ARGON2ID = bytes.fromhex("9e298b1956db4773b23dfc3ec6f0a1e6")

MAX_ARGON2_KIB = 1 << 20  # 1 GiB
MAX_ARGON2_PASSES = 100
MAX_ARGON2_LANES = 64
MAX_AES_ROUNDS = 50_000_000
MAX_XML = 256 * 1024 * 1024
MAX_FILE = 512 * 1024 * 1024
MAX_DEPTH = 100
BLOCK = 1024 * 1024
ROOT_NAME = "OSYR"
_EPOCH_SHIFT = 62135596800  # seconds from 0001-01-01 to 1970-01-01
_ZERO_UUID = base64.b64encode(bytes(16)).decode()
_BAD_XML_CHARS = re.compile("[^\t\n\r -퟿-�\U00010000-\U0010ffff]")


class KdbxError(Exception):
    """A file that does not open; .code says why (NOT_KDBX, WRONG_PASSWORD, DAMAGED, UNSUPPORTED)."""

    def __init__(self, code, message=""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


def _zero(*bufs):
    for b in bufs:
        if isinstance(b, bytearray):
            ossl.zero(b)


def _u32(buf, pos):
    return struct.unpack_from("<I", buf, pos)[0]


# ---------------------------------------------------------------- reading the header

def _parse_header(data):
    """(fields, end): the outer header's fields by id, and the offset just after the header."""
    if len(data) < 8 or data[:4] != _SIG1:
        raise KdbxError(NOT_KDBX, "not a KeePass database")
    if data[4:8] in _SIG2_OLD:
        raise KdbxError(UNSUPPORTED, "an old KeePass format")
    if data[4:8] != _SIG2:
        raise KdbxError(NOT_KDBX, "not a KeePass database")
    if len(data) < 12:
        raise KdbxError(DAMAGED, "the file ends inside the header")
    major = struct.unpack_from("<H", data, 10)[0]
    if major != 4:
        raise KdbxError(UNSUPPORTED, f"KDBX {major}.x is not supported (only 4.x)")
    pos, fields = 12, {}
    while True:
        if pos + 5 > len(data):
            raise KdbxError(DAMAGED, "the file ends inside the header")
        fid, size = data[pos], _u32(data, pos + 1)
        pos += 5
        if size > len(data) - pos:
            raise KdbxError(DAMAGED, "the file ends inside the header")
        fields.setdefault(fid, bytes(data[pos:pos + size]))
        pos += size
        if fid == 0:
            return fields, pos


def _variant_dict(buf):
    """A KDBX VariantDictionary as {name: value}."""
    if len(buf) < 3 or (struct.unpack_from("<H", buf, 0)[0] >> 8) != 1:
        raise KdbxError(DAMAGED, "the key derivation settings are not readable")
    pos, out = 2, {}

    def take(n):
        nonlocal pos
        if n > len(buf) - pos:
            raise KdbxError(DAMAGED, "the key derivation settings are cut short")
        piece = buf[pos:pos + n]
        pos += n
        return piece

    while True:
        kind = take(1)[0]
        if kind == 0:
            return out
        name = take(_u32(take(4), 0))
        value = take(_u32(take(4), 0))
        try:
            key = name.decode("utf-8")
            if kind == 0x04 and len(value) == 4:
                val = struct.unpack("<I", value)[0]
            elif kind == 0x05 and len(value) == 8:
                val = struct.unpack("<Q", value)[0]
            elif kind == 0x08 and len(value) == 1:
                val = value[0] != 0
            elif kind == 0x0C and len(value) == 4:
                val = struct.unpack("<i", value)[0]
            elif kind == 0x0D and len(value) == 8:
                val = struct.unpack("<q", value)[0]
            elif kind == 0x18:
                val = value.decode("utf-8")
            elif kind == 0x42:
                val = bytes(value)
            else:
                raise KdbxError(DAMAGED, "the key derivation settings are not readable")
        except UnicodeDecodeError:
            raise KdbxError(DAMAGED, "the key derivation settings are not readable") from None
        out.setdefault(key, val)


def _kdf_settings(raw):
    """Checks the KDF's parameters against the limits; ("aes"|"ARGON2D"|"ARGON2ID", parameters). Runs nothing."""
    p = _variant_dict(raw)
    uid = p.get("$UUID")
    if not isinstance(uid, bytes):
        raise KdbxError(DAMAGED, "no key derivation function in the header")
    salt = p.get("S")
    if not isinstance(salt, bytes):
        raise KdbxError(DAMAGED, "the key derivation settings are incomplete")
    if uid in _KDF_AES:
        rounds = p.get("R")
        if not isinstance(rounds, int) or len(salt) != 32:
            raise KdbxError(DAMAGED, "the key derivation settings are incomplete")
        if not 1 <= rounds <= MAX_AES_ROUNDS:
            raise KdbxError(UNSUPPORTED, "too many key derivation rounds")
        return "aes", {"S": salt, "R": rounds}
    if uid not in (_KDF_ARGON2D, _KDF_ARGON2ID):
        raise KdbxError(UNSUPPORTED, "an unknown key derivation function")
    lanes, mem, passes = p.get("P"), p.get("M"), p.get("I")
    version, secret, ad = p.get("V", 0x13), p.get("K", b""), p.get("A", b"")
    if not all(isinstance(v, int) for v in (lanes, mem, passes, version)) or not isinstance(secret, bytes) \
            or not isinstance(ad, bytes):
        raise KdbxError(DAMAGED, "the key derivation settings are incomplete")
    kib = mem // 1024
    if not (1 <= lanes <= MAX_ARGON2_LANES and 1 <= passes <= MAX_ARGON2_PASSES and 8 * lanes <= kib <= MAX_ARGON2_KIB):
        raise KdbxError(UNSUPPORTED, "the key derivation settings are out of the supported range")
    if version not in (0x10, 0x13) or not 8 <= len(salt) <= 1024 or len(secret) > 1024 or len(ad) > 1024:
        raise KdbxError(UNSUPPORTED, "the key derivation settings are out of the supported range")
    kind = "ARGON2D" if uid == _KDF_ARGON2D else "ARGON2ID"
    return kind, {"S": salt, "P": lanes, "KIB": kib, "I": passes, "V": version, "K": secret, "A": ad}


# ---------------------------------------------------------------- keys

def _keyfile_key(keyfile):
    """The 32-byte key of a key file (KeePass's rules): XML 1.0 or 2.0, 32 raw bytes, 64 hex digits, or the SHA-256."""
    kf = bytes(keyfile)
    if len(kf) == 32:
        return bytearray(kf)
    text = kf[3:] if kf.startswith(b"\xef\xbb\xbf") else kf
    if text.lstrip()[:1] == b"<" and b"<!DOCTYPE" not in text.upper() and b"<!ENTITY" not in text.upper():
        try:
            root = ET.fromstring(text)
        except (ET.ParseError, ValueError):
            root = None
        if root is not None and root.tag == "KeyFile":
            data = root.find("Key/Data")
            version = (root.findtext("Meta/Version") or "").strip()
            if data is not None and data.text:
                try:
                    if version.startswith("2."):
                        key = bytes.fromhex("".join((data.text or "").split()))
                        want = (data.get("Hash") or "").replace(" ", "").lower()
                        if want and hashlib.sha256(key).digest()[:4].hex() != want:
                            raise KdbxError(DAMAGED, "the key file is damaged")
                    else:
                        key = base64.b64decode(data.text.strip(), validate=True)
                except (ValueError, binascii.Error):
                    key = None
                if key is not None:
                    return bytearray(key if len(key) == 32 else hashlib.sha256(key).digest())
    if len(kf) == 64:
        try:
            return bytearray(bytes.fromhex(kf.decode("ascii")))
        except (ValueError, UnicodeDecodeError):
            pass
    return bytearray(hashlib.sha256(kf).digest())


def _composite_key(password, keyfile):
    """sha256(sha256(password) + key file key). An empty password is left out when there is a key file."""
    h = hashlib.sha256()
    if keyfile is None or len(password):
        h.update(hashlib.sha256(password).digest())
    if keyfile is not None:
        kk = _keyfile_key(keyfile)
        h.update(kk)
        _zero(kk)
    return bytearray(h.digest())


def _transform(kdf, composite):
    """The transformed key (a bytearray) for the settings that _kdf_settings let through."""
    kind, p = kdf
    try:
        if kind == "aes":
            return bytearray(hashlib.sha256(ossl.aes256_ecb_rounds(p["S"], composite, p["R"])).digest())
        return bytearray(ossl.argon2(kind, composite, p["S"], p["I"], p["KIB"], p["P"], 32, p["V"], p["K"], p["A"]))
    except ossl.BadData:
        raise KdbxError(UNSUPPORTED, "the key derivation could not run (settings, or not enough memory)") from None


def _derive(seed, transformed):
    """(cipher key, HMAC base key): sha256(seed + transformed), sha512(seed + transformed + 01)."""
    c = hashlib.sha256()
    c.update(seed)
    c.update(transformed)
    m = hashlib.sha512()
    m.update(seed)
    m.update(transformed)
    m.update(b"\x01")
    return bytearray(c.digest()), bytearray(m.digest())


def _block_key(index, hmac_base):
    """The HMAC key of block `index` (2**64-1 for the header)."""
    h = hashlib.sha512()
    h.update(struct.pack("<Q", index))
    h.update(hmac_base)
    return bytearray(h.digest())


def _mac(key, *parts):
    m = hmac.new(key, digestmod=hashlib.sha256)
    for part in parts:
        m.update(part)
    return m.digest()


# ---------------------------------------------------------------- reading the body

def _unpack(payload):
    """The inner header's (stream id, stream key) and the XML that follows it."""
    pos, stream_id, key = 0, None, None
    while True:
        if pos + 5 > len(payload):
            raise KdbxError(DAMAGED, "the inner header is cut short")
        fid, size = payload[pos], _u32(payload, pos + 1)
        pos += 5
        if size > len(payload) - pos:
            raise KdbxError(DAMAGED, "the inner header is cut short")
        if fid == 1 and size == 4:
            stream_id = _u32(payload, pos)
        elif fid == 2:
            key = bytearray(payload[pos:pos + size])
        pos += size
        if fid == 0:
            break
    if stream_id is None or key is None:
        raise KdbxError(DAMAGED, "the inner header is incomplete")
    if stream_id != 3:
        _zero(key)
        raise KdbxError(UNSUPPORTED, "this inner stream cipher is not supported (only ChaCha20)")
    return key, payload[pos:]


_XML_DECL = re.compile(rb"^\s*<\?xml[^>]*?encoding\s*=\s*[\"']([^\"']+)[\"']", re.I)


def _parse_xml(raw):
    raw = bytes(raw)
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        upper = raw.decode("utf-8").upper()
    except UnicodeDecodeError:
        raise KdbxError(DAMAGED, "the database XML is not UTF-8") from None
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise KdbxError(DAMAGED, "the database XML holds a declaration that is not allowed")
    m = _XML_DECL.match(raw)
    if m and m.group(1).lower() not in (b"utf-8", b"utf8"):
        raise KdbxError(DAMAGED, "the database XML is not UTF-8")
    try:
        return ET.fromstring(raw)
    except (ET.ParseError, ValueError):
        raise KdbxError(DAMAGED, "the database XML is not readable") from None


def _decrypt_protected(root, stream_key):
    """Replaces every Protected="True" value, in document order (History too), by its plain text."""
    values, raws = [], []
    for el in root.iter("Value"):
        if (el.get("Protected") or "").lower() == "true":
            try:
                raw = base64.b64decode("".join((el.text or "").split()), validate=True)
            except (ValueError, binascii.Error):
                raise KdbxError(DAMAGED, "a protected value is not readable") from None
            values.append(el)
            raws.append(raw)
    if not values:
        return
    joined = bytearray(b"".join(raws))
    material = hashlib.sha512(stream_key).digest()
    plain = bytearray()
    try:
        plain = bytearray(ossl.chacha20(material[:32], material[32:44], joined)) if joined else bytearray()
        pos = 0
        for el, raw in zip(values, raws):
            try:
                el.text = plain[pos:pos + len(raw)].decode("utf-8")
            except UnicodeDecodeError:
                raise KdbxError(DAMAGED, "a protected value is not readable") from None
            pos += len(raw)
    finally:
        _zero(joined, plain)


def _entry(el, path):
    strings = {}
    for s in el.findall("String"):
        strings.setdefault(s.findtext("Key") or "", s.findtext("Value") or "")
    lower = {k.lower(): v for k, v in strings.items()}
    return {"title": strings.get("Title", ""), "url": strings.get("URL", ""), "username": strings.get("UserName", ""),
            "password": strings.get("Password", ""), "notes": strings.get("Notes", ""), "group": path,
            "otp": lower.get("otp") or lower.get("totp seed") or ""}


def _walk(group, path, skip, out, depth):
    if depth > MAX_DEPTH:
        raise KdbxError(DAMAGED, "the groups are nested too deep")
    if skip and (group.findtext("UUID") or "").strip() == skip:
        return
    path = path + [group.findtext("Name") or ""]
    for child in group:
        if child.tag == "Entry":
            out.append(_entry(child, "/".join(path)))
        elif child.tag == "Group":
            _walk(child, path, skip, out, depth + 1)


def _entries(root):
    if root.tag != "KeePassFile" or root.find("Root") is None:
        raise KdbxError(DAMAGED, "the database XML is not a KeePass database")
    skip = (root.findtext("Meta/RecycleBinUUID") or "").strip()
    if skip == _ZERO_UUID:
        skip = ""
    out = []
    for group in root.find("Root").findall("Group"):
        _walk(group, [], skip, out, 0)
    return out


def _gunzip(raw):
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = d.decompress(raw, MAX_XML + 1)
        if len(out) > MAX_XML:
            raise KdbxError(UNSUPPORTED, "the database is too large")
        if not d.eof:
            raise KdbxError(DAMAGED, "the compressed data is cut short")
    except zlib.error:
        raise KdbxError(DAMAGED, "the compressed data is damaged") from None
    return out


def read(data, password, keyfile=None):
    """The entries of a KDBX 4 file (see the module docstring). KdbxError for anything that does not open."""
    if not isinstance(password, (bytearray, bytes)):
        raise TypeError("the password must be a bytearray")
    data = bytes(data)
    if len(data) > MAX_FILE:
        raise KdbxError(UNSUPPORTED, "the file is too large")
    fields, end = _parse_header(data)
    if len(data) < end + 64:
        raise KdbxError(DAMAGED, "the file ends inside the header")
    if not hmac.compare_digest(hashlib.sha256(data[:end]).digest(), data[end:end + 32]):
        raise KdbxError(DAMAGED, "the header does not match its checksum")
    cipher, comp, seed, iv, kdfp = (fields.get(i) for i in (2, 3, 4, 7, 11))
    if None in (cipher, comp, seed, iv, kdfp) or len(comp) != 4 or len(seed) < 16:
        raise KdbxError(DAMAGED, "the header is incomplete")
    if cipher not in (_CIPHER_AES, _CIPHER_CHACHA):
        raise KdbxError(UNSUPPORTED, "this cipher is not supported (AES-256 and ChaCha20 are)")
    if len(iv) != (16 if cipher == _CIPHER_AES else 12):
        raise KdbxError(DAMAGED, "the header is damaged")
    compressed = _u32(comp, 0)
    if compressed not in (0, 1):
        raise KdbxError(UNSUPPORTED, "an unknown compression")
    kdf = _kdf_settings(kdfp)
    composite = _composite_key(password, keyfile)
    transformed = cipher_key = hmac_base = hkey = stream_key = xml = None
    plain = bytearray()
    try:
        transformed = _transform(kdf, composite)
        cipher_key, hmac_base = _derive(seed, transformed)
        hkey = _block_key(0xFFFFFFFFFFFFFFFF, hmac_base)
        if not hmac.compare_digest(_mac(hkey, data[:end]), data[end + 32:end + 64]):
            raise KdbxError(WRONG_PASSWORD, "wrong password (or key file)")
        pos, index, chunks = end + 64, 0, []
        while True:
            if pos + 36 > len(data):
                raise KdbxError(DAMAGED, "the file is cut short")
            mac, size = data[pos:pos + 32], _u32(data, pos + 32)
            pos += 36
            if size > len(data) - pos:
                raise KdbxError(DAMAGED, "the file is cut short")
            block = data[pos:pos + size]
            bkey = _block_key(index, hmac_base)
            try:
                good = hmac.compare_digest(_mac(bkey, struct.pack("<QI", index, size), block), mac)
            finally:
                _zero(bkey)
            if not good:
                raise KdbxError(DAMAGED, "a block of the file is damaged")
            pos += size
            index += 1
            if size == 0:
                break
            chunks.append(block)
        body = b"".join(chunks)
        try:
            if cipher == _CIPHER_AES:
                plain = bytearray(ossl.aes256_cbc(cipher_key, iv, body, False))
            else:
                plain = bytearray(ossl.chacha20(cipher_key, iv, body))
        except ossl.BadData:
            raise KdbxError(DAMAGED, "the file does not decrypt") from None
        except ValueError:
            raise KdbxError(UNSUPPORTED, "the file is too large") from None
        if compressed:
            unpacked = bytearray(_gunzip(bytes(plain)))
            _zero(plain)
            plain = unpacked
        stream_key, xml = _unpack(plain)
        root = _parse_xml(xml)
        _decrypt_protected(root, stream_key)
        return _entries(root)
    finally:
        _zero(composite, transformed, cipher_key, hmac_base, hkey, stream_key, xml, plain)


# ---------------------------------------------------------------- writing

def _text(value, what):
    """A field as str, checked for what XML 1.0 can hold."""
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).decode("utf-8")
    if not isinstance(value, str):
        raise TypeError(f"{what} must be a string")
    if _BAD_XML_CHARS.search(value):
        raise ValueError(f"{what} holds a character that a KeePass file cannot store")
    return value


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#13;")


def _stamp(secs):
    return base64.b64encode(struct.pack("<q", int(secs) + _EPOCH_SHIFT)).decode()


class _Node:
    def __init__(self, name):
        self.name, self.kids, self.entries = name, {}, []


def _tree(entries):
    root = _Node(ROOT_NAME)
    for i, e in enumerate(entries):
        parts = [_text(p, "a group name") for p in _text(e.get("group"), "a group name").split("/") if p]
        if parts and parts[0] == ROOT_NAME:
            parts = parts[1:]
        node = root
        for part in parts:
            node = node.kids.setdefault(part, _Node(part))
        node.entries.append(e)
    return root


def _times(now):
    t = _stamp(now)
    return (f"<Times><CreationTime>{t}</CreationTime><LastModificationTime>{t}</LastModificationTime>"
            f"<LastAccessTime>{t}</LastAccessTime><ExpiryTime>{t}</ExpiryTime><Expires>False</Expires>"
            f"<UsageCount>0</UsageCount><LocationChanged>{t}</LocationChanged></Times>")


def _xml(entries, now):
    """The database XML as a list of str and ("P", n): a protected value, whose plain bytes are in `secret[n]`."""
    parts, secret = [], []

    def uid():
        return base64.b64encode(os.urandom(16)).decode()

    def field(key, value, protected=False):
        k, v = _esc(key), _esc(value)
        if protected:
            secret.append(bytearray(value.encode("utf-8")))
            parts.extend([f'<String><Key>{k}</Key><Value Protected="True">', len(secret) - 1, "</Value></String>"])
        else:
            parts.append(f"<String><Key>{k}</Key><Value>{v}</Value></String>")

    def group(node):
        parts.append(f"<Group><UUID>{uid()}</UUID><Name>{_esc(node.name)}</Name><Notes></Notes><IconID>48</IconID>"
                     f"{_times(now)}<IsExpanded>True</IsExpanded><DefaultAutoTypeSequence></DefaultAutoTypeSequence>"
                     f"<EnableAutoType>null</EnableAutoType><EnableSearching>null</EnableSearching>"
                     f"<LastTopVisibleEntry>{_ZERO_UUID}</LastTopVisibleEntry>")
        for e in node.entries:
            parts.append(f"<Entry><UUID>{uid()}</UUID><IconID>0</IconID><ForegroundColor></ForegroundColor>"
                         f"<BackgroundColor></BackgroundColor><OverrideURL></OverrideURL><Tags></Tags>{_times(now)}")
            field("Title", _text(e.get("title"), "a title"))
            field("UserName", _text(e.get("username"), "a user name"))
            field("Password", _text(e.get("password"), "a password"), True)
            field("URL", _text(e.get("url"), "an address"))
            field("Notes", _text(e.get("notes"), "a note"))
            otp = _text(e.get("otp"), "an otp field")
            if otp:
                field("otp", otp, True)
            parts.append("<AutoType><Enabled>True</Enabled><DataTransferObfuscation>0</DataTransferObfuscation>"
                         "</AutoType></Entry>")
        for kid in node.kids.values():
            group(kid)
        parts.append("</Group>")

    parts.append('<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n<KeePassFile><Meta>'
                 f"<Generator>OSYR</Generator><DatabaseName>{ROOT_NAME}</DatabaseName>"
                 f"<DatabaseNameChanged>{_stamp(now)}</DatabaseNameChanged><MemoryProtection>"
                 "<ProtectTitle>False</ProtectTitle><ProtectUserName>False</ProtectUserName>"
                 "<ProtectPassword>True</ProtectPassword><ProtectURL>False</ProtectURL>"
                 "<ProtectNotes>False</ProtectNotes></MemoryProtection><RecycleBinEnabled>True</RecycleBinEnabled>"
                 f"<RecycleBinUUID>{_ZERO_UUID}</RecycleBinUUID><HistoryMaxItems>10</HistoryMaxItems>"
                 "<HistoryMaxSize>6291456</HistoryMaxSize></Meta><Root>")
    group(_tree(entries))
    parts.append("</Root></KeePassFile>")
    return parts, secret


def _variant_entry(kind, name, value):
    n = name.encode()
    return bytes([kind]) + struct.pack("<I", len(n)) + n + struct.pack("<I", len(value)) + value


def _write(entries, password, keyfile=None, memory_kib=65536, passes=3, lanes=2):
    """write() with the parts the tests turn: a key file and the Argon2 cost (the public write has the defaults)."""
    if not isinstance(password, (bytearray, bytes)):
        raise TypeError("the password must be a bytearray")
    now = int(time.time())
    parts, secret = _xml(entries, now)
    inner_key = bytearray(os.urandom(64))
    material = hashlib.sha512(inner_key).digest()
    joined = bytearray(b"".join(secret))
    composite = transformed = cipher_key = hmac_base = hkey = None
    xml = payload = bytearray()
    try:
        sealed = bytearray(ossl.chacha20(material[:32], material[32:44], joined)) if joined else bytearray()
        pos, xml = 0, bytearray()
        for part in parts:
            if isinstance(part, int):
                n = len(secret[part])
                xml += base64.b64encode(sealed[pos:pos + n])
                pos += n
            else:
                xml += part.encode("utf-8")
        _zero(sealed)
        payload = bytearray(struct.pack("<BIIBI", 1, 4, 3, 2, 64)) + inner_key + b"\x00" + struct.pack("<I", 0) + xml
        packed = gzip.compress(bytes(payload), 6, mtime=0)
        # the outer header
        seed, iv, salt = os.urandom(32), os.urandom(16), os.urandom(32)
        kdf = (_variant_entry(0x42, "$UUID", _KDF_ARGON2ID) + _variant_entry(0x42, "S", salt)
               + _variant_entry(0x04, "P", struct.pack("<I", lanes))
               + _variant_entry(0x05, "M", struct.pack("<Q", memory_kib * 1024))
               + _variant_entry(0x05, "I", struct.pack("<Q", passes))
               + _variant_entry(0x04, "V", struct.pack("<I", 0x13)))
        kdf = struct.pack("<H", 0x0100) + kdf + b"\x00"
        header = _SIG1 + _SIG2 + struct.pack("<HH", 0, 4)
        for fid, value in ((2, _CIPHER_AES), (3, struct.pack("<I", 1)), (4, seed), (7, iv), (11, kdf),
                           (0, b"\r\n\r\n")):
            header += bytes([fid]) + struct.pack("<I", len(value)) + value
        composite = _composite_key(password, keyfile)
        transformed = _transform(("ARGON2ID", {"S": salt, "P": lanes, "KIB": memory_kib, "I": passes, "V": 0x13,
                                               "K": b"", "A": b""}), composite)
        cipher_key, hmac_base = _derive(seed, transformed)
        body = ossl.aes256_cbc(cipher_key, iv, packed, True)
        hkey = _block_key(0xFFFFFFFFFFFFFFFF, hmac_base)
        out = [header, hashlib.sha256(header).digest(), _mac(hkey, header)]
        index = 0
        for off in range(0, len(body), BLOCK):
            chunk = body[off:off + BLOCK]
            out.append(_block_mac(index, hmac_base, chunk) + struct.pack("<I", len(chunk)) + chunk)
            index += 1
        out.append(_block_mac(index, hmac_base, b"") + struct.pack("<I", 0))
        return b"".join(out)
    finally:
        for s in secret:
            _zero(s)
        _zero(inner_key, joined, composite, transformed, cipher_key, hmac_base, hkey, xml, payload)


def _block_mac(index, hmac_base, chunk):
    key = _block_key(index, hmac_base)
    try:
        return _mac(key, struct.pack("<QI", index, len(chunk)), chunk)
    finally:
        _zero(key)


def write(entries, password):
    """A KDBX 4.0 file with these entries (dicts with title, url, username, password, notes, group, otp)."""
    return _write(entries, password)
