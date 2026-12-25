---
id: sync-and-sharing
title: Sync between devices and sharing files
short: Sync & sharing
summary: The encrypted sync of one person's devices through the sync server, and sending files to a phone on the home network.
order: 150
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/
  - scripts/sync-server.py
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.service
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.timer
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/share.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lan.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-share-port
  - board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-share
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/filekey.py
commands: [sync, share]
commit: acf38471
---

## Why this piece exists {#why}

Two separate needs live here, with one thing in common: data leaves the computer, so the code is careful about who may read it.

- **Sync.** A person may have a computer and a phone (or two computers). They want the same notes, documents, calendar events, chats
  and assistant memories on all of them, without handing them to a company. OSYR keeps the data **sealed on the device**
  and uses a small server only as a mailbox for sealed items.
- **Sharing.** The person wants to put a photo on the phone, or get one from it, without a cable, a cloud account or an app on the phone.
  `osyr share` serves the files for a few minutes to the home wifi and shows a QR code.

Both are the person's own commands. The assistant may not run `osyr sync`, and `osyr share` asks the person every time.

## Sync: the idea {#sync}

The rule is that **the server cannot read anything**. Every item (a note, a calendar event, a chat) is sealed with AES-256-GCM
on the device before it leaves it, with a key the server never gets. What the server holds is a list of opaque blobs with
random-looking names and a counter. The full protocol is in `docs/SYNC-PROTOCOL.md`; this section follows the code.

The package {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/}} has these parts:

| File | Role |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/cli.py}} | the commands `osyr sync on`, `add`, `join`, `now`, `devices`, `forget`, `off` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/keys.py}} | the keys, item names, sealing, pairing and key rotation |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/crypto.py}} | AES-256-GCM, X25519 and HKDF, called from OpenSSL's `libcrypto` through `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/xwing.py}} | the post-quantum key exchange (X-Wing), shared with private calls ([[calls]]) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py}} | one sync cycle: what to send, what to take, what to do on a conflict |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/sources.py}} | the kinds of data that are synced, and how each is read and written |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/state.py}} | what this device remembers between cycles |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/client.py}} | the HTTP client of the server (standard library only; https, except for `127.0.0.1` in tests; no redirects) |

### What is synced {#sources}

`sources.py` has one source for each kind:

| Kind | Where it lives | Item id |
| --- | --- | --- |
| note | `~/Notes/*.md` | the file name |
| doc | `~/Documents`: `.odt .ods .odp .pdf .md .txt` | the path inside |
| event | `~/Calendar/agenda.ics`, one item per event | the event's UID |
| chat | `~/.local/share/osyr/chats/*.json` | the file name |
| memory | `~/.local/share/osyr/memory.json`, one item per note | a hash of its text |

What comes from another device is checked like any input from outside: a link is never followed (`O_NOFOLLOW`), paths stay inside
the source's folder, hidden folders (`.versions`, `.trash`) are skipped, and a file over `MAX_CONTENT` (47 MiB) is not synced. Writes are atomic.
A note overwritten from another device keeps its earlier version in `.versions`, and one deleted from another device goes to `.trash`.

### Keys and sealing {#keys}

The first device makes a random key `K` (epoch 1) and a name key (`SyncKeys.new`). An item's name on the server is
`HMAC(name_key, kind + NUL + id)` cut to 32 hex characters (`item_name`), so the server sees neither kind nor name. An item is
`OSY1 || epoch || AES-256-GCM(...)`, bound to its name (`seal_item`), so the server cannot swap one item for another.
Keys and the device identity are stored in `~/.local/share/osyr/sync/keys.json` (mode 0600 in a 0700 folder, refused if it is open to others).

### Adding a device: the pairing {#pairing}

A new device needs `K`, and it must get it in a way the server cannot tamper with. The steps, as `add` and `join` in `sync/cli.py` do them:

1. On the first device the person runs `osyr sync add`. The server gives a short **invite code** (8 letters, valid 10 minutes). It is shown
   on the screen, with a QR code when `qrencode` exists.
2. On the new device the person runs `osyr sync join <server>` and types the code (the code is asked, not given on the command line: other
   users can read command lines).
3. The new device first posts a **commitment** to its keys and id (`commit`, slot `b_commit`). Only then does the inviter post a
   key pair made for this pairing alone, and the new device posts its keys. Committing first stops the server from choosing keys to match.
4. Both screens show **6 digits** computed over both keys and both ids (`check_digits`). The person says yes on the first device only if
   the second shows the same digits.
5. The first device seals `K` for the new one (`wrap_for_pairing`) with a key made from both an **X-Wing** exchange to the new device's [[glossary#x-wing|X-Wing]] key and an
   X25519 exchange between the pairing key and the new device's X25519 key, so a
   server that stores the wrap today cannot open it even with a quantum computer later. It then confirms the device and adds it to the sealed
   `devices` list.

Stopped in any other way (a no, a timeout), the device that enrolled with the code is forgotten by the server. The very first device is made with a **setup code** that the
server's administrator makes (`sync-server.py add-space`).

### One sync cycle {#cycle}

`osyr sync now` is what {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.service}} runs, started by
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.timer}}. The timer is **off by default**: the commands tell the person to run
`systemctl --user enable --now osyr-sync.timer`. When on, it runs two minutes after boot and then 5 minutes after each run ends (`OnUnitInactiveSec=5min`), at low priority (`Nice=10`, idle I/O).
The service does nothing unless `~/.local/share/osyr/sync/keys.json` exists.

The engine ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py#Engine}}, method `cycle`) does two phases:

- **Up.** Every source is scanned. An item whose content differs from the last synced one is sealed and sent with the next counter of this device in its
  **version vector** (a small table "device -> how many changes it made", which tells which of two versions is newer). The upload says which version it expects (`If-Seq`); a 409
  means someone else wrote first, and the two are merged.
- **Down.** The server's changes since the last seen sequence number are fetched and opened. A version older than the known one is ignored (a replay);
  a newer one is written locally if the local one has not changed since the last sync; otherwise it is a **conflict**.

The rule for conflicts is that **nothing is lost**. A note, document or chat keeps the local version and writes the other beside it as
`<name> (from <device>).<ext>`, and the assistant is told on its next turn. For calendar events the later time wins and the other goes to the Agenda's `.versions`;
memory notes keep both. An edit always beats a deletion, and deletions travel as small sealed deletion marks.

### Forgetting a device {#forget}

`osyr sync forget <name>` is for a lost or given-away device. The server refuses it from then on, and the device where it is run **rotates the key**: a new `K` at
epoch+1 is wrapped for each remaining device (`wrap_rotation`), and the items are sealed again with it (`start_reseal`), so the forgotten device cannot read what is
written afterwards. The other devices take the new key at their next sync. Data it already had is, of course, still on it.

### Who may run it {#only-person}

The commands are the person's. `run` in `sync/cli.py` refuses with `USER_ONLY` when called with `--json` or from inside a chat session (`OSYR_CHAT_SESSION`),
and the ones that change who is in refuse without a terminal. It also refuses to run as root (`NOT_AS_ROOT`).

## The sync server {#server}

{{file:scripts/sync-server.py}} is a standard-library Python server (HTTP and SQLite) that "keeps the encrypted items of one person's OSYR devices; it cannot read them". It listens
behind Apache, under `/osyr-sync/v1/`. Its resources, in `route`: `enroll`, `invite`, `changes`, `devices`, `pairing/<slot>`, `items/<name>`, `keys/<device>`.

- A **space** is one person's store, with a size limit (`DEFAULT_QUOTA`, 2 GiB). The administrator makes one on the server with `add-space`, which prints the setup code once; `list-spaces` and `remove-space` are the other
  two admin commands, run on the server, never over HTTP.
- Tokens, setup codes and invite codes are stored only as SHA-256 hashes. Setup codes last 7 days (`SETUP_TTL`), invite codes 10 minutes (`INVITE_TTL`).
- Wrong codes are rate limited per address (`WRONG_PER_ADDRESS`) and in all (`WRONG_ALL`). An item is at most 64 MiB (`MAX_ITEM`).
- The pairing code travels in a header (`X-Pair-Code`), not in the URL, because URLs end up in web server logs. Names, tokens and addresses are not logged.
- A JSON body is decoded as strict UTF-8; one that is not, or that nests deeper than Python can parse, is a `400`.

## `filekey.py`: secrets at rest on the phone {#filekey}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/filekey.py}} is a small helper for the phone app. On the computer, the secret files of calls and sync are plain files with mode 0600 in 0700 folders, protected by the
disk's encryption. The Android app adds a layer: it hands each Python program a key (itself guarded by Android's keystore) on standard input, and `set_key` makes the
writers of secret files seal them as `MAGIC || nonce || AES-256-GCM(...)`, with the file name in the authenticated data so that one sealed file cannot be put in another's place. Without a key
(the computer), `seal` and `open` do nothing and every file is byte for byte as before. Where a file exists but cannot be opened, readers raise `Locked` and never treat it as "no file yet", so a new call identity or new sync keys are
never made over a good file by mistake.

## Sharing files with a phone {#share}

`osyr share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/share.py}}) has three forms:

| Command | What it does |
| --- | --- |
| `osyr share <files...> [--minutes N]` | serve the files; the phone scans a QR code and downloads them (several files: one zip) |
| `osyr share receive [--minutes N]` | the phone opens a page, picks files and sends them; they land in `~/Downloads/phone` |
| `osyr share stop` | end what is being shared |

The default is 10 minutes (`DEFAULT_MINUTES`), at most 60. Why plain HTTP and not HTTPS: a phone shows a frightening warning for a self-signed certificate (teaching people to click through it), and no public
certificate exists for an address of the home network. The header of `share.py` lists what makes it safe anyway.

### The steps {#share-steps}

1. **Where am I?** `lan.current()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lan.py}}) finds the home network: a physical interface (wifi or cable, never a VPN, a container bridge or the loopback) with a private IPv4 address
   (10/8, 172.16/12, 192.168/16) on a subnet no bigger than a /16. A public address is refused.
2. **Ask the person.** `start` makes a question naming the network (the wifi's name or "the cable") and every file, with a confirm token. In the chat this is the command's own question
   (`CONFIRM_REQUIRED`), never answered with "always". Files that are secrets (`zones.hidden`: passwords, keys) are refused.
3. **Open the files once**, after the yes (`Share`), and make a **128-bit random token** (`secrets.token_urlsafe(16)`) that goes in the address: `http://<address>:<port>/<token>/`. The address never maps to a path.
4. **Listen** on the home network's address only, on a random port (`Server`).
5. **Open the firewall for that port** with `osyr-share-port` (below).
6. **Show the QR code** in a window (`window_qr`) or in the terminal; the address is passed through a file or a pipe, never a command line.
7. **Serve** until the download, the time limit, Ctrl+C or `osyr share stop`; then close the port, the window and the files. Only addresses in the home subnet are answered (`allowed`); a wrong token counts, and after `BAD_MAX` (50) wrong requests it stops
   (`PROBED`).

Receiving writes only into `~/Downloads/phone` under a cleaned name that never replaces a file, with limits: 4 GiB per file, 8 GiB in all, 500 files, and always `RECEIVE_KEEP_FREE` (1 GiB) left on the disk.
The tool log keeps counts, sizes and durations, never names, addresses or the token.

### Opening one firewall port {#share-port}

The firewall normally refuses everything coming in ([[security-hardening]]). A share needs one port open to the home subnet. That needs root, and the person must not need a password for each share, so:

- {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-share}} lets the members of `osyr-people` run `/usr/lib/osyr/osyr-share-port open *` and `close *` without a password, and nothing else. Its name sorts after `wheel` on purpose: sudo uses the last matching rule.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-share-port}} runs as root and checks everything itself: the port is 1024-65535, the minutes 1-60; it works out the subnet itself (never taken from the caller);
  it opens a port only if an `osyr share` process of the person who ran sudo (`SUDO_UID`) is **listening on it right then** on the home address (it reads `/proc/net/tcp` and then which process holds that socket);
  and never more than `MAX_OPEN` (2) ports at once. So no other program can use it to open the firewall.
- The port goes into the [[glossary#nftables|nftables]] set `share4` of the table `inet osyr` **with a timeout** (the minutes plus one). If `osyr share` is killed, the kernel closes the port when the time is up. Reloading the firewall empties the set.
  Closing needs no checks, since it only takes access away.

## What this does not do {#limits}

- Sync hides **content**, not **that you sync**: the server sees how many items there are, their sizes, when they change and from which address. Names of items are hidden.
- A device that was synced and then forgotten keeps what it already had.
- A share uses plain HTTP on the home network: someone on the same wifi who can watch traffic could see the file during the download. The token, the single download and the short time limit what they could do.
- OSYR does not know which wifi is yours: it asks every time.
