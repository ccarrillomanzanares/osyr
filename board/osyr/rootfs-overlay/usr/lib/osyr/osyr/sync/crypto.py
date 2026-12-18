"""The sync's primitives: AES-256-GCM, X25519 and HKDF-SHA256 (docs/SYNC-PROTOCOL.md, section 1).

OpenSSL's libcrypto is called through ctypes: the laptop's image has it (libcrypto.so.3), and
so has CPython's Android package (libcrypto_python.so). Nothing else is needed.

  seal(key32, plaintext, aad) -> nonce(12) || ciphertext || tag(16)
  open_sealed(key32, blob, aad) -> plaintext            any failure: BadData
  x25519_keypair() -> (private32, public32)
  x25519_public(private32) -> public32
  x25519(private32, peer_public32) -> shared32          all-zero result: BadData
  hkdf(key, info, length=32, salt=b"") -> bytes         RFC 5869, SHA-256
  random(n) -> os.urandom(n)

libcrypto is loaded on first use; when no usable one is found, Unavailable is raised.
"""
import ctypes
import ctypes.util
import hashlib
import hmac
import os
import sys
import threading

NONCE = 12
TAG = 16
KEY = 32
OVERHEAD = NONCE + TAG

_EVP_PKEY_X25519 = 1034  # NID_X25519
_EVP_CTRL_GCM_SET_IVLEN = 0x9
_EVP_CTRL_GCM_GET_TAG = 0x10
_EVP_CTRL_GCM_SET_TAG = 0x11
_MAX_LEN = 2**31 - 1  # EVP_*Update take an int length


class Unavailable(Exception):
    """No usable libcrypto (OpenSSL 3) on this system."""


class BadData(Exception):
    """A blob that does not open: short, changed, wrong key or wrong aad; or a bad X25519 input."""


_lib = None
_lock = threading.Lock()

_vp, _int, _sz = ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t
_SIGNATURES = {
    # name: (restype, argtypes)
    "OpenSSL_version_num": (ctypes.c_ulong, []),
    "EVP_aes_256_gcm": (_vp, []),
    "EVP_CIPHER_CTX_new": (_vp, []),
    "EVP_CIPHER_CTX_free": (None, [_vp]),
    "EVP_CIPHER_CTX_ctrl": (_int, [_vp, _int, _int, _vp]),
    "EVP_EncryptInit_ex": (_int, [_vp, _vp, _vp, _vp, _vp]),
    "EVP_EncryptUpdate": (_int, [_vp, _vp, ctypes.POINTER(_int), _vp, _int]),
    "EVP_EncryptFinal_ex": (_int, [_vp, _vp, ctypes.POINTER(_int)]),
    "EVP_DecryptInit_ex": (_int, [_vp, _vp, _vp, _vp, _vp]),
    "EVP_DecryptUpdate": (_int, [_vp, _vp, ctypes.POINTER(_int), _vp, _int]),
    "EVP_DecryptFinal_ex": (_int, [_vp, _vp, ctypes.POINTER(_int)]),
    "EVP_PKEY_new_raw_private_key": (_vp, [_int, _vp, _vp, _sz]),
    "EVP_PKEY_new_raw_public_key": (_vp, [_int, _vp, _vp, _sz]),
    "EVP_PKEY_get_raw_public_key": (_int, [_vp, _vp, ctypes.POINTER(_sz)]),
    "EVP_PKEY_free": (None, [_vp]),
    "EVP_PKEY_CTX_new": (_vp, [_vp, _vp]),
    "EVP_PKEY_CTX_free": (None, [_vp]),
    "EVP_PKEY_derive_init": (_int, [_vp]),
    "EVP_PKEY_derive_set_peer": (_int, [_vp, _vp]),
    "EVP_PKEY_derive": (_int, [_vp, _vp, ctypes.POINTER(_sz)]),
}


def test_library():
    """[the libcrypto named by OSYR_TEST_LIBCRYPTO] or []: the tests' way to use the image's OpenSSL on a machine whose
    own is older (tests/run.py on Ubuntu 24.04's 3.0; LD_LIBRARY_PATH broke that machine's ssh-keygen, the image's
    OpenSSL has no engines). An absolute path only, and never for root."""
    p = os.environ.get("OSYR_TEST_LIBCRYPTO") or ""
    return [p] if os.path.isabs(p) and os.geteuid() != 0 else []


def _candidates():
    # On Android CPython's own OpenSSL comes first: find_library there gives the system's
    # private BoringSSL (/system/lib64/libcrypto.so), which an app may not load.
    names = test_library() + (["libcrypto_python.so"] if sys.platform == "android" else [])
    try:
        found = ctypes.util.find_library("crypto")
    except Exception:  # find_library runs helpers (ldconfig, gcc) that may be missing
        found = None
    if found:
        names.append(found)
    names += ["libcrypto.so.3", "libcrypto_python.so"]
    return list(dict.fromkeys(names))


def _load():
    """The first candidate that loads, has every function and is OpenSSL 3 or later (anything
    else, such as a BoringSSL, is skipped and the next name tried)."""
    global _lib
    with _lock:
        if _lib is not None:
            return _lib
        tried = []
        for name in _candidates():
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
    """True when libcrypto loads."""
    try:
        _load()
        return True
    except Unavailable:
        return False


def random(n):
    return os.urandom(n)


def _check_key(key):
    if not isinstance(key, (bytes, bytearray)) or len(key) != KEY:
        raise ValueError("the key must be 32 bytes")


def _encrypt(key, nonce, plaintext, aad):
    """AES-256-GCM with a given nonce -> ciphertext || tag. Only seal() and the tests call it:
    a nonce must never be used twice with one key."""
    lib = _load()
    _check_key(key)
    if len(nonce) != NONCE:
        raise ValueError("the nonce must be 12 bytes")
    plaintext, aad = bytes(plaintext), bytes(aad)
    if len(plaintext) > _MAX_LEN or len(aad) > _MAX_LEN:
        raise ValueError("too long")
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise MemoryError("EVP_CIPHER_CTX_new")
    try:
        n = _int(0)
        if (lib.EVP_EncryptInit_ex(ctx, lib.EVP_aes_256_gcm(), None, None, None) != 1
                or lib.EVP_CIPHER_CTX_ctrl(ctx, _EVP_CTRL_GCM_SET_IVLEN, NONCE, None) != 1
                or lib.EVP_EncryptInit_ex(ctx, None, None, bytes(key), bytes(nonce)) != 1):
            raise RuntimeError("AES-GCM setup failed")
        if aad and lib.EVP_EncryptUpdate(ctx, None, ctypes.byref(n), aad, len(aad)) != 1:
            raise RuntimeError("AES-GCM aad failed")
        out = ctypes.create_string_buffer(len(plaintext) + 16)
        if plaintext and lib.EVP_EncryptUpdate(ctx, out, ctypes.byref(n), plaintext, len(plaintext)) != 1:
            raise RuntimeError("AES-GCM encrypt failed")
        total = n.value
        fin = _int(0)
        if lib.EVP_EncryptFinal_ex(ctx, ctypes.byref(out, total), ctypes.byref(fin)) != 1:
            raise RuntimeError("AES-GCM final failed")
        total += fin.value
        tag = ctypes.create_string_buffer(TAG)
        if lib.EVP_CIPHER_CTX_ctrl(ctx, _EVP_CTRL_GCM_GET_TAG, TAG, tag) != 1:
            raise RuntimeError("AES-GCM tag failed")
        return out.raw[:total] + tag.raw
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)


def _decrypt(key, nonce, ciphertext, tag, aad):
    lib = _load()
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise MemoryError("EVP_CIPHER_CTX_new")
    out = None
    try:
        n = _int(0)
        if (lib.EVP_DecryptInit_ex(ctx, lib.EVP_aes_256_gcm(), None, None, None) != 1
                or lib.EVP_CIPHER_CTX_ctrl(ctx, _EVP_CTRL_GCM_SET_IVLEN, NONCE, None) != 1
                or lib.EVP_DecryptInit_ex(ctx, None, None, bytes(key), bytes(nonce)) != 1):
            raise BadData("AES-GCM setup failed")
        if aad and lib.EVP_DecryptUpdate(ctx, None, ctypes.byref(n), aad, len(aad)) != 1:
            raise BadData("AES-GCM aad failed")
        out = ctypes.create_string_buffer(len(ciphertext) + 16)
        if ciphertext and lib.EVP_DecryptUpdate(ctx, out, ctypes.byref(n), ciphertext, len(ciphertext)) != 1:
            raise BadData("AES-GCM decrypt failed")
        total = n.value
        tagbuf = ctypes.create_string_buffer(tag, TAG)
        if lib.EVP_CIPHER_CTX_ctrl(ctx, _EVP_CTRL_GCM_SET_TAG, TAG, tagbuf) != 1:
            raise BadData("AES-GCM tag failed")
        fin = _int(0)
        if lib.EVP_DecryptFinal_ex(ctx, ctypes.byref(out, total), ctypes.byref(fin)) != 1:
            ctypes.memset(out, 0, len(out))  # the unauthenticated bytes never leave
            raise BadData("the blob does not open (changed, wrong key or wrong aad)")
        return out.raw[:total + fin.value]
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)


def seal(key, plaintext, aad=b""):
    """AES-256-GCM with a fresh random 12-byte nonce -> nonce || ciphertext || tag(16)."""
    nonce = os.urandom(NONCE)
    return nonce + _encrypt(key, nonce, plaintext, aad)


def open_sealed(key, blob, aad=b""):
    """The plaintext of seal()'s blob; BadData for anything that is not exactly that."""
    _check_key(key)
    blob, aad = bytes(blob), bytes(aad)
    if len(blob) < OVERHEAD:
        raise BadData("blob too short")
    if len(blob) - OVERHEAD > _MAX_LEN or len(aad) > _MAX_LEN:
        raise BadData("blob too long")
    return _decrypt(key, blob[:NONCE], blob[NONCE:-TAG], blob[-TAG:], aad)


def _pkey(raw, private):
    lib = _load()
    if not isinstance(raw, (bytes, bytearray)) or len(raw) != KEY:
        raise BadData("an X25519 key is 32 bytes")
    make = lib.EVP_PKEY_new_raw_private_key if private else lib.EVP_PKEY_new_raw_public_key
    pkey = make(_EVP_PKEY_X25519, None, bytes(raw), KEY)
    if not pkey:
        raise BadData("libcrypto refused the X25519 key")
    return pkey


def x25519_public(private):
    """The public key (32 bytes) of a 32-byte X25519 private key."""
    lib = _load()
    pkey = _pkey(private, True)
    try:
        buf = ctypes.create_string_buffer(KEY)
        n = _sz(KEY)
        if lib.EVP_PKEY_get_raw_public_key(pkey, buf, ctypes.byref(n)) != 1 or n.value != KEY:
            raise RuntimeError("EVP_PKEY_get_raw_public_key failed")
        return buf.raw
    finally:
        lib.EVP_PKEY_free(pkey)


def x25519_keypair():
    """A new X25519 key pair: (private32, public32)."""
    private = os.urandom(KEY)
    return private, x25519_public(private)


def x25519(private, peer_public):
    """The X25519 shared secret (32 bytes). An all-zero result (a low-order peer key) is BadData."""
    lib = _load()
    pkey = _pkey(private, True)
    peer = ctx = None
    try:
        peer = _pkey(peer_public, False)
        ctx = lib.EVP_PKEY_CTX_new(pkey, None)
        if not ctx:
            raise MemoryError("EVP_PKEY_CTX_new")
        n = _sz(KEY)
        buf = ctypes.create_string_buffer(KEY)
        if (lib.EVP_PKEY_derive_init(ctx) != 1 or lib.EVP_PKEY_derive_set_peer(ctx, peer) != 1
                or lib.EVP_PKEY_derive(ctx, buf, ctypes.byref(n)) != 1 or n.value != KEY):
            raise BadData("X25519 failed (a low-order or bad peer key)")
        shared = buf.raw
        if hmac.compare_digest(shared, bytes(KEY)):
            raise BadData("X25519 gave all zeros (a low-order peer key)")
        return shared
    finally:
        if ctx:
            lib.EVP_PKEY_CTX_free(ctx)
        if peer:
            lib.EVP_PKEY_free(peer)
        lib.EVP_PKEY_free(pkey)


def hkdf(key, info, length=32, salt=b""):
    """HKDF-SHA256 (RFC 5869): extract with salt (empty = 32 zero bytes), expand with info."""
    if not 0 < length <= 255 * 32:
        raise ValueError("HKDF length out of range")
    prk = hmac.new(bytes(salt) or bytes(32), bytes(key), hashlib.sha256).digest()
    out, block, i = b"", b"", 1
    while len(out) < length:
        block = hmac.new(prk, block + bytes(info) + bytes([i]), hashlib.sha256).digest()
        out += block
        i += 1
    return out[:length]
