"""Private calls: no phone number, no account (docs/CALLS-PLAN.md, 5 and 7.4).

    osyr call private <contact> [--mail | --ring]   a link by mail (or a ring on their OSYR), then the call
    osyr call link [--ttl N]                        a link for the person to send themself
    osyr call card [save <name> <card>]             the person's call card (for OSYR-to-OSYR ringing)
    osyr call listen                                wait for rings (opt-in service: osyr-call-ring.service)

The handshake (X-Wing key agreement, check code, sealed signalling) runs here, in Python, on callcrypto.py: the same
bytes as the page a guest opens in a browser. Only the media (WebRTC, Opus, sealing each frame) is the helper's
(`osyr-call-rtc`, JSON lines on its stdin/stdout: plan 7.4). The server only introduces the two sides.

What the assistant may know: that a private call to a contact was started, ended or failed (a code). Never the link,
its secret, the check code, an address, a name or an id: the command sends the mail itself, results and traces
carry none of them, and the link or the card is shown only to a person at a terminal (and put in the clipboard).
"""
import base64
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

from .. import notify, trace
from . import callcrypto as cc
from . import contacts as ct
from . import store

DEFAULT_SERVER = "https://call.ccmai.org/api/v1"
DEFAULT_STUN = ["stun:stun.cloudflare.com:3478"]
DEFAULT_TTL = 3600   # (the server's MAX_TTL too)
POW_BITS = 16
POW_PREFIX = b"osyr-call pow v1"
HELPER = "osyr-call-rtc"
CAPS = "codec=opus"   # (nothing in the clear about this side: plan 7.3, finding 5)
GUARD_SECONDS = 3
GUARD_SEALED = 5
RING_MAX_AGE = 3600
RING_ANSWER_S = 40
CARD_PREFIX = "osyr-call-card:v1."
RING_TAG = 3
UA = "osyr-call/1"   # (Cloudflare refuses urllib's own agent: error 1010)
HEX32, HEX64 = re.compile(r"[0-9a-f]{32}"), re.compile(r"[0-9a-f]{64}")

WORDS = {
    "es": {"q_mail": "¿Enviar por correo un enlace de llamada privada a {who} ({addr})? Solo ella o él lo abre; la llamada va cifrada.",
           "q_ring": "¿Hacer sonar la llamada privada en el OSYR de {who}?",
           "subject": "Te invito a una llamada privada",
           "body": "Hola,\n\nTe invito a una llamada de voz privada, cifrada de extremo a extremo. Abre este enlace en tu navegador "
                   "(móvil u ordenador), pulsa «Empezar» y habla:\n\n{link}\n\nEl enlace sirve para una sola persona. En las dos "
                   "pantallas aparecerán 4 dibujos: dilos en voz alta; si no coinciden, cuelga.\n",
           "n_wait": "Llamada privada: esperando a que abran el enlace", "n_code": "Llamada privada · código de comprobación",
           "n_code_body": "Decid estos 4 dibujos en voz alta: {code}. Si no coinciden, cuelga.",
           "n_in": "Llamada privada de {who}", "n_in_keys": "Super+Alt+A contesta · Super+Alt+H rechaza",
           "unknown": "alguien que no está en tus contactos", "n_fail": "La llamada privada no se pudo hacer",
           "n_end": "Llamada privada terminada", "ended": "Llamada privada terminada.",
           "win_title": "Llamada privada", "win_code": "Código de comprobación (decidlo en voz alta; si no coincide, cuelga)",
           "win_keys": "h + Intro: colgar · m + Intro: silenciar", "win_wait": "Esperando…", "win_on": "En llamada",
           "no_helper": "Este equipo aún no tiene el programa de voz de las llamadas privadas.",
           "link_in_clip": "El enlace está en el portapapeles; envíalo tú por el medio que prefieras.",
           "card_in_clip": "La tarjeta está en el portapapeles; pásala a quien quieras que te llame."},
    "en": {"q_mail": "Send a private call link to {who} ({addr}) by mail? Only they open it; the call is end-to-end encrypted.",
           "q_ring": "Ring {who}'s OSYR with a private call?",
           "subject": "An invitation to a private call",
           "body": "Hi,\n\nI would like to talk with you in a private voice call, end-to-end encrypted. Open this link in your browser "
                   "(phone or computer), press \"Start\" and talk:\n\n{link}\n\nThe link works for one person only. Both screens "
                   "show 4 pictures: say them out loud to each other; if they differ, hang up.\n",
           "n_wait": "Private call: waiting for the link to be opened", "n_code": "Private call · check code",
           "n_code_body": "Say these 4 pictures to each other: {code}. If they differ, hang up.",
           "n_in": "Private call from {who}", "n_in_keys": "Super+Alt+A answers · Super+Alt+H refuses",
           "unknown": "someone who is not in your contacts", "n_fail": "The private call could not be made",
           "n_end": "Private call ended", "ended": "Private call ended.",
           "win_title": "Private call", "win_code": "Check code (say it out loud; if it differs, hang up)",
           "win_keys": "h + Enter: hang up · m + Enter: mute", "win_wait": "Waiting…", "win_on": "In a call",
           "no_helper": "This computer does not have the private-call voice program yet.",
           "link_in_clip": "The link is in the clipboard; send it yourself in whatever way you like.",
           "card_in_clip": "The card is in the clipboard; give it to whoever should be able to ring you."},
    "fr": {"q_mail": "Envoyer par courrier un lien d'appel privé à {who} ({addr}) ? Seule cette personne l'ouvre ; l'appel est chiffré de bout en bout.",
           "q_ring": "Faire sonner l'appel privé sur l'OSYR de {who} ?",
           "subject": "Invitation à un appel privé",
           "body": "Bonjour,\n\nJe voudrais te parler dans un appel vocal privé, chiffré de bout en bout. Ouvre ce lien dans ton navigateur "
                   "(téléphone ou ordinateur), appuie sur « Démarrer » et parle :\n\n{link}\n\nLe lien ne sert qu'à une personne. Les deux "
                   "écrans montrent 4 images : dites-les à voix haute ; si elles diffèrent, raccroche.\n",
           "n_wait": "Appel privé : en attente que le lien soit ouvert", "n_code": "Appel privé · code de vérification",
           "n_code_body": "Dites-vous ces 4 images : {code}. Si elles diffèrent, raccrochez.",
           "n_in": "Appel privé de {who}", "n_in_keys": "Super+Alt+A répond · Super+Alt+H refuse",
           "unknown": "quelqu'un qui n'est pas dans tes contacts", "n_fail": "L'appel privé n'a pas pu être passé",
           "n_end": "Appel privé terminé", "ended": "Appel privé terminé.",
           "win_title": "Appel privé", "win_code": "Code de vérification (dites-le à voix haute ; s'il diffère, raccrochez)",
           "win_keys": "h + Entrée : raccrocher · m + Entrée : couper le micro", "win_wait": "En attente…", "win_on": "En appel",
           "no_helper": "Cet ordinateur n'a pas encore le programme vocal des appels privés.",
           "link_in_clip": "Le lien est dans le presse-papiers ; envoie-le toi-même comme tu veux.",
           "card_in_clip": "La carte est dans le presse-papiers ; donne-la à qui doit pouvoir t'appeler."},
    "ca": {"q_mail": "Enviar per correu un enllaç de trucada privada a {who} ({addr})? Només aquesta persona l'obre; la trucada va xifrada.",
           "q_ring": "Fer sonar la trucada privada a l'OSYR de {who}?",
           "subject": "Et convido a una trucada privada",
           "body": "Hola,\n\nEt convido a una trucada de veu privada, xifrada d'extrem a extrem. Obre aquest enllaç al navegador "
                   "(mòbil o ordinador), prem «Comença» i parla:\n\n{link}\n\nL'enllaç serveix per a una sola persona. A les dues "
                   "pantalles apareixeran 4 dibuixos: digueu-los en veu alta; si no coincideixen, penja.\n",
           "n_wait": "Trucada privada: esperant que s'obri l'enllaç", "n_code": "Trucada privada · codi de comprovació",
           "n_code_body": "Digueu-vos aquests 4 dibuixos: {code}. Si no coincideixen, penjeu.",
           "n_in": "Trucada privada de {who}", "n_in_keys": "Super+Alt+A contesta · Super+Alt+H rebutja",
           "unknown": "algú que no és als teus contactes", "n_fail": "La trucada privada no s'ha pogut fer",
           "n_end": "Trucada privada acabada", "ended": "Trucada privada acabada.",
           "win_title": "Trucada privada", "win_code": "Codi de comprovació (digueu-lo en veu alta; si no coincideix, penja)",
           "win_keys": "h + Retorn: penjar · m + Retorn: silenciar", "win_wait": "Esperant…", "win_on": "En trucada",
           "no_helper": "Aquest equip encara no té el programa de veu de les trucades privades.",
           "link_in_clip": "L'enllaç és al porta-retalls; envia'l tu pel mitjà que vulguis.",
           "card_in_clip": "La targeta és al porta-retalls; dona-la a qui t'hagi de poder trucar."},
    "de": {"q_mail": "Einen Link zu einem privaten Anruf per Mail an {who} ({addr}) senden? Nur diese Person öffnet ihn; der Anruf ist Ende-zu-Ende-verschlüsselt.",
           "q_ring": "Den privaten Anruf auf dem OSYR von {who} klingeln lassen?",
           "subject": "Einladung zu einem privaten Anruf",
           "body": "Hallo,\n\nich möchte mit dir in einem privaten, Ende-zu-Ende-verschlüsselten Sprachanruf sprechen. Öffne diesen Link in deinem Browser "
                   "(Handy oder Computer), tippe auf „Start“ und sprich:\n\n{link}\n\nDer Link gilt nur für eine Person. Beide "
                   "Bildschirme zeigen 4 Bilder: Sagt sie euch laut; wenn sie sich unterscheiden, leg auf.\n",
           "n_wait": "Privater Anruf: warte, bis der Link geöffnet wird", "n_code": "Privater Anruf · Prüfcode",
           "n_code_body": "Sagt euch diese 4 Bilder: {code}. Wenn sie sich unterscheiden, legt auf.",
           "n_in": "Privater Anruf von {who}", "n_in_keys": "Super+Alt+A nimmt ab · Super+Alt+H lehnt ab",
           "unknown": "jemand, der nicht in deinen Kontakten ist", "n_fail": "Der private Anruf kam nicht zustande",
           "n_end": "Privater Anruf beendet", "ended": "Privater Anruf beendet.",
           "win_title": "Privater Anruf", "win_code": "Prüfcode (laut sagen; wenn er sich unterscheidet, auflegen)",
           "win_keys": "h + Eingabe: auflegen · m + Eingabe: stumm", "win_wait": "Warte…", "win_on": "Im Gespräch",
           "no_helper": "Dieser Computer hat das Sprachprogramm für private Anrufe noch nicht.",
           "link_in_clip": "Der Link liegt in der Zwischenablage; schick ihn selbst, wie du möchtest.",
           "card_in_clip": "Die Karte liegt in der Zwischenablage; gib sie dem, der dich anrufen können soll."},
    "it": {"q_mail": "Inviare per posta un link di chiamata privata a {who} ({addr})? Solo questa persona lo apre; la chiamata è cifrata end-to-end.",
           "q_ring": "Far squillare la chiamata privata sull'OSYR di {who}?",
           "subject": "Invito a una chiamata privata",
           "body": "Ciao,\n\nvorrei parlare con te in una chiamata vocale privata, cifrata end-to-end. Apri questo link nel browser "
                   "(telefono o computer), premi «Inizia» e parla:\n\n{link}\n\nIl link vale per una sola persona. Su entrambi gli "
                   "schermi compaiono 4 immagini: ditele ad alta voce; se sono diverse, riaggancia.\n",
           "n_wait": "Chiamata privata: in attesa che il link sia aperto", "n_code": "Chiamata privata · codice di verifica",
           "n_code_body": "Ditevi queste 4 immagini: {code}. Se sono diverse, riagganciate.",
           "n_in": "Chiamata privata da {who}", "n_in_keys": "Super+Alt+A risponde · Super+Alt+H rifiuta",
           "unknown": "qualcuno che non è nei tuoi contatti", "n_fail": "La chiamata privata non è riuscita",
           "n_end": "Chiamata privata terminata", "ended": "Chiamata privata terminata.",
           "win_title": "Chiamata privata", "win_code": "Codice di verifica (ditelo ad alta voce; se è diverso, riaggancia)",
           "win_keys": "h + Invio: riagganciare · m + Invio: silenzio", "win_wait": "In attesa…", "win_on": "In chiamata",
           "no_helper": "Questo computer non ha ancora il programma vocale delle chiamate private.",
           "link_in_clip": "Il link è negli appunti; mandalo tu nel modo che preferisci.",
           "card_in_clip": "La scheda è negli appunti; dalla a chi deve poterti chiamare."},
    "pt": {"q_mail": "Enviar por correio uma ligação de chamada privada a {who} ({addr})? Só essa pessoa a abre; a chamada é cifrada de ponta a ponta.",
           "q_ring": "Fazer tocar a chamada privada no OSYR de {who}?",
           "subject": "Convite para uma chamada privada",
           "body": "Olá,\n\nqueria falar contigo numa chamada de voz privada, cifrada de ponta a ponta. Abre esta ligação no navegador "
                   "(telemóvel ou computador), carrega em «Começar» e fala:\n\n{link}\n\nA ligação serve só para uma pessoa. Nos dois "
                   "ecrãs aparecem 4 desenhos: dizei-os em voz alta; se forem diferentes, desliga.\n",
           "n_wait": "Chamada privada: à espera de que a ligação seja aberta", "n_code": "Chamada privada · código de verificação",
           "n_code_body": "Dizei estes 4 desenhos: {code}. Se forem diferentes, desligai.",
           "n_in": "Chamada privada de {who}", "n_in_keys": "Super+Alt+A atende · Super+Alt+H recusa",
           "unknown": "alguém que não está nos teus contactos", "n_fail": "A chamada privada não se pôde fazer",
           "n_end": "Chamada privada terminada", "ended": "Chamada privada terminada.",
           "win_title": "Chamada privada", "win_code": "Código de verificação (dizei-o em voz alta; se for diferente, desliga)",
           "win_keys": "h + Enter: desligar · m + Enter: silenciar", "win_wait": "À espera…", "win_on": "Em chamada",
           "no_helper": "Este computador ainda não tem o programa de voz das chamadas privadas.",
           "link_in_clip": "A ligação está na área de transferência; envia-a tu pelo meio que preferires.",
           "card_in_clip": "O cartão está na área de transferência; dá-o a quem deva poder ligar-te."},
}


def lang():
    code = (os.environ.get("LANG") or "en")[:2]
    return code if code in WORDS else "en"


def words(key, **kw):
    s = WORDS[lang()][key]
    return s.format(**kw) if kw else s


# --- Settings -----------------------------------------------------------------------------------------

def settings():
    """{"server", "ttl", "stun"}: ~/.config/osyr/call/private.json, OSYR_CALL_SERVER over the server."""
    cfg = {"server": DEFAULT_SERVER, "ttl": DEFAULT_TTL, "stun": list(DEFAULT_STUN)}
    try:
        with open(os.path.join(store.conf_dir(), "private.json")) as f:
            d = json.load(f)
        if isinstance(d, dict):
            if isinstance(d.get("server"), str) and d["server"].startswith(("https://", "http://127.0.0.1")):
                cfg["server"] = d["server"].rstrip("/")
            if isinstance(d.get("ttl"), int) and 60 <= d["ttl"] <= 86400:
                cfg["ttl"] = d["ttl"]
            if isinstance(d.get("stun"), list) and all(isinstance(u, str) and u.startswith(("stun:", "turn:")) for u in d["stun"]):
                cfg["stun"] = d["stun"]
    except (OSError, ValueError):
        pass
    env = os.environ.get("OSYR_CALL_SERVER")
    if env:
        cfg["server"] = env.rstrip("/")
    return cfg


def page_url(server):
    """https://ccmai.org/call/api/v1 -> https://ccmai.org/call/ (where the guest page is)."""
    return re.sub(r"api/v1/?$", "", server.rstrip("/") + "/") if server.rstrip("/").endswith("api/v1") else server.rstrip("/") + "/"


def helper_command():
    """The media helper, or None when this build has none."""
    env = os.environ.get("OSYR_CALL_RTC")
    if env:
        return env.split() if os.path.exists(env.split()[0]) else None
    for d in ("/usr/bin", "/usr/lib/osyr", *os.environ.get("PATH", "").split(os.pathsep)):
        p = os.path.join(d, HELPER)
        if d and os.access(p, os.X_OK):
            return [p]
    return None


# --- The call server (plan 5.2) ------------------------------------------------------------------------

class ServerError(Exception):
    """kind: network | limit | bad | gone."""

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


def solve_pow(ident, bits=POW_BITS, challenge=""):
    """SHA-256(prefix + challenge + id + nonce) with `bits` leading zero bits (the server's pow.challenge)."""
    i = 0
    while True:
        nonce = _base36(i)
        h = int.from_bytes(hashlib.sha256(POW_PREFIX + challenge.encode() + ident.encode() + nonce.encode()).digest(), "big")
        if h >> (256 - bits) == 0:
            return nonce
        i += 1


def _base36(n):
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while True:
        n, r = divmod(n, 36)
        out = digits[r] + out
        if not n:
            return out


class Server:
    """POST /call/api/v1 with {"op", ...}; the answer's "r" is ok, exists, gone or limit."""

    def __init__(self, url=None):
        self.url = url or settings()["server"]

    def call(self, op, timeout=35, **body):
        req = urllib.request.Request(self.url, json.dumps(dict(op=op, **body)).encode(),
                                     {"content-type": "application/json", "user-agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                return {"r": "limit"}
            raise ServerError("bad" if e.code == 400 else "network") from None
        except (OSError, ValueError):
            raise ServerError("network") from None


def proof(server, ident):
    """{"challenge", "pow"}: the server's fresh challenge, solved for this id (room or box)."""
    r = server.call("pow.challenge")
    if r.get("r") != "ok" or not isinstance(r.get("challenge"), str):
        raise ServerError("bad")
    bits = r.get("bits") if isinstance(r.get("bits"), int) and 0 <= r["bits"] <= 24 else POW_BITS
    return {"challenge": r["challenge"], "pow": solve_pow(ident, bits, r["challenge"])}


def make_room(server, ttl=None):
    """A new link: returns {"s", "link", "room", "cap"}. Raises ServerError (limit, network) or ServerError('bad')."""
    cfg = settings()
    s = os.urandom(32)
    d = cc.derive_link(s)
    room = d["room"].hex()
    r = server.call("room.create", room=room, join_hash=d["join_hash"].hex(), ttl=min(ttl or cfg["ttl"], 3600),
                    **proof(server, room))
    if r.get("r") == "limit":
        raise ServerError("limit")
    if r.get("r") != "ok" or not HEX32.fullmatch(str(r.get("cap"))):
        raise ServerError("bad")
    return {"s": s, "room": room, "cap": r["cap"], "link": page_url(server.url) + "#" + cc.link_string(s)}


# --- The person's call card and rings (plan 5.5) -------------------------------------------------------

def card_load():
    try:
        with open(store.card_file()) as f:
            d = json.load(f)
        if isinstance(d, dict) and HEX32.fullmatch(d.get("box", "")) and HEX64.fullmatch(d.get("key", "")) and d.get("seed"):
            return d
    except (OSError, ValueError):
        pass
    return None


def card_string(c):
    pk = cc.xwing_keygen(cc.from_b64url(c["seed"], 32))
    return CARD_PREFIX + cc.b64url(json.dumps({"box": c["box"], "pk": cc.b64url(pk), "name": c.get("name", "")[:40]},
                                              separators=(",", ":")).encode())


def parse_card(text):
    """{"box", "pk" (bytes), "name"} of a card string, or None."""
    text = (text or "").strip()
    if not text.startswith(CARD_PREFIX):
        return None
    try:
        d = json.loads(cc.from_b64url(text[len(CARD_PREFIX):]))
        pk = cc.from_b64url(d["pk"], cc.XWING_PK)
        if not HEX32.fullmatch(d["box"]):
            return None
        return {"box": d["box"], "pk": pk, "name": str(d.get("name", ""))[:40]}
    except Exception:  # noqa: BLE001 (anything wrong with a card is "not a card")
        return None


def card_create(server, name=""):
    """Makes the person's card (once): keys, a mailbox on the server. Returns the stored dict."""
    c = card_load()
    if c is None:
        c = {"seed": cc.b64url(os.urandom(32)), "box": os.urandom(16).hex(), "key": os.urandom(32).hex(), "name": name[:40]}
        store.private_dir(store.secrets_dir())
        store.write_private(store.card_file(), json.dumps(c))
    open_box(server, c)
    return c


def open_box(server, c):
    r = server.call("box.open", box=c["box"], box_hash=hashlib.sha256(bytes.fromhex(c["key"])).hexdigest(),
                    **proof(server, c["box"]))
    if r.get("r") == "limit":
        raise ServerError("limit")
    if r.get("r") not in ("ok",):
        raise ServerError("bad")


def ring_seal(card, secret, my_card_string="", now=None):
    """The blob that rings the owner of `card` (parse_card): the link secret, sealed to their key."""
    ct, ss = cc.xwing_encaps(card["pk"], os.urandom(64))
    key = cc._c.hkdf(ss, b"osyr-call ring v1" + ct, 32)
    nonce = os.urandom(12)
    pt = json.dumps({"s": cc.link_string(secret), "t": int(now or time.time()), "card": my_card_string},
                    separators=(",", ":")).encode()
    box = cc._c._encrypt(key, nonce, pt, bytes([RING_TAG]) + ct)
    return base64.b64encode(bytes([RING_TAG]) + ct + nonce + box).decode()


def ring_open(c, blob, now=None):
    """{"s": link secret bytes, "t", "card": caller's card string} or None (not for us, broken, too old)."""
    try:
        raw = base64.b64decode(blob, validate=True)
        if raw[0] != RING_TAG or len(raw) < 1 + cc.XWING_CT + 12 + 16:
            return None
        ct, nonce, box = raw[1:1 + cc.XWING_CT], raw[1 + cc.XWING_CT:13 + cc.XWING_CT], raw[13 + cc.XWING_CT:]
        ss = cc.xwing_decaps(ct, cc.from_b64url(c["seed"], 32))
        key = cc._c.hkdf(ss, b"osyr-call ring v1" + ct, 32)
        pt = json.loads(cc._c._decrypt(key, nonce, box[:-16], box[-16:], bytes([RING_TAG]) + ct))
        if abs((now or time.time()) - int(pt["t"])) > RING_MAX_AGE:
            return None
        return {"s": cc.parse_link(pt["s"]), "t": int(pt["t"]), "card": str(pt.get("card") or "")}
    except Exception:  # noqa: BLE001 (a ring that does not open is somebody else's or forged: ignored)
        return None


def name_of_card(card_text):
    """The contact whose saved card is this one (the caller's name comes from the person's own contacts)."""
    want = parse_card(card_text)
    if not want:
        return ""
    cards = {}
    try:
        with open(store.cards_file()) as f:
            cards = json.load(f)
    except (OSError, ValueError):
        pass
    for name, text in (cards.items() if isinstance(cards, dict) else []):
        got = parse_card(text)
        if got and got["pk"] == want["pk"]:
            return str(name)[:60]
    return ""


# --- Emoji of the check code -------------------------------------------------------------------------

def emoji_names(indexes, language=None):
    """[(emoji, name in the language)] for the 4 indexes of the check code (names from the page's i18n.json)."""
    language = language or lang()
    names = {}
    for base in (os.path.join(os.path.dirname(os.path.abspath(__file__)), *[".."] * 4, "share", "osyr", "call"),
                 "/usr/share/osyr/call"):
        try:
            with open(os.path.join(base, "i18n.json"), encoding="utf-8") as f:
                names = json.load(f).get("emoji") or []
            break
        except (OSError, ValueError):
            continue
    out = []
    for i in indexes:
        g, n = cc.SAS_EMOJI[i]
        try:
            n = names[i]["n"].get(language) or n
        except (IndexError, KeyError, TypeError, AttributeError):
            pass
        out.append((g, n))
    return out


# --- A running call ------------------------------------------------------------------------------------

class Helper:
    """The media helper process, spoken to in JSON lines (plan 7.4)."""

    def __init__(self, command, on_event, err_path=None):
        self.on_event = on_event
        err = open(err_path, "ab") if err_path else subprocess.DEVNULL
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                     close_fds=True)
        if err_path:
            err.close()
        self.lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, dict):
                self.on_event(ev)
        self.on_event({"ev": "ended", "eof": True})

    def send(self, obj):
        try:
            with self.lock:
                self.proc.stdin.write((json.dumps(obj, separators=(",", ":")) + "\n").encode())
                self.proc.stdin.flush()
        except (OSError, ValueError):
            return False
        return True

    def stop(self):
        self.send({"op": "stop"})
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.terminate()   # (our own child, by its handle)
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class Session:
    """One private call, as side "a" (the one who made the link or rang) or "b" (the guest / the one rung).

    run() returns when the call is over; the reason is in .reason (a fixed word, also the trace's code)."""

    def __init__(self, side, secret, cap=None, name="", server=None, helper=None, run=None, notice=None,
                 start_time=None, stun=None):
        self.side, self.other = side, ("b" if side == "a" else "a")
        self.secret, self.cap, self.name = secret, cap, name
        self.server = server or Server()
        self.helper_cmd = helper
        self.run_dir = run or store.run_dir()
        self.notice = notice or (lambda title, body, tag: notify.send(title, body, "critical", 60000, replace=tag))
        self.stun = stun or settings()["stun"]
        self.link = cc.derive_link(secret)
        self.room = self.link["room"].hex()
        self.hs = cc.Caller(secret, CAPS) if side == "a" else cc.Guest(secret, CAPS)
        self.after = 0
        self.seq = 0
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.reason = None
        self.state = "calling"
        self.muted = False
        self.helper = None
        self.sealed_ready = False
        self.connected_at = None
        self.stats = {}
        self.started = time.time()
        self.code = None
        self.answered = False
        self.guard_timer = None

    # state file (for the bar, Talk, osyr call status); never the link, the secret or an address
    def write_state(self):
        c = {"state": self.state, "peer": self.name or "guest", "kind": "private", "muted": self.muted,
             "seconds": int(time.time() - self.connected_at) if self.connected_at else 0}
        try:
            store.private_dir(self.run_dir)
            store.write_private(store.private_state_file(self.run_dir),
                                json.dumps({"pid": os.getpid(), "call": c, "code": self.code}))
        except OSError:
            pass

    def trace(self, event, code=None, detail=None):
        trace.record("call private", event, code, time.time() - self.started, detail)

    # server
    def _post(self, blob):
        with self.lock:
            self.seq += 1
            r = self.server.call("room.send", room=self.room, side=self.side, cap=self.cap, seq=self.seq,
                                 blob=base64.b64encode(blob).decode())
        if r.get("r") != "ok":
            raise ServerError("gone")

    def _send_handshake(self, msg):
        self._post(b"\x01" + json.dumps(msg, separators=(",", ":")).encode())

    def _send_signal(self, payload):
        with self.lock:   # (the counter and the order of sealed messages go together)
            m = self.hs.seal_signal(payload)
            self.seq += 1
            box = cc.from_b64url(m["box"])
            blob = b"\x02" + int(m["n"]).to_bytes(4, "big") + box
            r = self.server.call("room.send", room=self.room, side=self.side, cap=self.cap, seq=self.seq,
                                 blob=base64.b64encode(blob).decode())
        if r.get("r") != "ok":
            raise ServerError("gone")

    def start_helper(self):
        if self.helper_cmd is None:
            raise FileNotFoundError("no helper")
        os.makedirs(self.run_dir, mode=0o700, exist_ok=True)
        self.helper = Helper(self.helper_cmd, self.on_helper, os.path.join(self.run_dir, "rtc.err"))
        k = self.hs.media_keys()
        self.helper.send({"op": "start", "role": "offer" if self.side == "a" else "answer", "codec": "opus",
                          "stun": self.stun,
                          "keys": {d: {"key": k[d]["key"].hex(), "salt": k[d]["salt"].hex()} for d in ("send", "recv")}})

    # blobs from the other side
    def on_blob(self, b):
        if not b:
            raise cc.NotSecure("empty")
        if b[0] == 1:
            if self.sealed_ready:
                raise cc.NotSecure("handshake after keys")
            out = self.hs.receive(json.loads(b[1:]))
            for m in out:
                self._send_handshake(m)
            if self.hs.ready:
                self.on_ready()
        elif b[0] == 2 and len(b) > 5:
            if not self.sealed_ready:
                raise cc.NotSecure("sealed before keys")
            m = {"t": "sealed", "n": int.from_bytes(b[1:5], "big"), "box": cc.b64url(b[5:])}
            self.on_signal(json.loads(self.hs.open_signal(m)))
        else:
            raise cc.NotSecure("unknown message")

    def on_ready(self):
        self.sealed_ready = True
        self.code = list(self.hs.sas_indexes)
        self.state = "calling"
        self.write_state()
        shown = " ".join(g for g, _ in emoji_names(self.code))
        spoken = ", ".join(n for _, n in emoji_names(self.code))
        self.notice(words("n_code"), words("n_code_body", code=f"{shown} ({spoken})"), "osyr-call-private")
        self.start_helper()
        self.trace("handshake", "OK")

    def on_signal(self, m):
        t = m.get("t")
        if t == "bye":
            return self.finish("ended_other")
        if not self.helper:
            raise cc.NotSecure("signalling before the helper")
        if t == "sdp" and isinstance(m.get("d"), dict):
            self.helper.send({"op": "sdp", "type": m["d"].get("type"), "sdp": m["d"].get("sdp")})
        elif t == "ice" and isinstance(m.get("c"), dict) and m["c"].get("candidate"):
            self.helper.send({"op": "ice", "candidate": m["c"]["candidate"], "mid": str(m["c"].get("sdpMid") or "0")})

    # events of the helper
    def on_helper(self, ev):
        kind = ev.get("ev")
        try:
            if kind == "sdp":
                self._send_signal({"t": "sdp", "d": {"type": ev.get("type"), "sdp": ev.get("sdp")}})
            elif kind == "ice":
                self._send_signal({"t": "ice", "c": {"candidate": ev.get("candidate"), "sdpMid": ev.get("mid") or "0",
                                                     "sdpMLineIndex": 0}})
            elif kind == "state":
                s = ev.get("state")
                if s == "connected" and not self.connected_at:
                    self.connected_at = time.time()
                    self.state, self.answered = "active", True
                    self.write_state()
                    self.guard_timer = threading.Timer(GUARD_SECONDS, self.guard)
                    self.guard_timer.daemon = True
                    self.guard_timer.start()
                    self.trace("connected", "OK")
                elif s == "failed":
                    self.finish("ICE_FAILED")
            elif kind == "stats":
                self.stats = {k: ev.get(k) for k in ("sealed", "opened", "dropped")}
            elif kind == "error":
                code = str(ev.get("code") or "INTERNAL")
                self.finish(code if re.fullmatch(r"[A-Z_]{3,24}", code) else "INTERNAL")
            elif kind == "ended":
                self.finish("ended_other" if self.state == "active" else "HELPER_ENDED")
        except (ServerError, cc.NotSecure):
            self.finish("NOT_SECURE")

    def guard(self):
        """Plan 4.3.1: the call stops unless frames really are sealed and the other side's arrive."""
        if self.done.is_set():
            return
        st = self.stats
        if not ((st.get("sealed") or 0) >= GUARD_SEALED and (st.get("opened") or 0) + (st.get("dropped") or 0) >= 1):
            self.finish("NOT_PRIVATE")

    # control (osyr call hangup / mute / status)
    def handle(self, op, **kw):
        if op == "hangup":
            self.finish("ended")
            return {"ok": True}
        if op == "mute":
            on = kw.get("state")
            self.muted = (not self.muted) if on is None else (on == "on")
            if self.helper:
                self.helper.send({"op": "mute", "on": self.muted})
            self.write_state()
            return {"ok": True, "data": {"muted": self.muted}}
        if op == "status":
            return {"ok": True, "data": {"call": {"state": self.state, "peer": self.name or "guest", "kind": "private",
                                                  "muted": self.muted}}}
        return {"ok": False, "code": "CALL_NO_CALL"}

    def finish(self, reason):
        if self.done.is_set():
            return
        self.reason = reason
        self.done.set()
        if self.guard_timer:
            self.guard_timer.cancel()
        threading.Thread(target=self._shutdown, daemon=True).start()

    def _shutdown(self):
        try:
            if self.sealed_ready and self.reason not in ("ended_other",):
                try:
                    self._send_signal({"t": "bye"})
                except (ServerError, cc.NotSecure):
                    pass
            if self.helper:
                self.helper.stop()
            if self.cap:
                try:
                    self.server.call("room.end", timeout=5, room=self.room, cap=self.cap)
                except ServerError:
                    pass
        finally:
            self.state = "ended"
            self.shut = True
            self.write_state()

    # the loop
    def poll(self):
        fails = 0
        while not self.done.is_set():
            try:
                r = self.server.call("room.recv", room=self.room, side=self.side, cap=self.cap, after=self.after)
                fails = 0
            except ServerError:
                fails += 1
                if fails > 4:
                    return self.finish("NO_NETWORK")
                time.sleep(min(fails, 3))
                continue
            if r.get("r") != "ok":
                return self.finish("ended_other" if self.state == "active" else ("EXPIRED" if self.side == "a" else "GONE"))
            try:
                for m in r.get("msgs") or []:
                    self.after = max(self.after, int(m["n"]))
                    self.on_blob(base64.b64decode(m["blob"]))
                    if self.done.is_set():
                        return
            except (cc.NotSecure, ValueError, KeyError, TypeError):
                return self.finish("NOT_SECURE")
            except ServerError:
                return self.finish("NO_NETWORK")
            except FileNotFoundError:
                return self.finish("NO_HELPER")
            if r.get("ended") and not r.get("msgs"):
                return self.finish("ended_other")

    def run(self):
        self.shut = False
        try:
            if self.side == "b":
                r = self.server.call("room.join", room=self.room, join=self.link["join"].hex())
                if r.get("r") != "ok" or not HEX32.fullmatch(str(r.get("cap"))):
                    self.trace("fail", "GONE")
                    self.reason = "GONE"
                    self.state = "ended"
                    self.write_state()
                    return self.reason
                self.cap = r["cap"]
                self._send_handshake(self.hs.commit_message())
            self.write_state()
            t = threading.Thread(target=self.poll, daemon=True)
            t.start()
            self.done.wait()
            for _ in range(100):   # (the shutdown thread: bye, helper, room.end)
                if self.shut:
                    break
                time.sleep(0.05)
        except ServerError:
            self.reason = self.reason or "NO_NETWORK"
            self.done.set()
        finally:
            self.write_state()
            self.close_out()
        return self.reason

    def close_out(self):
        seconds = int(time.time() - self.connected_at) if self.connected_at else 0
        ok = self.reason in ("ended", "ended_other")
        self.trace("ended" if ok else "fail", self.reason, f"sealed {self.stats.get('sealed')} opened {self.stats.get('opened')} "
                   f"dropped {self.stats.get('dropped')}" if self.stats else None)
        store.add_history({"t": store.now(), "dir": "out" if self.side == "a" else "in", "peer": "private",
                           "name": self.name, "answered": self.answered, "seconds": seconds, "kind": "private"})
        if not ok:
            self.notice(words("n_fail"), self.reason or "", "osyr-call-private")
        else:
            self.notice(words("n_end"), "", "osyr-call-private")


# --- The control socket ----------------------------------------------------------------------------------

class Control:
    """A Unix socket (0600, in the 0700 runtime folder) for osyr call answer | hangup | mute | status."""

    def __init__(self, handler, run=None):
        self.handler = handler
        self.run = run or store.run_dir()
        store.private_dir(self.run)
        self.path = store.private_socket(self.run)
        try:
            os.unlink(self.path)
        except OSError:
            pass
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old = os.umask(0o177)
        try:
            self.srv.bind(self.path)
        finally:
            os.umask(old)
        self.srv.listen(4)
        self.stopped = False
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while not self.stopped:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn):
        try:
            conn.settimeout(5)
            data = b""
            while not data.endswith(b"\n") and len(data) < 4096:
                chunk = conn.recv(1024)
                if not chunk:
                    break
                data += chunk
            req = json.loads(data or b"{}")
            res = self.handler(str(req.get("op")), **{k: v for k, v in req.items() if k != "op"})
            conn.sendall((json.dumps(res) + "\n").encode())
        except (OSError, ValueError, TypeError):
            pass
        finally:
            conn.close()

    def close(self):
        self.stopped = True
        try:
            self.srv.close()
            os.unlink(self.path)
        except OSError:
            pass


def request(op, run=None, **kw):
    """Asks the running private call (or listener) to do something; None when there is none."""
    path = store.private_socket(run)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(8)
        s.connect(path)
        s.sendall((json.dumps(dict(op=op, **kw)) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
        return json.loads(data)
    except (OSError, ValueError):
        return None
    finally:
        s.close()


def private_pid(run=None):
    """The pid of a live private call or listener, from its state file (None when there is none)."""
    pid = store.read_private(run).get("pid")
    if not isinstance(pid, int):
        return None
    try:
        os.kill(pid, 0)
    except OSError:
        return None
    return pid


# --- The listener (rings) ----------------------------------------------------------------------------------

class Listener:
    """Waits on the person's mailbox; a ring shows a notice and waits for `osyr call answer`."""

    def __init__(self, server=None, helper=None, run=None, notice=None, card=None, answer_s=RING_ANSWER_S):
        self.server = server or Server()
        self.helper, self.run_dir = helper, run or store.run_dir()
        self.notice = notice or (lambda title, body, tag: notify.send(title, body, "critical", 60000, replace=tag))
        self.card = card or card_load()
        self.answer_s = answer_s
        self.after = 0
        self.stop = threading.Event()
        self.pending = None      # {"s", "name"} while it rings
        self.answer = threading.Event()
        self.refuse = threading.Event()
        self.session = None
        self.control = None
        self.rings_seen = 0

    def handle(self, op, **kw):
        if self.session is not None:
            return self.session.handle(op, **kw)
        if self.pending is not None:
            if op == "answer":
                self.answer.set()
                return {"ok": True}
            if op == "hangup":
                self.refuse.set()
                return {"ok": True}
            if op == "status":
                return {"ok": True, "data": {"call": {"state": "ringing", "peer": self.pending["name"], "kind": "private"}}}
        if op == "answer":
            return {"ok": False, "code": "CALL_NOTHING_RINGING"}
        return {"ok": False, "code": "CALL_NO_CALL"}

    def write_idle(self):
        try:
            store.private_dir(self.run_dir)
            call = {"state": "ringing", "peer": self.pending["name"], "kind": "private"} if self.pending else None
            store.write_private(store.private_state_file(self.run_dir), json.dumps({"pid": os.getpid(), "call": call, "listener": True}))
        except OSError:
            pass

    def one_round(self):
        """One long poll; returns how many rings were handled."""
        r = self.server.call("box.wait", box=self.card["box"], key=self.card["key"], after=self.after)
        if r.get("r") == "gone":
            open_box(self.server, self.card)
            return 0
        if r.get("r") != "ok":
            raise ServerError("bad")
        n = 0
        for ring in r.get("rings") or []:
            self.after = max(self.after, int(ring["n"]))
            info = ring_open(self.card, ring["blob"])
            if info is None:
                trace.record("call private", "ring", "IGNORED")
                continue
            self.rings_seen += 1
            n += 1
            self.ring(info)
        return n

    def ring(self, info):
        name = name_of_card(info["card"]) if info["card"] else ""
        shown = name or words("unknown")
        self.pending = {"s": info["s"], "name": name}
        self.answer.clear()
        self.refuse.clear()
        self.write_idle()
        self.notice(words("n_in", who=shown), words("n_in_keys"), "osyr-call-private")
        trace.record("call private", "ring", "OK", None, "known" if name else "unknown")
        end = time.time() + self.answer_s
        while time.time() < end and not (self.answer.is_set() or self.refuse.is_set() or self.stop.is_set()):
            time.sleep(0.05)
        pending, self.pending = self.pending, None
        if not self.answer.is_set():
            store.add_history({"t": store.now(), "dir": "in", "peer": "private", "name": name, "answered": False,
                               "seconds": 0, "kind": "private"})
            trace.record("call private", "ring", "MISSED" if not self.refuse.is_set() else "REFUSED")
            self.write_idle()
            return
        self.session = Session("b", pending["s"], name=name, server=self.server, helper=self.helper, run=self.run_dir,
                               notice=self.notice)
        try:
            self.session.run()
        finally:
            self.session = None
            self.write_idle()

    def run_forever(self):
        self.control = Control(self.handle, self.run_dir)
        self.write_idle()
        fails = 0
        try:
            open_box(self.server, self.card)
            while not self.stop.is_set():
                try:
                    self.one_round()
                    fails = 0
                except ServerError:
                    fails += 1
                    trace.record("call private", "listen", "NO_NETWORK")
                    self.stop.wait(min(60, 2 ** min(fails, 6)))
        finally:
            self.control.close()
            try:
                os.unlink(store.private_state_file(self.run_dir))
            except OSError:
                pass


# --- Entry of the detached process (started by the commands) -----------------------------------------------

def _main_session():
    """The session process (privatecli.start_session runs this): the job as JSON on stdin ({side, secret, cap, name}); the secret never
    appears in a command line."""
    job = json.loads(sys.stdin.read())
    secret = cc.from_b64url(job["secret"], 32)
    sess = Session(job.get("side", "a"), secret, cap=job.get("cap"), name=job.get("name", ""),
                   helper=helper_command(), server=Server(job.get("server")))
    ctl = Control(sess.handle)
    import signal
    signal.signal(signal.SIGTERM, lambda *_: sess.finish("ended"))
    if sess.side == "a":
        sess.notice(words("n_wait"), "", "osyr-call-private")
    try:
        sess.run()
    finally:
        ctl.close()
    return 0


def _main_listen():
    c = card_load()
    if c is None:
        print("No call card yet: run osyr call card", file=sys.stderr)
        return 1
    import signal
    lst = Listener(helper=helper_command(), card=c)
    signal.signal(signal.SIGTERM, lambda *_: lst.stop.set())
    lst.run_forever()
    return 0
