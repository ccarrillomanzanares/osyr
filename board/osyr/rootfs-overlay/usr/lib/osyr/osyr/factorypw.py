"""The factory password: the image ships with osyr/osyr (and root/osyr), a password everyone knows.

Three places need to know whether it is still in force: the first-start wizard (the rule for
a new password), osyr-install (it must not copy the known password to a disk) and the
boot-time check behind `osyr sys status`. The check works on the hash in /etc/shadow, so
it needs root. Python 3.13 has no `crypt` module: libcrypt, the library PAM itself uses,
is called through ctypes.
"""
import ctypes
import os

FACTORY = "osyr"
MIN_LEN = 8
SHADOW = os.environ.get("OSYR_SHADOW", "/etc/shadow")
ACCOUNTS = ("osyr", "root")  # the ones the image ships with the factory password
FLAG = "/run/osyr/factory-password"  # written at boot by osyr-factory-check: account names, never a secret

# What people type when told to "make it hard": the rows of the keyboard (also backwards
# and in the French and German layouts) and the three words everyone tries first.
# Not a strength meter: it only shuts the doors that are open to anyone.
ROWS = ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm", "azertyuiop", "qsdfghjklm", "qwertzuiop",
        "yxcvbnm", "1qaz2wsx3edc", "qazwsxedc")
WORDS = ("password", "contrasena", "contraseña", "passw0rd")


def refusal(password, user=""):
    """None if the password may be chosen; otherwise the reason, in a sentence."""
    low = password.lower()
    if len(password) < MIN_LEN:
        return f"At least {MIN_LEN} characters."
    if low in (FACTORY, user.lower()) or low.replace(FACTORY, "") == "":
        return "Not that one: it is the factory password or your user name."
    if any(low in row or low in row[::-1] for row in ROWS) or low in WORDS or len(set(low)) == 1:
        return "Too easy to guess (a row of the keyboard, a word everyone tries, one character repeated)."
    return None


_LIBS = ("libcrypt.so.2", "libcrypt.so.1", "libcrypt.so")


def _crypt():
    for name in _LIBS:
        try:
            fn = ctypes.CDLL(name, use_errno=True).crypt
        except (OSError, AttributeError):
            continue
        fn.restype = ctypes.c_char_p
        fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        return fn
    return None


def matches(hashed, password):
    """True if `hashed` (a shadow field) is the hash of `password`; False if not, or if the account
    cannot log in with a password (locked, empty); None if libcrypt could not be used."""
    if not hashed or hashed[0] in "!*":
        return False
    fn = _crypt()
    if fn is None:
        return None
    try:
        out = fn(password.encode(), hashed.encode())
    except (UnicodeError, ValueError):
        return None
    return out is not None and out.decode() == hashed


def shadow_hash(user, path=None):
    """The hash field of `user` in the shadow file, or None if there is no such account or no access."""
    try:
        with open(path or SHADOW) as f:
            for line in f:
                parts = line.rstrip("\n").split(":")
                if parts[0] == user and len(parts) > 1:
                    return parts[1]
    except OSError:
        pass
    return None


def is_factory(user, path=None):
    """Does `user` still have the factory password? True, False, or None when it cannot be known
    (shadow not readable, no libcrypt): the callers say so and go on instead of blocking."""
    hashed = shadow_hash(user, path)
    if hashed is None:
        return None
    return matches(hashed, FACTORY)


def still_factory(path=None):
    """The accounts that have the factory password. None if it could not be checked at all."""
    seen = {u: is_factory(u, path) for u in ACCOUNTS}
    if all(v is None for v in seen.values()):
        return None
    return [u for u, v in seen.items() if v]


def update_flag(flag=None, path=None):
    """Root, at boot and whenever shadow changes: leaves the flag if an account still has the factory
    password (the account names, nothing else) and takes it away if not. If it cannot be checked,
    the flag stays as it was."""
    flag = flag or FLAG
    left = still_factory(path)
    if left:
        os.makedirs(os.path.dirname(flag), exist_ok=True)
        with open(flag, "w") as f:
            f.write("\n".join(left) + "\n")
        os.chmod(flag, 0o644)
    elif left is not None and os.path.exists(flag):
        os.remove(flag)
    return left


def warning(flag=None):
    """The one-line warning for `osyr sys status`, or None. It reads only the flag: an ordinary
    user cannot read shadow."""
    try:
        with open(flag or FLAG) as f:
            left = [x for x in f.read().split() if x in ACCOUNTS]
    except OSError:
        return None
    if not left:
        return None
    if "osyr" in left:
        return ("This computer still has the factory password (osyr), which everyone knows: "
                "run osyr-firstboot --force to choose your own.")
    return "The root account still has the factory password, which everyone knows: run sudo passwd -l root"
