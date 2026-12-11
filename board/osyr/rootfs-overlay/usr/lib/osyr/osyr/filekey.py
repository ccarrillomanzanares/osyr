"""Secret files sealed at rest with a key the device's keystore guards (the phone app; nothing changes without it).

On the laptop the secrets of calls and sync are 0600 files in 0700 folders, under the disk's encryption. The Android
app (osyr-mobile) adds a layer: a random 32-byte key-encryption key, itself wrapped by a non-exportable key of the
Android Keystore, is handed to each Python program on its standard input at start, and the program calls set_key().
From then on the writers of secret files (osyr/call/store.write_private for files in the call secrets folder,
osyr/sync/keys.save_state) seal what they write, and their readers open it:

    MAGIC || nonce (12) || AES-256-GCM(key, nonce, data, AAD = MAGIC || file name)

The file's own name is in the AAD, so one sealed file cannot be put in another's place (the call card in place of the
personal link). Without a key (the laptop, or set_key(None)): seal() returns the data unchanged and open() returns a
plain file unchanged, so every file and test of the laptop stays byte for byte as it was.
With a key, a PLAIN file is refused too (Locked): a file put in place by someone without the key is never taken as
ours. The one way a plain file becomes ours is reseal(path), the one-time migration the phone runs at each start
before anything reads (files written plain before the update); after it every file is sealed.
A sealed file read without the key, or one that does not open, raises Locked (an OSError). Readers must NOT take
Locked as "no file yet": they raise it, and writers call guard(path) first, so a file that is there but does not
open is never replaced (a new call identity, an empty list of verified contacts, new sync keys).
"""
import os

MAGIC = b"osyr-sealed-file v1\n"
NONCE = 12
_key = None


class Locked(OSError):
    """A sealed file without the key to open it, or one that does not open (changed, or another key)."""


def set_key(key):
    """The key-encryption key for this process (32 bytes), or None to go back to plain files."""
    global _key
    if key is not None and (not isinstance(key, (bytes, bytearray)) or len(key) != 32):
        raise ValueError("the file key must be 32 bytes")
    _key = bytes(key) if key is not None else None


def active():
    return _key is not None


def is_sealed(raw):
    return raw[:len(MAGIC)] == MAGIC


def _aad(path):
    return MAGIC + os.path.basename(path).encode()


def seal(data, path):
    """The bytes to write at `path`: sealed when a key is set, else `data` itself."""
    if _key is None:
        return data
    from .sync import crypto as _c
    nonce = os.urandom(NONCE)
    return MAGIC + nonce + _c._encrypt(_key, nonce, bytes(data), _aad(path))


def open_bytes(raw, path):
    """The plain bytes of what was read from `path`. Without a key a plain file is returned as it is; with a key
    only a sealed one opens (a plain one is refused: reseal() is the one-time migration)."""
    if not is_sealed(raw):
        if _key is not None:
            raise Locked(f"{os.path.basename(path)} is not sealed, and this process expects it sealed")
        return raw
    if _key is None:
        raise Locked(f"{os.path.basename(path)} is sealed and this process has no key")
    from .sync import crypto as _c
    body = raw[len(MAGIC):]
    if len(body) < NONCE + 16:
        raise Locked(f"{os.path.basename(path)} is cut short")
    try:
        return _c._decrypt(_key, body[:NONCE], body[NONCE:-16], body[-16:], _aad(path))
    except Exception:  # noqa: BLE001 (a wrong key or a changed file: it does not open)
        raise Locked(f"{os.path.basename(path)} does not open with this key") from None


def read_text(path):
    """A secret file's text (plain or sealed). OSError (also Locked) as open() would raise."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        raw = f.read()
    return open_bytes(raw, path).decode("utf-8")


def guard(path):
    """Before replacing `path`: Locked when it is there but does not open (sealed with another key, changed, or
    sealed and this process has no key; or plain while a key is set). Nothing when it is missing or opens."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return
    with os.fdopen(fd, "rb") as f:
        raw = f.read()
    open_bytes(raw, path)


def reseal(path):
    """With a key set: a plain file at `path` is written again sealed (0600, atomically). True when it did."""
    if _key is None:
        return False
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return False
    with os.fdopen(fd, "rb") as f:
        raw = f.read()
    if is_sealed(raw):
        return False
    tmp = f"{path}.{os.getpid()}.seal"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(seal(raw, path))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True
