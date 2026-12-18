"""The password vault's primitives, from OpenSSL's libcrypto through ctypes (docs/PASSWORDS-PLAN.md, section 1).

The laptop's image has libcrypto (OpenSSL 3.6), as the sync does (osyr/sync/crypto.py); nothing else is added.

  chacha20_poly1305_seal(key32, nonce12, plaintext, aad=b"") -> ciphertext || tag(16)
  chacha20_poly1305_open(key32, nonce12, blob, aad=b"")       -> bytearray     any failure: BadData
  chacha20(key32, nonce12, data, counter=0)                   -> bytearray  (the bare stream: KeePass's inner one)
  aes256_cbc(key32, iv16, data, encrypt)                      -> bytearray  (PKCS#7 padding)
  aes256_ecb_rounds(key32, block32, rounds)                   -> bytearray  (KeePass's AES-KDF)
  argon2(kind, password, salt, iterations, memory_kib, lanes, length=32, version=0x13) -> bytearray
  zero(buffer)                                                 writes zeros over a bytearray or a ctypes buffer

Everything that can be secret comes back as a bytearray, copied there from OpenSSL's buffer (which is zeroed),
so that the caller can zero it when done (`zero`). Python's own str and bytes
cannot be zeroed: the vault keeps secrets in bytearrays as long as it can, and says where it cannot (the plan).
"""
import ctypes
import ctypes.util
import os
import threading

TAG = 16
_CTRL_AEAD_SET_IVLEN = 0x9
_CTRL_AEAD_GET_TAG = 0x10
_CTRL_AEAD_SET_TAG = 0x11
_MAX_LEN = 2**31 - 1


class Unavailable(Exception):
    """No usable libcrypto (OpenSSL 3) on this system."""


class BadData(Exception):
    """Something that does not open: changed, wrong key, or not what it says it is."""


class _Param(ctypes.Structure):
    # OSSL_PARAM (openssl/core.h)
    _fields_ = [("key", ctypes.c_char_p), ("data_type", ctypes.c_uint), ("data", ctypes.c_void_p),
                ("data_size", ctypes.c_size_t), ("return_size", ctypes.c_size_t)]


_vp, _int, _sz = ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t
_SIGNATURES = {
    "OpenSSL_version_num": (ctypes.c_ulong, []),
    "EVP_chacha20_poly1305": (_vp, []),
    "EVP_chacha20": (_vp, []),
    "EVP_aes_256_cbc": (_vp, []),
    "EVP_aes_256_ecb": (_vp, []),
    "EVP_CIPHER_CTX_new": (_vp, []),
    "EVP_CIPHER_CTX_free": (None, [_vp]),
    "EVP_CIPHER_CTX_ctrl": (_int, [_vp, _int, _int, _vp]),
    "EVP_CIPHER_CTX_set_padding": (_int, [_vp, _int]),
    "EVP_CipherInit_ex": (_int, [_vp, _vp, _vp, _vp, _vp, _int]),
    "EVP_CipherUpdate": (_int, [_vp, _vp, ctypes.POINTER(_int), _vp, _int]),
    "EVP_CipherFinal_ex": (_int, [_vp, _vp, ctypes.POINTER(_int)]),
    "EVP_KDF_fetch": (_vp, [_vp, ctypes.c_char_p, ctypes.c_char_p]),
    "EVP_KDF_free": (None, [_vp]),
    "EVP_KDF_CTX_new": (_vp, [_vp]),
    "EVP_KDF_CTX_free": (None, [_vp]),
    "EVP_KDF_derive": (_int, [_vp, _vp, _sz, ctypes.POINTER(_Param)]),
}

_lib = None
_lock = threading.Lock()


def _load():
    global _lib
    with _lock:
        if _lib is not None:
            return _lib
        # (OSYR_TEST_LIBCRYPTO: the tests' image OpenSSL on an older machine, as osyr/sync/crypto.py test_library;
        # an absolute path only, never for root)
        p = os.environ.get("OSYR_TEST_LIBCRYPTO") or ""
        names = [p] if os.path.isabs(p) and os.geteuid() != 0 else []
        try:
            found = ctypes.util.find_library("crypto")
        except Exception:  # find_library runs helpers that may be missing
            found = None
        if found:
            names.append(found)
        names.append("libcrypto.so.3")
        tried = []
        for name in dict.fromkeys(names):
            try:
                lib = ctypes.CDLL(name)
                for fn, (restype, argtypes) in _SIGNATURES.items():
                    f = getattr(lib, fn)
                    f.restype, f.argtypes = restype, argtypes
                if lib.OpenSSL_version_num() < 0x30000000:
                    raise OSError("older than OpenSSL 3")
            except (OSError, AttributeError) as e:
                tried.append(f"{name}: {e}")
                continue
            _lib = lib
            return lib
        raise Unavailable("no usable libcrypto (OpenSSL 3): " + "; ".join(tried))


def available():
    try:
        _load()
        return True
    except Unavailable:
        return False


def zero(buf):
    """Writes zeros over a bytearray (or a ctypes buffer) in place. Anything else is left alone."""
    try:
        if isinstance(buf, bytearray):
            if buf:
                ctypes.memset((ctypes.c_char * len(buf)).from_buffer(buf), 0, len(buf))
        elif isinstance(buf, ctypes.Array):
            ctypes.memset(buf, 0, ctypes.sizeof(buf))
    except (TypeError, ValueError, BufferError):
        pass


def _copy_out(buf, n):
    """The first n bytes of a ctypes buffer, copied straight into a new bytearray (no bytes object in between,
    which could not be zeroed)."""
    out = bytearray(n)
    if n:
        ctypes.memmove((ctypes.c_char * n).from_buffer(out), buf, n)
    return out


def _ptr(b):
    """A pointer to the bytes of b without a copy when it is a bytearray (bytes are passed as they are)."""
    if isinstance(b, bytearray):
        return (ctypes.c_char * len(b)).from_buffer(b) if b else None
    return bytes(b)


def _check(key, n=32):
    if not isinstance(key, (bytes, bytearray)) or len(key) != n:
        raise ValueError(f"the key must be {n} bytes")


def _cipher(cipher, key, iv, data, encrypt, padding=True, aead=None):
    """One EVP cipher run; the output in a bytearray (zeroed and dropped when it does not authenticate)."""
    lib = _load()
    if len(data) > _MAX_LEN:
        raise ValueError("too long")
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise MemoryError("EVP_CIPHER_CTX_new")
    out = ctypes.create_string_buffer(len(data) + 32)
    try:
        n = _int(0)
        enc = 1 if encrypt else 0
        if lib.EVP_CipherInit_ex(ctx, cipher, None, None, None, enc) != 1:
            raise BadData("cipher setup failed")
        if aead is not None and lib.EVP_CIPHER_CTX_ctrl(ctx, _CTRL_AEAD_SET_IVLEN, len(iv), None) != 1:
            raise BadData("cipher setup failed")
        if lib.EVP_CipherInit_ex(ctx, None, None, _ptr(key), _ptr(iv) if iv is not None else None, enc) != 1:
            raise BadData("cipher setup failed")
        if not padding:
            lib.EVP_CIPHER_CTX_set_padding(ctx, 0)
        if aead is not None:
            aad, tag = aead
            if aad and lib.EVP_CipherUpdate(ctx, None, ctypes.byref(n), _ptr(aad), len(aad)) != 1:
                raise BadData("aad failed")
            if not encrypt:
                tagbuf = ctypes.create_string_buffer(bytes(tag), TAG)
                if lib.EVP_CIPHER_CTX_ctrl(ctx, _CTRL_AEAD_SET_TAG, TAG, tagbuf) != 1:
                    raise BadData("tag failed")
        total = 0
        if data and lib.EVP_CipherUpdate(ctx, out, ctypes.byref(n), _ptr(data), len(data)) != 1:
            raise BadData("cipher failed")
        total = n.value if data else 0
        fin = _int(0)
        if lib.EVP_CipherFinal_ex(ctx, ctypes.byref(out, total), ctypes.byref(fin)) != 1:
            raise BadData("does not open (changed, or the wrong key)")
        total += fin.value
        result = _copy_out(out, total)
        if aead is not None and encrypt:
            tag = ctypes.create_string_buffer(TAG)
            if lib.EVP_CIPHER_CTX_ctrl(ctx, _CTRL_AEAD_GET_TAG, TAG, tag) != 1:
                raise BadData("tag failed")
            result += tag.raw
        return result
    finally:
        ctypes.memset(out, 0, ctypes.sizeof(out))
        lib.EVP_CIPHER_CTX_free(ctx)


def chacha20_poly1305_seal(key, nonce, plaintext, aad=b""):
    """ChaCha20-Poly1305 (RFC 8439): ciphertext || tag. A nonce must never be used twice with one key."""
    _check(key)
    if len(nonce) != 12:
        raise ValueError("the nonce must be 12 bytes")
    return bytes(_cipher(_load().EVP_chacha20_poly1305(), key, nonce, plaintext, True, aead=(aad, None)))


def chacha20_poly1305_open(key, nonce, blob, aad=b""):
    """The plaintext (a bytearray) of chacha20_poly1305_seal's blob; BadData for anything else."""
    _check(key)
    if len(nonce) != 12 or len(blob) < TAG:
        raise BadData("too short")
    return _cipher(_load().EVP_chacha20_poly1305(), key, nonce, bytes(blob[:-TAG]), False,
                   aead=(aad, bytes(blob[-TAG:])))


def chacha20(key, nonce, data, counter=0):
    """The bare ChaCha20 stream (RFC 8439, 32-bit counter) XORed over data: OpenSSL's IV is the counter (4 bytes,
    little-endian) and the 12-byte nonce."""
    _check(key)
    if len(nonce) != 12:
        raise ValueError("the nonce must be 12 bytes")
    iv = counter.to_bytes(4, "little") + bytes(nonce)
    return _cipher(_load().EVP_chacha20(), key, iv, data, True)


def aes256_cbc(key, iv, data, encrypt):
    """AES-256-CBC with PKCS#7 padding. Decrypting with a bad pad is BadData."""
    _check(key)
    if len(iv) != 16:
        raise ValueError("the IV must be 16 bytes")
    return _cipher(_load().EVP_aes_256_cbc(), key, iv, data, encrypt)


def aes256_ecb_rounds(key, block, rounds):
    """KeePass's AES-KDF: each 16-byte half of `block` encrypted `rounds` times with AES-256-ECB, no padding."""
    _check(key)
    lib = _load()
    if len(block) != 32 or not 0 <= rounds < 2**64:
        raise ValueError("a 32-byte block and a round count")
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise MemoryError("EVP_CIPHER_CTX_new")
    a = ctypes.create_string_buffer(bytes(block), 32)
    b = ctypes.create_string_buffer(32 + 16)
    try:
        if lib.EVP_CipherInit_ex(ctx, lib.EVP_aes_256_ecb(), None, _ptr(key), None, 1) != 1:
            raise BadData("cipher setup failed")
        lib.EVP_CIPHER_CTX_set_padding(ctx, 0)
        n = _int(0)
        update, ref = lib.EVP_CipherUpdate, ctypes.byref(n)
        src, dst = a, b
        for _ in range(rounds):
            if update(ctx, dst, ref, src, 32) != 1:
                raise BadData("cipher failed")
            src, dst = dst, src
        return _copy_out(src, 32)
    finally:
        ctypes.memset(a, 0, 32)
        ctypes.memset(b, 0, 48)
        lib.EVP_CIPHER_CTX_free(ctx)


_OSSL_PARAM_UNSIGNED_INTEGER = 2
_OSSL_PARAM_OCTET_STRING = 5


def argon2(kind, password, salt, iterations, memory_kib, lanes, length=32, version=0x13, secret=b"", ad=b""):
    """Argon2 (RFC 9106) through OpenSSL's EVP_KDF ("ARGON2D", "ARGON2I" or "ARGON2ID"; OpenSSL 3.2 or later).
    Single-threaded: the result is the same whatever the number of threads."""
    lib = _load()
    if kind not in ("ARGON2D", "ARGON2I", "ARGON2ID"):
        raise ValueError("unknown Argon2 kind")
    for v in (iterations, memory_kib, lanes, version):
        if not isinstance(v, int) or not 0 < v < 2**32:
            raise BadData("an Argon2 parameter out of range")
    kdf = lib.EVP_KDF_fetch(None, kind.encode(), None)
    if not kdf:
        raise Unavailable("this libcrypto has no Argon2 (OpenSSL 3.2 or later)")
    ctx = lib.EVP_KDF_CTX_new(kdf)
    lib.EVP_KDF_free(kdf)
    if not ctx:
        raise MemoryError("EVP_KDF_CTX_new")
    keep, copies = [], []

    def octets(name, b):
        if isinstance(b, bytearray) and b:
            buf = (ctypes.c_char * len(b)).from_buffer(b)  # the caller's own buffer: no copy, not zeroed here
        else:
            buf = ctypes.create_string_buffer(bytes(b), max(1, len(b)))
            copies.append(buf)
        keep.append(buf)
        return _Param(name, _OSSL_PARAM_OCTET_STRING, ctypes.cast(buf, ctypes.c_void_p), len(b), 0)

    def uint(name, v):
        buf = ctypes.c_uint32(v)
        keep.append(buf)
        return _Param(name, _OSSL_PARAM_UNSIGNED_INTEGER, ctypes.cast(ctypes.pointer(buf), ctypes.c_void_p), 4, 0)

    params = [octets(b"pass", password), octets(b"salt", salt), uint(b"iter", iterations),
              uint(b"memcost", memory_kib), uint(b"lanes", lanes), uint(b"version", version)]
    if secret:
        params.append(octets(b"secret", secret))
    if ad:
        params.append(octets(b"ad", ad))
    params.append(_Param(None, 0, None, 0, 0))
    arr = (_Param * len(params))(*params)
    out = ctypes.create_string_buffer(length)
    try:
        if lib.EVP_KDF_derive(ctx, out, length, arr) != 1:
            raise BadData("Argon2 failed (parameters out of range, or not enough memory)")
        return _copy_out(out, length)
    finally:
        ctypes.memset(out, 0, length)
        for b in copies:
            ctypes.memset(b, 0, ctypes.sizeof(b))
        lib.EVP_KDF_CTX_free(ctx)
