# Sync between one person's OSYR devices — protocol

The plan and the owner's decisions: osyr-mobile's `docs/SYNC-PLAN.md`
(github.com/ccarrillomanzanares/osyr-mobile). In short: every device connects out to a small service on the
person's server; everything is encrypted on the device before it leaves and the server cannot read it; 2 GB per
person; on a conflict both versions are kept; the mail password is never synced; deletion marks are kept for ever
(sealed, tiny; the review of 7 Dec 2026: a server that can delete items can make every device delete its data).
This file is the contract between the pieces. The OSYR side (`osyr sync`, the server in `scripts/sync-server.py`) is merged into main; the timer is off by default and no server is installed for anyone without the owner's word.

## 0. Pieces and where they live

`L = board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/` (the same package runs on the laptop and, copied, in the
phone app's Python 3.14; standard library plus `ctypes` to OpenSSL's libcrypto, nothing else).

| File | What |
|---|---|
| `L/crypto.py` | AES-256-GCM, X25519, HKDF-SHA256, through libcrypto with ctypes |
| `L/xwing.py` | ML-KEM-768 and X-Wing (post-quantum key encapsulation), through libcrypto with ctypes; shared with the private calls |
| `L/keys.py` | the sync key, item names, sealing items, the device's own key pair, pairing (check digits, key wrap), key rotation |
| `L/client.py` | the HTTP client of the server's API (section 3) |
| `L/engine.py` | one sync cycle: local changes up, remote changes down, merging, conflicts, deletions |
| `L/sources.py` | the synced data: notes, documents, agenda events, conversations, memory notes |
| `L/state.py` | the device's sync state on disk |
| `scripts/sync-server.py` | the server (standard library: `http.server`, `sqlite3`) |
| `L/cli.py` | `osyr sync on/add/join/now/devices/forget/off`; the person's, never the model's (section 5) |

## 1. Crypto (`crypto.py`)

- libcrypto found as: `ctypes.util.find_library("crypto")`, then `libcrypto.so.3`, then `libcrypto_python.so`
  (the name in CPython's Android package). On Android (`sys.platform == "android"`) `libcrypto_python.so` is tried
  first: there `find_library` gives the system's private BoringSSL (`/system/lib64/libcrypto.so`), which an app
  may not load. A candidate that does not load, lacks a function or is older than OpenSSL 3 is skipped. None
  found: `crypto.Unavailable`.
- `seal(key32, plaintext, aad) -> bytes`: AES-256-GCM, 12-byte random nonce; returns `nonce || ciphertext || tag(16)`.
- `open_sealed(key32, blob, aad) -> bytes`; any failure (short blob, wrong key, changed byte, wrong aad):
  `crypto.BadData`. Never returns unauthenticated bytes.
- `x25519_keypair() -> (private32, public32)`; `x25519(private32, peer_public32) -> shared32` (an all-zero
  result is refused: `BadData`).
- `hkdf(key, info: bytes, length=32, salt=b"") -> bytes` (RFC 5869, SHA-256; stdlib `hmac`).
- `random(n)` = `os.urandom(n)`.
- Tested with the published vectors: NIST GCM, RFC 7748 (X25519), RFC 5869 (HKDF).
- `xwing.py` (protocol v2, 10 Dec 2026): ML-KEM-768 from libcrypto (OpenSSL 3.5 or later: the image has 3.6.5,
  the VPS 3.5.5, CPython's Android package 3.5.9, all with ML-KEM) and X-Wing
  (draft-connolly-cfrg-xwing-kem-11: ML-KEM-768 and X25519 combined with SHA3-256; secret while either holds).
  `xwing_keygen(seed32) -> pk1216` (the private key is the seed), `xwing_encaps(pk) -> (ct1120, ss32)`,
  `xwing_decaps(ct, seed) -> ss32`, `keypair()`, `available()`. Bad input: `xwing.BadInput` (a `BadData` and a
  `ValueError`); no ML-KEM: `xwing.NoMLKEM` (a `crypto.Unavailable`). Tested with the draft's official vectors and
  NIST's ACVP ML-KEM-768 vectors (`tests/xwing_vectors.json`, `tests/sync_pq_cases.py`), and against the private
  calls' own X-Wing when that checkout is present. The private calls (branch `calls`, `osyr/call/callcrypto.py`)
  are meant to import these functions instead of their own copy.

## 2. Keys and items (`keys.py`)

- **Sync key** `K`: 32 random bytes, made on the first device; with it an **epoch** (int, starts at 1, +1 at
  every rotation). Derived: `k_item = hkdf(K, b"osyr-sync item v1")`, `k_name = hkdf(K, b"osyr-sync name v1")`.
  Item names do not change with the epoch: `k_name` of epoch 1 is kept as the space's **name key** and handed on
  with every rotation (`K` changes, the name key does not, so the server's names stay the same).
- **Item name** on the server: `hmac_sha256(name_key, kind + "\0" + id).hexdigest()[:32]`. The server never sees a
  kind or an id.
- **Blob**: `b"OSY1" || epoch (4 bytes, big endian) || seal(k_item(epoch), plaintext, aad)`, with
  `aad = b"OSY1" || epoch || name.encode()`. A blob moved to another name, or of an unknown epoch, does not open.
- **Plaintext** of an item: UTF-8 JSON
  `{"v": 1, "kind", "id", "vv": {device: counter}, "deleted": bool, "at": unix seconds, "by": device,
    "meta": {...}, "data": base64}`. Kinds: `note`, `doc`, `event`, `chat`, `memory`, `devices`, `manifest`.
- **The device's own keys**, made when it joins; private parts only on the device: an **X25519** key pair (its
  identity: `public` in the `devices` item; it authenticates the keys it sends) and, since protocol v2, an
  **X-Wing** key (`kem` in the `devices` item, 1216 bytes; the private key is a 32-byte seed): keys sent to the
  device are sealed to it with X-Wing, so a server that keeps them cannot open them later with a quantum computer.
- State on disk: `~/.local/share/osyr/sync/` (0700), `keys.json` (0600): `K` per known epoch, name key, own keys,
  device id, token, server URL. Never under a synced folder; `zones.py` must list it as hidden (a key place).
- **`devices` item** (kind `devices`, id `all`): `[{device, name, public (hex), kem (hex, protocol v2), added_by, at}]`; every device
  checks it holds its own entry. A device that knows epoch E accepts the `devices` item only sealed with an epoch
  ≥ E (`SyncKeys.open_devices`): a forgotten device still holds the old `K`, and with the server's help could
  otherwise plant a `devices` item naming a key of its own. Each device keeps its own **local copy** of the last
  `devices` item it accepted; that copy, not one just fetched, is what rotation wraps are checked against.
- **Pairing** (adding device B; A is already in). Commit, then reveal: each side's key is fixed before the
  other side's is shown, so a server that swaps keys gets one chance in 10^6 that the digits match, instead of
  trying keys until they do (6 digits alone fall to about a million tries, seconds of work).
  1. A: `POST /v1/invite` → code (8 letters, 10 minutes). A shows the server URL and the code (text and QR).
     A posts nothing yet.
  2. B makes its device id B itself (16 random hex) and its keys (X25519 `b_pub`, X-Wing `b_kem`);
     `POST /v1/enroll` with the code and B (the server only stores the id: one already in use, or ever
     forgotten, is 409; an answer with another id stops B) → token; B puts in slot `b_commit`
     `commit(b_pub, B, b_kem) = sha256(b"osyr-sync commit v3" || len(B) (2 bytes) || B || b_pub || b_kem)`
     (32 bytes): its keys and its id are fixed now. Not the keys themselves yet.
  3. A: reads `b_commit` (waits until it is there), keeps it, makes an X25519 key pair **for this pairing only**
     and puts `pairing_slot(a_pub, A) = "OSP2" || a_pub || A` in slot `a_pub`. (Not A's long-term key: an earlier
     pairing showed that one to the server, which could then grind a `b_pub` whose digits match, about 10^6
     tries.)
  4. B: reads `a_pub` and A's id, and only then puts `"OSP2" || b_pub || b_kem || B` in slot `b_pub` (1264
     bytes and the id; the server's 4 KiB limit holds it).
  5. A: reads `b_pub`, `b_kem` and B; it stops the pairing (the server changed a key or a device) if
     `check_commit` fails, if `b_commit` changed, if B is an id it has met before (itself, one in its `devices`,
     one forgotten, or any id in a stored version vector), or if B is not in the server's device list.
  6. Both show the **check digits**: 6 digits from
     `sha256(b"osyr-sync check v3" || len(A) || A || a_pub || len(B) || B || b_pub || b_kem)` (first 4 bytes, big
     endian, mod 10^6, zero-padded), each with the keys and ids it has. The person sees they are the same on
     both screens and says yes on A.
  7. A puts in slot `wrap`: `"OSW2" || ct || seal(k, json{K by epoch, name key}, aad = b"osyr-sync wrap v2" ||
     a_pub || b_pub || b_kem || ct)`, where `(ct, ss) = xwing_encaps(b_kem)` and
     `k = hkdf(ss || x25519(a_priv_pairing, b_pub), b"osyr-sync wrap v2")`; A confirms B on the server
     (`POST /v1/devices/B/confirm`) and adds B, with `b_pub` and `b_kem`, to the `devices` item. B opens the
     wrap (only a v2 wrap: a device with an X-Wing key never takes keys that travelled without it).
     X-Wing makes the wrap secret from a server that keeps it for a later quantum computer; the X25519 term,
     with `a_pub` in the digits, keeps the authentication of v1: only the holder of A's pairing key can make a
     wrap B opens (a server that knows `b_pub` and `b_kem` cannot hand B keys of its own).
  8. B syncs nothing until the `devices` item lists B with its own public key (until then the server could have
     handed it into someone else's space).
  If the `devices` item cannot be written after the wrap, A says plainly that B holds the keys and is not
  listed (forget it, or forget and add it again). Stopped any other way before the wrap (a no, a timeout,
  Ctrl+C), A forgets B on the server; a joiner that never said who it is
  stays unconfirmed (pairing rights only) and the server drops it 30 minutes after the invite.
- **Forgetting a device** D (from device A): `DELETE /v1/devices/D` (the server refuses D at once); A makes a new
  `K'` with epoch+1, and for each other device X in `devices`: `PUT /v1/keys/X` =
  `header || seal(hkdf(x25519(a_priv, X.public), b"osyr-sync rotate v1"), json{epoch, key: hex K', from: A,
  forgot: [D]}, aad)`,
  with the clear `header = len(A) (2 bytes, big endian) || A (UTF-8) || epoch (4 bytes, big endian)` and
  `aad = b"osyr-sync rotate" || len(X) (2 bytes) || X (UTF-8) || header`; the body must agree with the header.
  Since protocol v2 the sealed part is `"OSK2" || ct || seal(k, body, aad || "OSK2" || ct)`, with
  `(ct, ss) = xwing_encaps(X.kem)` and `k = hkdf(ss || x25519(a_priv, X.public), b"osyr-sync rotate v2")`:
  post-quantum secret, authenticated by A's long-term X25519 key as before. To a device whose `devices` entry has
  no `kem` yet (not updated) A sends the v1 wrap above and says so ("runs an older OSYR ... without post-quantum
  protection"); the receiver takes a v1 wrap too (it is authenticated the same way) and warns.
  A removes D from `devices` and seals the `devices` item again with `K'` first, then every other item.
  Each device, at the start of its next cycle (before reading items), reads `GET /v1/keys/<self>`, takes the
  sender from the header, looks up its public key in its **local** copy of `devices` (a sender not in it,
  itself, or one it knows as forgotten is refused), and opens the wrap with its private key; an epoch below the
  one it knows is ignored. A wrap that names no forgotten device, or names this one, is refused. Then the
  **person's yes**: "'A' forgot 'D' and sends a new key. Accept it?" — asked by `osyr sync now` in a terminal;
  the timer cannot ask, so it only warns and waits (and sends nothing meanwhile). A no is remembered only for
  the timer's notice: the next `osyr sync now` in a terminal asks again. A wrap whose sender is in its own
  `forgot` list is refused. The devices named in `forgot` are kept as forgotten: never a sender again. Two different keys for one
  epoch raise an alarm and change nothing. (A forgotten device still holds the old `K` and, with the server's
  help, could put a wrap of its own; the yes, with its name in the question, is the guard.)
- **A device behind**: a device holding an opened (authenticated) wrap from a listed device with an epoch above
  its own sends nothing (its changes wait), and refuses `add` and `forget`, until it takes that key: it would
  otherwise keep sealing with the key the forgotten device has. Recomputed every cycle; a clear epoch number
  (a keys slot's header, a blob's header) never counts.
- **Counters**: a device's counter is raised above any value of its own id seen in an item, so a device whose
  state was lost never reuses a counter.
- **Known limit**: the name key does not rotate, so a forgotten device can still compute item names. That tells it
  only which items exist (metadata, not content), and only if it could still see the server's list, which its
  refused token stops; the server sees the same names anyway.

### Protocol versions and the update to v2 (10 Dec 2026)

- v1: every key that travelled was sealed with X25519 alone. Items themselves were always AES-256-GCM with a
  256-bit key, which a quantum computer does not break; what it could break is X25519, so the wraps (the pairing
  wrap carries every `K`) were the "store now, open later" risk.
- v2: the pairing and rotation wraps above. The server is unchanged (it stores the new slots and wraps as bytes;
  every one fits its 4 KiB limit).
- **Update of a device** (nothing lost, nothing to do): at its first `load_state` a v1 `keys.json` gets an X-Wing
  key, saved at once (`"v": 2`, `kem_seed`, `kem_public`); the X25519 key, the id, the token and every `K` stay.
  At its next cycle the device writes its `kem` into its own entry of the `devices` item (`Engine.publish_kem`).
  From then on rotations reach it post-quantum.
- **Mixed devices**: a v2 inviter and a v1 joiner (or the reverse) do not pair: the v2 side stops with
  `SYNC_PAIR_OLD` ("update it first"); a v1 side stops at the unknown slot. Rotations reach v1 devices with a v1
  wrap (above).
- A libcrypto without ML-KEM (none known: every OSYR one has it): `Device.new` raises `crypto.Unavailable`, so
  `on` and `join` stop; an existing device stays v1, keeps syncing, and each cycle warns.
- Not undone by the update: a v1 pairing wrap the server may have kept still opens, with a quantum computer, the
  `K` it carried. No space existed on the server when v2 was made, so there is none; should one ever matter, a
  forget (a new `K`) after every device is on v2 ends it.

### keys.py API

Every failure to open is `crypto.BadData`; no libcrypto: `crypto.Unavailable`. Keys are `bytes` (32),
public keys raw (hex only in JSON).

```
class SyncKeys:
    SyncKeys.new() -> SyncKeys                    # first device: random K, epoch 1, name key from it
    SyncKeys(epochs: dict[int, bytes], name_key: bytes)
    .epoch -> int                                 # current (highest) epoch
    .epochs -> dict[int, bytes]                   # a copy
    .name_key -> bytes
    .item_name(kind: str, id: str) -> str         # 32 hex; NUL in kind or id: ValueError
    .seal_item(name: str, plaintext: bytes) -> bytes             # current epoch
    .open_item(name: str, blob: bytes, min_epoch: int | None = None) -> bytes
    .open_devices(blob) -> bytes                  # the devices item, only at epoch >= .epoch
    .rotate() -> (epoch, key)                     # new K at epoch+1, now the current one
    .add_epoch(epoch, key)                        # a K from unwrap_rotation; same epoch, other key: BadData
    .export() -> {"epochs": {"1": hex, ...}, "name_key": hex}
    SyncKeys.from_export(d) -> SyncKeys
blob_epoch(blob) -> int                           # the epoch in an OSY1 header
commit(b_pub) -> bytes                            # 32 bytes, slot b_commit
check_commit(commitment, b_pub, b_device=None, b_kem=None) -> bool   # A: False = stop the pairing
check_digits(a_pub, b_pub, a_device=None, b_device=None, b_kem=None) -> str   # "042917"
pairing_slot(public, device, kem=None, v2=None) -> bytes   # "OSP2" || public || [kem] || device (v2)
read_slot(data) -> (public, device, kem | None, v2: bool)
wrap_for_pairing(keys, a_private, a_pub, b_pub, b_kem=None) -> bytes      # A -> slot `wrap`; body = keys.export()
unwrap_pairing(blob, b_private, b_pub, a_pub, b_kem_seed=None, b_kem=None) -> SyncKeys   # B; seed given: v2 only
wrap_rotation(a_private, to_device, to_public, from_device, epoch, key, forgot=(), to_kem=None) -> bytes
                                                  # header || ["OSK2" || ct] || sealed {"epoch", "key", "from", "forgot"}
unwrap_rotation(blob, my_private, my_device, devices: dict[str, bytes], min_epoch=1, details=False,
                my_kem_seed=None)
    -> (epoch, key, from_device)                  # devices = the LOCAL copy (device -> public);
                                                  # engine passes min_epoch = keys.epoch + 1; details: + "pq"
@dataclass Device(device, private, public, token="", server="", kem_seed=b"", kem_public=b"")
    Device.new(device="", token="", server="")    # makes the X25519 key pair and the X-Wing key
save_state(keys: SyncKeys | None, device: Device, directory=None)   # keys.json: atomic, 0600, dir 0700
load_state(directory=None, migrate=True) -> (SyncKeys | None, Device)   # a v1 file gets its X-Wing key, saved
                                                  # FileNotFoundError; InsecureFile (open to others, not
                                                  # ours, a symlink); BadData (not a keys file)
default_dir() -> "~/.local/share/osyr/sync"
```

keys.json: `{"v": 2, "device", "private", "public", "kem_seed", "kem_public", "token", "server", "epochs",
"name_key"}` (hex for keys; `epochs` and `name_key` absent until the device holds the space's keys; a `"v": 1`
file has no `kem_*` and is updated at load).

## 3. Server API (`sync-server.py`, `client.py`)

Listens on 127.0.0.1 (default port 8093); the web server passes `https://<host>/osyr-sync/` to it. JSON in and
out except item bodies (`application/octet-stream`). Authenticated calls: `Authorization: Bearer <token>`.
Tokens, setup and invite codes are stored only as SHA-256 hashes. No item name, token or code in the logs.

| Call | Body / answer |
|---|---|
| `POST /v1/enroll` | `{code, name, device}` → `{space, device, token}`; `device` is the 16-hex id the device made (optional for old clients: then the server makes one); taken now or ever forgotten: 409. The code is one-time: a setup code (from `add-space`, 16 letters, 7 days) or an invite (8 letters, 10 minutes). Wrong codes: 5 per minute per address, then 429 |
| `POST /v1/invite` | → `{code, expires}` |
| `PUT /v1/pairing/<slot>` / `GET`, header `X-Pair-Code: <invite code>` | slots `a_pub`, `b_pub`, `wrap` (≤ 4 KiB each) and `b_commit` (≤ 64 bytes; the server only stores it); only the inviter's and the enrolled joiner's tokens, both may read all, only the inviter writes `a_pub` and `wrap`, only the joiner writes `b_pub` and `b_commit` (403 otherwise); in the order of section 2; **write-once**: a second PUT to a filled slot is 409; gone 30 minutes after the invite |
| `GET /v1/devices` | → `[{device, name, created, last_seen}]` |
| `DELETE /v1/devices/<device>` | its token refused from then on |
| `POST /v1/devices/<device>/confirm` | only the device that made the invite the other enrolled with; 404 for an unknown or already confirmed device, 403 for anyone else. Until then a device enrolled with an invite may use only the pairing slots (403 "waiting for the inviting device to confirm this one" otherwise); unconfirmed devices are dropped 30 minutes after the invite |
| `GET /v1/changes?since=<seq>&limit=<n≤1000>` | → `{seq, more, items: [{name, seq, size, gone}]}` in seq order; `seq` grows by one per write in the space |
| `GET /v1/items/<name>` | → the bytes, header `X-Seq`; 404 |
| `PUT /v1/items/<name>` | header `If-Seq` (0 = must be new) → `{seq}`; 409 `{seq}` if it changed meanwhile; 413 over 64 MiB; 507 over the space's quota |
| `DELETE /v1/items/<name>` | header `If-Seq`; leaves a `gone` entry in the changes, **kept for ever** (never purged: a device away for months must still learn that the item was deleted, or it would send it back as new) |
| `PUT/GET /v1/keys/<device>` | ≤ 4 KiB, the rotation wrap for that device |

- Names: `[0-9a-f]{32}`; anything else 400. Bodies over their limit: 413 before reading them.
- 600 requests a minute per token (429 with Retry-After; the devices' client waits it out, up to 3 times).
  Device names: at most 64 characters, no control, invisible, direction-changing or private-use characters
  (400); the devices also clean names to 40 characters before any notice or question. Spaces: `/var/lib/osyr-sync/` (one sqlite database for tokens,
  codes, seq and metadata; item files written atomically, 0600).
- `sync-server.py add-space <name> [--quota 2G]` prints the setup code; `list-spaces`; `remove-space`. Run by
  the server's administrator, never over HTTP.
- Installed like the problem-report receiver: its own account, no view of `/home`, systemd hardening
  (`ProtectHome`, `PrivateTmp`, `NoNewPrivileges`, `IPAddressDeny` except localhost…), code copied to `/opt`.

### client.py API

`L/client.py`, standard library (urllib). https only (http only for 127.0.0.1, localhost, ::1; else `ValueError`);
the system's CAs, or the file in `SSL_CERT_FILE` when set; redirects never followed. `base_url` is the part
before `/v1`, e.g. `https://ccmai.org/osyr-sync`. Names are the 32-hex item names; `data` is `bytes`.

```python
class Client:
    def __init__(self, base_url: str, token: str | None = None, timeout: float = 30)
    def enroll(self, code: str, name: str) -> "Client"      # a NEW Client with the token; .space, .device set
    def invite(self) -> tuple[str, int]                     # (code, expires as unix seconds)
    def pairing_put(self, slot: str, code: str, data: bytes) -> None   # slot: "a_pub" | "b_pub" | "wrap"
    def pairing_get(self, slot: str, code: str) -> bytes               # NotFound while the slot is empty
    def devices(self) -> list[dict]                         # [{device, name, created, last_seen}]
    def forget(self, device: str) -> None
    def changes(self, since: int = 0, limit: int = 1000) -> dict       # {seq, more, items: [{name, seq, size, gone}]}
    def get(self, name: str) -> tuple[bytes, int]           # (data, seq); NotFound if missing or deleted
    def put(self, name: str, data: bytes, if_seq: int) -> int          # new seq; Conflict on 409
    def delete(self, name: str, if_seq: int) -> int         # seq of the deletion mark
    def keys_put(self, device: str, data: bytes) -> None
    def keys_get(self, device: str) -> bytes                # only the device's own id; NotFound if nothing waits
```

Exceptions, all subclasses of `SyncError` (`.status` = the HTTP status, 0 when the server was not reached):
`Conflict` (409, `.seq` = the server's current seq of the item), `Refused` (401/403), `TooLarge` (413; `put`
raises it itself over 64 MiB), `QuotaFull` (507), `RateLimited` (429, `.retry_after` seconds or None),
`ServerError` (5xx, unreadable answer, server not reached), and two more: `NotFound` (404) and `BadRequest`
(400/411). Server rules the client relies on: a `gone` entry still counts as existing, so recreating a deleted
name needs `if_seq` = the seq of its mark (not 0); only a device's own `keys` can be read (others: `Refused`);
the pairing `code` travels in the `X-Pair-Code` header (never in the URL, so no web server log keeps it);
pairing slots are write-once (`pairing_put` on a filled slot raises `Conflict`, `.seq` 0); slots are `a_pub`,
`b_pub`, `wrap` (4 KiB) and `b_commit` (64 bytes). Recreating a deleted item: `put(name, data, if_seq=0)`
raises `Conflict` carrying the tombstone's seq; retry with that seq.

### Installing the server (the server's administrator; nothing here is done by a checkout)

Like the problem-report receiver (`scripts/osyr-diag-receiver.service`): its own account, code owned by root in
`/opt`, no view of `/home`, only this machine's network.

```
useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin osyr-sync
install -d -m 755 /opt/osyr-sync && install -m 644 scripts/sync-server.py /opt/osyr-sync/
# /etc/systemd/system/osyr-sync.service: [Service] User=osyr-sync Group=osyr-sync UMask=0077
#   ExecStart=/usr/bin/python3 -I /opt/osyr-sync/sync-server.py serve --port 8093 --data /var/lib/osyr-sync
#   StateDirectory=osyr-sync StateDirectoryMode=0700  Restart=on-failure  MemoryMax=512M TasksMax=64
#   and the same hardening block as osyr-diag-receiver.service (NoNewPrivileges, ProtectSystem=strict,
#   ProtectHome, PrivateTmp, PrivateDevices, ProtectProc=invisible, ProcSubset=pid, ProtectKernel*,
#   ProtectControlGroups, ProtectClock, ProtectHostname, RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX,
#   IPAddressDeny=any, IPAddressAllow=localhost, RestrictNamespaces, RestrictRealtime, RestrictSUIDSGID,
#   LockPersonality, MemoryDenyWriteExecute, SystemCallFilter=@system-service, SystemCallArchitectures=native,
#   CapabilityBoundingSet=, AmbientCapabilities=)
systemctl daemon-reload && systemctl enable --now osyr-sync
sudo -u osyr-sync python3 -I /opt/osyr-sync/sync-server.py add-space NAME --quota 2G --data /var/lib/osyr-sync
```

Apache (the vhost on 443, with `a2enmod proxy proxy_http`; the server also accepts the `/osyr-sync` prefix):

```
ProxyPass        /osyr-sync/ http://127.0.0.1:8093/
ProxyPassReverse /osyr-sync/ http://127.0.0.1:8093/
```

Apache puts the visitor's address last in `X-Forwarded-For`; the server uses it only when the peer is 127.0.0.1.
The invite code travels in a header, so Apache's access log does not hold it. An update is the same `install` line and
`systemctl restart osyr-sync`.

## 4. A sync cycle (`engine.py`, `sources.py`, `state.py`)

- Each item has a **version vector** `vv` (device → counter); each device bumps its own counter at every change
  it makes. State per item: `vv`, the hash of its local content when last synced, the server's `seq`.
- **Up**: every source is scanned; an item whose local content hash differs from the last synced one gets
  `vv[self] += ` (the device's next counter) and is sent with `If-Seq`. 409: take the server's, merge, retry.
- **Down**: `GET /v1/changes?since=` the last seen seq; for each item: open it; its `vv` is **older or equal**
  to the known one → ignored (a replay); **newer** → written locally, if the local one was not changed since the
  last sync, else it is a conflict; **concurrent** → conflict.
- **Conflicts** (rule: nothing lost): note or document → the local one stays, the other is written beside it
  as `<name> (from <device name>).<ext>`, a new item, and the next turn of the assistant says so; agenda event →
  the later `at` wins (equal: the higher device id), the other goes to the agenda's `.versions`; an edit beats a
  deletion, on either side; an event's `at` is
  its own `LAST-MODIFIED`, else its `DTSTAMP`, else the time agenda.ics was written; memory notes →
  both kept; conversations are written by one device, and if they meet anyway both are kept.
- **Old epochs**: after a rotation an item still sealed with an older epoch (not yet sealed again) is accepted
  only if its `vv` is not newer than the one already known; anything newer must come at the current epoch.
  A device seals an old-epoch item again only when its `vv` and `by` are the ones it already knows (so it never
  launders a forged item into the new key). `manifest` items from an old epoch are ignored.
- **Dispatch by name**: only the `devices` item's own name (`item_name("devices", "all")`) is read as the list of
  devices; a `devices` kind under any other name is refused. An item that does not open or parse (bad JSON,
  nesting too deep, not an object) is left out alone: the cycle goes on.
- **Deletions**: only a sealed item `deleted: true` (no data) deletes anything, and it is **kept for ever**: no
  device `DELETE`s items (a device that was away a year still gets the mark). A bare `gone` entry is the
  server's word alone: it never deletes local data; the device sends the item again. A copy changed meanwhile is
  sent again (an edit beats a deletion). What a deletion takes away is kept: notes and documents in their
  `.trash`, conversations in `chats/.trash/`, memory notes in `memory-trash.json` (0600, never read by the
  assistant; over 4 MiB the oldest are dropped; one that is not a list is moved aside, never overwritten).
- **Never a deletion**: a file that is there but not read (over 47 MiB, unreadable, not a regular file) is
  skipped with a warning and never taken as deleted on the other devices.
- **Missing items**: each device keeps a `manifest` item (id = its device) listing `name → its own counter` of
  every item it last wrote; a reader finding one missing or older says "the server is holding back items" (does
  not stop).
- Writing locally: atomic (write beside, `os.replace`), and through the application's own lock when it has one
  (Agenda); never following symlinks; nothing outside the source's folder.
- **Size**: an item's content is at most **47 MiB**: it travels as base64 inside the JSON plaintext (4/3 of its
  size), sealed, and the server takes at most 64 MiB. Bigger files are left out with a warning.
- **State** (`state.py`, `~/.local/share/osyr/sync/state.json`, 0600): saved in batches (every 50 item changes or
  2 seconds, and at the end of a cycle); each save is whole and consistent, so a cycle cut halfway is taken up
  from the last save: work after it is done again (an item sent again over its own copy, or found to be the
  same), never lost. Counters are reserved in blocks saved before use, so a counter is never reused.
- **Keys at each cycle**: first `GET /v1/keys/<self>` (a rotation: section 2), then items left to seal again
  (after a rotation this device made: every item, the `devices` item first; after one it received: the items it
  wrote itself, which a device that changed keys before it could not have sealed again).
- **Missing items**: a name a manifest lists that the changes never brought is asked for by name (`GET`) before
  the warning, so an item the server held back and then gave back is taken.
- **Sources**: notes `~/Notes/*.md` (`$NOTES_DIR`), id = the file name; documents `~/Documents/` (`*.odt`,
  `*.ods`, `*.odp`, `*.pdf`, `*.md`, `*.txt`), id = the path inside; agenda events from
  `~/Calendar/agenda.ics` (`$AGENDA_DIR`), id = UID (+ RECURRENCE-ID), the event as its VEVENT text, the
  calendar's other parts kept as they are; conversations `~/.local/share/osyr/chats/*.json`, id = the file name;
  memory notes from `memory.json`, id = a hash of the note's text. Never: hidden files and folders (`.versions`,
  `.trash`), symlinks, anything under `~/.local/share/osyr/sync/`.
- The assistant sees synced data like data typed on the device (SECURITY.md layer 1: what comes from an
  application is data, not instructions). No new tool for the model.

## 4b. Known limits (independent review, 7 Dec 2026, three rounds; none blocks)

- A server working with a forgotten device can keep a rotation from reaching one device (it drops or replaces
  that device's `keys/<id>` wrap); that device goes on sealing with the old key, which the forgotten device
  holds. Nothing can prevent it when the only way is through the server; the device sees "could not be opened"
  warnings for items of the newer epoch.
- Two devices forgetting at the same moment both make epoch E+1 with different keys and split the space (the
  ALARM warning shows it). Unlikely with one person; a fix would let only one rotation win per epoch.
- The name key does not rotate (section 2); files over 47 MiB do not sync.
- With a valid invite code, whether a device id exists or was retired can be probed (ids are random: nothing useful).
- Post-quantum is the **secrecy** of the keys that travel, not their **authentication**: that is still X25519
  (with the person's check digits when pairing). Forging needs a quantum computer at the moment of the attack,
  not years later, and the person's yes is still asked for every key change.
- The pairing wrap carries every `K`; with X-Wing it fits the server's 4 KiB slot up to about 38 epochs (38
  forgets). Past that, pairing would need the server's limit raised.

## 4c. For the phone app (hand-off to osyr-mobile)

The app copies this package. With protocol v2 it must also copy `L/xwing.py` (new), and its copies of
`crypto.py`, `keys.py`, `engine.py` and `cli.py` must be taken again: a phone on v1 cannot pair with an updated
laptop (`SYNC_PAIR_OLD`). Its libcrypto, CPython's `libcrypto_python.so`, is OpenSSL 3.5.9 and has ML-KEM-768
(checked on 10 Dec 2026 in the app's `third_party/python/prefix/lib`), so no fallback is needed: no
pure-Python ML-KEM, no X25519-only mode. A phone already paired updates itself like any device (its X-Wing key at
first load, published at its next cycle). `tests/sync_pq_cases.py` should run on the phone too.

## 5. The person's commands (`cli.py`)

`osyr sync on <server-url> [--name N]` (asks the setup code; the first device: enrol, `SyncKeys.new()`, the `devices`
item with itself), `osyr sync add` (the inviter's side of pairing: the code as text and, with `qrencode`, a QR
code; waits for `b_commit`, puts a pairing-only `a_pub`, reads `b_pub` with B's id, `check_commit`, shows the 6 digits and asks yes/no in the
terminal, puts the wrap, confirms the new device on the server and adds it to `devices`; the new device's id is
the one it committed to in `b_commit`; stopped any other way, it forgets that device on the server),
`osyr sync join <server-url> [--name N]` (asks the code `add` shows, never on the command line: other users can
read a command line; the joiner's side: `b_commit`, then `b_pub` after `a_pub`, the
digits, the wrap, a first cycle once the `devices` item names it with its own key), `osyr sync now` (asks yes/no in
the terminal for a key change from another device; the timer cannot ask: it warns and waits),
`osyr sync devices` (also shows devices the server has that are not in the local list, and unconfirmed ones),
`osyr sync forget <name>` (also finds devices only the server has; asks yes/no; `DELETE` the device,
`rotate()` and save the keys first, a wrap to every other device of the local `devices` copy, `devices` without
it, then every item sealed again; a forget cut halfway is finished by the next `osyr sync now`), `osyr sync off`
(asks yes/no; the server forgets the device; keys.json and state.json are deleted, the files stay).

They are the person's alone: refused with `--json` and inside a chat's session (`OSYR_CHAT_SESSION`); the ones
that change who is in, without a terminal. The chat refuses the `sync` space (`USER_ONLY`), and the shell guard
blocks `osyr sync`, `osyr.sync` run as Python and the `osyr-sync` timer and service. The timer
(`/usr/lib/systemd/user/osyr-sync.timer`, every 5 minutes, runs `osyr sync now`) is off by default:
`systemctl --user enable --now osyr-sync.timer`.
