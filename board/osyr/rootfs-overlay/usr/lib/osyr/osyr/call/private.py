"""Private calls: no phone number, no account (docs/CALLS-PLAN.md, 5 and 7.5).

    osyr call private <contact> [--mail | --ring]   a link by mail (or a ring on their OSYR), then the call
    osyr call link [--ttl N]                        a link for the person to send themself
    osyr call card [save <name> <card>]             the person's call card (for OSYR-to-OSYR ringing)
    osyr call listen                                wait for rings (opt-in service: osyr-call-ring.service)

The handshake (X-Wing key agreement, check code, sealed signalling) runs here, in Python, on callcrypto.py: the same
bytes as the page a guest opens in a browser. Only the media (WebRTC, Opus, sealing each frame) is the helper's
(`osyr-call-rtc`, driven by osyr/call/rtc.py over its JSON-lines protocol: plan 7.4, 7.5). The server only introduces the two sides.

What the assistant may know: that a private call to a contact was started, ended or failed (a code). Never the link,
its secret, the check code, an address, a name or an id: the command sends the mail itself, results and traces
carry none of them, and the link or the card is shown only to a person at a terminal (and put in the clipboard).
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

from .. import notify, trace
from . import callcrypto as cc
from . import rtc
from . import contacts as ct
from . import store
from . import trust

DEFAULT_SERVER = "https://call.ccmai.org/api/v1"
DEFAULT_STUN = ["stun:stun.cloudflare.com:3478"]
DEFAULT_TTL = 3600   # (the server's MAX_TTL too)
POW_BITS = 16
POW_PREFIX = b"osyr-call pow v1"
HELPER = "osyr-call-rtc"
CAPS = "codec=opus"   # (nothing in the clear about this side: plan 7.3, finding 5)
RING_MAX_AGE = 3600
RING_SKEW = 120        # seconds a ring may seem to come from the future (two clocks)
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
           "unproven": '{who} (aún sin comprobar que es su clave)', "unknown": "alguien que no está en tus contactos", "n_fail": "La llamada privada no se pudo hacer",
           "n_end": "Llamada privada terminada", "ended": "Llamada privada terminada.",
           "win_title": "Llamada privada", "win_code": "Código de comprobación (decidlo en voz alta; si no coincide, cuelga)",
           "win_keys": "h + Intro: colgar · m + Intro: silenciar", "win_wait": "Esperando…", "win_on": "En llamada",
           "no_helper": "Este equipo aún no tiene el programa de voz de las llamadas privadas.",
           "link_in_clip": "El enlace está en el portapapeles; envíalo tú por el medio que prefieras.",
           "card_in_clip": "La tarjeta está en el portapapeles; pásala a quien quieras que te llame.",
           "n_verified": 'Llamada privada · contacto verificado',
           "n_verified_body": '{who} tiene la misma clave de seguridad que cuando comparasteis los dibujos: no hace falta compararlos.',
           "n_changed": 'Atención: la clave de seguridad de {who} ha cambiado',
           "n_changed_body": 'La clave de seguridad de este contacto ha cambiado: comparad los dibujos antes de hablar: {code}. Si no coinciden, cuelga.',
           "win_verified": '✓ Contacto verificado: la misma clave de seguridad que cuando comparasteis los dibujos.',
           "win_changed": '⚠ La clave de seguridad de este contacto ha cambiado: comparad los dibujos antes de hablar.',
           "win_ask": '¿Los mismos dibujos en las dos pantallas? s + Intro: sí, recordar este contacto como verificado · n + Intro: no, colgar',
           "say_code": 'Código de comprobación: {code}.',
           "say_verified": 'Contacto verificado.',
           "say_changed": 'Atención: la clave de seguridad de este contacto ha cambiado. Comparad los dibujos antes de hablar: {code}.',
           "identity_fail": 'El otro lado no pudo demostrar que es {who}: la llamada se ha cortado.'},
    "en": {"q_mail": "Send a private call link to {who} ({addr}) by mail? Only they open it; the call is end-to-end encrypted.",
           "q_ring": "Ring {who}'s OSYR with a private call?",
           "subject": "An invitation to a private call",
           "body": "Hi,\n\nI would like to talk with you in a private voice call, end-to-end encrypted. Open this link in your browser "
                   "(phone or computer), press \"Start\" and talk:\n\n{link}\n\nThe link works for one person only. Both screens "
                   "show 4 pictures: say them out loud to each other; if they differ, hang up.\n",
           "n_wait": "Private call: waiting for the link to be opened", "n_code": "Private call · check code",
           "n_code_body": "Say these 4 pictures to each other: {code}. If they differ, hang up.",
           "n_in": "Private call from {who}", "n_in_keys": "Super+Alt+A answers · Super+Alt+H refuses",
           "unproven": '{who} (not yet proven to be their key)', "unknown": "someone who is not in your contacts", "n_fail": "The private call could not be made",
           "n_end": "Private call ended", "ended": "Private call ended.",
           "win_title": "Private call", "win_code": "Check code (say it out loud; if it differs, hang up)",
           "win_keys": "h + Enter: hang up · m + Enter: mute", "win_wait": "Waiting…", "win_on": "In a call",
           "no_helper": "This computer does not have the private-call voice program yet.",
           "link_in_clip": "The link is in the clipboard; send it yourself in whatever way you like.",
           "card_in_clip": "The card is in the clipboard; give it to whoever should be able to ring you.",
           "n_verified": 'Private call · verified contact',
           "n_verified_body": '{who} has the same security key as when you compared the emoji: no need to compare them.',
           "n_changed": "Warning: {who}'s security key changed",
           "n_changed_body": "This contact's security key changed — compare the emoji before talking: {code}. If they differ, hang up.",
           "win_verified": '✓ Verified contact: the same security key as when you compared the emoji.',
           "win_changed": "⚠ This contact's security key changed — compare the emoji before talking.",
           "win_ask": 'Same emoji on both screens? y + Enter: yes, remember this contact as verified · n + Enter: no, hang up',
           "say_code": 'Check code: {code}.',
           "say_verified": 'Verified contact.',
           "say_changed": "Warning: this contact's security key changed. Compare the emoji before talking: {code}.",
           "identity_fail": 'The other side could not prove it is {who}: the call was ended.'},
    "fr": {"q_mail": "Envoyer par courrier un lien d'appel privé à {who} ({addr}) ? Seule cette personne l'ouvre ; l'appel est chiffré de bout en bout.",
           "q_ring": "Faire sonner l'appel privé sur l'OSYR de {who} ?",
           "subject": "Invitation à un appel privé",
           "body": "Bonjour,\n\nJe voudrais te parler dans un appel vocal privé, chiffré de bout en bout. Ouvre ce lien dans ton navigateur "
                   "(téléphone ou ordinateur), appuie sur « Démarrer » et parle :\n\n{link}\n\nLe lien ne sert qu'à une personne. Les deux "
                   "écrans montrent 4 images : dites-les à voix haute ; si elles diffèrent, raccroche.\n",
           "n_wait": "Appel privé : en attente que le lien soit ouvert", "n_code": "Appel privé · code de vérification",
           "n_code_body": "Dites-vous ces 4 images : {code}. Si elles diffèrent, raccrochez.",
           "n_in": "Appel privé de {who}", "n_in_keys": "Super+Alt+A répond · Super+Alt+H refuse",
           "unproven": '{who} (clé pas encore prouvée)', "unknown": "quelqu'un qui n'est pas dans tes contacts", "n_fail": "L'appel privé n'a pas pu être passé",
           "n_end": "Appel privé terminé", "ended": "Appel privé terminé.",
           "win_title": "Appel privé", "win_code": "Code de vérification (dites-le à voix haute ; s'il diffère, raccrochez)",
           "win_keys": "h + Entrée : raccrocher · m + Entrée : couper le micro", "win_wait": "En attente…", "win_on": "En appel",
           "no_helper": "Cet ordinateur n'a pas encore le programme vocal des appels privés.",
           "link_in_clip": "Le lien est dans le presse-papiers ; envoie-le toi-même comme tu veux.",
           "card_in_clip": "La carte est dans le presse-papiers ; donne-la à qui doit pouvoir t'appeler.",
           "n_verified": 'Appel privé · contact vérifié',
           "n_verified_body": '{who} a la même clé de sécurité que lorsque vous avez comparé les images : inutile de les comparer.',
           "n_changed": 'Attention : la clé de sécurité de {who} a changé',
           "n_changed_body": 'La clé de sécurité de ce contact a changé — comparez les images avant de parler : {code}. Si elles diffèrent, raccrochez.',
           "win_verified": '✓ Contact vérifié : la même clé de sécurité que lorsque vous avez comparé les images.',
           "win_changed": '⚠ La clé de sécurité de ce contact a changé — comparez les images avant de parler.',
           "win_ask": 'Les mêmes images sur les deux écrans ? o + Entrée : oui, retenir ce contact comme vérifié · n + Entrée : non, raccrocher',
           "say_code": 'Code de vérification : {code}.',
           "say_verified": 'Contact vérifié.',
           "say_changed": 'Attention : la clé de sécurité de ce contact a changé. Comparez les images avant de parler : {code}.',
           "identity_fail": "L'autre côté n'a pas pu prouver qu'il est {who} : l'appel a été coupé."},
    "ca": {"q_mail": "Enviar per correu un enllaç de trucada privada a {who} ({addr})? Només aquesta persona l'obre; la trucada va xifrada.",
           "q_ring": "Fer sonar la trucada privada a l'OSYR de {who}?",
           "subject": "Et convido a una trucada privada",
           "body": "Hola,\n\nEt convido a una trucada de veu privada, xifrada d'extrem a extrem. Obre aquest enllaç al navegador "
                   "(mòbil o ordinador), prem «Comença» i parla:\n\n{link}\n\nL'enllaç serveix per a una sola persona. A les dues "
                   "pantalles apareixeran 4 dibuixos: digueu-los en veu alta; si no coincideixen, penja.\n",
           "n_wait": "Trucada privada: esperant que s'obri l'enllaç", "n_code": "Trucada privada · codi de comprovació",
           "n_code_body": "Digueu-vos aquests 4 dibuixos: {code}. Si no coincideixen, penjeu.",
           "n_in": "Trucada privada de {who}", "n_in_keys": "Super+Alt+A contesta · Super+Alt+H rebutja",
           "unproven": '{who} (encara sense comprovar que és la seva clau)', "unknown": "algú que no és als teus contactes", "n_fail": "La trucada privada no s'ha pogut fer",
           "n_end": "Trucada privada acabada", "ended": "Trucada privada acabada.",
           "win_title": "Trucada privada", "win_code": "Codi de comprovació (digueu-lo en veu alta; si no coincideix, penja)",
           "win_keys": "h + Retorn: penjar · m + Retorn: silenciar", "win_wait": "Esperant…", "win_on": "En trucada",
           "no_helper": "Aquest equip encara no té el programa de veu de les trucades privades.",
           "link_in_clip": "L'enllaç és al porta-retalls; envia'l tu pel mitjà que vulguis.",
           "card_in_clip": "La targeta és al porta-retalls; dona-la a qui t'hagi de poder trucar.",
           "n_verified": 'Trucada privada · contacte verificat',
           "n_verified_body": '{who} té la mateixa clau de seguretat que quan vau comparar els dibuixos: no cal comparar-los.',
           "n_changed": 'Atenció: la clau de seguretat de {who} ha canviat',
           "n_changed_body": "La clau de seguretat d'aquest contacte ha canviat: compareu els dibuixos abans de parlar: {code}. Si no coincideixen, penja.",
           "win_verified": '✓ Contacte verificat: la mateixa clau de seguretat que quan vau comparar els dibuixos.',
           "win_changed": "⚠ La clau de seguretat d'aquest contacte ha canviat: compareu els dibuixos abans de parlar.",
           "win_ask": 'Els mateixos dibuixos a les dues pantalles? s + Retorn: sí, recordar aquest contacte com a verificat · n + Retorn: no, penjar',
           "say_code": 'Codi de comprovació: {code}.',
           "say_verified": 'Contacte verificat.',
           "say_changed": "Atenció: la clau de seguretat d'aquest contacte ha canviat. Compareu els dibuixos abans de parlar: {code}.",
           "identity_fail": "L'altre costat no ha pogut demostrar que és {who}: la trucada s'ha tallat."},
    "de": {"q_mail": "Einen Link zu einem privaten Anruf per Mail an {who} ({addr}) senden? Nur diese Person öffnet ihn; der Anruf ist Ende-zu-Ende-verschlüsselt.",
           "q_ring": "Den privaten Anruf auf dem OSYR von {who} klingeln lassen?",
           "subject": "Einladung zu einem privaten Anruf",
           "body": "Hallo,\n\nich möchte mit dir in einem privaten, Ende-zu-Ende-verschlüsselten Sprachanruf sprechen. Öffne diesen Link in deinem Browser "
                   "(Handy oder Computer), tippe auf „Start“ und sprich:\n\n{link}\n\nDer Link gilt nur für eine Person. Beide "
                   "Bildschirme zeigen 4 Bilder: Sagt sie euch laut; wenn sie sich unterscheiden, leg auf.\n",
           "n_wait": "Privater Anruf: warte, bis der Link geöffnet wird", "n_code": "Privater Anruf · Prüfcode",
           "n_code_body": "Sagt euch diese 4 Bilder: {code}. Wenn sie sich unterscheiden, legt auf.",
           "n_in": "Privater Anruf von {who}", "n_in_keys": "Super+Alt+A nimmt ab · Super+Alt+H lehnt ab",
           "unproven": '{who} (Schlüssel noch nicht bestätigt)', "unknown": "jemand, der nicht in deinen Kontakten ist", "n_fail": "Der private Anruf kam nicht zustande",
           "n_end": "Privater Anruf beendet", "ended": "Privater Anruf beendet.",
           "win_title": "Privater Anruf", "win_code": "Prüfcode (laut sagen; wenn er sich unterscheidet, auflegen)",
           "win_keys": "h + Eingabe: auflegen · m + Eingabe: stumm", "win_wait": "Warte…", "win_on": "Im Gespräch",
           "no_helper": "Dieser Computer hat das Sprachprogramm für private Anrufe noch nicht.",
           "link_in_clip": "Der Link liegt in der Zwischenablage; schick ihn selbst, wie du möchtest.",
           "card_in_clip": "Die Karte liegt in der Zwischenablage; gib sie dem, der dich anrufen können soll.",
           "n_verified": 'Privater Anruf · verifizierter Kontakt',
           "n_verified_body": '{who} hat denselben Sicherheitsschlüssel wie beim Vergleich der Bilder: kein Vergleich nötig.',
           "n_changed": 'Achtung: der Sicherheitsschlüssel von {who} hat sich geändert',
           "n_changed_body": 'Der Sicherheitsschlüssel dieses Kontakts hat sich geändert — vergleicht die Bilder, bevor ihr sprecht: {code}. Wenn sie sich unterscheiden, leg auf.',
           "win_verified": '✓ Verifizierter Kontakt: derselbe Sicherheitsschlüssel wie beim Vergleich der Bilder.',
           "win_changed": '⚠ Der Sicherheitsschlüssel dieses Kontakts hat sich geändert — vergleicht die Bilder, bevor ihr sprecht.',
           "win_ask": 'Dieselben Bilder auf beiden Bildschirmen? j + Eingabe: ja, diesen Kontakt als verifiziert merken · n + Eingabe: nein, auflegen',
           "say_code": 'Prüfcode: {code}.',
           "say_verified": 'Verifizierter Kontakt.',
           "say_changed": 'Achtung: der Sicherheitsschlüssel dieses Kontakts hat sich geändert. Vergleicht die Bilder, bevor ihr sprecht: {code}.',
           "identity_fail": 'Die andere Seite konnte nicht beweisen, dass sie {who} ist: der Anruf wurde beendet.'},
    "it": {"q_mail": "Inviare per posta un link di chiamata privata a {who} ({addr})? Solo questa persona lo apre; la chiamata è cifrata end-to-end.",
           "q_ring": "Far squillare la chiamata privata sull'OSYR di {who}?",
           "subject": "Invito a una chiamata privata",
           "body": "Ciao,\n\nvorrei parlare con te in una chiamata vocale privata, cifrata end-to-end. Apri questo link nel browser "
                   "(telefono o computer), premi «Inizia» e parla:\n\n{link}\n\nIl link vale per una sola persona. Su entrambi gli "
                   "schermi compaiono 4 immagini: ditele ad alta voce; se sono diverse, riaggancia.\n",
           "n_wait": "Chiamata privata: in attesa che il link sia aperto", "n_code": "Chiamata privata · codice di verifica",
           "n_code_body": "Ditevi queste 4 immagini: {code}. Se sono diverse, riagganciate.",
           "n_in": "Chiamata privata da {who}", "n_in_keys": "Super+Alt+A risponde · Super+Alt+H rifiuta",
           "unproven": '{who} (chiave non ancora verificata)', "unknown": "qualcuno che non è nei tuoi contatti", "n_fail": "La chiamata privata non è riuscita",
           "n_end": "Chiamata privata terminata", "ended": "Chiamata privata terminata.",
           "win_title": "Chiamata privata", "win_code": "Codice di verifica (ditelo ad alta voce; se è diverso, riaggancia)",
           "win_keys": "h + Invio: riagganciare · m + Invio: silenzio", "win_wait": "In attesa…", "win_on": "In chiamata",
           "no_helper": "Questo computer non ha ancora il programma vocale delle chiamate private.",
           "link_in_clip": "Il link è negli appunti; mandalo tu nel modo che preferisci.",
           "card_in_clip": "La scheda è negli appunti; dalla a chi deve poterti chiamare.",
           "n_verified": 'Chiamata privata · contatto verificato',
           "n_verified_body": '{who} ha la stessa chiave di sicurezza di quando avete confrontato le immagini: non serve confrontarle.',
           "n_changed": 'Attenzione: la chiave di sicurezza di {who} è cambiata',
           "n_changed_body": 'La chiave di sicurezza di questo contatto è cambiata — confrontate le immagini prima di parlare: {code}. Se sono diverse, riaggancia.',
           "win_verified": '✓ Contatto verificato: la stessa chiave di sicurezza di quando avete confrontato le immagini.',
           "win_changed": '⚠ La chiave di sicurezza di questo contatto è cambiata — confrontate le immagini prima di parlare.',
           "win_ask": 'Le stesse immagini sui due schermi? s + Invio: sì, ricordare questo contatto come verificato · n + Invio: no, riagganciare',
           "say_code": 'Codice di verifica: {code}.',
           "say_verified": 'Contatto verificato.',
           "say_changed": 'Attenzione: la chiave di sicurezza di questo contatto è cambiata. Confrontate le immagini prima di parlare: {code}.',
           "identity_fail": "L'altra parte non ha potuto dimostrare di essere {who}: la chiamata è stata chiusa."},
    "pt": {"q_mail": "Enviar por correio uma ligação de chamada privada a {who} ({addr})? Só essa pessoa a abre; a chamada é cifrada de ponta a ponta.",
           "q_ring": "Fazer tocar a chamada privada no OSYR de {who}?",
           "subject": "Convite para uma chamada privada",
           "body": "Olá,\n\nqueria falar contigo numa chamada de voz privada, cifrada de ponta a ponta. Abre esta ligação no navegador "
                   "(telemóvel ou computador), carrega em «Começar» e fala:\n\n{link}\n\nA ligação serve só para uma pessoa. Nos dois "
                   "ecrãs aparecem 4 desenhos: dizei-os em voz alta; se forem diferentes, desliga.\n",
           "n_wait": "Chamada privada: à espera de que a ligação seja aberta", "n_code": "Chamada privada · código de verificação",
           "n_code_body": "Dizei estes 4 desenhos: {code}. Se forem diferentes, desligai.",
           "n_in": "Chamada privada de {who}", "n_in_keys": "Super+Alt+A atende · Super+Alt+H recusa",
           "unproven": '{who} (chave ainda não comprovada)', "unknown": "alguém que não está nos teus contactos", "n_fail": "A chamada privada não se pôde fazer",
           "n_end": "Chamada privada terminada", "ended": "Chamada privada terminada.",
           "win_title": "Chamada privada", "win_code": "Código de verificação (dizei-o em voz alta; se for diferente, desliga)",
           "win_keys": "h + Enter: desligar · m + Enter: silenciar", "win_wait": "À espera…", "win_on": "Em chamada",
           "no_helper": "Este computador ainda não tem o programa de voz das chamadas privadas.",
           "link_in_clip": "A ligação está na área de transferência; envia-a tu pelo meio que preferires.",
           "card_in_clip": "O cartão está na área de transferência; dá-o a quem deva poder ligar-te.",
           "n_verified": 'Chamada privada · contacto verificado',
           "n_verified_body": '{who} tem a mesma chave de segurança de quando compararam os desenhos: não é preciso compará-los.',
           "n_changed": 'Atenção: a chave de segurança de {who} mudou',
           "n_changed_body": 'A chave de segurança deste contacto mudou — comparai os desenhos antes de falar: {code}. Se forem diferentes, desliga.',
           "win_verified": '✓ Contacto verificado: a mesma chave de segurança de quando compararam os desenhos.',
           "win_changed": '⚠ A chave de segurança deste contacto mudou — comparai os desenhos antes de falar.',
           "win_ask": 'Os mesmos desenhos nos dois ecrãs? s + Enter: sim, lembrar este contacto como verificado · n + Enter: não, desligar',
           "say_code": 'Código de verificação: {code}.',
           "say_verified": 'Contacto verificado.',
           "say_changed": 'Atenção: a chave de segurança deste contacto mudou. Comparai os desenhos antes de falar: {code}.',
           "identity_fail": 'O outro lado não conseguiu provar que é {who}: a chamada foi cortada.'},
}


def lang():
    code = (os.environ.get("LANG") or "en")[:2]
    return code if code in WORDS else "en"


def words(key, **kw):
    s = WORDS[lang()][key]
    return s.format(**kw) if kw else s


# --- Settings -----------------------------------------------------------------------------------------

def settings():
    """{"server", "ttl", "stun", "say_code"}: ~/.config/osyr/call/private.json, OSYR_CALL_SERVER over the server.
    say_code (default on): the call window reads the 4 emoji aloud, on this computer only (osyr call say-code on|off)."""
    cfg = {"server": DEFAULT_SERVER, "ttl": DEFAULT_TTL, "stun": list(DEFAULT_STUN), "say_code": True}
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
            if isinstance(d.get("say_code"), bool):
                cfg["say_code"] = d["say_code"]
    except (OSError, ValueError):
        pass
    env = os.environ.get("OSYR_CALL_SERVER")
    if env:
        cfg["server"] = env.rstrip("/")
    return cfg


def set_say_code(on):
    """Turns reading the check code aloud on or off (kept in private.json with the other settings)."""
    path = os.path.join(store.conf_dir(), "private.json")
    try:
        with open(path) as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    d["say_code"] = bool(on)
    store.private_dir(store.conf_dir())
    store.write_private(path, json.dumps(d))


def say(text, language=None):
    """Reads a text aloud on this computer only (OSYR's own voice, Piper or espeak): never sent into the call by
    itself. Best effort: a voice that cannot start is traced by osyr/voice.py, and the call goes on."""
    try:
        from .. import voice
        voice.speak(text, language or lang())
    except Exception:  # noqa: BLE001 (no voice is no reason to end a call)
        trace.record("call private", "say", "VOICE_FAILED")


def verify_token(name, pid):
    """The token of the person's yes to "same emoji?" for the call of this process: from the secret salt of OSYR's
    runtime folder (which the assistant's tools cannot read), the contact and the call's pid."""
    return store.token("verify", "private", f"{ct.fold(name or '')}:{pid}")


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


def identity_for(peer_card_text, mine=None):
    """{"seed", "pk", "peer"} for rtc.Peer when this device has a card and the other side's card is known (an OSYR to
    OSYR ring), else None (a link call: the other side may be a browser, which has no long-term key)."""
    mine = mine if mine is not None else card_load()
    peer = parse_card(peer_card_text) if peer_card_text else None
    if not mine or not peer:
        return None
    seed = cc.from_b64url(mine["seed"], 32)
    return {"seed": seed, "pk": cc.xwing_keygen(seed), "peer": peer["pk"]}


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
        age = (now or time.time()) - int(pt["t"])
        if not -RING_SKEW <= age <= RING_MAX_AGE:   # (too old, or from the future beyond a clock's drift)
            return None
        return {"s": cc.parse_link(pt["s"]), "t": int(pt["t"]), "card": str(pt.get("card") or ""),
                "mark": hashlib.sha256(ct).hexdigest()}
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
# The room, the handshake, the sealed signalling and the helper's protocol are osyr/call/rtc.py's Peer (one
# implementation, also used by the helper's own tests); Session adds what the person and the assistant see.

REASONS = {"identity": "IDENTITY_FAILED", "hangup": "ended", "other": "ended_other", "not_secure": "NOT_SECURE", "no_frames": "NOT_PRIVATE",
           "ice_failed": "ICE_FAILED", "network": "NO_NETWORK", "limit": "LIMIT", "no_helper": "NO_HELPER",
           "audio": "NO_AUDIO", "helper": "HELPER_ENDED", "no_keys": "INTERNAL", "bad_input": "INTERNAL",
           "internal": "INTERNAL"}


class Session:
    """One private call, as side "a" (the one who made the link or rang) or "b" (the guest / the one rung).

    run() returns when the call is over; the reason is in .reason (a fixed word, also the trace's code)."""

    def __init__(self, side, secret, cap=None, name="", server=None, helper=None, run=None, notice=None,
                 start_time=None, stun=None, identity=None, speak=None):
        self.side = side
        self.cap, self.name = cap, name
        self.server = server or Server()
        self.helper_cmd = helper
        self.run_dir = run or store.run_dir()
        self.notice = notice or (lambda title, body, tag: notify.send(title, body, "critical", 60000, replace=tag))
        self.stun = stun or settings()["stun"]
        self.identity = identity
        self.peer = rtc.Peer(side, secret, self._api, self._start_helper, ice=self.stun, cap=cap, identity=identity)
        self.speak = speak if speak is not None else (say if settings()["say_code"] else (lambda *a: None))
        # None: no long-term keys (a link call); "pending": waiting for the other's proof; then "verified" (same key
        # as when the person confirmed the emoji), "changed" (another key: warn) or "new" (proven, not yet verified)
        self.trust = "pending" if identity else None
        self.used_tokens = set()
        self.room = self.peer.room
        self.reason = None
        self.state = "calling"
        self.muted = False
        self.connected_at = None
        self.stats = {}
        self.started = time.time()
        self.code = None
        self.answered = False

    @property
    def helper(self):
        return self.peer.helper

    def _api(self, op, **body):
        try:
            return self.server.call(op, timeout=5 if op == "room.end" else 35, **body)
        except ServerError as e:
            raise rtc.CallEnded("limit" if e.kind == "limit" else "network") from None

    def _start_helper(self):
        if self.helper_cmd is None:
            raise FileNotFoundError("no helper")
        store.private_dir(self.run_dir)
        return rtc.RtcHelper.from_command(self.helper_cmd, stderr=os.path.join(self.run_dir, "rtc.err"))

    # state file (for the bar, Talk, osyr call status); never the link, the secret or an address
    def write_state(self):
        c = {"state": self.state, "peer": self.name or "guest", "kind": "private", "muted": self.muted,
             "seconds": int(time.time() - self.connected_at) if self.connected_at else 0, "trust": self.trust}
        try:
            store.private_dir(self.run_dir)
            store.write_private(store.private_state_file(self.run_dir),
                                json.dumps({"pid": os.getpid(), "call": c, "code": self.code}))
        except OSError:
            pass

    def trace(self, event, code=None, detail=None):
        trace.record("call private", event, code, time.time() - self.started, detail)

    def on_event(self, kind, data):
        if kind == "code":
            self.code = list(data)
            self.write_state()
            self.trace("handshake", "OK")
            if self.identity is None:      # (with card keys, what to say waits for the other side's proof)
                self.tell_code()
        elif kind == "identity":
            self.trust = trust.state(self.name, self.identity["peer"]) if self.name else "new"
            self.write_state()
            self.trace("identity", "OK", self.trust)
            self.tell_code()
        elif kind == "state" and data == "connected" and not self.connected_at:
            self.connected_at = time.time()
            self.state, self.answered = "active", True
            self.write_state()
            self.trace("connected", "OK")
        elif kind == "guard":
            self.trace("guard", "OK")
        elif kind == "stats" and isinstance(data, dict):
            self.stats = {k: data.get(k) for k in ("sent", "opened", "dropped")}

    def tell_code(self):
        """The check code in a notice and aloud (this computer only): or, for a verified contact, just that."""
        e = emoji_names(self.code or [])
        shown = " ".join(g for g, _ in e)
        spoken = ", ".join(n for _, n in e)
        who = self.name or words("unknown")
        if self.trust == "verified":
            self.notice(words("n_verified"), words("n_verified_body", who=who), "osyr-call-private")
            self.speak(words("say_verified"))
        elif self.trust == "changed":
            self.notice(words("n_changed", who=who), words("n_changed_body", code=f"{shown} ({spoken})"), "osyr-call-private")
            self.speak(words("say_changed", code=spoken))
        else:
            self.notice(words("n_code"), words("n_code_body", code=f"{shown} ({spoken})"), "osyr-call-private")
            self.speak(words("say_code", code=spoken))

    def verify(self, token=None):
        """The person said both screens show the same emoji: remember this contact's card key as verified. Needs the
        token of the person's yes (verify_token: the confirmation of osyr call verify, or the call window's y), once."""
        if not token or token in self.used_tokens or not hmac.compare_digest(str(token), verify_token(self.name, os.getpid())):
            return {"ok": False, "code": "CALL_VERIFY_NO_YES"}
        self.used_tokens.add(token)
        if self.trust is None:
            return {"ok": False, "code": "CALL_VERIFY_NO_KEY"}
        if self.trust == "pending" or not self.code:
            return {"ok": False, "code": "CALL_VERIFY_NOT_YET"}
        if not self.name:
            return {"ok": False, "code": "CALL_VERIFY_UNKNOWN"}
        trust.mark(self.name, self.identity["peer"])
        self.trust = "verified"
        self.write_state()
        self.trace("verify", "OK")
        return {"ok": True, "data": {"verified": "verified", "name": self.name}}

    # control (osyr call hangup / mute / status / verify)
    def handle(self, op, **kw):
        if op == "hangup":
            self.finish("ended")
            return {"ok": True}
        if op == "mute":
            on = kw.get("state")
            self.muted = (not self.muted) if on is None else (on == "on")
            self.peer.mute(self.muted)
            self.write_state()
            return {"ok": True, "data": {"muted": self.muted}}
        if op == "status":
            return {"ok": True, "data": {"call": {"state": self.state, "peer": self.name or "guest", "kind": "private",
                                                  "muted": self.muted, "trust": self.trust}}}
        if op == "verify":
            return self.verify(kw.get("token"))
        if op == "unverify":
            if self.trust in ("verified", "changed"):
                self.trust = "new"
                self.write_state()
            return {"ok": True}
        return {"ok": False, "code": "CALL_NO_CALL"}

    def finish(self, reason="ended"):
        """Hangs up from this side (the person, SIGTERM); the reason of any other end comes from the Peer."""
        threading.Thread(target=self.peer.hangup, daemon=True).start()

    def _reason(self, why):
        if why == "gone":
            return "ended_other" if self.state == "active" else ("EXPIRED" if self.side == "a" else "GONE")
        if why == "helper" and self.state == "active":
            return "ended_other"
        return REASONS.get(why, "INTERNAL")

    def run(self):
        self.write_state()
        try:
            why = self.peer.run(self.on_event)
        except Exception:  # noqa: BLE001 (whatever broke, the call ends with a code, not a traceback)
            self.peer.hangup()
            why = "internal"
        self.reason = self._reason(why)
        self.state = "ended"
        self.write_state()
        if self.side == "b" and self.peer.cap is None:   # never got into the room (wrong or used link)
            self.trace("fail", self.reason.upper())
            return self.reason
        self.close_out()
        return self.reason

    def close_out(self):
        seconds = int(time.time() - self.connected_at) if self.connected_at else 0
        ok = self.reason in ("ended", "ended_other")
        self.trace("ended" if ok else "fail", (self.reason or "INTERNAL").upper(), f"sent {self.stats.get('sent')} opened {self.stats.get('opened')} "
                   f"dropped {self.stats.get('dropped')}" if self.stats else None)
        store.add_history({"t": store.now(), "dir": "out" if self.side == "a" else "in", "peer": "private",
                           "name": self.name, "answered": self.answered, "seconds": seconds, "kind": "private"})
        if self.reason == "IDENTITY_FAILED":
            self.notice(words("n_fail"), words("identity_fail", who=self.name or words("unknown")), "osyr-call-private")
        elif not ok:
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

    def __init__(self, server=None, helper=None, run=None, notice=None, card=None, answer_s=RING_ANSWER_S, speak=None):
        self.server = server or Server()
        self.helper, self.run_dir = helper, run or store.run_dir()
        self.notice = notice or (lambda title, body, tag: notify.send(title, body, "critical", 60000, replace=tag))
        self.card = card or card_load()
        self.answer_s = answer_s
        self.speak = speak
        self.after = 0
        self.stop = threading.Event()
        self.pending = None      # {"s", "name"} while it rings
        self.answer = threading.Event()
        self.refuse = threading.Event()
        self.session = None
        self.control = None
        self.rings_seen = 0
        self.seen = {}           # hash of a ring's X-Wing ciphertext -> when: a ring replayed by the server rings once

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
            now = time.time()
            self.seen = {m: t for m, t in self.seen.items() if now - t <= RING_MAX_AGE + RING_SKEW}
            if info["mark"] in self.seen:
                trace.record("call private", "ring", "REPLAYED")
                continue
            self.seen[info["mark"]] = now
            self.rings_seen += 1
            n += 1
            self.ring(info)
        return n

    def ring(self, info):
        name = name_of_card(info["card"]) if info["card"] else ""
        # (who rings is only claimed until the call proves the card key: the notice says so)
        shown = words("unproven", who=name) if name else words("unknown")
        self.pending = {"s": info["s"], "name": name, "card": info["card"]}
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
                               notice=self.notice, identity=identity_for(pending["card"], self.card), speak=self.speak)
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
                   helper=helper_command(), server=Server(job.get("server")),
                   identity=identity_for(job.get("peer_card") or ""))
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
