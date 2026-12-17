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
verified call and is then listed in "more" (absent until then: an entry made before v0.62.0 reads the same). A call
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


def _more_file():
    try:
        with open(store.more_cards_file()) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def more_cards(name):
    """The other devices' card strings saved for this contact (`card save ... --device`), at most MAX_MORE. Every
    name of the file that folds to this contact's key counts (a hand-edited "bea" and "Bea" are one contact)."""
    out = []
    for k, v in _more_file().items():
        if _key(k) == _key(name) and isinstance(v, list):
            out += [c for c in v if isinstance(c, str) and c not in out]
    return out[:MAX_MORE]


def set_more_cards(name, cards):
    """Writes the contact's other devices' cards (one name for all the spellings that fold to it)."""
    d = {k: v for k, v in _more_file().items() if _key(k) != _key(name)}
    if cards:
        d[name[:60]] = list(cards)[:MAX_MORE]
    store.private_dir(store.conf_dir())
    store.write_private(store.more_cards_file(), json.dumps(d))


def _fp_of_card(text):
    from .private import parse_card   # (private imports this module)
    c = parse_card(text) if isinstance(text, str) else None
    return fingerprint(c["pk"]) if c else None


def is_more(name, pk):
    """True when this key is one of the contact's other devices (and not its main card in cards.json)."""
    fp = fingerprint(pk)
    return any(_fp_of_card(t) == fp for t in more_cards(name)) and not is_main(name, pk)


def is_main(name, pk):
    """True when this key is the contact's main card saved with `osyr call card save` (cards.json)."""
    try:
        with open(store.cards_file()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return False
    fp = fingerprint(pk)
    return any(_key(k) == _key(name) and _fp_of_card(v) == fp for k, v in (d.items() if isinstance(d, dict) else []))


def state(name, pk):
    """'verified' | 'changed' | 'new' for this contact and the card key it holds now (a different key turns a
    verified mark into 'changed', kept; the pair ring keys of the old one go first). Another device of the contact
    is 'verified' or 'new', never 'changed'. OSError when the change cannot be written (nothing half-done: the keys
    go before the mark)."""
    if not name:
        return "new"
    with ringkey.locked():
        d = load()
        e = d.get(_key(name))
        if not isinstance(e, dict):
            return "new"
        fp = fingerprint(pk)
        if e.get("state") == "verified" and e.get("fp") == fp:
            return "verified"
        if fp in _more(e) and not is_main(name, pk):
            return "verified"
        if fp != e.get("fp") and is_more(name, pk):
            return "new"
        if not e.get("fp"):
            return "new"
        if e.get("state") != "changed":
            ringkey.forget_cards([e.get("fp")])
            d[_key(name)] = dict(e, state="changed")
            _save(d)
        return "changed"


def mark(name, pk):
    """The person confirmed the emoji with this key: the main card's mark, or (another device, not the main card)
    one more card. A key that is the main card (cards.json) is always marked as the main card."""
    with ringkey.locked():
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
            if old and old != fp:
                ringkey.forget_cards([old])
            d[_key(name)] = n
        _save(d)


def forget(name):
    """True when there was a mark. Every pair ring key of the contact's cards goes first, then the mark."""
    with ringkey.locked():
        d = load()
        e = d.get(_key(name))
        if e is None:
            return False
        if isinstance(e, dict):
            ringkey.forget_cards([e.get("fp")] + _more(e))
        del d[_key(name)]
        _save(d)
        return True


def card_saved(name, pk):
    """A main card was saved for this contact (cards.json, already written): the marks follow. -> True when the
    contact had another main card marked, which is now 'changed' (warn).

    The promotion rule (ring mode review, 17 Dec 2026): a card saved as the main one leaves the other devices
    (morecards.json and "more"). The old main card's pair keys go in every case. If the new main card had been
    verified by a call of its own (its fingerprint in "more"), it becomes the verified main card and the old main
    mark is dropped; otherwise the old mark stays as 'changed' (the warning of every next call until the person
    compares the emoji with the new card). Saving a card never makes a contact verified by itself.
    -> "changed" (warn), "promoted" (a device verified by its own call is the main card now) or None."""
    fp = fingerprint(pk)
    with ringkey.locked():
        cards = [c for c in more_cards(name) if _fp_of_card(c) != fp]
        if len(cards) != len(more_cards(name)):
            set_more_cards(name, cards)
        d = load()
        e = d.get(_key(name))
        if not isinstance(e, dict):
            return None
        more = _more(e)
        old = e.get("fp")
        if fp == old:
            if fp in more:
                d[_key(name)] = dict(e, more=[f for f in more if f != fp])
                _save(d)
            return None
        rest = [f for f in more if f != fp]
        if fp in more:                               # verified by its own call: the verified main card now
            if old:
                ringkey.forget_cards([old])
            d[_key(name)] = dict({"fp": fp, "state": "verified"}, **({"more": rest} if rest else {}))
            _save(d)
            return "promoted"
        if not old:                                  # only other devices were verified: nothing to warn about
            return None
        ringkey.forget_cards([old])
        d[_key(name)] = dict({"fp": old, "state": "changed"}, **({"more": rest} if rest else {}))
        _save(d)
        return "changed"


def remove_device(name, fp):
    """Drops one other device of the contact: its card, its mark in "more" and its pair keys (keys first)."""
    with ringkey.locked():
        ringkey.forget_cards([fp])
        d = load()
        e = d.get(_key(name))
        if isinstance(e, dict) and fp in _more(e):
            rest = [f for f in _more(e) if f != fp]
            d[_key(name)] = {k: v for k, v in e.items() if k != "more"}
            if rest:
                d[_key(name)]["more"] = rest
            if not d[_key(name)]:
                del d[_key(name)]
            _save(d)
        set_more_cards(name, [c for c in more_cards(name) if _fp_of_card(c) != fp])


def all_ring_cards():
    """Every contact's verified cards (fingerprints): the only cards a pair ring key may be kept for."""
    out = set()
    for k in load():
        out.update(ring_cards(k))
    return out


def remember_pair(peer_pk, my_pk, key):
    """Keeps a call's pair ring key for the other card, only while that card is a verified card of some contact
    (checked under the same lock as unverify: a key never outlives its mark). -> True when kept."""
    with ringkey.locked():
        keep = all_ring_cards()
        return ringkey.remember(fingerprint(peer_pk), fingerprint(my_pk), key, keep=keep) is not None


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
