"""Who "Ana" is, for osyr call: a small adapter to the contacts.

1. The Falken Contacts application, when it is installed (`osyr contacts find <words>`, called in this
   process through the Falken host, as the chat calls it). Its answer is read loosely: a list of people
   under data.contacts / data.items / data.results / data.people, each with a name and its phones and
   SIP addresses under the usual names (phones, phone, tel, numbers; sip, sips, impp), as strings or
   as {number|value|uri, label|type}.
2. The vCards (*.vcf) in ~/Contacts: FN, TEL, EMAIL, IMPP/X-SIP and X-OSYR-CALL lines. They are the answer when
   there is no Contacts application or it knows nobody by those words (a .vcf the person put there by hand), and they
   complete the application's answer: it says a person has a call card but never passes the card on (a card must
   not travel in a chat result or a log), so the card is read here, from the one vCard of that person.

lookup(words) -> [{"name", "sip": [uri...], "phones": [{"number", "label"}...], "emails": [address...], "card": "osyr-call-card:..."
or ""}] (emails and card are for private calls: a vCard line X-OSYR-CALL, or `osyr call card save`), the people whose name
has every word (capitals and accents do not count). A whole name that matches exactly wins over people
whose name only contains it ("Ana" is Ana when there is an Ana, even beside Ana María).
"""
import glob
import json
import os
import re
import unicodedata

from . import store


def fold(text):
    t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", t))


def _as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _phones(item):
    out = []
    for key in ("phones", "phone", "tel", "telephone", "numbers", "mobile"):
        for p in _as_list(item.get(key)):
            if isinstance(p, dict):
                number, label = p.get("number") or p.get("value") or p.get("tel"), p.get("label") or p.get("type") or ""
            else:
                number, label = p, ""
            n = store.clean_number(str(number or "").replace("tel:", ""))
            if n and n not in [x["number"] for x in out]:
                out.append({"number": n, "label": str(label)[:20]})
    return out


def _sips(item):
    out = []
    for key in ("sip", "sips", "impp", "voip", "sip_address"):
        for s in _as_list(item.get(key)):
            v = s.get("uri") or s.get("value") if isinstance(s, dict) else s
            v = str(v or "").strip()
            if v and not v.lower().startswith(("sip:", "sips:")) and "@" in v:
                v = "sip:" + v
            if store.is_sip(v) and v not in out:
                out.append(v)
    return out


EMAIL = re.compile(r"[^@\s<>,;\"']{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}")
CARD = re.compile(r"osyr-call-card:v1\.[A-Za-z0-9_-]{20,4000}")


def _emails(item):
    out = []
    for key in ("emails", "email", "mail", "e-mail"):
        for e in _as_list(item.get(key)):
            v = e.get("address") or e.get("value") or e.get("email") if isinstance(e, dict) else e
            v = str(v or "").strip().lower().replace("mailto:", "")
            if EMAIL.fullmatch(v) and v not in out:
                out.append(v)
    return out


def _card_of(item):
    # (the Contacts application only says `osyr_call: true`; the card itself is read from the vCard file)
    for key in ("osyr_call", "x-osyr-call", "call_card"):
        v = str(item.get(key) or "").strip()
        if CARD.fullmatch(v):
            return v
    return ""


def saved_cards():
    """Cards saved with `osyr call card save`: {folded name: card}."""
    try:
        with open(store.cards_file()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return {fold(k): v for k, v in d.items() if isinstance(v, str) and CARD.fullmatch(v)} if isinstance(d, dict) else {}


def _people_from_app(words):
    try:
        from .. import falkencli
        if "contacts" not in falkencli.names():
            return None
        res = falkencli.run("contacts", ["find", *words.split()], True).as_dict()
    except Exception:  # noqa: BLE001 (no Contacts, or a broken one: the vCards are read instead)
        return None
    if not res.get("ok"):
        return [] if res.get("code") in ("NOT_FOUND", "CONTACT_NOT_FOUND", "NO_MATCH") else None
    data = res.get("data") or {}
    items = next((data[k] for k in ("contacts", "items", "results", "people", "matches") if isinstance(data.get(k), list)),
                 [data] if data.get("name") else [])
    out = []
    for it in items:
        if isinstance(it, dict):
            name = str(it.get("name") or it.get("fn") or it.get("title") or "").strip()
            if name:
                out.append({"name": name, "sip": _sips(it), "phones": _phones(it), "emails": _emails(it),
                            "card": _card_of(it)})
    return out


def _unfold_vcard(text):
    return re.sub(r"\r?\n[ \t]", "", text)


def _people_from_vcards(folder=None):
    folder = folder or os.environ.get("CONTACTS_DIR") or os.path.join(os.path.expanduser("~"), "Contacts")
    out = []
    for path in sorted(glob.glob(os.path.join(folder, "*.vcf"))):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = _unfold_vcard(f.read())
        except OSError:
            continue
        for card in re.findall(r"BEGIN:VCARD(.*?)END:VCARD", text, re.S | re.I):
            item = {"name": "", "phones": [], "sip": [], "emails": [], "card": ""}
            for line in card.splitlines():
                m = re.match(r"(?:item\d+\.)?([A-Za-z-]+)((?:;[^:]*)?):(.*)", line.strip())
                if not m:
                    continue
                key, params, value = m.group(1).upper(), m.group(2).upper(), m.group(3).strip()
                if key == "FN":
                    item["name"] = value
                elif key == "TEL":
                    label = (re.search(r"TYPE=([A-Z,]+)", params) or [None, ""])[1].split(",")[0].lower()
                    item["phones"].append({"number": value, "label": label})
                elif key == "EMAIL" and value:
                    item["emails"].append(value)
                elif key == "X-OSYR-CALL" and CARD.fullmatch(value):
                    item["card"] = value
                elif key in ("IMPP", "X-SIP") and (value.lower().startswith(("sip:", "sips:")) or key == "X-SIP"):
                    item["sip"].append(value)
            if item["name"]:
                out.append({"name": item["name"], "phones": _phones(item), "sip": _sips(item),
                            "emails": _emails(item), "card": item["card"]})
    return out


def _value(x):
    return x["number"] if isinstance(x, dict) else x


def _same_person(person, cards):
    """The one vCard that is this person of the application's answer, or None: the same name, and when several
    cards carry that name, the only one that shares a phone, a mail or a SIP address with the person. Two people
    of the same name must never get each other's numbers or call card (a private call would ring the wrong one)."""
    same = [c for c in cards if fold(c["name"]) == fold(person["name"])]
    if len(same) > 1:
        mine = {_value(x) for k in ("sip", "phones", "emails") for x in person[k]}
        same = [c for c in same if mine & {_value(x) for k in ("sip", "phones", "emails") for x in c[k]}]
    return same[0] if len(same) == 1 else None


def lookup(words, folder=None):
    want = fold(words).split()
    if not want:
        return []
    people = _people_from_app(" ".join(want)) if folder is None else None
    if people is None:
        people = _people_from_vcards(folder)
    elif folder is None:
        # 12 Dec 2026: the application passes on SIP addresses but keeps the call card out of its answers, and a
        # person who is only in a .vcf of ~/Contacts is not in the application at all. The vCards fill what the
        # application's answer lacks, and when the application knows nobody by these words they are the answer.
        cards = _people_from_vcards()
        for p in people:
            c = _same_person(p, cards)
            if c:
                have = [_value(x) for k in ("sip", "phones", "emails") for x in p[k]]
                for k in ("sip", "phones", "emails"):
                    p[k] = p[k] + [x for x in c[k] if _value(x) not in have]
                p["card"] = p["card"] or c["card"]
        if not people:
            people = cards
    saved = saved_cards()
    for p in people:
        p.setdefault("emails", [])
        p["card"] = p.get("card") or saved.get(fold(p["name"]), "")
    found = [p for p in people if all(w in fold(p["name"]).split() for w in want)]
    exact = [p for p in found if fold(p["name"]) == " ".join(want)]
    return exact or found


def name_for(number, folder=None):
    """The contact whose phone is this number (for the history of a call that comes in), or ''."""
    n = store.clean_number(number or "")
    if not n:
        return ""
    for p in _people_from_vcards(folder):
        if any(ph["number"] == n for ph in p["phones"]):
            return p["name"]
    return ""
