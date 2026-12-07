"""osyr sync — this device's sync state on disk (docs/SYNC-PROTOCOL.md, section 4).

One JSON file, ~/.local/share/osyr/sync/state.json ($XDG_DATA_HOME respected, as memory.py does), 0600 in a
0700 folder, written atomically (beside it, then os.replace). The engine saves it after every item, so a cycle
cut halfway leaves it as it was after the last item done.

What it holds:
  device    this device's id (the one keys.json has; given when the state is first made)
  counter   the last counter this device used in a version vector (saved before it is used: never reused)
  seq       the last server seq the down phase has gone through
  items     per server item name: kind, id, vv, hash (of the local content when last synced; None for a deletion
            mark), seq (the server's, of the version known), at, by (of that version), deleted, and the flags
            dirty (send again), skipped (not ours to write: an unknown kind, a refused id, a manifest)
  gone      names the server reported as gone (deletion marks past 30 days), with their seq
  pending   names to fetch again at the next cycle (an application had the file busy, a write was refused)
  manifests per other device: {name: counter} of its last manifest item
  notices   conflicts not yet told to the person (the assistant's next turn reads and clears them)
"""
import json
import os
import secrets

VERSION = 1


def default_path():
    data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(data, "osyr", "sync", "state.json")


class State:
    def __init__(self, path=None, device=None):
        self.path = path or default_path()
        self.device = device
        self.counter = 0
        self.seq = 0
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
        st.counter = int(data.get("counter") or 0)
        st.seq = int(data.get("seq") or 0)
        st.items = {k: v for k, v in (data.get("items") or {}).items() if isinstance(v, dict)}
        st.gone = dict(data.get("gone") or {})
        st.pending = [n for n in data.get("pending") or [] if isinstance(n, str)]
        st.manifests = {k: v for k, v in (data.get("manifests") or {}).items() if isinstance(v, dict)}
        st.notices = [n for n in data.get("notices") or [] if isinstance(n, dict)]
        return st

    def save(self):
        folder = os.path.dirname(self.path)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        data = json.dumps({"v": VERSION, "device": self.device, "counter": self.counter, "seq": self.seq,
                           "items": self.items, "gone": self.gone, "pending": self.pending,
                           "manifests": self.manifests, "notices": self.notices},
                          ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        tmp = f"{self.path}.{secrets.token_hex(6)}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise

    # --- Counter and items ----------------------------------------------------------------------

    def next_counter(self):
        """The next counter of this device, saved before it is handed out: a version sent and then lost in a
        crash can never share its vector with a different content."""
        self.counter += 1
        self.save()
        return self.counter

    def item(self, name):
        return self.items.get(name)

    def put_item(self, name, **fields):
        """Records what is known of one item and saves."""
        self.items[name] = {k: v for k, v in fields.items() if v is not None and v is not False}
        self.save()

    def drop_item(self, name):
        if self.items.pop(name, None) is not None:
            self.save()

    def of_kind(self, kind):
        return {n: i for n, i in self.items.items() if i.get("kind") == kind and not i.get("skipped")}
