"""Verified contacts of private calls (docs/CALLS-PLAN.md 5.6), like a messenger's safety numbers.

After both people saw the same 4 emoji in an OSYR-to-OSYR call (where the other side proved it holds the key of its
call card), the person may say so: this device then remembers that contact's card key as verified. The next calls with
the same key need no comparing; if the key is different, the mark becomes "changed" and stays so (a warning in every
call) until the person compares the emoji again and confirms.

Kept in ~/.config/osyr/call/secrets/verified.json (0600, the 0700 secrets folder: a secret zone the assistant's tools
never read, and not synced): {folded contact name: {"fp": SHA-256 of the card key, hex, "state": "verified" |
"changed"}}. Only fingerprints, never a key; the assistant sees only the words verified, changed or not verified.
"""
import hashlib
import json
import os

from .. import filekey
from . import contacts as ct
from . import store


def path():
    return os.path.join(store.secrets_dir(), "verified.json")


def fingerprint(pk):
    return hashlib.sha256(b"osyr-call identity v1" + bytes(pk)).hexdigest()


def load():
    try:
        d = json.loads(store.read_secret(path()))
        return d if isinstance(d, dict) else {}
    except filekey.Locked:
        raise   # (there, but it does not open: never "no verified contacts", which the next mark would save)
    except (OSError, ValueError):
        return {}


def _save(d):
    store.private_dir(store.conf_dir())
    store.private_dir(store.secrets_dir())
    store.write_private(path(), json.dumps(d))


def _key(name):
    return ct.fold(name or "")[:60]


def state(name, pk):
    """'verified' | 'changed' | 'new' for this contact and the card key it holds now (a different key turns a
    verified mark into 'changed', kept)."""
    if not name:
        return "new"
    d = load()
    e = d.get(_key(name))
    if not isinstance(e, dict):
        return "new"
    if e.get("state") == "verified" and e.get("fp") == fingerprint(pk):
        return "verified"
    if e.get("state") != "changed":
        d[_key(name)] = {"fp": e.get("fp"), "state": "changed"}
        _save(d)
    return "changed"


def mark(name, pk):
    d = load()
    d[_key(name)] = {"fp": fingerprint(pk), "state": "verified"}
    _save(d)


def forget(name):
    """True when there was a mark."""
    d = load()
    if d.pop(_key(name), None) is None:
        return False
    _save(d)
    return True


def card_saved(name, pk):
    """A card saved for a contact: True when it has a key other than the verified one (now 'changed')."""
    e = load().get(_key(name))
    if isinstance(e, dict) and e.get("fp") != fingerprint(pk):
        state(name, pk)
        return True
    return False


def word(name):
    """What the assistant may know about a contact: 'verified', 'changed' or 'not verified'."""
    e = load().get(_key(name))
    if not isinstance(e, dict):
        return "not verified"
    return "verified" if e.get("state") == "verified" else "changed"
