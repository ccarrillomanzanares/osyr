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
MIN_LEN = 12  # = multiuser.PASSWORD_MIN_LEN (a test checks they agree): a person's password also locks their files
SHADOW = os.environ.get("OSYR_SHADOW", "/etc/shadow")
ACCOUNTS = ("osyr", "root")  # the ones the image ships with the factory password
FLAG = "/run/osyr/factory-password"  # written at boot by osyr-factory-check: account names, never a secret
CHECKED = "/run/osyr/factory-checked"  # empty, left beside the flag when the check could be made
# How root is locked (run as root). Not `passwd -l root`: since v0.60 /usr/bin/passwd is OSYR's wrapper, which changes
# only the caller's own password and refuses root (docs/MULTIUSER-PLAN.md 2.3.3); shadow's usermod does the lock.
LOCK_ROOT = ("usermod", "-L", "root")
LOCK_ROOT_TEXT = "sudo usermod -L root"

# The one rule for a new password. Callers: osyr-firstboot, osyr-install (M1), osyr-people-root (M1) and
# the helper osyr-homekey (E, which answers WEAK_PASSWORD):
#     factorypw.refusal(password, user="") -> None (accepted) or one plain sentence
#     factorypw.refusal_code(password, user="") -> None or (code, sentence); code is one of CODES
# It is not a strength meter: it shuts the doors open to anyone (too short, the factory password, the account
# name, keyboard rows, one character repeated, the commonest passwords of the seven languages).
CODES = ("LENGTH", "FACTORY", "NAME", "KEYBOARD", "REPEATED", "COMMON")

# Keyboard rows (also backwards and in the French and German layouts).
ROWS = ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm", "azertyuiop", "qsdfghjklm", "qwertzuiop",
        "yxcvbnm", "1qaz2wsx3edc", "qazwsxedc", "abcdefghijklmnopqrstuvwxyz", "12345678901234567890")

# The commonest passwords and the words people build them from, in es, en, fr, ca, de, it, pt. Lower case, no accents
# (the check folds both). A password is refused when, after dropping digits and symbols at its ends and
# undoing the usual look-alike letters (4 for a, 0 for o...), what is left is one of these, or one repeated,
# or two of them side by side. The list is short on purpose: with 12 characters minimum only these
# stems can still be guessed in a few tries.
COMMON = frozenset("""
password passw0rd pass passwd contrasena clave secreto secret admin administrator administrador root toor welcome
bienvenido bienvenida login letmein master dragon monkey shadow sunshine princess football baseball soccer hockey
iloveyou loveyou abc abcdef abcdefg trustno1 qwerty qwertz azerty asdf asdfgh zxcvb zxcvbn computer ordenador
ordinateur computador rechner internet mypassword mipassword micontrasena tuclave changeme cambiame test testing
prueba probando hello hola bonjour salut hallo ciao ola ola123 buenosdias buenasnoches buongiorno guten
amor amorcito cariño carino mivida teamo teamoo te amo tequiero tequieromucho corazon princesa princesita
mariposa estrella estrellita tigre leon lobo gato perro bebe nena nene flores chocolate futbol barcelona
barca realmadrid madrid sevilla valencia athletic atletico boca river messi ronaldo cristiano
michael jennifer jordan superman batman pokemon starwars matrix liverpool chelsea arsenal manchester
jesus dios diosmio familia mama papa mamamia hermano hermana amigos amigo amiga
motdepasse motdepasse1 bonjour123 azertyuiop soleil chouchou doudou jetaime tuaime chaton chocolat marseille
paris amour cherie
contrasenya clau secreta molt visca barca1899 catalunya gracies bonavida
passwort kennwort geheim hallo123 schatz liebe sonne fussball hamburg berlin bayern deutschland
sommer winter frühling fruhling mondschein mauer
parola password1 segreto ciao123 amore ciaociao tiamo juventus milan inter napoli roma italia stella
senha segredo senha123 palavra benfica sporting porto portugal obrigado saudade lisboa brasil
qazwsx qazwsxedc 1qaz2wsx zaq12wsx 1q2w3e4r 1q2w3e 123qwe qweasd qweasdzxc poiuytrewq lkjhgfdsa
letmein123 iloveyou123 welcome123 admin123 password123 root123 osyrosyr osyr
""".split())
# the look-alike letters people swap in (p4ssw0rd, s3cr3t)
LEET = str.maketrans("4301!$5@7", "aeoiissat")
_STRIP = "0123456789!?.,;:-_*#+=~ "


def _fold(text):
    """Lower case, accents removed (Español -> espanol)."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def _stem(text):
    """What is left of a password once its digits and symbols at both ends are gone."""
    return _fold(text).strip(_STRIP)


def _is_common(low):
    """The password is, once folded and de-leeted, a common word, one repeated, or two of them side by side."""
    for form in {_stem(low), _stem(low).translate(LEET).strip(_STRIP), _fold(low).translate(LEET).strip(_STRIP)}:
        if not form:
            continue
        if form in COMMON:
            return True
        # one word repeated, or two words joined (mamamama, passwordpassword, holamundo is not in the list)
        for w in COMMON:
            if len(w) >= 3 and form.startswith(w):
                rest = form[len(w):].strip(_STRIP)
                if rest in COMMON or (rest and (w * 6).startswith(rest)):
                    return True
    return False


def refusal_code(password, user=""):
    """None if the password may be chosen; otherwise (code, the reason in a sentence)."""
    low = password.lower()
    who = user.lower()
    if len(password) < MIN_LEN:
        return "LENGTH", f"At least {MIN_LEN} characters."
    if FACTORY in low and low.replace(FACTORY, "").strip(_STRIP) == "":
        return "FACTORY", "Not that one: it is the factory password."
    if who and (low == who or _stem(low) == _stem(who) or
                (len(who) >= 3 and who in low and len(low.replace(who, "").strip(_STRIP)) <= 3)):
        return "NAME", "Not that one: it is your user name."
    if any(t in row or t in row[::-1] for row in ROWS for t in (low, _stem(low)) if len(t) >= (6 if t != low else 1)):
        return "KEYBOARD", "Too easy to guess (a row of the keyboard)."
    if len(set(low)) <= 2 or len(set(low)) == 1:
        return "REPEATED", "Too easy to guess (one or two characters repeated)."
    if _is_common(low):
        return "COMMON", "Too easy to guess (a word or password everyone tries first)."
    return None


def refusal(password, user=""):
    """None if the password may be chosen; otherwise the reason, in a sentence."""
    r = refusal_code(password, user)
    return r[1] if r else None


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


def _marker(flag, checked):
    """Where the "checked" marker is: beside the flag, unless told otherwise."""
    if checked:
        return checked
    return os.path.join(os.path.dirname(flag), os.path.basename(CHECKED)) if flag else CHECKED


def _write(path, text):
    """Writes `path` (mode 0644) without following a link planted at that name: a new file beside
    it, which a link cannot stand in for, takes its place."""
    tmp = f"{path}.{os.getpid()}.tmp"
    _remove(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "w") as f:
        os.fchmod(fd, 0o644)
        f.write(text)
    os.replace(tmp, path)


def _remove(path):
    try:
        os.remove(path)  # a link itself, never what it points to
    except FileNotFoundError:
        pass


def update_flag(flag=None, path=None, checked=None):
    """Root, at boot and whenever shadow changes: leaves the flag if an account still has the factory
    password (the account names, nothing else) and takes it away if not; either way it leaves the
    marker that says the check was made. If it cannot be checked, both stay as they were."""
    checked = _marker(flag, checked)
    flag = flag or FLAG
    left = still_factory(path)
    if left is None:
        return None
    os.makedirs(os.path.dirname(flag), exist_ok=True)
    os.makedirs(os.path.dirname(checked), exist_ok=True)
    if left:
        _write(flag, "\n".join(left) + "\n")
    else:
        _remove(flag)
    _write(checked, "")
    return left


def root_safe(flag=None, checked=None):
    """Is root known to be off the factory password? True: the check ran and did not list root.
    False: the flag lists root. None: no check has run, so it cannot be known. It reads only the
    flag and the marker: an ordinary user cannot read shadow."""
    checked = _marker(flag, checked)
    try:
        with open(flag or FLAG) as f:
            if "root" in f.read().split():
                return False
    except OSError:
        pass
    return True if os.path.exists(checked) else None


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
    return f"The root account still has the factory password, which everyone knows: run {LOCK_ROOT_TEXT}"
