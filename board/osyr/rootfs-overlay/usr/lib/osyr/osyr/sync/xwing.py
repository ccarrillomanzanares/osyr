"""ML-KEM-768 and X-Wing, the post-quantum key encapsulation shared by the sync and the private calls.

X-Wing is draft-connolly-cfrg-xwing-kem-11: ML-KEM-768 and X25519 together, combined with SHA3-256, so the
shared secret stays secret while either of the two holds. ML-KEM-768 comes from OpenSSL's libcrypto (3.5 or
later: the image has 3.6, CPython's Android package 3.5.9) through ctypes; X25519 and the library loading
from osyr.sync.crypto; SHA3 and SHAKE from hashlib. Standard library only, so the phone app's copy of the
sync package runs it as it is.

  mlkem_keygen(seed64) -> (ek1184, dk2400)      seed = d || z (FIPS 203 KeyGen_internal)
  mlkem_encaps(ek, m32) -> (ct1088, ss32)        derandomized (OpenSSL's "ikme")
  mlkem_decaps(dk, ct) -> ss32
  xwing_keygen(seed32) -> pk1216                 the private key is the 32-byte seed itself
  xwing_encaps(pk, eseed64=None) -> (ct1120, ss32)   eseed None: 64 random bytes
  xwing_decaps(ct, seed32) -> ss32
  keypair() -> (seed32, pk1216)
  available() -> bool                            this libcrypto has ML-KEM-768

Bad input (a wrong length, a public key OpenSSL's FIPS 203 check refuses, a low-order X25519 part) raises
BadInput, which is both crypto.BadData and ValueError; no ML-KEM in the libcrypto raises NoMLKEM, both
crypto.Unavailable and RuntimeError. Tested with the draft's and NIST's vectors (tests/xwing_cases.py).
"""
import ctypes
import hashlib
import os

from . import crypto as _c

XWING_SEED, XWING_PK, XWING_CT, XWING_SS = 32, 1216, 1120, 32
MLKEM_EK, MLKEM_DK, MLKEM_CT = 1184, 2400, 1088
_LABEL = b"\\.//^\\"


class BadInput(_c.BadData, ValueError):
    """A key or ciphertext of the wrong size, or one the checks refuse."""


class NoMLKEM(_c.Unavailable, RuntimeError):
    """This libcrypto has no ML-KEM-768 (OpenSSL 3.5 or later is needed)."""


class _Param(ctypes.Structure):
    _fields_ = [("key", ctypes.c_char_p), ("data_type", ctypes.c_uint), ("data", ctypes.c_void_p),
                ("data_size", ctypes.c_size_t), ("return_size", ctypes.c_size_t)]


_OCTET = 5  # OSSL_PARAM_OCTET_STRING
_vp, _int, _sz = ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t
_MLKEM = {
    "EVP_PKEY_CTX_new_from_name": (_vp, [_vp, ctypes.c_char_p, ctypes.c_char_p]),
    "EVP_PKEY_CTX_new_from_pkey": (_vp, [_vp, _vp, ctypes.c_char_p]),
    "EVP_PKEY_CTX_free": (None, [_vp]),
    "EVP_PKEY_keygen_init": (_int, [_vp]),
    "EVP_PKEY_CTX_set_params": (_int, [_vp, _vp]),
    "EVP_PKEY_generate": (_int, [_vp, ctypes.POINTER(_vp)]),
    "EVP_PKEY_get_octet_string_param": (_int, [_vp, ctypes.c_char_p, _vp, _sz, ctypes.POINTER(_sz)]),
    "EVP_PKEY_new_raw_public_key_ex": (_vp, [_vp, ctypes.c_char_p, ctypes.c_char_p, _vp, _sz]),
    "EVP_PKEY_new_raw_private_key_ex": (_vp, [_vp, ctypes.c_char_p, ctypes.c_char_p, _vp, _sz]),
    "EVP_PKEY_encapsulate_init": (_int, [_vp, _vp]),
    "EVP_PKEY_encapsulate": (_int, [_vp, _vp, ctypes.POINTER(_sz), _vp, ctypes.POINTER(_sz)]),
    "EVP_PKEY_decapsulate_init": (_int, [_vp, _vp]),
    "EVP_PKEY_decapsulate": (_int, [_vp, _vp, ctypes.POINTER(_sz), _vp, _sz]),
    "EVP_PKEY_free": (None, [_vp]),
}
_ready = None


def _lib():
    global _ready
    lib = _c._load()
    if _ready is not lib:
        try:
            for fn, (res, args) in _MLKEM.items():
                f = getattr(lib, fn)
                f.restype, f.argtypes = res, args
        except AttributeError as e:
            raise NoMLKEM(f"this libcrypto is older than OpenSSL 3.5 ({e})") from None
        _ready = lib
    return lib


def _params(**kv):
    """An OSSL_PARAM array of octet strings; keeps the buffers alive on the array object."""
    arr = (_Param * (len(kv) + 1))()
    bufs = []
    for i, (k, v) in enumerate(kv.items()):
        b = ctypes.create_string_buffer(bytes(v), len(v))
        bufs.append(b)
        arr[i] = _Param(k.encode(), _OCTET, ctypes.cast(b, _vp), len(v), 0)
    arr._bufs = bufs
    return arr


def _octet(lib, pkey, name, size):
    buf = ctypes.create_string_buffer(size)
    n = _sz(0)
    if lib.EVP_PKEY_get_octet_string_param(pkey, name.encode(), buf, size, ctypes.byref(n)) != 1 or n.value != size:
        raise RuntimeError(f"ML-KEM: no {name}")
    return buf.raw


def _bytes(v, n, what):
    if not isinstance(v, (bytes, bytearray)) or len(v) != n:
        raise BadInput(f"{what} must be {n} bytes")
    return bytes(v)


def mlkem_keygen(seed):
    """(ek, dk) from the 64-byte seed d || z."""
    seed = _bytes(seed, 64, "the ML-KEM seed")
    lib = _lib()
    ctx = lib.EVP_PKEY_CTX_new_from_name(None, b"ML-KEM-768", None)
    if not ctx:
        raise NoMLKEM("this libcrypto has no ML-KEM-768 (OpenSSL 3.5 or later needed)")
    pkey = _vp()
    try:
        p = _params(seed=seed)
        if (lib.EVP_PKEY_keygen_init(ctx) != 1 or lib.EVP_PKEY_CTX_set_params(ctx, p) != 1
                or lib.EVP_PKEY_generate(ctx, ctypes.byref(pkey)) != 1):
            raise RuntimeError("ML-KEM keygen failed")
        return _octet(lib, pkey, "pub", MLKEM_EK), _octet(lib, pkey, "priv", MLKEM_DK)
    finally:
        if pkey:
            lib.EVP_PKEY_free(pkey)
        lib.EVP_PKEY_CTX_free(ctx)


def mlkem_encaps(ek, m):
    """(ct, ss). OpenSSL checks the key (FIPS 203 7.2) on import: a bad key raises BadInput."""
    ek, m = _bytes(ek, MLKEM_EK, "the ML-KEM public key"), _bytes(m, 32, "the ML-KEM randomness")
    lib = _lib()
    pkey = lib.EVP_PKEY_new_raw_public_key_ex(None, b"ML-KEM-768", None, ek, len(ek))
    if not pkey:
        raise BadInput("the ML-KEM public key is not valid")
    ctx = lib.EVP_PKEY_CTX_new_from_pkey(None, pkey, None)
    try:
        ct = ctypes.create_string_buffer(MLKEM_CT)
        ss = ctypes.create_string_buffer(32)
        nct, nss = _sz(MLKEM_CT), _sz(32)
        if (not ctx or lib.EVP_PKEY_encapsulate_init(ctx, _params(ikme=m)) != 1
                or lib.EVP_PKEY_encapsulate(ctx, ct, ctypes.byref(nct), ss, ctypes.byref(nss)) != 1):
            raise RuntimeError("ML-KEM encapsulate failed")
        return ct.raw[:nct.value], ss.raw[:nss.value]
    finally:
        if ctx:
            lib.EVP_PKEY_CTX_free(ctx)
        lib.EVP_PKEY_free(pkey)


def mlkem_decaps(dk, ct):
    dk, ct = _bytes(dk, MLKEM_DK, "the ML-KEM private key"), _bytes(ct, MLKEM_CT, "the ML-KEM ciphertext")
    lib = _lib()
    pkey = lib.EVP_PKEY_new_raw_private_key_ex(None, b"ML-KEM-768", None, dk, len(dk))
    if not pkey:
        raise BadInput("the ML-KEM private key is not valid")
    ctx = lib.EVP_PKEY_CTX_new_from_pkey(None, pkey, None)
    try:
        ss = ctypes.create_string_buffer(32)
        n = _sz(32)
        if (not ctx or lib.EVP_PKEY_decapsulate_init(ctx, None) != 1
                or lib.EVP_PKEY_decapsulate(ctx, ss, ctypes.byref(n), ct, len(ct)) != 1):
            raise RuntimeError("ML-KEM decapsulate failed")
        return ss.raw[:n.value]
    finally:
        if ctx:
            lib.EVP_PKEY_CTX_free(ctx)
        lib.EVP_PKEY_free(pkey)


# ---------- X-Wing (draft-connolly-cfrg-xwing-kem-11) ----------

def _expand(seed):
    seed = _bytes(seed, XWING_SEED, "the X-Wing seed")
    e = hashlib.shake_256(seed).digest(96)
    ek, dk = mlkem_keygen(e[:64])
    sk_x = e[64:]
    return dk, sk_x, ek, _c.x25519_public(sk_x)


def _combine(ss_m, ss_x, ct_x, pk_x):
    return hashlib.sha3_256(ss_m + ss_x + ct_x + pk_x + _LABEL).digest()


def _x25519(private, public):
    try:
        return _c.x25519(private, public)
    except _c.BadData as e:
        raise BadInput(str(e)) from None


def xwing_keygen(seed):
    """The 1216-byte public key of a 32-byte seed (the seed is the private key)."""
    _, _, ek, pk_x = _expand(seed)
    return ek + pk_x


def xwing_encaps(pk, eseed=None):
    """(ct, ss) for the public key pk; eseed (64 bytes) only for the test vectors."""
    pk = _bytes(pk, XWING_PK, "the X-Wing public key")
    eseed = os.urandom(64) if eseed is None else _bytes(eseed, 64, "the X-Wing randomness")
    pk_m, pk_x = pk[:MLKEM_EK], pk[MLKEM_EK:]
    ek_x = eseed[32:]
    ct_x = _c.x25519_public(ek_x)
    ss_x = _x25519(ek_x, pk_x)
    ct_m, ss_m = mlkem_encaps(pk_m, eseed[:32])
    return ct_m + ct_x, _combine(ss_m, ss_x, ct_x, pk_x)


def xwing_decaps(ct, seed):
    ct = _bytes(ct, XWING_CT, "the X-Wing ciphertext")
    dk, sk_x, _, pk_x = _expand(seed)
    ct_m, ct_x = ct[:MLKEM_CT], ct[MLKEM_CT:]
    return _combine(mlkem_decaps(dk, ct_m), _x25519(sk_x, ct_x), ct_x, pk_x)


def keypair():
    """A new X-Wing key pair: (seed32, public1216)."""
    seed = os.urandom(XWING_SEED)
    return seed, xwing_keygen(seed)


def available():
    """True when the libcrypto loads and has ML-KEM-768."""
    try:
        xwing_keygen(bytes(XWING_SEED))
        return True
    except (_c.Unavailable, RuntimeError):
        return False
