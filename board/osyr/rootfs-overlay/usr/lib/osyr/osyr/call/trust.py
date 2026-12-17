"""Verified contacts of private calls (docs/CALLS-PLAN.md 5.6), like a messenger's safety numbers.

After both people saw the same 4 emoji in an OSYR-to-OSYR call (where the other side proved it holds the key of its
call card), the person may say so: this device then remembers that contact's card key as verified. The next calls with
the same key need no comparing; if the key is different, the mark becomes "changed" and stays so (a warning in every
call) until the person compares the emoji again and confirms.

Kept in ~/.config/osyr/call/secrets/verified.json (0600, the 0700 secrets folder: a secret zone the assistant's tools
never read, and not synced): {folded contact name: {"fp": SHA-256 of the card key, hex, "state": "verified" |
"changed", "more": [fp, ...]}}. Only fingerprints, never a key; the assistant sees only the words verified, changed or
not verified.

Several devices (ring mode, CALLS-PLAN 5.10): a contact has ONE main card (cards.json or their vCard: the one a card
ring goes to, "fp" above, exactly as before) and may have up to MAX_MORE more cards, one per other device, saved with
`osyr call card save <name> <card> --device` (store.more_cards_file()). Each of those becomes verified only by its own
verified call and is then listed in "more" (absent until then: an entry made before v0.61.0 reads the same). A call
with one of them is "verified" or "new", never "changed": another device is not a changed key. "more" is used only to
pick the cards an invitation mail carries a ring tag for (ringkey.py). The pair ring keys of a card go whenever its
mark goes: unverify (forget), a changed key, another main card verified in its place.
"""
import hashlib
import json
import os

from .. import filekey
from . import contacts as ct
from . import ringkey
from . import store

MAX_MORE = 3   # more cards per contact (other devices): with the main one, at most ringkey.MAX_TAGS tags a mail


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


def _more(e):
    return [f for f in (e.get("more") or []) if isinstance(f, str) and ringkey.FP_RE.fullmatch(f)][:MAX_MORE]


def more_cards(name):
    """The other devices' card strings saved for this contact (`card save ... --device`), at most MAX_MORE."""
    try:
        with open(store.more_cards_file()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return []
    for k, v in (d.items() if isinstance(d, dict) else []):
        if _key(k) == _key(name) and isinstance(v, list):
            return [c for c in v if isinstance(c, str)][:MAX_MORE]
    return []


def is_more(name, pk):
    """True when this key is one of the contact's other devices (not its main card)."""
    from .private import parse_card   # (private imports this module)
    fp = fingerprint(pk)
    return any((c := parse_card(t)) and fingerprint(c["pk"]) == fp for t in more_cards(name))


def state(name, pk):
    """'verified' | 'changed' | 'new' for this contact and the card key it holds now (a different key turns a
    verified mark into 'changed', kept; the pair ring keys of the old one go). Another device of the contact is
    'verified' or 'new', never 'changed'."""
    if not name:
        return "new"
    d = load()
    e = d.get(_key(name))
    if not isinstance(e, dict):
        return "new"
    fp = fingerprint(pk)
    if e.get("state") == "verified" and e.get("fp") == fp:
        return "verified"
    if fp in _more(e):
        return "verified"
    if fp != e.get("fp") and is_more(name, pk):
        return "new"
    if not e.get("fp"):
        return "new"
    if e.get("state") != "changed":
        d[_key(name)] = dict(e, state="changed")
        _save(d)
        ringkey.forget_cards([e.get("fp")])
    return "changed"


def mark(name, pk):
    """The person confirmed the emoji with this key: the main card's mark, or (another device) one more card."""
    d = load()
    e = d.get(_key(name))
    e = e if isinstance(e, dict) else {}
    fp = fingerprint(pk)
    more = _more(e)
    if fp != e.get("fp") and is_more(name, pk):
        d[_key(name)] = dict(e, more=(more if fp in more else more + [fp])[-MAX_MORE:])
    else:
        old = e.get("fp")
        n = {"fp": fp, "state": "verified"}
        if [f for f in more if f != fp]:
            n["more"] = [f for f in more if f != fp]
        d[_key(name)] = n
        if old and old != fp:
            ringkey.forget_cards([old])
    _save(d)


def forget(name):
    """True when there was a mark. Every pair ring key of the contact's cards goes with it."""
    d = load()
    e = d.pop(_key(name), None)
    if e is None:
        return False
    _save(d)
    if isinstance(e, dict):
        ringkey.forget_cards([e.get("fp")] + _more(e))
    return True


def card_saved(name, pk):
    """A main card saved for a contact: True when it has a key other than the verified one (now 'changed')."""
    e = load().get(_key(name))
    if isinstance(e, dict) and e.get("fp") and e.get("fp") != fingerprint(pk):
        state(name, pk)
        return True
    return False


def ring_cards(name):
    """Fingerprints of the contact's verified cards (main first, then other devices): the cards an invitation mail
    may carry a ring tag for."""
    e = load().get(_key(name)) if name else None
    if not isinstance(e, dict):
        return []
    out = [e["fp"]] if e.get("state") == "verified" and isinstance(e.get("fp"), str) else []
    return out + [f for f in _more(e) if f not in out]


def word(name):
    """What the assistant may know about a contact: 'verified', 'changed' or 'not verified'."""
    e = load().get(_key(name))
    if not isinstance(e, dict):
        return "not verified"
    if not e.get("fp"):
        return "verified" if _more(e) else "not verified"
    return "verified" if e.get("state") == "verified" else "changed"
