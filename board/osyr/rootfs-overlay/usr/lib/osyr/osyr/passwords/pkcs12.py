"""A personal digital certificate from a .p12 / .pfx file (PKCS#12), read with OpenSSL's libcrypto through ctypes
(docs/SECURITY.md, 13b; the vault keeps what comes out, docs/PASSWORDS-PLAN.md, section 6).

    read(data, password) -> Certificate     password: a bytearray (zeroed by the caller)
    info(pem) -> dict                        the public facts of a PEM certificate (name, issuer, dates)
    check_entry(cert, chain, key) -> (cert, chain)   what the vault keeps, checked again from the PEMs alone

A file exported from Windows ("Yes, export the private key") holds the person's certificate, its private key and
usually the certificates of the authority that issued it. Older exports protect the certificates with RC2-40, which
OpenSSL 3 keeps in its "legacy" provider: it is loaded for this (the image has ossl-modules/legacy.so).

What comes back is PEM, the form GLib's GTlsCertificate reads (g_tls_certificate_new_from_pem): the person's
certificate first, then the authorities that issued it in order, and the private key as unencrypted PKCS#8 ("BEGIN
PRIVATE KEY"). The key is in a bytearray, copied out of a secure-memory BIO (OpenSSL clears it when it frees it):
the caller zeroes it. Errors are Pkcs12Error with a code: WRONG_PASSWORD, NOT_PKCS12, NO_KEY, KEY_MISMATCH,
UNSUPPORTED, DAMAGED.
"""
import ctypes
import time

from . import ossl

NID_COMMON_NAME, NID_COUNTRY, NID_ORGANIZATION, NID_ORG_UNIT = 13, 14, 17, 18
NID_GIVEN_NAME, NID_SURNAME, NID_SERIAL_NUMBER = 99, 100, 105
X509_PURPOSE_SSL_CLIENT = 1
BIO_CTRL_INFO = 3
FILE_MAX = 1 << 20        # a .p12 is a few KB; anything over 1 MiB is not one
CHAIN_MAX = 10


class Pkcs12Error(Exception):
    def __init__(self, code, hint=None):
        super().__init__(code)
        self.code, self.hint = code, hint


_vp, _int, _long = ctypes.c_void_p, ctypes.c_int, ctypes.c_long
_SIGNATURES = {
    "OSSL_PROVIDER_try_load": (_vp, [_vp, ctypes.c_char_p, _int]),
    "ERR_clear_error": (None, []),
    "d2i_PKCS12": (_vp, [_vp, ctypes.POINTER(_vp), _long]),
    "PKCS12_free": (None, [_vp]),
    "PKCS12_mac_present": (_int, [_vp]),
    "PKCS12_verify_mac": (_int, [_vp, _vp, _int]),
    "PKCS12_parse": (_int, [_vp, _vp, ctypes.POINTER(_vp), ctypes.POINTER(_vp), ctypes.POINTER(_vp)]),
    "EVP_PKEY_free": (None, [_vp]),
    "X509_free": (None, [_vp]),
    "OPENSSL_sk_num": (_int, [_vp]),
    "OPENSSL_sk_value": (_vp, [_vp, _int]),
    "OPENSSL_sk_free": (None, [_vp]),
    "X509_check_private_key": (_int, [_vp, _vp]),
    "X509_check_issued": (_int, [_vp, _vp]),
    "X509_check_purpose": (_int, [_vp, _int, _int]),
    "X509_get_subject_name": (_vp, [_vp]),
    "X509_get_issuer_name": (_vp, [_vp]),
    "X509_NAME_get_text_by_NID": (_int, [_vp, _int, ctypes.c_char_p, _int]),
    "X509_get0_notBefore": (_vp, [_vp]),
    "X509_get0_notAfter": (_vp, [_vp]),
    "ASN1_TIME_to_tm": (_int, [_vp, _vp]),
    "X509_digest": (_int, [_vp, _vp, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint)]),
    "EVP_sha256": (_vp, []),
    "BIO_s_secmem": (_vp, []),
    "BIO_s_mem": (_vp, []),
    "BIO_new": (_vp, [_vp]),
    "BIO_new_mem_buf": (_vp, [_vp, _int]),
    "BIO_free": (_int, [_vp]),
    "BIO_ctrl": (_long, [_vp, _int, _long, _vp]),
    "PEM_write_bio_X509": (_int, [_vp, _vp]),
    "PEM_write_bio_PrivateKey": (_int, [_vp, _vp, _vp, _vp, _int, _vp, _vp]),
    "PEM_read_bio_X509": (_vp, [_vp, _vp, _vp, _vp]),
    "PEM_read_bio_PrivateKey": (_vp, [_vp, _vp, _vp, _vp]),
}
_lib = None
_legacy = [False]


def _load():
    global _lib
    if _lib is None:
        lib = ossl._load()   # (the same libcrypto the vault uses; Unavailable when there is none)
        for fn, (restype, argtypes) in _SIGNATURES.items():
            f = getattr(lib, fn)
            f.restype, f.argtypes = restype, argtypes
        _lib = lib
    if not _legacy[0]:
        # RC2-40 and the other old ciphers of Windows' exports; the default provider stays (retain_fallbacks=1)
        _legacy[0] = bool(_lib.OSSL_PROVIDER_try_load(None, b"legacy", 1))
    return _lib


class Certificate:
    """What a .p12 gave: the certificate and its authorities (PEM, public), the key (PEM, a bytearray: secret), and
    the facts shown to the person (info())."""

    def __init__(self, cert_pem, chain_pem, key_pem, facts):
        self.cert_pem, self.chain_pem, self.key_pem, self.facts = cert_pem, chain_pem, key_pem, facts

    def close(self):
        ossl.zero(self.key_pem)


def _bio_out(lib, bio):
    """The bytes written to a memory BIO, copied straight into a bytearray."""
    p = _vp()
    n = lib.BIO_ctrl(bio, BIO_CTRL_INFO, 0, ctypes.byref(p))
    out = bytearray(max(0, n))
    if n > 0 and p.value:
        ctypes.memmove((ctypes.c_char * n).from_buffer(out), p.value, n)
    return out


def _pem_of(lib, x509):
    bio = lib.BIO_new(lib.BIO_s_mem())
    try:
        if lib.PEM_write_bio_X509(bio, x509) != 1:
            raise Pkcs12Error("DAMAGED", "The certificate in the file cannot be read.")
        return bytes(_bio_out(lib, bio)).decode("ascii")
    finally:
        lib.BIO_free(bio)


def _name_part(lib, name, nid):
    buf = ctypes.create_string_buffer(1024)
    n = lib.X509_NAME_get_text_by_NID(name, nid, buf, 1024)
    if n <= 0:
        return ""
    return buf.raw[:n].decode("utf-8", "replace").strip()


def _when(lib, t):
    """An ASN1_TIME as "YYYY-MM-DDTHH:MM:SSZ" (UTC), or ""."""
    tm = (ctypes.c_int * 16)()     # (struct tm: its first six ints are what is read; the rest is room)
    if not t or lib.ASN1_TIME_to_tm(t, ctypes.byref(tm)) != 1:
        return ""
    return f"{tm[5] + 1900:04d}-{tm[4] + 1:02d}-{tm[3]:02d}T{tm[2]:02d}:{tm[1]:02d}:{tm[0]:02d}Z"


def _facts(lib, x509):
    subj, iss = lib.X509_get_subject_name(x509), lib.X509_get_issuer_name(x509)
    md = ctypes.create_string_buffer(32)
    n = ctypes.c_uint(0)
    lib.X509_digest(x509, lib.EVP_sha256(), md, ctypes.byref(n))
    cn = _name_part(lib, subj, NID_COMMON_NAME)
    person = " ".join(p for p in (_name_part(lib, subj, NID_GIVEN_NAME), _name_part(lib, subj, NID_SURNAME)) if p)
    org = _name_part(lib, subj, NID_ORGANIZATION)
    issuer = _name_part(lib, iss, NID_COMMON_NAME) or _name_part(lib, iss, NID_ORGANIZATION) or \
        _name_part(lib, iss, NID_ORG_UNIT)
    return {"name": cn or person or org or "(no name)", "organization": org,
            "serial_number": _name_part(lib, subj, NID_SERIAL_NUMBER),
            "issuer": issuer or "(no name)", "issuer_organization": _name_part(lib, iss, NID_ORGANIZATION),
            "not_before": _when(lib, lib.X509_get0_notBefore(x509)),
            "not_after": _when(lib, lib.X509_get0_notAfter(x509)),
            "sha256": md.raw[:n.value].hex(),
            "client_auth": lib.X509_check_purpose(x509, X509_PURPOSE_SSL_CLIENT, 0) == 1}


def read(data, password):
    """The certificate, its authorities and its key from a PKCS#12 file's bytes and its password (a bytearray)."""
    lib = _load()
    if not isinstance(data, (bytes, bytearray)) or not 0 < len(data) <= FILE_MAX:
        raise Pkcs12Error("NOT_PKCS12", "That is not a certificate file (.p12 or .pfx).")
    lib.ERR_clear_error()
    buf = ctypes.create_string_buffer(bytes(data), len(data))
    p = _vp(ctypes.addressof(buf))
    p12 = lib.d2i_PKCS12(None, ctypes.byref(p), len(data))
    if not p12:
        lib.ERR_clear_error()
        raise Pkcs12Error("NOT_PKCS12", "That is not a certificate file (.p12 or .pfx).")
    pw = ctypes.create_string_buffer(len(password) + 1)   # (NUL-terminated for OpenSSL; zeroed below)
    if password:
        ctypes.memmove(pw, (ctypes.c_char * len(password)).from_buffer(password), len(password))
    pkey, cert, ca = _vp(), _vp(), _vp()
    others = []
    pwarg = pw
    try:
        if lib.PKCS12_mac_present(p12) == 1 and lib.PKCS12_verify_mac(p12, pw, len(password)) != 1:
            # A file with no password: some programs write it with an empty one, others with none at all (NULL)
            if password or lib.PKCS12_verify_mac(p12, None, 0) != 1:
                raise Pkcs12Error("WRONG_PASSWORD", "That is not the certificate file's password.")
            pwarg = None
        ok = lib.PKCS12_parse(p12, pwarg, ctypes.byref(pkey), ctypes.byref(cert), ctypes.byref(ca)) == 1
        if not ok and not password and pwarg is not None:
            lib.ERR_clear_error()
            for o in (pkey, cert):
                o.value = None
            ok = lib.PKCS12_parse(p12, None, ctypes.byref(pkey), ctypes.byref(cert), ctypes.byref(ca)) == 1
        if not ok:
            if lib.PKCS12_mac_present(p12) != 1:
                raise Pkcs12Error("WRONG_PASSWORD", "That is not the certificate file's password.")
            raise Pkcs12Error("UNSUPPORTED", "This certificate file uses a protection OSYR cannot open. Export it "
                                             "again (Windows: Export, \"Yes, export the private key\", TripleDES "
                                             "or AES256).")
        if ca.value:
            for i in range(min(lib.OPENSSL_sk_num(ca), CHAIN_MAX * 2)):
                others.append(lib.OPENSSL_sk_value(ca, i))
        if not cert.value:
            raise Pkcs12Error("NO_KEY", "This file has no certificate of a person in it.")
        if not pkey.value:
            raise Pkcs12Error("NO_KEY", "This file has the certificate but not its private key: export it again "
                                        "with \"Yes, export the private key\".")
        if lib.X509_check_private_key(cert, pkey) != 1:
            raise Pkcs12Error("KEY_MISMATCH", "The key in this file is not the certificate's.")
        facts = _facts(lib, cert)
        # The authorities in order: each one issued the one before (the others are left out)
        chain, last, left = [], cert.value, [o for o in others if o]
        while left and len(chain) < CHAIN_MAX:
            nxt = next((o for o in left if lib.X509_check_issued(o, last) == 0), None)
            if nxt is None or nxt == last:
                break
            chain.append(_pem_of(lib, nxt))
            left.remove(nxt)
            if lib.X509_check_issued(nxt, nxt) == 0:   # (a root: the end)
                break
            last = nxt
        cert_pem = _pem_of(lib, cert)
        bio = lib.BIO_new(lib.BIO_s_secmem())   # (OpenSSL clears this one when it frees it)
        try:
            if lib.PEM_write_bio_PrivateKey(bio, pkey, None, None, 0, None, None) != 1:
                raise Pkcs12Error("DAMAGED", "The key in the file cannot be read.")
            key_pem = _bio_out(lib, bio)
        finally:
            lib.BIO_free(bio)
        return Certificate(cert_pem, chain, key_pem, facts)
    finally:
        ctypes.memset(pw, 0, ctypes.sizeof(pw))
        ctypes.memset(buf, 0, ctypes.sizeof(buf))
        if ca.value:   # (every certificate of the stack, however many the file had)
            for i in range(lib.OPENSSL_sk_num(ca)):
                o = lib.OPENSSL_sk_value(ca, i)
                if o:
                    lib.X509_free(o)
            lib.OPENSSL_sk_free(ca)
        if cert.value:
            lib.X509_free(cert)
        if pkey.value:
            lib.EVP_PKEY_free(pkey)   # (OpenSSL clears a private key's numbers when it frees them)
        lib.PKCS12_free(p12)
        lib.ERR_clear_error()


def info(pem):
    """The public facts of a PEM certificate (the first one in pem)."""
    lib = _load()
    raw = pem.encode("ascii") if isinstance(pem, str) else bytes(pem)
    buf = ctypes.create_string_buffer(raw, len(raw))
    bio = lib.BIO_new_mem_buf(buf, len(raw))
    try:
        x = lib.PEM_read_bio_X509(bio, None, None, None)
        if not x:
            lib.ERR_clear_error()
            raise Pkcs12Error("DAMAGED", "A certificate in the vault cannot be read.")
        try:
            return _facts(lib, x)
        finally:
            lib.X509_free(x)
    finally:
        lib.BIO_free(bio)


def _pem_blocks(text, kind):
    """The PEM blocks of one kind ("CERTIFICATE") in text, each whole, in order."""
    begin, end = f"-----BEGIN {kind}-----", f"-----END {kind}-----"
    out, i = [], 0
    while True:
        a = text.find(begin, i)
        if a < 0:
            return out
        b = text.find(end, a)
        if b < 0:
            raise Pkcs12Error("DAMAGED", "The certificate cannot be read.")
        out.append(text[a:b + len(end)] + "\n")
        i = b + len(end)


def _x509(lib, pem):
    raw = pem.encode("ascii")
    buf = ctypes.create_string_buffer(raw, len(raw))
    bio = lib.BIO_new_mem_buf(buf, len(raw))
    try:
        x = lib.PEM_read_bio_X509(bio, None, None, None)
    finally:
        lib.BIO_free(bio)
    if not x:
        lib.ERR_clear_error()
        raise Pkcs12Error("DAMAGED", "The certificate cannot be read.")
    return x


def check_entry(cert_pem, chain, key_pem):
    """What the vault keeps, checked from the PEMs themselves (the vault does not trust whoever sent them): the
    first certificate is the person's; any other certificate block, there or in chain, must be the authority that
    issued the one before it (in order), or the whole is refused; the key must be that certificate's.
    Returns (certificate PEM, [authority PEMs])."""
    lib = _load()
    try:
        if not isinstance(cert_pem, str) or not isinstance(chain, list) or not all(isinstance(c, str) for c in chain):
            raise Pkcs12Error("DAMAGED", "The certificate cannot be read.")
        blocks = _pem_blocks(cert_pem, "CERTIFICATE")
        for c in chain:
            blocks += _pem_blocks(c, "CERTIFICATE")
    except (UnicodeEncodeError, ValueError):
        raise Pkcs12Error("DAMAGED", "The certificate cannot be read.")
    if not blocks or len(blocks) > CHAIN_MAX + 1:
        raise Pkcs12Error("DAMAGED", "The certificate cannot be read.")
    xs = []
    try:
        for b in blocks:
            xs.append(_x509(lib, b))
        for child, issuer in zip(xs, xs[1:]):
            if lib.X509_check_issued(issuer, child) != 0:
                raise Pkcs12Error("BAD_CHAIN", "A certificate given with it is not the authority that issued it.")
        if not isinstance(key_pem, str):
            raise Pkcs12Error("NO_KEY", "The certificate's key cannot be read.")
        raw = bytearray(key_pem.encode("ascii", "replace"))
        buf = ctypes.create_string_buffer(len(raw) + 1)
        ctypes.memmove(buf, (ctypes.c_char * len(raw)).from_buffer(raw), len(raw))
        ossl.zero(raw)
        bio = lib.BIO_new_mem_buf(buf, len(raw))
        try:
            k = lib.PEM_read_bio_PrivateKey(bio, None, None, None)
        finally:
            lib.BIO_free(bio)
            ctypes.memset(buf, 0, ctypes.sizeof(buf))
        if not k:
            lib.ERR_clear_error()
            raise Pkcs12Error("NO_KEY", "The certificate's key cannot be read.")
        try:
            if lib.X509_check_private_key(xs[0], k) != 1:
                lib.ERR_clear_error()
                raise Pkcs12Error("KEY_MISMATCH", "The key is not the certificate's.")
        finally:
            lib.EVP_PKEY_free(k)
    finally:
        for x in xs:
            lib.X509_free(x)
    return blocks[0], blocks[1:]


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def state(facts, now=None):
    """"valid", "expired" or "not_yet" for these facts, at now (an ISO UTC time; default: this moment)."""
    now = now or utc_now()
    if facts.get("not_after") and facts["not_after"] < now:
        return "expired"
    if facts.get("not_before") and facts["not_before"] > now:
        return "not_yet"
    return "valid"


def fingerprint_id(facts):
    """A short id for the person to name a certificate by: the start of its SHA-256 fingerprint."""
    return str(facts.get("sha256") or "")[:12]
