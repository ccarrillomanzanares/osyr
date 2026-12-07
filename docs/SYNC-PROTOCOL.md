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
| `L/cli.py` (later) | `osyr sync on/add/join/now/devices/forget/off`; the person's, never the model's |

## 1. Crypto (`crypto.py`)

- libcrypto found as: `ctypes.util.find_library("crypto")`, then `libcrypto.so.3`, then `libcrypto_python.so`
  (the name in CPython's Android package). None found: `crypto.Unavailable`.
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
  checks it holds its own entry.
- **Pairing** (adding device B; A is already in):
  1. A: `POST /v1/invite` → code (8 letters, 10 minutes); A puts its public key in the pairing slot `a_pub`.
     A shows the server URL and the code (text and QR).
  2. B: `POST /v1/enroll` with the code → token; B makes its key pair, puts it in slot `b_pub`, reads `a_pub`.
  3. Both show the **check digits**: 6 digits from `sha256(b"osyr-sync check" || a_pub || b_pub)` (first 4 bytes,
     big endian, mod 10^6, zero-padded). The person sees they are the same on both screens and says yes on A. A
     server that swapped a key gives different digits.
  4. A puts in slot `wrap`: `seal(hkdf(x25519(a_priv, b_pub), b"osyr-sync wrap v1"), json{K by epoch, name key},
     aad = b"osyr-sync wrap" || a_pub || b_pub)`; A adds B to the `devices` item. B opens it.
- **Forgetting a device** D (from device A): `DELETE /v1/devices/D` (the server refuses D at once); A makes a new
  `K'` with epoch+1, and for each other device X in `devices`: `PUT /v1/keys/X` =
  `seal(hkdf(x25519(a_priv, X.public), b"osyr-sync rotate v1"), json{epoch, K', from: A}, aad = b"osyr-sync rotate" || X.device || epoch)`;
  removes D from `devices`; then seals every item again with `K'`. Each device, at its next cycle, reads
  `GET /v1/keys/<self>`, opens it with its private key and the sender's public key from `devices`.

## 3. Server API (`sync-server.py`, `client.py`)

Listens on 127.0.0.1 (default port 8093); the web server passes `https://<host>/osyr-sync/` to it. JSON in and
out except item bodies (`application/octet-stream`). Authenticated calls: `Authorization: Bearer <token>`.
Tokens, setup and invite codes are stored only as SHA-256 hashes. No item name, token or code in the logs.

| Call | Body / answer |
|---|---|
| `POST /v1/enroll` | `{code, name}` → `{space, device, token}`. The code is one-time: a setup code (from `add-space`, 16 letters, 7 days) or an invite (8 letters, 10 minutes). Wrong codes: 5 per minute per address, then 429 |
| `POST /v1/invite` | → `{code, expires}` |
| `PUT /v1/pairing/<slot>` / `GET`, header `X-Pair-Code: <invite code>` | slots `a_pub`, `b_pub`, `wrap` (≤ 4 KiB each) and `b_commit` (≤ 64 bytes; the server only stores it); only the inviter's and the enrolled joiner's tokens, both may read all, only the inviter writes `a_pub` and `wrap`, only the joiner writes `b_pub` and `b_commit` (403 otherwise); **write-once**: a second PUT to a filled slot is 409; gone 30 minutes after the invite |
| `GET /v1/devices` | → `[{device, name, created, last_seen}]` |
| `DELETE /v1/devices/<device>` | its token refused from then on |
| `GET /v1/changes?since=<seq>&limit=<n≤1000>` | → `{seq, more, items: [{name, seq, size, gone}]}` in seq order; `seq` grows by one per write in the space |
| `GET /v1/items/<name>` | → the bytes, header `X-Seq`; 404 |
| `PUT /v1/items/<name>` | header `If-Seq` (0 = must be new) → `{seq}`; 409 `{seq}` if it changed meanwhile; 413 over 64 MiB; 507 over the space's quota |
| `DELETE /v1/items/<name>` | header `If-Seq`; leaves a `gone` entry in the changes |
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
  the later `at` wins (equal: the higher device id), the other goes to the agenda's `.versions`; memory notes →
  both kept; conversations are written by one device, and if they meet anyway both are kept.
- **Deletions**: an item `deleted: true` (no data), kept 30 days, then `DELETE`d. A device that was away does not
  bring a deleted note back.
- **Missing items**: each device keeps a `manifest` item (id = its device) listing `name → its own counter` of
  every item it last wrote; a reader finding one missing or older says "the server is holding back items" (does
  not stop).
- Writing locally: atomic (write beside, `os.replace`), and through the application's own lock when it has one
  (Agenda); never following symlinks; nothing outside the source's folder.
- **Sources**: notes `~/Notes/*.md` (`$NOTES_DIR`), id = the file name; documents `~/Documents/` (`*.odt`,
  `*.ods`, `*.odp`, `*.pdf`, `*.md`, `*.txt`; ≤ 64 MiB), id = the path inside; agenda events from
  `~/Calendar/agenda.ics` (`$AGENDA_DIR`), id = UID (+ RECURRENCE-ID), the event as its VEVENT text, the
  calendar's other parts kept as they are; conversations `~/.local/share/osyr/chats/*.json`, id = the file name;
  memory notes from `memory.json`, id = a hash of the note's text. Never: hidden files and folders (`.versions`,
  `.trash`), symlinks, anything under `~/.local/share/osyr/sync/`.
- The assistant sees synced data like data typed on the device (SECURITY.md layer 1: what comes from an
  application is data, not instructions). No new tool for the model.
