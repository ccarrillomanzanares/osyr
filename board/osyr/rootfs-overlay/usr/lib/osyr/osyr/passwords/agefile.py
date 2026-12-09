"""The vault's file format: age v1 (https://age-encryption.org/v1) with one passphrase (scrypt) recipient.

A vault is an ordinary age file: on any computer, `age -d vault.age` with the master password opens it, so the
person is never locked into OSYR. Only what age's scrypt recipient needs is written here, over OpenSSL (ossl.py):

    header   "age-encryption.org/v1\n"
             "-> scrypt <salt, 16 bytes, base64> <log2 N>\n"
             "<the file key (16 bytes) sealed with ChaCha20-Poly1305 under scrypt(password), nonce 0, base64>\n"
             "--- <HMAC-SHA256 of the header up to '---', key HKDF(file key, info 'header'), base64>\n"
    payload  nonce (16 random bytes), then the plaintext in chunks of 64 KiB, each sealed with ChaCha20-Poly1305
             under HKDF(file key, salt nonce, info 'payload'), nonce = 11-byte big-endian counter || 1 for the last
             chunk, 0 for the others.

The scrypt work factor written is 2^18 (age's own); a file asks for at most 2^20 when opened (1 GiB of memory),
and a vault's own file is opened only with the factor it was written with or more.

Writing again with the same file key (`seal_payload` with the header kept) is safe: each write draws a new payload
nonce, so the payload key is new every time. Writing a new scrypt stanza with the same salt would not be (its
nonce is always zero): a new header always takes a new salt and a new file key (`new_header`).
"""
import base64
import hashlib
import hmac
import os

from . import ossl

INTRO = b"age-encryption.org/v1\n"
SCRYPT_LABEL = b"age-encryption.org/v1/scrypt"
LOG_N = 18           # what is written (age's default: about a second and 256 MiB)
LOG_N_MAX = 20       # the most a file may ask for when it is opened
CHUNK = 64 * 1024
TAG = 16
HEADER_MAX = 4096    # bytes: a vault's header is about 150


class AgeError(Exception):
    """code: NOT_AGE (not an age file, or not one with a single passphrase), WRONG_PASSWORD, DAMAGED, TOO_HARD
    (a work factor above LOG_N_MAX). The message never holds anything of the file's content."""

    def __init__(self, code, message=None):
        super().__init__(message or code)
        self.code = code


def b64(data):
    return base64.b64encode(bytes(data)).rstrip(b"=")


def unb64(text):
    """age's base64: standard alphabet, no padding, canonical (a re-encoding gives the same text)."""
    if b"=" in text or b"\r" in text:
        raise AgeError("NOT_AGE", "bad base64")
    try:
        out = base64.b64decode(text + b"=" * (-len(text) % 4), validate=True)
    except ValueError:
        raise AgeError("NOT_AGE", "bad base64")
    if b64(out) != text:
        raise AgeError("NOT_AGE", "base64 that is not canonical")
    return out


def hkdf(ikm, salt, info, length=32):
    """HKDF-SHA256 (RFC 5869), as a bytearray. (Python's hmac makes its own bytes for the key and each block,
    which cannot be zeroed: the gap the plan names.)"""
    prk = hmac.new(bytes(salt) or bytes(32), ikm, hashlib.sha256).digest()
    out, block, i = bytearray(), b"", 1
    while len(out) < length:
        block = hmac.new(prk, block + info + bytes([i]), hashlib.sha256).digest()
        out += block
        i += 1
    del out[length:]
    return out


def scrypt_key(password, salt, log_n):
    """32 bytes from the password (a bytearray, never copied into a str) and the stanza's salt."""
    n = 1 << log_n
    return bytearray(hashlib.scrypt(password, salt=SCRYPT_LABEL + salt, n=n, r=8, p=1, dklen=32,
                                    maxmem=128 * 8 * (n + 2) + (1 << 20)))


def header_mac(file_key, header_until_dashes):
    key = hkdf(file_key, b"", b"header")
    try:
        return hmac.new(key, header_until_dashes, hashlib.sha256).digest()
    finally:
        ossl.zero(key)


def new_header(password, log_n=LOG_N):
    """(file key: bytearray of 16, header: bytes) for a new file, with a fresh salt and file key."""
    file_key = bytearray(os.urandom(16))
    salt = os.urandom(16)
    wrap = scrypt_key(password, salt, log_n)
    try:
        body = ossl.chacha20_poly1305_seal(wrap, bytes(12), file_key)
    finally:
        ossl.zero(wrap)
    head = INTRO + b"-> scrypt " + b64(salt) + b" " + str(log_n).encode() + b"\n" + b64(body) + b"\n---"
    return file_key, head + b" " + b64(header_mac(file_key, head)) + b"\n"


def parse_header(data):
    """(salt, log_n, sealed file key, header up to '---', mac, header length) of an age file with one scrypt
    stanza; AgeError otherwise."""
    if not data.startswith(INTRO):
        raise AgeError("NOT_AGE")
    end = data.find(b"\n---", 0, HEADER_MAX)
    if end < 0:
        raise AgeError("NOT_AGE", "no end of header")
    line_end = data.find(b"\n", end + 1)
    if line_end < 0:
        raise AgeError("NOT_AGE", "no end of header")
    head = data[:end + 4]
    mac_line = data[end + 4:line_end]
    if not mac_line.startswith(b" "):
        raise AgeError("NOT_AGE", "bad header")
    mac = unb64(mac_line[1:])
    lines = data[len(INTRO):end].split(b"\n")
    stanzas = [i for i, l in enumerate(lines) if l.startswith(b"-> ")]
    if stanzas != [0]:
        raise AgeError("NOT_AGE", "not a file of one password")
    args = lines[0][3:].split(b" ")
    if len(args) != 3 or args[0] != b"scrypt":
        raise AgeError("NOT_AGE", "not a file of one password")
    salt = unb64(args[1])
    if len(salt) != 16 or not args[2].isdigit() or args[2].startswith(b"0"):
        raise AgeError("NOT_AGE", "bad scrypt stanza")
    log_n = int(args[2])
    body_lines = lines[1:]
    # (a body is wrapped at 64 columns and ends with a shorter line: 32 bytes is one line of 43)
    if len(body_lines) != 1 or len(body_lines[0]) >= 64:
        raise AgeError("NOT_AGE", "bad scrypt stanza")
    body = unb64(body_lines[0])
    if len(body) != 32 or len(mac) != 32:
        raise AgeError("NOT_AGE", "bad scrypt stanza")
    return salt, log_n, body, head, mac, line_end + 1


def open_header(data, password, min_log_n=1):
    """(file key: bytearray, header: bytes) of an age file of one password; AgeError otherwise."""
    salt, log_n, body, head, mac, size = parse_header(data)
    if log_n > LOG_N_MAX:
        raise AgeError("TOO_HARD", f"the file asks for a work factor of 2^{log_n}")
    if not 1 <= log_n or log_n < min_log_n:
        raise AgeError("NOT_AGE", "a work factor too low for a vault")
    wrap = scrypt_key(password, salt, log_n)
    try:
        file_key = ossl.chacha20_poly1305_open(wrap, bytes(12), body)
    except ossl.BadData:
        raise AgeError("WRONG_PASSWORD")
    finally:
        ossl.zero(wrap)
    if len(file_key) != 16 or not hmac.compare_digest(header_mac(file_key, head), mac):
        ossl.zero(file_key)
        raise AgeError("DAMAGED", "the header was changed")
    return file_key, data[:size]


def log_n_of(data):
    return parse_header(data)[1]


def seal_payload(file_key, plaintext):
    """The payload (nonce and chunks) of plaintext (bytes or a bytearray) under this file key."""
    nonce = os.urandom(16)
    key = hkdf(file_key, nonce, b"payload")
    out = [nonce]
    try:
        n = len(plaintext)
        chunks = max(1, -(-n // CHUNK))
        view = memoryview(plaintext)
        for i in range(chunks):
            last = i == chunks - 1
            piece = view[i * CHUNK:(i + 1) * CHUNK]
            out.append(ossl.chacha20_poly1305_seal(key, i.to_bytes(11, "big") + (b"\x01" if last else b"\x00"),
                                                   bytearray(piece)))
        view.release()
    finally:
        ossl.zero(key)
    return b"".join(out)


def open_payload(file_key, payload):
    """The plaintext (a bytearray) of a payload; AgeError("DAMAGED") for anything changed, cut or added."""
    if len(payload) < 16 + TAG:
        raise AgeError("DAMAGED", "the payload is cut")
    key = hkdf(file_key, payload[:16], b"payload")
    out = bytearray()
    try:
        body = memoryview(payload)[16:]
        size = CHUNK + TAG
        chunks = max(1, -(-len(body) // size))
        for i in range(chunks):
            last = i == chunks - 1
            piece = body[i * size:(i + 1) * size]
            if len(piece) < TAG or (last and len(piece) == TAG and i > 0):
                raise AgeError("DAMAGED", "the payload is cut")
            try:
                plain = ossl.chacha20_poly1305_open(key, i.to_bytes(11, "big") + (b"\x01" if last else b"\x00"),
                                                    bytes(piece))
            except ossl.BadData:
                raise AgeError("DAMAGED", "the payload was changed or cut")
            out += plain
            ossl.zero(plain)
        body.release()
        return out
    except AgeError:
        ossl.zero(out)
        raise
    finally:
        ossl.zero(key)


def encrypt(password, plaintext, log_n=LOG_N):
    """A whole age file of one password."""
    file_key, header = new_header(password, log_n)
    try:
        return header + seal_payload(file_key, plaintext)
    finally:
        ossl.zero(file_key)


def decrypt(password, data, max_log_n=LOG_N_MAX):
    """The plaintext (a bytearray) of an age file of one password."""
    salt, log_n, *_ = parse_header(data)
    if log_n > max_log_n:
        raise AgeError("TOO_HARD")
    file_key, header = open_header(data, password)
    try:
        return open_payload(file_key, data[len(header):])
    finally:
        ossl.zero(file_key)
