"""osyr sync — one sync cycle (docs/SYNC-PROTOCOL.md, section 4).

    Engine(state, sources, sealer, client, device_name, devices_names_lookup, clock).cycle() -> report

Up: every source is scanned; an item whose content differs from the last synced one (or is gone: a deletion
mark) is sent with the next counter of this device in its version vector, with If-Seq. A 409: the server's is
read; if this version already contains it, sent again over it; else merged as below and sent.
Down: the server's changes since the last seen seq; each item is opened; its vector older or equal to the known
one: ignored (a replay); newer and the local one unchanged since the last sync: written locally; else a conflict.
Conflicts (rule: nothing lost): note, document, conversation -> the local one stays and the other is written
beside it as "<name> (from <device>).<ext>", a new item, and a notice is kept for the assistant's next turn;
agenda event -> the later `at` wins (equal: the higher device id), the other goes to the Agenda's .versions;
memory notes -> both kept. An edit always beats a deletion.
Deletions travel only as sealed deletion marks (deleted: true), kept for ever (they are tiny): a device that was
away does not bring a deleted note back. A bare `gone` entry is the server's word alone: it never deletes local
data; the item is sent again.
Each device keeps a `manifest` item (id = its device id): {name: its own counter} of every item it wrote; a
reader that has something older says "the server is holding back items".
Keys (section 2): at the start of each cycle the rotation wrap waiting for this device is read and opened with
the sender's public key from the LOCAL copy of the `devices` item (state.devices); the `devices` item is opened
only at the current epoch or later (open_devices); an item still sealed with an older epoch is accepted only if
its vector is not newer than the one known. After a rotation this device made, the `devices` item is sealed again
first (write_devices), then every other item (reseal); after one it received, the items it wrote itself.
The state is saved in batches; each save is consistent: a cycle cut halfway is taken up by the next one.

--- What the engine assumes of keys.py and client.py (check these names at the merge) ------------------------
  sealer.item_name(kind, id) -> str              32 hex
  sealer.seal_item(name, plaintext: bytes) -> bytes
  sealer.open_item(name, blob: bytes, min_epoch=None) -> bytes   raises BadData (of the sealer or its module)
  sealer.open_devices(blob) -> bytes; .epoch; .add_epoch(epoch, key)      (optional: a sealer without epochs)
  sealer's module: blob_epoch(blob), unwrap_rotation(blob, private, device, {device: public}, min_epoch,
                   details=True, my_kem_seed=...)  -> {"epoch", "key", "from", "forgot", "pq"}
  device (keys.Device: .device, .private, .public, .kem_seed, .kem_public), save_keys() -> None
                                                 (optional: no rotations without them)
  client.changes(since: int, limit: int) -> {"seq": int, "more": bool, "items": [{name, seq, size, gone}]}
  client.get(name) -> (bytes, seq)               404: raises client.NotFound (or returns None)
  client.put(name, data: bytes, if_seq: int) -> seq   409: raises client.Conflict with .seq
  client.delete(name, if_seq: int)               409: Conflict; 404: NotFound
  client.keys_get(device) -> bytes               404: NotFound (nothing waiting)
  A gone name still exists for If-Seq: recreating it takes the seq of its mark (Conflict.seq on if_seq 0).
  Any other error of the client with .status 413 or 507 skips that item with a warning; any other exception
  stops the cycle (the state stays as after the last item done).
  The exception classes are looked up as attributes of the sealer/client object, then of its module.
  devices_names_lookup(device_id) -> name or None; clock() -> unix seconds.
"""
import base64
import hashlib
import json
import sys
import time
import unicodedata

from .sources import Busy, Refused, MAX_CONTENT

MAX_BLOB = 64 * 1024 * 1024      # the server's limit of one item
MAX_ATTEMPTS = 4                 # 409 -> merge -> send again, at most this many times per item
PAGE = 1000
OWN_KINDS = ("manifest",)        # items of the engine itself
FOREIGN_KINDS = ("devices",)     # items of keys.py: kept track of, never written by the engine


class _Never(Exception):
    pass


class _Skip(Exception):
    pass


def _exc(obj, name, default):
    for place in (obj, sys.modules.get(type(obj).__module__)):
        c = getattr(place, name, None)
        if isinstance(c, type) and issubclass(c, BaseException):
            return c
    return default


def sha(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def compare(a, b):
    """'equal', 'older' (a before b), 'newer' (a after b) or 'concurrent', of two version vectors."""
    le = all(v <= b.get(k, 0) for k, v in a.items())
    ge = all(v <= a.get(k, 0) for k, v in b.items())
    return "equal" if le and ge else "older" if le else "newer" if ge else "concurrent"


def vmax(a, b):
    return {k: max(a.get(k, 0), b.get(k, 0)) for k in set(a) | set(b)}


def clean_name(name, limit=40):
    """A device's name as it may be shown in a notice or a question: no control, invisible or direction-
    changing characters, one line, at most `limit` characters."""
    text = "".join(" " if unicodedata.category(c) in ("Zl", "Zp") else c for c in str(name or "")
                   if unicodedata.category(c) not in ("Cc", "Cf", "Co", "Cs", "Cn"))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "\u2026"


class Item:
    """An item as opened from the server (old: sealed with an epoch older than the current one)."""
    __slots__ = ("kind", "id", "vv", "deleted", "at", "by", "meta", "data", "old")


KEM_PUBLIC = 1216                # bytes of an X-Wing public key (the `kem` of a devices entry, protocol v2)


def valid_devices(entries):
    """The entries of a `devices` item that are well formed: [{device, name, public (64 hex), kem (2432 hex,
    protocol v2; dropped when malformed), ...}]."""
    out = []
    for d in entries if isinstance(entries, list) else []:
        if isinstance(d, dict) and isinstance(d.get("device"), str) and d["device"] \
                and isinstance(d.get("name", ""), str) and isinstance(d.get("public"), str):
            try:
                if len(bytes.fromhex(d["public"])) == 32:
                    e = {k: d[k] for k in ("device", "name", "public", "added_by", "at") if k in d}
                    try:
                        if isinstance(d.get("kem"), str) and len(bytes.fromhex(d["kem"])) == KEM_PUBLIC:
                            e["kem"] = d["kem"]
                    except ValueError:
                        pass
                    out.append(e)
            except ValueError:
                pass
    return out


class Engine:
    def __init__(self, state, sources, sealer, client, device_name=None, devices_names_lookup=None, clock=None,
                 device=None, save_keys=None, approve=None):
        self.state = state
        self.sources = sources
        self.sealer = sealer
        self.client = client
        self.device = state.device
        self.device_name = device_name or state.device
        self.names = devices_names_lookup or (lambda d: None)
        self.clock = clock or time.time
        self.Conflict = _exc(client, "Conflict", _Never)
        self.NotFound = _exc(client, "NotFound", _Never)
        self.BadData = _exc(sealer, "BadData", ValueError)
        self.kmod = sys.modules.get(type(sealer).__module__)
        self.Unavailable = _exc(getattr(self.kmod, "crypto", None), "Unavailable", _Never)
        self.me = device                      # keys.Device: this device's key pair
        self.save_keys = save_keys or (lambda: None)
        # approve(question) -> True / False / None (cannot ask now: a timer): a key change needs the person's yes
        self.approve = approve
        self.report = {"sent": 0, "received": 0, "conflicts": [], "deleted": 0, "warnings": []}

    # --- The cycle ----------------------------------------------------------------------------

    def cycle(self):
        self.report = {"sent": 0, "received": 0, "conflicts": [], "deleted": 0, "warnings": []}
        try:
            self.take_rotation()
            if not self.member():
                return self.report
            self.reseal()
            if (self.state.item(self.devices_name()) or {}).get("dirty") and self.state.devices \
                    and self.sending_allowed():
                self.write_devices(lambda entries: entries or list(self.state.devices))
            self.publish_kem()
            self.up()
            for name in list(self.state.pending):  # what could not be written last time
                self.state.pending.remove(name)
                self.state.touch()
                self.down_one(name, None, False)
            self.down()
            self.send_manifest()
            self.check_manifests()
        finally:
            self.state.flush()
        return self.report

    def warn(self, text):
        if text not in self.report["warnings"]:
            self.report["warnings"].append(text)

    def who(self, device):
        mine = next((d.get("name") for d in self.state.devices if d.get("device") == device), None)
        return clean_name(mine or self.names(device) or str(device)[:8])

    def member(self):
        """This device is in the devices list with its own public key (a new device waits for it before it
        syncs: until then the server could have handed it someone else's space). Without keys (tests with a
        fake sealer), always."""
        if self.me is None:
            return True
        mine = self.me.public.hex()

        def listed():
            return any(d.get("device") == self.device and d.get("public") == mine for d in self.state.devices)
        if not listed():
            got = self.fetch(self.devices_name())
            if got is not None and got[0] is not None:
                self.take_devices(self.devices_name(), got[0], got[1])
        if listed():
            return True
        self.warn("this device is not (yet) in the list of devices with its own key: not syncing")
        return False

    def publish_kem(self):
        """Protocol v2: this device's X-Wing key in its own entry of the `devices` item, so that the keys other
        devices send it are sealed post-quantum. A device updated from v1 publishes it at its first cycle."""
        kem = getattr(self.me, "kem_public", b"") if self.me is not None else b""
        if not kem:
            if self.me is not None:
                self.warn("this device has no post-quantum key (its libcrypto has no ML-KEM): keys sent to it "
                          "are protected by X25519 only")
            return
        mine, kem = self.me.public.hex(), kem.hex()
        own = next((d for d in self.state.devices if d.get("device") == self.device and d.get("public") == mine),
                   None)
        if own is None or own.get("kem") == kem or not self.sending_allowed():
            return
        self.write_devices(lambda entries: [{**e, "kem": kem} if e["device"] == self.device and e["public"] == mine
                                            else e for e in entries])

    def sending_allowed(self):
        if self.state.behind > self.epoch:
            self.warn("the other devices use a newer key this device has not been given: nothing is sent until "
                      "it has (osyr sync now, in a terminal)")
            return False
        return True

    @property
    def epoch(self):
        return getattr(self.sealer, "epoch", 1)

    def blob_epoch(self, blob):
        f = getattr(self.kmod, "blob_epoch", None)
        if f is None:
            return self.epoch
        try:
            return f(blob)
        except Exception:  # (no header: open_item refuses it anyway)
            return self.epoch

    # --- Up -----------------------------------------------------------------------------------

    def up(self):
        for kind, src in self.sources.items():
            try:
                listing = src.list()
            except (Refused, Busy, OSError) as e:
                self.warn(f"{kind}: not synced this time ({e})")
                continue
            for iid in sorted(getattr(src, "skipped", ()) or ()):
                self.warn(f"{kind} {iid}: too big or cannot be read: not synced (and not deleted elsewhere)")
            for iid, entry in (listing or {}).items():
                if not src.valid_id(iid):
                    continue
                name = self.sealer.item_name(kind, iid)
                s = self.state.item(name)
                if s and s.get("skipped"):
                    continue
                if s is None or s.get("deleted") or s.get("dirty") or s.get("hash") != sha(entry.content):
                    self.push_safe(name, kind, iid)
            if listing is None:
                continue  # no folder: nothing is taken as deleted
            for name, s in list(self.state.of_kind(kind).items()):
                if not s.get("deleted") and s.get("id") not in listing:
                    if s["id"] in (getattr(src, "skipped", ()) or ()) or (hasattr(src, "exists") and src.exists(s["id"])):
                        continue  # there, but not read: never a deletion
                    self.push_safe(name, kind, s["id"])

    def push_safe(self, name, kind, iid):
        try:
            self.push(name, kind, iid)
        except (Refused, Busy, OSError) as e:
            self.warn(f"{kind} {iid}: not sent ({e})")

    def push(self, name, kind, iid, attempt=0, base_vv=None, if_seq=None):
        """Sends the local version (or a deletion mark, when it is not there) over what the server has."""
        if not self.sending_allowed():
            return self.mark_dirty(name, kind, iid, (self.state.item(name) or {}).get("vv") or {})
        s = self.state.item(name) or {}
        entry = self.sources[kind].read(iid)
        vv = dict(s.get("vv") or {}) if base_vv is None else dict(base_vv)
        if_seq = s.get("seq", 0) if if_seq is None else if_seq
        vv[self.device] = self.state.next_counter()
        now = self.clock()
        at = now
        if entry is not None and entry.meta.get("mtime"):
            at = min(entry.meta["mtime"], now)
        item = {"v": 1, "kind": kind, "id": iid, "vv": vv, "deleted": entry is None, "at": int(at),
                "by": self.device, "meta": {}}
        if entry is not None:
            item["data"] = base64.b64encode(entry.content).decode("ascii")
        blob = self.sealer.seal_item(name, json.dumps(item, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        if len(blob) > MAX_BLOB:
            self.warn(f"{kind} {iid}: too big to sync")
            return
        try:
            seq = self.client.put(name, blob, if_seq)
        except self.Conflict as c:
            if attempt >= MAX_ATTEMPTS:
                self.mark_dirty(name, kind, iid, vv)
                self.warn(f"{kind} {iid}: kept changing on the server; tried again next time")
                return
            got = self.fetch(name)
            if got is None:  # gone: sent as new, over its deletion mark
                return self.push(name, kind, iid, attempt + 1, vv, getattr(c, "seq", 0) or 0)
            remote, rseq = got
            if remote is None:
                self.mark_dirty(name, kind, iid, vv)
                return
            if compare(remote.vv, vv) in ("older", "equal"):  # ours already has it (a send cut by a crash)
                return self.push(name, kind, iid, attempt + 1, vv, rseq)
            return self.merge(name, remote, rseq, attempt + 1)
        except Exception as e:
            if getattr(e, "status", None) in (413, 507):
                self.warn(f"{kind} {iid}: refused by the server ({'too big' if e.status == 413 else 'space full'})")
                return
            raise
        self.state.put_item(name, kind=kind, id=iid, vv=vv, hash=sha(entry.content) if entry else None, seq=seq,
                            at=int(at), by=self.device, deleted=entry is None)
        self.report["sent"] += 1

    def mark_dirty(self, name, kind, iid, vv):
        s = dict(self.state.item(name) or {"kind": kind, "id": iid, "seq": 0})
        s.update(vv=vmax(s.get("vv") or {}, vv), dirty=True)
        self.state.put_item(name, **s)

    # --- Opening what the server has ------------------------------------------------------------

    def fetch(self, name):
        """(Item or None when it cannot be opened, seq), or None when the server has no such item."""
        try:
            got = self.client.get(name)
        except self.NotFound:
            return None
        if got is None:
            return None
        blob, seq = got
        try:
            if name == self.devices_name() and hasattr(self.sealer, "open_devices"):
                plaintext = self.sealer.open_devices(blob)  # (never at an epoch a forgotten device holds)
            else:
                plaintext = self.sealer.open_item(name, blob)
            item = self.parse(name, plaintext)
        except Exception:  # (BadData, bad JSON, a RecursionError from deep nesting...: this item only)
            if self.blob_epoch(blob) > self.epoch:  # sealed with a key not given yet: fetched again once it is
                # (the epoch in a header is not authenticated: it never stops this device from sending)
                if name not in self.state.pending:
                    self.state.pending.append(name)
                self.state.touch()
            self.warn("an item from the server could not be opened: left out")
            return None, seq
        item.old = self.blob_epoch(blob) < self.epoch
        mine = item.vv.get(self.device, 0)
        if isinstance(mine, int) and mine > self.state.counter:
            # (a counter of this id already used, e.g. state restored from a backup: never reused)
            self.state.counter = mine
            self.state.touch()
        return item, seq

    def devices_name(self):
        return self.sealer.item_name("devices", "all")

    def parse(self, name, plaintext):
        d = json.loads(plaintext.decode("utf-8"))
        if not isinstance(d, dict):
            raise ValueError("not an item")
        it = Item()
        it.kind, it.id, it.vv = d["kind"], d["id"], d["vv"]
        it.deleted, it.at, it.by, it.meta = d.get("deleted"), d.get("at"), d.get("by"), d.get("meta") or {}
        if d.get("v") != 1 or not isinstance(it.kind, str) or not isinstance(it.id, str) \
                or not isinstance(it.deleted, bool) or not isinstance(it.by, str) \
                or isinstance(it.at, bool) or not isinstance(it.at, (int, float)) or not isinstance(it.vv, dict) \
                or not all(isinstance(k, str) and type(v) is int and v >= 0 for k, v in it.vv.items()):
            raise ValueError("not an item")
        if self.sealer.item_name(it.kind, it.id) != name:
            raise ValueError("an item under another item's name")
        it.data = None
        if not it.deleted:
            it.data = base64.b64decode(d["data"], validate=True)
            if len(it.data) > MAX_CONTENT:
                raise ValueError("too big")
        return it

    # --- Down ---------------------------------------------------------------------------------

    def down(self):
        while True:
            page = self.client.changes(self.state.seq, PAGE)
            entries = page.get("items") or []
            last = {}
            for e in entries:
                last[e["name"]] = e
            for e in sorted(last.values(), key=lambda e: e["seq"]):
                self.down_one(e["name"], e["seq"], bool(e.get("gone")))
                if e["seq"] > self.state.seq:
                    self.state.seq = e["seq"]
                    self.state.touch()
            if not page.get("more") or not entries:
                if not page.get("more") and page.get("seq", 0) > self.state.seq:
                    self.state.seq = page["seq"]
                    self.state.touch()
                break

    def down_one(self, name, seq, gone):
        if gone:
            return self.gone(name, seq)
        s = self.state.item(name)
        if s and seq is not None and s.get("seq") == seq:
            return  # what this device sent, or already known
        got = self.fetch(name)
        if got is None:
            return  # (gone since: its gone entry follows)
        remote, rseq = got
        if remote is None:
            return
        try:
            # By name: only the devices item's own name reaches take_devices; a manifest only at the current epoch
            if name == self.devices_name() or remote.kind == "devices":
                if name != self.devices_name() or remote.id != "all":
                    return self.warn("an item claiming to be a list of devices under another name was refused")
                return self.take_devices(name, remote, rseq)
            if remote.kind == "manifest":
                if remote.old:
                    return  # (an old key's manifest: a forgotten device could have written it)
                return self.take_manifest(name, remote, rseq)
            self.merge(name, remote, rseq)
        except (Refused, Busy, OSError) as e:
            self.warn(f"{remote.kind} {clean_name(remote.id, 80)}: not written here ({e}); tried again next time")
            if name not in self.state.pending:
                self.state.pending.append(name)
                self.state.touch()

    def record_skipped(self, name, remote, rseq):
        self.state.put_item(name, kind=remote.kind, id=remote.id, vv=remote.vv, seq=rseq, at=remote.at,
                            by=remote.by, deleted=remote.deleted, skipped=True)

    def merge(self, name, remote, rseq, attempt=0):
        kind, iid = remote.kind, remote.id
        src = self.sources.get(kind)
        if src is None:
            if kind not in FOREIGN_KINDS + OWN_KINDS:
                self.warn(f"an item of an unknown kind ({kind[:20]}) was left out")
            return self.record_skipped(name, remote, rseq)
        if not src.valid_id(iid):
            self.warn(f"a {kind} with an unsafe name was refused")
            return self.record_skipped(name, remote, rseq)
        s = self.state.item(name)
        base = (s or {}).get("vv") or {}
        rel = compare(remote.vv, base)
        if getattr(remote, "old", False) and rel not in ("older", "equal"):
            # Sealed with a key from before the last rotation, and newer than what is known: a forgotten
            # device could have made it. Taken when it comes again at the current epoch.
            self.warn("an item sealed with an old key was left out until it is sealed with the new one")
            return
        if s and not s.get("skipped") and rel in ("older", "equal"):
            if rseq > s.get("seq", 0):
                if rel == "older":
                    self.warn("the server gave back an older version of an item: ignored")
                self.state.put_item(name, **{**s, "seq": rseq, "dirty": s.get("dirty") or rel == "older"})
            return
        local = src.read(iid)
        h_local, h_remote = sha(local.content if local else None), sha(remote.data)
        if s is None or s.get("skipped") or s.get("deleted"):
            changed = local is not None
        else:
            changed = bool(s.get("dirty")) or h_local != s.get("hash")
        merged = vmax(base, remote.vv)
        if h_local == h_remote:  # the same content (or deleted on both)
            self.state.put_item(name, kind=kind, id=iid, vv=merged, hash=h_local, seq=rseq, at=remote.at,
                                by=remote.by, deleted=remote.deleted, dirty=merged != remote.vv)
            return
        if rel == "newer" and not changed:
            self.apply(src, iid, remote)
            now = src.read(iid)
            self.state.put_item(name, kind=kind, id=iid, vv=remote.vv, hash=sha(now.content if now else None),
                                seq=rseq, at=remote.at, by=remote.by, deleted=remote.deleted)
            return
        self.resolve(src, iid, local, remote, s)
        self.push(name, kind, iid, attempt, merged, rseq)

    def apply(self, src, iid, remote):
        if remote.deleted:
            src.delete(iid)
            self.report["deleted"] += 1
        else:
            src.write(iid, remote.data, remote.meta)
            self.report["received"] += 1

    def resolve(self, src, iid, local, remote, s):
        """A conflict: what each kind keeps (nothing is lost)."""
        kind, who = src.kind, self.who(remote.by)
        if src.conflict == "later_wins" and remote.deleted:
            return  # changed here, deleted there: the change stays
        if src.conflict == "later_wins" and local is None:
            self.apply(src, iid, remote)  # deleted here, changed there: the change comes back
            return
        if src.conflict == "later_wins":
            local_at = local.meta.get("mtime") if local.meta.get("mtime") else self.clock()
            local_at = min(local_at, self.clock())
            remote_wins = (remote.at, remote.by) > (int(local_at), self.device)
            if remote_wins:
                self.apply(src, iid, remote)  # (the Agenda keeps the one it replaces in .versions)
            elif not remote.deleted:
                src.keep_aside(iid, remote.data)
            self.conflict(kind, iid, None, who, "kept the later change; the other is in the agenda's versions")
            return
        if remote.deleted:
            return  # changed here, deleted there: the change stays
        if local is None:
            self.apply(src, iid, remote)  # deleted here, changed there: the change comes back
            return
        copy = src.conflict_copy(iid, remote.data, who)
        if copy == iid:
            return  # (memory: the same note)
        self.conflict(kind, iid, copy, who, f"both kept: the other as {copy}")
        cname = self.sealer.item_name(kind, copy)
        cs = self.state.item(cname)
        entry = src.read(copy)
        if entry is not None and (cs is None or cs.get("hash") != sha(entry.content)):
            self.push(cname, kind, copy)

    def conflict(self, kind, iid, copy, who, what):
        c = {"kind": kind, "id": iid, "copy": copy, "from": who, "what": what}
        self.report["conflicts"].append(c)
        self.state.notices.append({**c, "at": int(self.clock())})
        self.state.touch()

    # --- Deletions ----------------------------------------------------------------------------

    def gone(self, name, seq):
        """A `gone` entry: the server says the item is no more. Nobody deletes items on the server (deletions
        travel as sealed deletion marks), so it is the server's word alone: local data is never deleted for it,
        and what this device knows of the item is sent again (over the mark: its seq)."""
        self.state.gone[name] = seq
        self.state.touch()
        s = self.state.item(name)
        if s is None:
            return
        if s.get("kind") == "manifest" and s.get("id") == self.device:
            return self.state.put_item(name, **{**s, "seq": seq or 0, "hash": None})  # (sent again at the end)
        if s.get("kind") == "devices":
            return self.state.put_item(name, **{**s, "seq": seq or 0, "dirty": True})  # (written again: cycle)
        if s.get("skipped"):
            return
        self.warn("the server dropped items this device has: they are sent again")
        self.state.put_item(name, **{**s, "seq": seq or 0, "dirty": True})

    # --- Manifests ----------------------------------------------------------------------------

    def manifest_entries(self):
        return {n: s["vv"][self.device] for n, s in self.state.items.items()
                if not s.get("skipped") and self.device in (s.get("vv") or {})}

    def send_manifest(self):
        name = self.sealer.item_name("manifest", self.device)
        entries = self.manifest_entries()
        data = json.dumps(entries, sort_keys=True).encode("utf-8")
        s = self.state.item(name) or {}
        if s.get("hash") == sha(data):
            return
        if_seq = s.get("seq", 0)
        for _ in range(MAX_ATTEMPTS):
            vv = dict(s.get("vv") or {})
            vv[self.device] = self.state.next_counter()
            item = {"v": 1, "kind": "manifest", "id": self.device, "vv": vv, "deleted": False,
                    "at": int(self.clock()), "by": self.device, "meta": {},
                    "data": base64.b64encode(data).decode("ascii")}
            blob = self.sealer.seal_item(name, json.dumps(item, sort_keys=True).encode("utf-8"))
            try:
                seq = self.client.put(name, blob, if_seq)
            except self.Conflict as e:  # only this device writes it: the server's is an old one
                if_seq = getattr(e, "seq", None)
                if if_seq is None:
                    got = self.fetch(name)
                    if_seq = got[1] if got else 0
                continue
            self.state.put_item(name, kind="manifest", id=self.device, vv=vv, hash=sha(data), seq=seq,
                                at=item["at"], by=self.device, skipped=True)
            return
        self.warn("this device's list of items could not be sent")

    def take_manifest(self, name, remote, rseq):
        self.record_skipped(name, remote, rseq)
        if remote.id == self.device or remote.by != remote.id:
            return
        try:
            entries = json.loads(remote.data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return
        if isinstance(entries, dict):
            self.state.manifests[remote.id] = {n: c for n, c in entries.items()
                                               if isinstance(n, str) and type(c) is int}
            self.state.touch()

    def check_manifests(self):
        def held(device, name, counter):
            s = self.state.item(name)
            return not (s and (s.get("vv") or {}).get(device, 0) >= counter) and name not in self.state.gone \
                and name not in self.state.pending  # (pending: the server gave it, this device could not write it)

        missing, tried = {}, set()
        for device, entries in list(self.state.manifests.items()):
            for name, counter in entries.items():
                if not held(device, name, counter):
                    continue
                if name not in tried:  # asked for by name: one left out of the changes, then given back, is taken
                    tried.add(name)
                    self.down_one(name, None, False)
                if held(device, name, counter):
                    missing[device] = missing.get(device, 0) + 1
        if missing:
            said = ", ".join(f"{n} from {self.who(d)}" for d, n in sorted(missing.items()))
            self.warn(f"the server is holding back items ({said})")

    # --- Keys: the devices item, rotations, sealing again -------------------------------------------

    def take_devices(self, name, remote, rseq):
        """The `devices` item (opened at the current epoch or later): kept as this device's local copy."""
        self.record_skipped(name, remote, rseq)
        if remote.deleted:
            return
        try:
            entries = valid_devices(json.loads(remote.data.decode("utf-8")))
        except (UnicodeDecodeError, ValueError):
            return self.warn("the list of devices could not be read")
        for d in entries:
            d["name"] = clean_name(d.get("name") or d["device"][:8])
        self.state.devices = entries
        self.state.touch()
        if entries and not any(d["device"] == self.device for d in entries):
            self.warn("this device is not in the space's list of devices: it may have been forgotten")

    def write_devices(self, change):
        """Writes the `devices` item as change(entries) makes it, sealed with the current epoch, over the
        server's (a 409: read it again and change that). The local copy follows."""
        name = self.devices_name()
        if self.state.behind > self.epoch:
            raise Refused("another device changed the keys and this one has not taken the new key yet "
                          "(osyr sync now, in a terminal)")
        for _ in range(MAX_ATTEMPTS):
            s = self.state.item(name) or {}
            entries, seq, vv = list(self.state.devices), s.get("seq", 0), dict(s.get("vv") or {})
            got = self.fetch(name)
            if got is not None:
                remote, seq = got
                if remote is not None and not remote.deleted:
                    entries = valid_devices(json.loads(remote.data.decode("utf-8")))
                    vv = vmax(vv, remote.vv)
            entries = valid_devices(change(entries))
            vv[self.device] = self.state.next_counter()
            item = {"v": 1, "kind": "devices", "id": "all", "vv": vv, "deleted": False, "at": int(self.clock()),
                    "by": self.device, "meta": {},
                    "data": base64.b64encode(json.dumps(entries, sort_keys=True).encode("utf-8")).decode("ascii")}
            blob = self.sealer.seal_item(name, json.dumps(item, sort_keys=True).encode("utf-8"))
            try:
                seq = self.client.put(name, blob, seq)
            except self.Conflict as c:
                if getattr(c, "seq", None) is not None:  # (gone on the server: written over its mark)
                    self.state.put_item(name, **{**(self.state.item(name) or {"kind": "devices", "id": "all",
                                                                              "skipped": True}), "seq": c.seq})
                continue
            self.state.devices = entries
            self.state.put_item(name, kind="devices", id="all", vv=vv, seq=seq, at=item["at"], by=self.device,
                                skipped=True)
            self.state.save()
            return entries
        raise RuntimeError("the list of devices kept changing on the server")

    def take_rotation(self):
        """A new key from another device: GET /v1/keys/<self>. Taken only when the sender is in the LOCAL copy of
        the devices list and was never named as forgotten, the change names the device(s) it forgets, and the
        person says yes (approve): a forgotten device, with the server's help, could otherwise hand over a key
        of its own. Two different keys for one epoch raise the alarm."""
        unwrap = getattr(self.kmod, "unwrap_rotation", None)
        if self.me is None or unwrap is None or not hasattr(self.client, "keys_get"):
            return
        try:
            blob = self.client.keys_get(self.device)
        except self.NotFound:
            blob = b""
        if self.state.behind:  # recomputed now, from authenticated evidence only (an opened wrap)
            self.state.behind = 0
            self.state.touch()
        if len(blob) < 6:
            return
        n = int.from_bytes(blob[:2], "big")
        said = int.from_bytes(blob[2 + n:6 + n], "big") if len(blob) >= 6 + n else 0
        sender = blob[2:2 + n].decode("utf-8", "replace")
        if said < self.epoch:
            return  # (an old one, taken before)
        if sender in self.state.forgotten:
            return self.warn(f"a key change from a forgotten device ({self.who(sender)}) was refused")
        devices = {}
        for d in self.state.devices:
            try:
                if d["device"] not in self.state.forgotten:
                    devices[d["device"]] = bytes.fromhex(d["public"])
            except (KeyError, ValueError):
                pass
        my_kem = getattr(self.me, "kem_public", b"") or b""
        published = bool(my_kem) and any(d.get("device") == self.device and d.get("kem") == my_kem.hex()
                                         for d in self.state.devices)
        try:
            got = unwrap(blob, self.me.private, self.device, devices, min_epoch=said, details=True,
                         my_kem_seed=getattr(self.me, "kem_seed", b"") or None, **({"require_pq": True} if published else {}))
        except self.Unavailable:
            return self.warn("a new key was offered but this computer's OpenSSL has no ML-KEM to open it: update "
                             "this computer")
        except (self.BadData, ValueError, TypeError) as e:
            if said > self.epoch:
                self.warn(f"a new key was offered but not taken ({e})")
            return
        known = self.sealer.epochs.get(got["epoch"]) if hasattr(self.sealer, "epochs") else None
        if known is not None:
            if known != got["key"]:
                self.warn(f"ALARM: two different keys claim key number {got['epoch']}: someone may be attacking "
                          "the sync. Nothing was changed; check which devices are in (osyr sync devices).")
            return
        forgot = [f for f in got["forgot"] if f]
        if not forgot or self.device in forgot or got["from"] in forgot:
            return self.warn("a key change that forgets no other device (or forgets this one, or its own "
                             "sender) was refused")
        if got["epoch"] > self.epoch:
            # Authenticated: a device in this device's list sends a newer key. Until it is taken, nothing is sent
            # (it would be sealed with the key the forgotten device still has)
            self.state.behind = got["epoch"]
            self.state.touch()
        if got.get("pq") is False:
            self.warn(f"the new key from '{self.who(got['from'])}' came without post-quantum protection (that "
                      "device runs an older OSYR: update it)")
        mark = hashlib.sha256(blob).hexdigest()
        question = (f"'{self.who(got['from'])}' forgot {', '.join(repr(self.who(f)) for f in forgot)} and sends "
                    "a new key. Accept it?")
        answer = self.approve(question) if self.approve else None
        if answer is None:
            said_no = " (you said no to it before)" if mark in self.state.declined else ""
            return self.warn(question + said_no + " Run osyr sync now in a terminal to answer; until then this "
                                                  "device sends nothing.")
        if not answer:
            if mark not in self.state.declined:  # (only for the timer's notice: the terminal asks again)
                self.state.declined = (self.state.declined + [mark])[-20:]
            self.state.save()
            return self.warn("the key change was refused: this device sends nothing while the others use the new "
                             "key (osyr sync now asks again)")
        try:
            self.sealer.add_epoch(got["epoch"], got["key"])
        except (self.BadData, ValueError) as e:
            return self.warn(f"ALARM: the new key could not be taken ({e})")
        self.save_keys()
        self.state.behind = 0
        self.state.forgotten = sorted(set(self.state.forgotten) | set(forgot))
        # What this device sent with the old key, and that nobody sealed again yet, is sealed with the new one
        self.state.reseal = {"epoch": got["epoch"], "left": sorted(n for n, s in self.state.items.items()
                                                                   if s.get("by") == self.device)}
        self.state.save()
        self.report["rotated"] = {"epoch": got["epoch"], "from": self.who(got["from"]),
                                  "forgot": [self.who(f) for f in forgot]}

    def start_reseal(self):
        """After this device made a rotation (and wrote the devices item with the new key): every item."""
        self.state.reseal = {"epoch": self.epoch, "left": sorted(n for n in self.state.items
                                                                 if n != self.devices_name())}
        self.state.save()

    def reseal(self):
        """Seals again with the current epoch the items left in state.reseal (unchanged plaintext: the other
        devices see the same vector and keep what they have)."""
        r = self.state.reseal
        if not r or "rotation" in r:  # (a rotation not finished yet: osyr sync now finishes it first)
            return
        for name in list(r.get("left") or []):
            try:
                blob, seq = self.client.get(name)
            except self.NotFound:
                blob = None
            if blob is not None and self.blob_epoch(blob) < self.epoch:
                try:
                    plaintext = self.sealer.open_item(name, blob)
                    # Only what this device already knows and trusts is sealed again: the same kind/id (parse),
                    # the same vector and the same writer as in its state. Anything else (a forged item a
                    # forgotten device put there with the old key) is left for its writer to send again.
                    it, s = self.parse(name, plaintext), self.state.item(name)
                    if s is None or s.get("vv") != it.vv or s.get("by") != it.by:
                        self.warn("an item sealed with the old key was not sealed again: it is not the version "
                                  "this device knows")
                        raise _Skip()
                    new = self.client.put(name, self.sealer.seal_item(name, plaintext), seq)
                    s = self.state.item(name)
                    if s and s.get("seq") == seq:
                        self.state.put_item(name, **{**s, "seq": new})
                except self.Conflict:
                    pass  # written again meanwhile: by a device that has the new key, or it seals its own
                except _Skip:
                    pass
                except (self.BadData, ValueError, KeyError, TypeError, RecursionError):
                    self.warn("an item could not be sealed again with the new key")
            r["left"].remove(name)
            self.state.touch()
        self.state.reseal = None
        self.state.save()
