"""osyr sync — this device's sync state on disk (docs/SYNC-PROTOCOL.md, section 4).

One JSON file, ~/.local/share/osyr/sync/state.json ($XDG_DATA_HOME respected, as memory.py does), 0600 in a
0700 folder, written atomically (beside it, then os.replace). Saves are batched (every SAVE_EVERY items or
SAVE_SECONDS, and at the end of a cycle): each save is a whole, consistent state, so a cycle cut halfway is
taken up from the last save; what was done after it is done again (an item sent again, or found already the
same), never lost. Counters are reserved in blocks saved before any of them is used: never reused.

What it holds:
  device    this device's id (the one keys.json has; given when the state is first made)
  counter   the last counter this device used in a version vector; reserved: the end of the saved block
  seq       the last server seq the down phase has gone through
  items     per server item name: kind, id, vv, hash (of the local content when last synced; None for a deletion
            mark), seq (the server's, of the version known), at, by (of that version), deleted, and the flags
            dirty (send again), skipped (not ours to write: an unknown kind, a refused id, a manifest)
  gone      names the server reported as gone (deletion marks past 30 days), with their seq
  pending   names to fetch again at the next cycle (an application had the file busy, a write was refused)
  manifests per other device: {name: counter} of its last manifest item
  notices   conflicts not yet told to the person (the assistant's next turn reads and clears them)
  devices   this device's LOCAL copy of the last `devices` item it accepted (rotation wraps are checked
            against it, never against one just fetched)
  reseal    {"epoch", "left": [names]}: items still to seal again with a new key (after a rotation)
  forgotten device ids forgotten (by this device, or named in a key change it accepted): never a sender
  declined  hashes of key changes the person said no to
  behind    the epoch of a newer key another listed device sent (an opened wrap) and this one has not
            taken; recomputed every cycle; while it is above this device's own, nothing is sent
"""
import json
import os
import secrets
import time

VERSION = 1
SAVE_EVERY = 50        # item changes between two saves
SAVE_SECONDS = 2.0     # or seconds
COUNTER_BLOCK = 64     # counters reserved by one save


def default_path():
    data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(data, "osyr", "sync", "state.json")


class State:
    def __init__(self, path=None, device=None):
        self.path = path or default_path()
        self.device = device
        self.counter = 0
        self.reserved = 0
        self.seq = 0
        self.devices = []
        self.reseal = None
        self.forgotten = []
        self.declined = []
        self.behind = 0
        self._changes = 0
        self._saved_at = time.monotonic()
        self.items = {}
        self.gone = {}
        self.pending = []
        self.manifests = {}
        self.notices = []

    # --- Disk ---------------------------------------------------------------------------------

    @classmethod
    def load(cls, path=None, device=None):
        """The state on disk; a new one (with this device id) when there is none. A file that cannot be read
        is not silently replaced: it raises, and the person is told (a new state would send everything again
        as conflicts)."""
        st = cls(path, device)
        try:
            fd = os.open(st.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except FileNotFoundError:
            if not st.device:
                st.device = secrets.token_hex(8)
            return st
        with os.fdopen(fd, "rb") as fh:
            data = json.loads(fh.read().decode("utf-8"))
        if not isinstance(data, dict) or data.get("v") != VERSION:
            raise ValueError("sync state: unknown format")
        if device and data.get("device") and data["device"] != device:
            raise ValueError("sync state: made for another device id")
        st.device = data.get("device") or device or secrets.token_hex(8)
        st.counter = st.reserved = max(int(data.get("counter") or 0), int(data.get("reserved") or 0))
        st.seq = int(data.get("seq") or 0)
        st.items = {k: v for k, v in (data.get("items") or {}).items() if isinstance(v, dict)}
        st.gone = dict(data.get("gone") or {})
        st.pending = [n for n in data.get("pending") or [] if isinstance(n, str)]
        st.manifests = {k: v for k, v in (data.get("manifests") or {}).items() if isinstance(v, dict)}
        st.notices = [n for n in data.get("notices") or [] if isinstance(n, dict)]
        st.devices = [d for d in data.get("devices") or [] if isinstance(d, dict)]
        st.reseal = data.get("reseal") if isinstance(data.get("reseal"), dict) else None
        st.forgotten = [d for d in data.get("forgotten") or [] if isinstance(d, str)]
        st.declined = [d for d in data.get("declined") or [] if isinstance(d, str)]
        st.behind = int(data.get("behind") or 0)
        return st

    def save(self):
        folder = os.path.dirname(self.path)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        data = json.dumps({"v": VERSION, "device": self.device, "counter": self.counter, "reserved": self.reserved,
                           "seq": self.seq, "items": self.items, "gone": self.gone, "pending": self.pending,
                           "manifests": self.manifests, "notices": self.notices, "devices": self.devices,
                           "reseal": self.reseal, "forgotten": self.forgotten, "declined": self.declined,
                           "behind": self.behind},
                          ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        tmp = f"{self.path}.{secrets.token_hex(6)}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
            self._changes, self._saved_at = 0, time.monotonic()
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise

    # --- Counter and items ----------------------------------------------------------------------

    def touch(self):
        """One change more; saved when enough have gathered (or enough time has passed)."""
        self._changes += 1
        if self._changes >= SAVE_EVERY or time.monotonic() - self._saved_at >= SAVE_SECONDS:
            self.save()

    def flush(self):
        if self._changes:
            self.save()

    def next_counter(self):
        """The next counter of this device. Its block is saved before any counter of it is handed out: a
        version sent and then lost in a crash can never share its vector with a different content."""
        if self.counter >= self.reserved:
            self.reserved = self.counter + COUNTER_BLOCK
            self.save()
        self.counter += 1
        self._changes += 1
        return self.counter

    def item(self, name):
        return self.items.get(name)

    def put_item(self, name, **fields):
        """Records what is known of one item and saves."""
        self.items[name] = {k: v for k, v in fields.items() if v is not None and v is not False}
        self.touch()

    def drop_item(self, name):
        if self.items.pop(name, None) is not None:
            self.touch()

    def of_kind(self, kind):
        return {n: i for n, i in self.items.items() if i.get("kind") == kind and not i.get("skipped")}
