"""Who "Ana" is, for osyr call: a small adapter to the contacts.

1. The Falken Contacts application, when it is installed (`osyr contacts find <words>`, called in this
   process through the Falken host, as the chat calls it). Its answer is read loosely: a list of people
   under data.contacts / data.items / data.results / data.people, each with a name and its phones and
   SIP addresses under the usual names (phones, phone, tel, numbers; sip, sips, impp), as strings or
   as {number|value|uri, label|type}. With the application there, only its people answer: when it knows
   nobody by those words, the answer is nobody. Its answers say a person has a call card (`osyr_call: true`)
   but never pass the card on (a card must not travel in a chat result or a log), so the card (and any phone,
   mail or SIP address the answer lacks) is read from the application's own file, contacts.vcf in
   $CONTACTS_DIR or ~/Contacts, and only from it: from the one card there with the same name, the name
   made as the application makes it (FN, else N, else ORG, else the mail's first part). Two cards of that
   name there: only the one that shares a phone, mail or SIP address with the person; else nothing is added.
   No other file is read then: a .vcf somebody put next to it (an archive, a copy) is not a contact.
2. The vCards (*.vcf) in ~/Contacts ($CONTACTS_DIR): FN, TEL, EMAIL, IMPP/X-SIP and X-OSYR-CALL lines. They are the
   answer only when there is no Contacts application.

lookup(words) -> [{"name", "sip": [uri...], "phones": [{"number", "label"}...], "emails": [address...], "card": "osyr-call-card:..."
or ""}] (emails and card are for private calls: a vCard line X-OSYR-CALL, or `osyr call card save`), the people whose name
has every word (capitals and accents do not count). A whole name that matches exactly wins over people
whose name only contains it ("Ana" is Ana when there is an Ana, even beside Ana María).
"""
import glob
import json
import os
import re
import stat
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


def contacts_dir():
    return os.environ.get("CONTACTS_DIR") or os.path.join(os.path.expanduser("~"), "Contacts")


def app_store():
    """The Contacts application's own file (contacts_path() in falken/apps/contacts/contacts_app.py)."""
    return os.path.join(contacts_dir(), "contacts.vcf")


def _vcard_parts(value):
    """A structured value (N, ORG) in its parts, the escapes taken out."""
    return [re.sub(r"\\(.)", lambda m: {"n": " ", "N": " "}.get(m.group(1), m.group(1)), x).strip()
            for x in re.split(r"(?<!\\);", value)]


def _people_from_vcards(folder=None):
    folder = folder or contacts_dir()
    out = []
    for path in sorted(glob.glob(os.path.join(folder, "*.vcf"))):
        out += _people_in(path)
    return out


def _people_in(path, app_names=False):
    """The people of one .vcf file. app_names: a card without FN is named as the Contacts application names it (N, then
    ORG, then the mail's first part), so that its name is the one the application's answer gives; without it such a
    card is skipped, as it always was here."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = _unfold_vcard(f.read())
    except OSError:
        return []
    out = []
    for card in re.findall(r"BEGIN:VCARD(.*?)END:VCARD", text, re.S | re.I):
        item = {"name": "", "phones": [], "sip": [], "emails": [], "card": "", "n": "", "org": ""}
        for line in card.splitlines():
            m = re.match(r"(?:item\d+\.)?([A-Za-z-]+)((?:;[^:]*)?):(.*)", line.strip())
            if not m:
                continue
            key, params, value = m.group(1).upper(), m.group(2).upper(), m.group(3).strip()
            if key == "FN":
                item["name"] = item["name"] or value
            elif key == "N":
                item["n"] = item["n"] or value
            elif key == "ORG":
                item["org"] = item["org"] or value
            elif key == "TEL":
                label = (re.search(r"TYPE=([A-Z,]+)", params) or [None, ""])[1].split(",")[0].lower()
                item["phones"].append({"number": value, "label": label})
            elif key == "EMAIL" and value:
                item["emails"].append(value)
            elif key == "X-OSYR-CALL" and CARD.fullmatch(value):
                item["card"] = value
            elif key in ("IMPP", "X-SIP") and (value.lower().startswith(("sip:", "sips:")) or key == "X-SIP"):
                item["sip"].append(value)
        if app_names and not item["name"].strip():
            n = (_vcard_parts(item["n"]) + [""] * 5)[:5]
            item["name"] = (" ".join(x for x in (n[1], n[2], n[0]) if x)   # N is family;given;additional;...
                            or _vcard_parts(item["org"])[0]
                            or (item["emails"][0].split("@")[0] if item["emails"] else ""))
        if item["name"].strip():
            out.append({"name": item["name"], "phones": _phones(item), "sip": _sips(item),
                        "emails": _emails(item), "card": item["card"]})
    return out


def _app_store_people():
    """The people of the application's own file, or [] when it is not a regular file of a real folder (the
    application does not read through a link either)."""
    folder, path = contacts_dir(), app_store()
    try:
        if not stat.S_ISDIR(os.lstat(folder).st_mode) or not stat.S_ISREG(os.lstat(path).st_mode):
            return []
    except OSError:
        return []
    return _people_in(path, app_names=True)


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
    else:
        # 12 Dec 2026: the application passes on SIP addresses but keeps the call card out of its answers; the card is
        # read from the application's own file. 12 Dec 2026 (review): only from it, and the application's people
        # are the whole answer: a .vcf somebody put next to it (an extracted archive, a copy) was found by "call
        # Bank" and its card could be merged into a real contact of the same name, a private call then ringing it.
        cards = _app_store_people()
        for p in people:
            # ("(no name)" is how the application shows a card without any name: nothing to match it by)
            c = _same_person(p, cards) if p["name"] != "(no name)" else None
            if c:
                have = [_value(x) for k in ("sip", "phones", "emails") for x in p[k]]
                for k in ("sip", "phones", "emails"):
                    p[k] = p[k] + [x for x in c[k] if _value(x) not in have]
                p["card"] = p["card"] or c["card"]
    saved = saved_cards()
    for p in people:
        p.setdefault("emails", [])
        p["card"] = p.get("card") or saved.get(fold(p["name"]), "")
    found = [p for p in people if all(w in fold(p["name"]).split() for w in want)]
    if not found and "@" in str(words):
        # An email address is a contact's when it is one of that contact's (13 Dec 2026, the owner's laptop: "call
        # <the address>" found nobody although a contact held it)
        found = [p for p in people if str(words).strip().lower() in [str(e).strip().lower() for e in p["emails"]]]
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
