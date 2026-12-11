"""The sync's keys and sealed items (docs/SYNC-PROTOCOL.md, section 2).

API (the engine codes against this; the same list is in the protocol, section 2, "keys.py API"):

  class SyncKeys                       the space's keys: K by epoch, and the name key
    SyncKeys.new() -> SyncKeys         first device: random K, epoch 1, name key from it
    SyncKeys(epochs: {int: bytes32}, name_key: bytes32)
    .epoch -> int                      the current (highest) epoch
    .epochs -> {int: bytes32}          a copy
    .name_key -> bytes32
    .item_name(kind, id) -> str        32 hex characters, the item's name on the server
    .seal_item(name, plaintext) -> bytes            sealed with the current epoch
    .open_item(name, blob, min_epoch=None) -> bytes BadData if it does not open, its epoch is
                                       unknown or (given min_epoch) older than min_epoch
    .open_devices(blob) -> bytes       the `devices` item; only at the current epoch or later
    .rotate() -> (epoch, key32)        a new K at epoch+1, which becomes the current one
    .add_epoch(epoch, key32)           a K received by rotation (unwrap_rotation)
    .export() -> dict / SyncKeys.from_export(dict)   {"epochs": {"1": hex}, "name_key": hex}
  blob_epoch(blob) -> int              the epoch in a blob's header (BadData if no header)
  commit(b_pub, b_device, b_kem) -> bytes32   B's commitment to its keys AND its id, slot `b_commit`, posted
                                       before A shows a_pub (b_kem None: the v2 form; b_device None too: v1)
  check_commit(commitment, b_pub, b_device, b_kem) -> bool   A: refuse the pairing when False
  check_digits(a_pub, b_pub, a_device, b_device, b_kem) -> str   6 digits over all keys and both ids
  pairing_slot(public, device, kem=None) -> bytes   the a_pub / b_pub slot. Protocol v2 (post-quantum):
                                       "OSP2" || public32 || kem1216 (B only) || device id (ASCII hex);
                                       without "OSP2" (v1): public32 || device id
  read_slot(data) -> (public32, device, kem1216 or None, v2: bool)   BadData if it is not one
  read_pairing_slot(data) -> (public32, device)  the v1 reader (BadData for a v2 slot)
  wrap_for_pairing(keys, a_private, a_pub, b_pub, b_kem=None) -> bytes      A, for slot `wrap`
  unwrap_pairing(blob, b_private, b_pub, a_pub, b_kem_seed=None, b_kem=None) -> SyncKeys   B; BadData.
                                       Given b_kem_seed, only a v2 (post-quantum) wrap is accepted
  wrap_rotation(a_private, to_device, to_public, from_device, epoch, key32, forgot=(), to_kem=None) -> bytes
                                       A, for PUT /v1/keys/<to_device>; the body names the device(s)
                                       this rotation forgets
                                       blob = len(from) (2 bytes BE) || from (UTF-8) || epoch (4 BE)
                                       || ["OSK2" || X-Wing ciphertext, given to_kem] || sealed part
  unwrap_rotation(blob, my_private, my_device, devices, min_epoch=1, details=False, my_kem_seed=None)
                                       -> (epoch, key32, from_device), or with details=True
                                       {"epoch", "key", "from", "forgot": [device ids], "pq": bool}
                                       devices: {device: public32}, this device's LOCAL copy of the
                                       `devices` item; BadData if the sender is not in it, is this
                                       device, the epoch is below min_epoch, or it does not open
  Device(device, private, public, token="", server="", kem_seed=b"", kem_public=b"")
                                       this device: its X25519 key (authentication) and its X-Wing key
                                       (post-quantum key transport); Device.new(device, token, server)
  save_state(keys_or_None, device, directory=None)          keys.json, atomic, 0600 in a 0700 folder
  load_state(directory=None, migrate=True) -> (SyncKeys or None, Device)   a v1 keys.json (no X-Wing key)
                                       gets one and is saved again; FileNotFoundError; InsecureFile if the
                                       file or folder is open to others or not ours, or is a link
  default_dir() -> ~/.local/share/osyr/sync

Every failure to open (a changed byte, wrong name, wrong aad, unknown epoch) is crypto.BadData;
crypto.Unavailable when there is no libcrypto.

Protocol v2 (10 Dec 2026): every key that travels (the pairing wrap, the rotation wraps) is sealed with
hkdf(X-Wing shared secret || X25519(sender, receiver)): the X-Wing part (ML-KEM-768 + X25519) keeps it secret
from a server that stores it today and has a quantum computer later; the static X25519 part keeps the
authentication of v1 (only the holder of the sender's private key can make it).
"""
import errno
import fcntl
import hashlib
import hmac
import json
import os
import stat
import struct
from dataclasses import dataclass

from . import crypto, xwing
from .. import filekey
from .crypto import BadData

MAGIC = b"OSY1"
HEADER = len(MAGIC) + 4
MAX_EPOCH = 2**32 - 1

_ITEM_INFO = b"osyr-sync item v1"
_NAME_INFO = b"osyr-sync name v1"
_WRAP_INFO = b"osyr-sync wrap v1"
_ROTATE_INFO = b"osyr-sync rotate v1"
_WRAP_AAD = b"osyr-sync wrap"
_WRAP2_INFO = b"osyr-sync wrap v2"
_ROTATE2_INFO = b"osyr-sync rotate v2"
SLOT_V2 = b"OSP2"        # a v2 pairing slot
WRAP_V2 = b"OSW2"        # a v2 pairing wrap
ROTATE_V2 = b"OSK2"      # a v2 rotation wrap, after the clear header
_ROTATE_AAD = b"osyr-sync rotate"
_CHECK = b"osyr-sync check"
_COMMIT = b"osyr-sync commit"

KEYS_FILE = "keys.json"
MIGRATE_LOCK = ".keys.lock"   # (load_state's migration to protocol v2 takes it)


class InsecureFile(Exception):
    """keys.json or its folder can be read by others, is not ours, or is a symbolic link."""


def _key32(k, what="key"):
    if not isinstance(k, (bytes, bytearray)) or len(k) != 32:
        raise ValueError(f"the {what} must be 32 bytes")
    return bytes(k)


def _epoch_bytes(epoch):
    if not isinstance(epoch, int) or not 1 <= epoch <= MAX_EPOCH:
        raise ValueError("epoch out of range")
    return struct.pack(">I", epoch)


def blob_epoch(blob):
    """The epoch written in a blob's header; BadData if the blob has no OSY1 header."""
    blob = bytes(blob)
    if len(blob) < HEADER or blob[:4] != MAGIC:
        raise BadData("not an OSY1 blob")
    return struct.unpack(">I", blob[4:HEADER])[0]


class SyncKeys:
    """The space's keys: K per known epoch (the highest is the current one) and the name key,
    which stays the one derived from K of epoch 1 so that item names never change."""

    def __init__(self, epochs, name_key):
        if not epochs:
            raise ValueError("at least one epoch")
        self._epochs = {}
        for e, k in epochs.items():
            _epoch_bytes(e)
            self._epochs[e] = _key32(k)
        self._name_key = _key32(name_key, "name key")
        self._item_keys = {}

    @classmethod
    def new(cls):
        k = crypto.random(32)
        return cls({1: k}, crypto.hkdf(k, _NAME_INFO))

    @property
    def epoch(self):
        return max(self._epochs)

    @property
    def epochs(self):
        return dict(self._epochs)

    @property
    def name_key(self):
        return self._name_key

    def _item_key(self, epoch):
        if epoch not in self._epochs:
            raise BadData(f"unknown epoch {epoch}")
        if epoch not in self._item_keys:
            self._item_keys[epoch] = crypto.hkdf(self._epochs[epoch], _ITEM_INFO)
        return self._item_keys[epoch]

    def item_name(self, kind, id):
        """hmac_sha256(name_key, kind + "\\0" + id), first 32 hex characters. A NUL in the kind
        or the id is refused (it would make two pairs give the same name)."""
        if not isinstance(kind, str) or not isinstance(id, str) or "\0" in kind or "\0" in id or not kind:
            raise ValueError("kind and id are strings without NUL; the kind is not empty")
        return hmac.new(self._name_key, f"{kind}\0{id}".encode(), hashlib.sha256).hexdigest()[:32]

    @staticmethod
    def _aad(epoch, name):
        if not isinstance(name, str) or not name:
            raise ValueError("the item name is a non-empty string")
        return MAGIC + _epoch_bytes(epoch) + name.encode()

    def seal_item(self, name, plaintext):
        """OSY1 || epoch || seal(k_item(epoch), plaintext, aad), with the current epoch."""
        e = self.epoch
        return MAGIC + _epoch_bytes(e) + crypto.seal(self._item_key(e), plaintext, self._aad(e, name))

    def open_item(self, name, blob, min_epoch=None):
        """The plaintext of a blob stored under `name`. BadData if it was sealed for another
        name, any byte changed, its epoch is unknown, or it is older than min_epoch."""
        blob = bytes(blob)
        e = blob_epoch(blob)
        if min_epoch is not None and e < min_epoch:
            raise BadData(f"epoch {e} is older than {min_epoch}")
        return crypto.open_sealed(self._item_key(e), blob[HEADER:], self._aad(e, name))

    def open_devices(self, blob):
        """The `devices` item (kind `devices`, id `all`): accepted only when sealed with the
        current epoch or a later known one, never with a K a forgotten device still holds."""
        return self.open_item(self.item_name("devices", "all"), blob, min_epoch=self.epoch)

    def rotate(self):
        """A new random K at the next epoch, now the current one. Returns (epoch, K)."""
        e = self.epoch + 1
        _epoch_bytes(e)
        k = crypto.random(32)
        self._epochs[e] = k
        return e, k

    def add_epoch(self, epoch, key):
        """A K received from another device (unwrap_rotation). An epoch already known with a
        different key is refused: BadData."""
        _epoch_bytes(epoch)
        key = _key32(key)
        old = self._epochs.get(epoch)
        if old is not None and not hmac.compare_digest(old, key):
            raise BadData(f"epoch {epoch} is already known with another key")
        self._epochs[epoch] = key

    def export(self):
        return {"epochs": {str(e): k.hex() for e, k in sorted(self._epochs.items())},
                "name_key": self._name_key.hex()}

    @classmethod
    def from_export(cls, d):
        try:
            return cls({int(e): bytes.fromhex(k) for e, k in d["epochs"].items()},
                       bytes.fromhex(d["name_key"]))
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise BadData(f"bad key data: {e}") from None


# --- pairing ---------------------------------------------------------------------------------

def _kem(k, what="X-Wing public key"):
    if not isinstance(k, (bytes, bytearray)) or len(k) != xwing.XWING_PK:
        raise ValueError(f"the {what} must be {xwing.XWING_PK} bytes")
    return bytes(k)


def commit(b_pub, b_device=None, b_kem=None):
    """B's commitment to its public key(s) (and, given, its device id), posted before A posts a_pub, so a
    server cannot pick a key (or an id) for B's side after seeing A's.
    v1: sha256("osyr-sync commit" || b_pub); v2: sha256("osyr-sync commit v2" || len-prefixed b_device || b_pub);
    v3 (protocol v2, with the X-Wing key): sha256("osyr-sync commit v3" || len-prefixed b_device || b_pub || b_kem)."""
    if b_kem is not None:
        return hashlib.sha256(_COMMIT + b" v3" + _len_prefixed(b_device or "") + _key32(b_pub, "public key")
                              + _kem(b_kem)).digest()
    if b_device is None:
        return hashlib.sha256(_COMMIT + _key32(b_pub, "public key")).digest()
    return hashlib.sha256(_COMMIT + b" v2" + _len_prefixed(b_device) + _key32(b_pub, "public key")).digest()


def check_commit(commitment, b_pub, b_device=None, b_kem=None):
    """True when b_pub (and b_device, b_kem) is what B committed to."""
    if not isinstance(commitment, (bytes, bytearray)) or len(commitment) != 32:
        return False
    try:
        return hmac.compare_digest(bytes(commitment), commit(b_pub, b_device, b_kem))
    except ValueError:
        return False


def check_digits(a_pub, b_pub, a_device=None, b_device=None, b_kem=None):
    """6 digits from sha256("osyr-sync check" || a_pub || b_pub) or, with the device ids,
    sha256("osyr-sync check v2" || len-prefixed a_device || a_pub || len-prefixed b_device || b_pub), or, with B's
    X-Wing key (protocol v2), sha256("osyr-sync check v3" || len-prefixed a_device || a_pub || len-prefixed b_device
    || b_pub || b_kem): first 4 bytes, big endian, mod 10^6, zero-padded."""
    if b_kem is not None:
        d = hashlib.sha256(_CHECK + b" v3" + _len_prefixed(a_device or "") + _key32(a_pub, "public key")
                           + _len_prefixed(b_device or "") + _key32(b_pub, "public key") + _kem(b_kem)).digest()
    elif a_device is None and b_device is None:
        d = hashlib.sha256(_CHECK + _key32(a_pub, "public key") + _key32(b_pub, "public key")).digest()
    else:
        d = hashlib.sha256(_CHECK + b" v2" + _len_prefixed(a_device or "") + _key32(a_pub, "public key")
                           + _len_prefixed(b_device or "") + _key32(b_pub, "public key")).digest()
    return f"{struct.unpack('>I', d[:4])[0] % 1000000:06d}"


def pairing_slot(public, device, kem=None, v2=None):
    """The a_pub / b_pub slot. v2 (the default when kem is given; A's slot passes v2=True): "OSP2" || the 32-byte
    public key || the X-Wing public key (B's slot only) || the device id (ASCII). v1: public key || device id."""
    if kem is not None or v2:
        return SLOT_V2 + _key32(public, "public key") + (_kem(kem) if kem is not None else b"") \
            + device.encode("ascii")
    return _key32(public, "public key") + device.encode("ascii")


def _device_id(raw):
    try:
        device = raw.decode("ascii")
    except UnicodeDecodeError:
        raise BadData("bad pairing slot") from None
    if not 1 <= len(device) <= 64 or not all(c in "0123456789abcdef" for c in device):
        raise BadData("bad pairing slot")
    return device


def read_slot(data):
    """(public, device, kem or None, v2) from an a_pub / b_pub slot of either version; BadData if it is not one.
    A v2 slot holds an X-Wing key when it is long enough for one (B's) and none otherwise (A's)."""
    data = bytes(data)
    if data[:4] == SLOT_V2 and len(data) > 4 + 32:
        rest = data[4 + 32:]
        if len(rest) > xwing.XWING_PK:
            return data[4:36], _device_id(rest[xwing.XWING_PK:]), rest[:xwing.XWING_PK], True
        return data[4:36], _device_id(rest), None, True
    if len(data) < 33:
        raise BadData("bad pairing slot")
    return data[:32], _device_id(data[32:]), None, False


def read_pairing_slot(data):
    """(public, device) from a v1 a_pub / b_pub slot; BadData if it is not one."""
    data = bytes(data)
    if len(data) < 33:
        raise BadData("bad pairing slot")
    return data[:32], _device_id(data[32:])


def _shared_key(private, public, info):
    return crypto.hkdf(crypto.x25519(_key32(private, "private key"), _key32(public, "public key")), info)


def _seal_to(from_private, to_public, to_kem, info, body, aad):
    """Protocol v2: X-Wing ciphertext || seal(hkdf(ss || X25519(from, to), info), body, aad || ciphertext)."""
    ct, ss = xwing.xwing_encaps(_kem(to_kem))
    dh = crypto.x25519(_key32(from_private, "private key"), _key32(to_public, "public key"))
    return ct + crypto.seal(crypto.hkdf(ss + dh, info), body, aad + ct)


def _open_from(blob, my_private, my_kem_seed, from_public, info, aad):
    blob = bytes(blob)
    if len(blob) < xwing.XWING_CT + crypto.OVERHEAD:
        raise BadData("the wrap is too short")
    ct = blob[:xwing.XWING_CT]
    try:
        ss = xwing.xwing_decaps(ct, _key32(my_kem_seed, "X-Wing seed"))
        dh = crypto.x25519(_key32(my_private, "private key"), _key32(from_public, "public key"))
    except ValueError as e:
        raise BadData(str(e)) from None
    return crypto.open_sealed(crypto.hkdf(ss + dh, info), blob[xwing.XWING_CT:], aad + ct)


def wrap_for_pairing(keys, a_private, a_pub, b_pub, b_kem=None):
    """A, after the person said the check digits match: the space's keys for B. Given B's X-Wing key (protocol
    v2): "OSW2" || X-Wing ciphertext || sealed, the key from both X-Wing and X25519(a_private, b_pub)."""
    body = json.dumps(keys.export(), separators=(",", ":")).encode()
    if b_kem is not None:
        aad = _WRAP_AAD + b" v2" + bytes(a_pub) + bytes(b_pub) + _kem(b_kem)
        return WRAP_V2 + _seal_to(a_private, b_pub, b_kem, _WRAP2_INFO, body, aad)
    k = _shared_key(a_private, b_pub, _WRAP_INFO)
    return crypto.seal(k, body, _WRAP_AAD + bytes(a_pub) + bytes(b_pub))


def unwrap_pairing(blob, b_private, b_pub, a_pub, b_kem_seed=None, b_kem=None):
    """B: the space's keys from A's wrap. BadData if it does not open or is not key data. A device that has an
    X-Wing key (b_kem_seed given) takes only a v2 wrap: the keys never travel without post-quantum protection."""
    blob = bytes(blob)
    if b_kem_seed is not None:
        if blob[:4] != WRAP_V2:
            raise BadData("the wrap is not post-quantum (protocol v2)")
        b_kem = b_kem if b_kem is not None else xwing.xwing_keygen(b_kem_seed)
        aad = _WRAP_AAD + b" v2" + bytes(a_pub) + bytes(b_pub) + _kem(b_kem)
        body = _open_from(blob[4:], b_private, b_kem_seed, a_pub, _WRAP2_INFO, aad)
    else:
        k = _shared_key(b_private, a_pub, _WRAP_INFO)
        body = crypto.open_sealed(k, blob, _WRAP_AAD + bytes(a_pub) + bytes(b_pub))
    try:
        d = json.loads(body)
    except ValueError:
        raise BadData("the wrap is not JSON") from None
    if not isinstance(d, dict):
        raise BadData("the wrap is not key data")
    return SyncKeys.from_export(d)


# --- rotation --------------------------------------------------------------------------------

def _len_prefixed(text):
    raw = text.encode()
    if not raw or len(raw) > 0xFFFF:
        raise ValueError("a device id is 1 to 65535 bytes")
    return struct.pack(">H", len(raw)) + raw


def _rotation_header(from_device, epoch):
    return _len_prefixed(from_device) + _epoch_bytes(epoch)


def _rotate_aad(to_device, header):
    return _ROTATE_AAD + _len_prefixed(to_device) + header


def wrap_rotation(a_private, to_device, to_public, from_device, epoch, key, forgot=(), to_kem=None):
    """A, after forgetting a device: the new K for device `to_device` (PUT /v1/keys/<to_device>).
    Clear header (sender, epoch), then the sealed body; the header is in the aad. The body names the
    device(s) forgotten (`forgot`): the receiver refuses wraps from them, and asks its person first.
    Given the receiver's X-Wing key (protocol v2): header || "OSK2" || X-Wing ciphertext || sealed, the key from
    both X-Wing and X25519(a_private, to_public); without it (a device not updated yet), the v1 wrap."""
    header = _rotation_header(from_device, epoch)
    body = json.dumps({"epoch": epoch, "key": _key32(key).hex(), "from": from_device,
                       "forgot": [str(f) for f in forgot]}, separators=(",", ":")).encode()
    if to_kem is not None:
        return header + ROTATE_V2 + _seal_to(a_private, to_public, to_kem, _ROTATE2_INFO, body,
                                             _rotate_aad(to_device, header) + ROTATE_V2)
    k = _shared_key(a_private, to_public, _ROTATE_INFO)
    return header + crypto.seal(k, body, _rotate_aad(to_device, header))


def unwrap_rotation(blob, my_private, my_device, devices, min_epoch=1, details=False, my_kem_seed=None,
                    require_pq=False):
    """This device: (epoch, K, from_device) from GET /v1/keys/<self>.

    The sender named in the header is looked up in `devices`, this device's LOCAL copy of the
    `devices` item ({device: public32}; never one just fetched with a key it cannot check).
    BadData if the header is malformed, the sender is unknown or is this device, the epoch is
    below min_epoch, the wrap does not open, or the body disagrees with the header. A v2 wrap ("OSK2" after
    the header) needs my_kem_seed; a v1 wrap (from a device not updated yet) is still taken: it is
    authenticated the same way, only not post-quantum ("pq": False in the details)."""
    blob = bytes(blob)
    try:
        n = struct.unpack(">H", blob[:2])[0]
        sender = blob[2:2 + n].decode()
        if n == 0 or len(blob) < 2 + n + 4:
            raise ValueError("short header")
        epoch = struct.unpack(">I", blob[2 + n:6 + n])[0]
    except (struct.error, ValueError) as e:
        raise BadData(f"bad rotation header: {e}") from None
    header, sealed = blob[:6 + n], blob[6 + n:]
    if sender == my_device or sender not in devices:
        raise BadData("the rotation wrap is not from a known other device")
    if epoch < max(min_epoch, 1):
        raise BadData(f"rotation to epoch {epoch}, older than {min_epoch}")
    aad = _rotate_aad(my_device, header)
    body, pq = None, False
    if sealed[:4] == ROTATE_V2 and my_kem_seed:
        try:
            body, pq = _open_from(sealed[4:], my_private, my_kem_seed, devices[sender], _ROTATE2_INFO,
                                  aad + ROTATE_V2), True
        except BadData:
            body = None  # (a v1 wrap whose random nonce starts with "OSK2", one in 2^32: tried as v1 below)
    if body is None and require_pq:
        # (this device's X-Wing key is in the devices list the others read: an old-style wrap is a downgrade)
        raise BadData("an old-style key change (no post-quantum protection) was refused: this device has published "
                      "its X-Wing key")
    if body is None:
        try:
            k = _shared_key(my_private, devices[sender], _ROTATE_INFO)
        except ValueError as e:
            raise BadData(str(e)) from None
        body = crypto.open_sealed(k, sealed, aad)
    try:
        d = json.loads(body)
        key = bytes.fromhex(d["key"])
        if d["epoch"] != epoch or d["from"] != sender or len(key) != 32:
            raise ValueError("the body does not match the header")
        forgot = d.get("forgot", [])
        if not isinstance(forgot, list) or not all(isinstance(f, str) for f in forgot):
            raise ValueError("bad list of forgotten devices")
    except (ValueError, KeyError, TypeError) as err:
        raise BadData(f"bad rotation wrap: {err}") from None
    if details:
        return {"epoch": epoch, "key": key, "from": sender, "forgot": forgot, "pq": pq}
    return epoch, key, sender


# --- this device and keys.json ---------------------------------------------------------------

@dataclass
class Device:
    """This device: its X25519 key pair (its identity in the `devices` item: authenticates what it sends) and,
    since protocol v2, its X-Wing key (kem_seed is the private key; kem_public is listed as `kem` in the
    `devices` item): keys sent to this device are sealed to it, post-quantum."""
    device: str
    private: bytes
    public: bytes
    token: str = ""
    server: str = ""
    kem_seed: bytes = b""
    kem_public: bytes = b""

    @classmethod
    def new(cls, device="", token="", server=""):
        private, public = crypto.x25519_keypair()
        kem_seed, kem_public = xwing.keypair()  # no ML-KEM in the libcrypto: xwing.NoMLKEM (crypto.Unavailable)
        return cls(device, private, public, token, server, kem_seed, kem_public)

    def add_kem(self):
        """Protocol v1 -> v2 (a device that joined before 10 Dec 2026): makes its X-Wing key. True if it made one."""
        if self.kem_seed:
            return False
        self.kem_seed, self.kem_public = xwing.keypair()
        return True

    def __repr__(self):  # never the private key or the token in a log
        return f"Device({self.device!r}, public={self.public.hex()}, server={self.server!r})"


def default_dir():
    home = os.environ.get("HOME") or os.path.expanduser("~")
    return os.path.join(home, ".local", "share", "osyr", "sync")


def save_state(keys, device, directory=None):
    """keys.json, written beside and renamed over (atomic), 0600, in a 0700 folder."""
    directory = directory or default_dir()
    os.makedirs(directory, mode=0o700, exist_ok=True)
    st = os.lstat(directory)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise InsecureFile(f"{directory} is not a folder of ours")
    os.chmod(directory, 0o700)
    d = {"v": 2 if device.kem_seed else 1, "device": device.device, "private": device.private.hex(),
         "public": device.public.hex(), "token": device.token, "server": device.server}
    if device.kem_seed:
        d.update(kem_seed=device.kem_seed.hex(), kem_public=device.kem_public.hex())
    if keys is not None:
        d.update(keys.export())
    data = json.dumps(d, indent=1).encode()
    path = os.path.join(directory, KEYS_FILE)
    filekey.guard(path)               # (a keys.json that is there but does not open is never replaced: Locked)
    data = filekey.seal(data, path)   # (sealed only with a file key: the phone app; osyr/filekey.py)
    tmp = os.path.join(directory, f".{KEYS_FILE}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def load_state(directory=None, migrate=True):
    """(SyncKeys or None, Device) from keys.json. FileNotFoundError when there is none;
    InsecureFile when the file or its folder is open to others, not ours, or a link. A v1 file (no X-Wing
    key) gets one and is saved again, unless migrate is False: under a lock, with keys.json read again inside it,
    so two processes starting at once (the timer and a command) never give the device two different X-Wing keys."""
    directory = directory or default_dir()
    keys, device = _read_state(directory)
    if not migrate or device.kem_seed:
        return keys, device
    lock = os.open(os.path.join(directory, MIGRATE_LOCK), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        keys, device = _read_state(directory)   # (another process may have migrated it meanwhile)
        if device.kem_seed:
            return keys, device
        # A keys.json of protocol v1: this device gets its X-Wing key now, saved at once (its X25519 key, its
        # identity, stays). Without ML-KEM in the libcrypto it stays v1 and keeps working (keys reach it unsealed
        # by X-Wing until then); the engine says so.
        try:
            device.add_kem()
        except crypto.Unavailable:
            return keys, device
        save_state(keys, device, directory)
        return keys, device
    finally:
        os.close(lock)   # (closing releases the lock)


def _read_state(directory):
    """(SyncKeys or None, Device) as keys.json holds them now (load_state checks the folder first)."""
    dst = os.lstat(directory)
    if not stat.S_ISDIR(dst.st_mode) or dst.st_uid != os.getuid() or dst.st_mode & 0o077:
        raise InsecureFile(f"{directory} must be a 0700 folder of ours")
    path = os.path.join(directory, KEYS_FILE)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise InsecureFile(f"{path} is a symbolic link") from None
        raise
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise InsecureFile(f"{path} must be a 0600 file of ours")
        with os.fdopen(fd, "rb") as f:
            fd = None
            raw = f.read()
    finally:
        if fd is not None:
            os.close(fd)
    raw = filekey.open_bytes(raw, path)   # (a sealed keys.json, phone app; plain on the laptop: as it is)
    try:
        d = json.loads(raw)
        device = Device(d["device"], bytes.fromhex(d["private"]), bytes.fromhex(d["public"]),
                        d.get("token", ""), d.get("server", ""))
        _key32(device.private, "private key")
        _key32(device.public, "public key")
        if "kem_seed" in d:
            device.kem_seed, device.kem_public = bytes.fromhex(d["kem_seed"]), bytes.fromhex(d["kem_public"])
            _key32(device.kem_seed, "X-Wing seed")
            _kem(device.kem_public)
            try:
                if xwing.xwing_keygen(device.kem_seed) != device.kem_public:
                    raise ValueError("the X-Wing public key is not the seed's")
            except crypto.Unavailable:
                pass
    except (ValueError, KeyError, TypeError) as e:
        raise BadData(f"{path} is not a keys file: {e}") from None
    keys = SyncKeys.from_export(d) if "epochs" in d else None
    return keys, device
