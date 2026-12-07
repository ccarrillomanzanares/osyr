# Sync between one person's OSYR devices — protocol

The plan and Carlos's decisions: osyr-mobile's `docs/SYNC-PLAN.md`
(github.com/ccarrillomanzanares/osyr-mobile). In short: every device connects out to a small service on the
person's server; everything is encrypted on the device before it leaves and the server cannot read it; 2 GB per
person; on a conflict both versions are kept; the mail password is never synced; deletion marks kept 30 days.
This file is the contract between the pieces. Branch `sync` of OSYR; nothing of it is merged into main or
installed on a server without Carlos's word.

## 0. Pieces and where they live

`L = board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/` (the same package runs on the laptop and, copied, in the
phone app's Python 3.14; standard library plus `ctypes` to OpenSSL's libcrypto, nothing else).

| File | What |
|---|---|
| `L/crypto.py` | AES-256-GCM, X25519, HKDF-SHA256, through libcrypto with ctypes |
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
- **The device's own key pair** (X25519), made when it joins; private part only on the device.
- State on disk: `~/.local/share/osyr/sync/` (0700), `keys.json` (0600): `K` per known epoch, name key, own key
  pair, device id, token, server URL. Never under a synced folder; `zones.py` must list it as hidden (a key place).
- **`devices` item** (kind `devices`, id `all`): `[{device, name, public (hex), added_by, at}]`; every device
  checks it holds its own entry. A device that knows epoch E accepts the `devices` item only sealed with an epoch
  ≥ E (`SyncKeys.open_devices`): a forgotten device still holds the old `K`, and with the server's help could
  otherwise plant a `devices` item naming a key of its own. Each device keeps its own **local copy** of the last
  `devices` item it accepted; that copy, not one just fetched, is what rotation wraps are checked against.
- **Pairing** (adding device B; A is already in). Commit, then reveal: each side's key is fixed before the
  other side's is shown, so a server that swaps keys gets one chance in 10^6 that the digits match, instead of
  trying keys until they do (6 digits alone fall to about a million tries, seconds of work).
  1. A: `POST /v1/invite` → code (8 letters, 10 minutes). A shows the server URL and the code (text and QR).
     A posts nothing yet.
  2. B: `POST /v1/enroll` with the code → token; B makes its key pair and puts in slot `b_commit`
     `commit(b_pub) = sha256(b"osyr-sync commit" || b_pub)` (32 bytes). Not `b_pub` yet.
  3. A: reads `b_commit` (waits until it is there), keeps it, and only then puts its public key in slot `a_pub`.
  4. B: reads `a_pub`, and only then puts `b_pub` in slot `b_pub`.
  5. A: reads `b_pub`; if `sha256(b"osyr-sync commit" || b_pub)` is not the `b_commit` it kept
     (`check_commit`), A stops the pairing and says the server changed a key. A slot that changes after it
     was read (a second `b_commit`, `a_pub` or `b_pub`) also stops it.
  6. Both show the **check digits**: 6 digits from `sha256(b"osyr-sync check" || a_pub || b_pub)` (first 4 bytes,
     big endian, mod 10^6, zero-padded), each with the keys it has. The person sees they are the same on both
     screens and says yes on A.
  7. A puts in slot `wrap`: `seal(hkdf(x25519(a_priv, b_pub), b"osyr-sync wrap v1"), json{K by epoch, name key},
     aad = b"osyr-sync wrap" || a_pub || b_pub)`; A adds B to the `devices` item. B opens it.
- **Forgetting a device** D (from device A): `DELETE /v1/devices/D` (the server refuses D at once); A makes a new
  `K'` with epoch+1, and for each other device X in `devices`: `PUT /v1/keys/X` =
  `header || seal(hkdf(x25519(a_priv, X.public), b"osyr-sync rotate v1"), json{epoch, key: hex K', from: A}, aad)`,
  with the clear `header = len(A) (2 bytes, big endian) || A (UTF-8) || epoch (4 bytes, big endian)` and
  `aad = b"osyr-sync rotate" || len(X) (2 bytes) || X (UTF-8) || header`; the body must agree with the header.
  A removes D from `devices` and seals the `devices` item again with `K'` first, then every other item.
  Each device, at the start of its next cycle (before reading items), reads `GET /v1/keys/<self>`, takes the
  sender from the header, looks up its public key in its **local** copy of `devices` (a sender not in it, or
  itself, is refused), and opens the wrap with its private key; an epoch not above the one it knows is ignored.
- **Known limit**: the name key does not rotate, so a forgotten device can still compute item names. That tells it
  only which items exist (metadata, not content), and only if it could still see the server's list, which its
  refused token stops; the server sees the same names anyway.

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
check_commit(commitment, b_pub) -> bool           # A: False = stop the pairing
check_digits(a_pub, b_pub) -> str                 # "042917"
wrap_for_pairing(keys, a_private, a_pub, b_pub) -> bytes        # A -> slot `wrap`; body = keys.export()
unwrap_pairing(blob, b_private, b_pub, a_pub) -> SyncKeys       # B
wrap_rotation(a_private, to_device, to_public, from_device, epoch, key) -> bytes
                                                  # header || sealed body {"epoch", "key": hex, "from"}
unwrap_rotation(blob, my_private, my_device, devices: dict[str, bytes], min_epoch=1)
    -> (epoch, key, from_device)                  # devices = the LOCAL copy (device -> public);
                                                  # engine passes min_epoch = keys.epoch + 1
@dataclass Device(device: str, private: bytes, public: bytes, token: str = "", server: str = "")
    Device.new(device="", token="", server="")    # makes the X25519 key pair
save_state(keys: SyncKeys | None, device: Device, directory=None)   # keys.json: atomic, 0600, dir 0700
load_state(directory=None) -> (SyncKeys | None, Device)
                                                  # FileNotFoundError; InsecureFile (open to others, not
                                                  # ours, a symlink); BadData (not a keys file)
default_dir() -> "~/.local/share/osyr/sync"
```

keys.json: `{"v": 1, "device", "private", "public", "token", "server", "epochs", "name_key"}` (hex for keys;
`epochs` and `name_key` absent until the device holds the space's keys).

## 3. Server API (`sync-server.py`, `client.py`)

Listens on 127.0.0.1 (default port 8093); the web server passes `https://<host>/osyr-sync/` to it. JSON in and
out except item bodies (`application/octet-stream`). Authenticated calls: `Authorization: Bearer <token>`.
Tokens, setup and invite codes are stored only as SHA-256 hashes. No item name, token or code in the logs.

| Call | Body / answer |
|---|---|
| `POST /v1/enroll` | `{code, name}` → `{space, device, token}`. The code is one-time: a setup code (from `add-space`, 16 letters, 7 days) or an invite (8 letters, 10 minutes). Wrong codes: 5 per minute per address, then 429 |
| `POST /v1/invite` | → `{code, expires}` |
| `PUT /v1/pairing/<slot>` / `GET`, header `X-Pair-Code: <invite code>` | slots `a_pub`, `b_pub`, `wrap` (≤ 4 KiB each) and `b_commit` (≤ 64 bytes; the server only stores it); only the inviter's and the enrolled joiner's tokens, both may read all, only the inviter writes `a_pub` and `wrap`, only the joiner writes `b_pub` and `b_commit` (403 otherwise); in the order of section 2; **write-once**: a second PUT to a filled slot is 409; gone 30 minutes after the invite |
| `GET /v1/devices` | → `[{device, name, created, last_seen}]` |
| `DELETE /v1/devices/<device>` | its token refused from then on |
| `GET /v1/changes?since=<seq>&limit=<n≤1000>` | → `{seq, more, items: [{name, seq, size, gone}]}` in seq order; `seq` grows by one per write in the space |
| `GET /v1/items/<name>` | → the bytes, header `X-Seq`; 404 |
| `PUT /v1/items/<name>` | header `If-Seq` (0 = must be new) → `{seq}`; 409 `{seq}` if it changed meanwhile; 413 over 64 MiB; 507 over the space's quota |
| `DELETE /v1/items/<name>` | header `If-Seq`; leaves a `gone` entry in the changes, **kept for ever** (never purged: a device away for months must still learn that the item was deleted, or it would send it back as new) |
| `PUT/GET /v1/keys/<device>` | ≤ 4 KiB, the rotation wrap for that device |

- Names: `[0-9a-f]{32}`; anything else 400. Bodies over their limit: 413 before reading them.
- 120 requests a minute per token (429). Spaces: `/var/lib/osyr-sync/` (one sqlite database for tokens,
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
- **Conflicts** (Carlos: nothing lost): note or document → the local one stays, the other is written beside it
  as `<name> (from <device name>).<ext>`, a new item, and the next turn of the assistant says so; agenda event →
  the later `at` wins (equal: the higher device id), the other goes to the agenda's `.versions`; an event's `at` is
  its own `LAST-MODIFIED`, else its `DTSTAMP`, else the time agenda.ics was written; memory notes →
  both kept; conversations are written by one device, and if they meet anyway both are kept.
- **Old epochs**: after a rotation an item still sealed with an older epoch (not yet sealed again) is accepted
  only if its `vv` is not newer than the one already known; anything newer must come at the current epoch.
- **Deletions**: an item `deleted: true` (no data), kept 30 days, then `DELETE`d (by any device that sees it
  that old). A device that was away does not bring a deleted note back: within 30 days it gets the mark; after,
  the server's `gone` entry (kept for ever) deletes its unchanged copy. A copy changed meanwhile is sent again
  (an edit beats a deletion).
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

## 5. The person's commands (`cli.py`)

`osyr sync on <server-url> <setup-code> [--name N]` (the first device: enrol, `SyncKeys.new()`, the `devices`
item with itself), `osyr sync add` (the inviter's side of pairing: the code as text and, with `qrencode`, a QR
code; waits for `b_commit`, puts `a_pub`, reads `b_pub`, `check_commit`, shows the 6 digits and asks yes/no in the
terminal, puts the wrap, adds the new device to `devices`; the new device's id is the newest one on
`GET /v1/devices` that is not in the local `devices` copy), `osyr sync join <server-url> <code> [--name N]` (the
joiner's side: `b_commit`, then `b_pub` after `a_pub`, the digits, the wrap, a first cycle once the `devices` item
names it), `osyr sync now`, `osyr sync devices`, `osyr sync forget <name>` (asks yes/no; `DELETE` the device,
`rotate()` and save the keys first, a wrap to every other device of the local `devices` copy, `devices` without
it, then every item sealed again; a forget cut halfway is finished by the next `osyr sync now`), `osyr sync off`
(asks yes/no; the server forgets the device; keys.json and state.json are deleted, the files stay).

They are the person's alone: refused with `--json` and inside a chat's session (`OSYR_CHAT_SESSION`); the ones
that change who is in, without a terminal. The chat refuses the `sync` space (`USER_ONLY`), and the shell guard
blocks `osyr sync`, `osyr.sync` run as Python and the `osyr-sync` timer and service. The timer
(`/usr/lib/systemd/user/osyr-sync.timer`, every 5 minutes, runs `osyr sync now`) is off by default:
`systemctl --user enable --now osyr-sync.timer`.
