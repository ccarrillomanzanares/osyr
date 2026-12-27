"""Private calls: no phone number, no account (docs/CALLS-PLAN.md, 5 and 7.5).

    osyr call private <contact> [--mail | --ring]   a link by mail (or a ring on their OSYR), then the call
    osyr call link [--ttl N]                        a link for the person to send themself
    osyr call card [save <name> <card>]             the person's call card (for OSYR-to-OSYR ringing)
    osyr call listen                                wait for rings (opt-in service: osyr-call-ring.service)
    osyr call mylink [new | off | name <t>|off | hours HH-HH|off]   the person's personal call link (plan 5.7)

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
import struct
import sys
import threading
import time
import urllib.error
import urllib.request

from .. import filekey, notify, trace
from . import callcrypto as cc
from . import media
from . import rtc
from . import contacts as ct
from . import ringkey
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
PEEK_EVERY_S = 3       # a mail ring (ring mode, 5.10) asks room.peek this often while it rings; the first gone stops it
BAND_WAIT_S = 4        # a share starts only once the red band shows it (osyr-recbar beats every second)
BAND_GRACE_S = 6       # ... and stops when it has not beaten for this long (screen.GRACE, as a recording)
BRIEF_MS = 6000        # the share's notices on the overlay layer: short; the band and the bar stay
CARD_PREFIX = "osyr-call-card:v1."
RING_TAG = 3
MYLINK_PREFIX = "r2."
LINK_RING_MAX_AGE = 600   # (the server keeps a link ring 60 s; this only bounds the caller's clock)
LINK_CARD_AAD = b"osyr-call link card v2"
LINK_COMMIT = 16          # bytes of SHA-256(link public key) in the link itself
UA = "osyr-call/1"   # (Cloudflare refuses urllib's own agent: error 1010)
HEX32, HEX64 = re.compile(r"[0-9a-f]{32}"), re.compile(r"[0-9a-f]{64}")

WORDS = {
    "es": {"n_in_link": "Llamada privada a través de tu enlace", "via_link": "alguien con tu enlace de llamada",
           "mylink_in_clip": "Tu enlace de llamada está en el portapapeles (y en la pantalla, con su código QR). Quien lo tenga puede llamarte desde un navegador.",
           "q_mail": "¿Enviar por correo un enlace de llamada privada a {who} ({addr})? Solo ella o él lo abre; la llamada va cifrada.",
           "q_ring": "¿Hacer sonar la llamada privada en el OSYR de {who}?",
           "subject": "{who} te invita a una llamada privada",
           "body": "{who} te invita a una llamada de voz privada. Este correo lo ha enviado {who} desde su propia cuenta de correo.\n\nSe abre en el navegador del móvil o del ordenador: no hay que instalar nada ni registrarse. Abre el enlace, pulsa «Empezar» y habla.\n\n{link}\n\nVálido {dur}, un solo uso.\nAl conectar, las dos pantallas muestran 4 dibujos: decidlos en voz alta; si no coinciden, cuelga.\nNunca te pediremos datos, contraseñas ni pagos.\nSi no esperabas esta llamada, ignora este correo.\n",
           "share": "Mi enlace de llamada privada (de {who}). Se abre en el navegador: no hay que instalar nada ni registrarse; pulsa «Llamar».\n\n{link}\n\nSirve hasta que lo cambie. Al conectar, las dos pantallas muestran 4 dibujos: decidlos en voz alta; si no coinciden, cuelga.\nNunca te pediremos datos, contraseñas ni pagos.\n",
           "dur_h1": "1 hora", "dur_hn": "{n} horas", "dur_mn": "{n} minutos",
           "n_wait": "Llamada privada: esperando a que abran el enlace", "n_code": "Llamada privada · código de comprobación",
           "n_code_body": "Decid estos 4 dibujos en voz alta: {code}. Si no coinciden, cuelga.",
           "n_in": "Llamada privada de {who}", "n_in_keys": "Super+Alt+A contesta · Super+Alt+H rechaza",
           "unproven": '{who} (aún sin comprobar que es su clave)', "unknown": "alguien que no está en tus contactos", "n_fail": "La llamada privada no se pudo hacer",
           "n_end": "Llamada privada terminada", "ended": "Llamada privada terminada.",
           "win_title": "Llamada privada", "win_code": "Código de comprobación (decidlo en voz alta; si no coincide, cuelga)",
           "win_video_keys": "c + Intro: cámara · w + Intro: compartir una ventana", "win_cam_on": "● Tu cámara está encendida: la otra parte te ve.", "win_share_on": "● Estás compartiendo: la otra parte lo ve.", "win_peer_cam": "La cámara de la otra persona está encendida.", "win_peer_share": "La otra persona está compartiendo su pantalla.",
           "win_paste": "No se ha aceptado el texto pegado: escribe tu respuesta.",
           "win_keys": "h + Intro: colgar · m + Intro: silenciar", "win_wait": "Esperando…", "win_on": "En llamada",
           "n_reconnecting": "Llamada privada: se ha perdido la conexión, reconectando…", "n_reconnected": "Llamada privada: conexión recuperada",
           "win_reconnecting": "Conexión perdida: reconectando…", "lost": "La conexión se perdió y no se pudo recuperar.",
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
    "en": {"n_in_link": "Private call through your call link", "via_link": "someone with your call link",
           "mylink_in_clip": "Your call link is in the clipboard (and on the screen, with its QR code). Whoever has it can call you from a browser.",
           "q_mail": "Send a private call link to {who} ({addr}) by mail? Only they open it; the call is end-to-end encrypted.",
           "q_ring": "Ring {who}'s OSYR with a private call?",
           "subject": "{who} invites you to a private call",
           "body": "{who} invites you to a private voice call. {who} sent this mail from their own mail account.\n\nIt opens in the browser of your phone or computer: nothing to install, no sign-up. Open the link, press \"Start\" and talk.\n\n{link}\n\nValid for {dur}, single use.\nOnce connected, both screens show 4 pictures: say them out loud; if they differ, hang up.\nWe will never ask you for personal data, passwords or payments.\nIf you were not expecting this call, ignore this mail.\n",
           "share": "My private call link (from {who}). It opens in the browser: nothing to install, no sign-up; press \"Call\".\n\n{link}\n\nIt works until I change it. Once connected, both screens show 4 pictures: say them out loud; if they differ, hang up.\nWe will never ask you for personal data, passwords or payments.\n",
           "dur_h1": "1 hour", "dur_hn": "{n} hours", "dur_mn": "{n} minutes",
           "n_wait": "Private call: waiting for the link to be opened", "n_code": "Private call · check code",
           "n_code_body": "Say these 4 pictures to each other: {code}. If they differ, hang up.",
           "n_in": "Private call from {who}", "n_in_keys": "Super+Alt+A answers · Super+Alt+H refuses",
           "unproven": '{who} (not yet proven to be their key)', "unknown": "someone who is not in your contacts", "n_fail": "The private call could not be made",
           "n_end": "Private call ended", "ended": "Private call ended.",
           "win_title": "Private call", "win_code": "Check code (say it out loud; if it differs, hang up)",
           "win_video_keys": "c + Enter: camera · w + Enter: share a window", "win_cam_on": "● Your camera is on: the other side sees you.", "win_share_on": "● You are sharing: the other side sees it.", "win_peer_cam": "The other person's camera is on.", "win_peer_share": "The other person is sharing their screen.",
           "win_paste": "The pasted text was not taken: type your answer.",
           "win_keys": "h + Enter: hang up · m + Enter: mute", "win_wait": "Waiting…", "win_on": "In a call",
           "n_reconnecting": "Private call: connection lost, reconnecting…", "n_reconnected": "Private call: connection restored",
           "win_reconnecting": "Connection lost: reconnecting…", "lost": "The connection was lost and could not be restored.",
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
    "fr": {"n_in_link": "Appel privé par ton lien d'appel", "via_link": "quelqu'un qui a ton lien d'appel",
           "mylink_in_clip": "Ton lien d'appel est dans le presse-papiers (et à l'écran, avec son code QR). Qui l'a peut t'appeler depuis un navigateur.",
           "q_mail": "Envoyer par courrier un lien d'appel privé à {who} ({addr}) ? Seule cette personne l'ouvre ; l'appel est chiffré de bout en bout.",
           "q_ring": "Faire sonner l'appel privé sur l'OSYR de {who} ?",
           "subject": "{who} t'invite à un appel privé",
           "body": "{who} t'invite à un appel vocal privé. Ce courrier a été envoyé par {who} depuis son propre compte de courrier.\n\nIl s'ouvre dans le navigateur du téléphone ou de l'ordinateur : rien à installer, aucune inscription. Ouvre le lien, appuie sur « Démarrer » et parle.\n\n{link}\n\nValable {dur}, une seule utilisation.\nUne fois connectés, les deux écrans montrent 4 images : dites-les à voix haute ; si elles diffèrent, raccroche.\nNous ne te demanderons jamais de données personnelles, de mots de passe ni de paiements.\nSi tu n'attendais pas cet appel, ignore ce courrier.\n",
           "share": "Mon lien d'appel privé (de {who}). Il s'ouvre dans le navigateur : rien à installer, aucune inscription ; appuie sur « Appeler ».\n\n{link}\n\nIl marche jusqu'à ce que je le change. Une fois connectés, les deux écrans montrent 4 images : dites-les à voix haute ; si elles diffèrent, raccroche.\nNous ne te demanderons jamais de données personnelles, de mots de passe ni de paiements.\n",
           "dur_h1": "1 heure", "dur_hn": "{n} heures", "dur_mn": "{n} minutes",
           "n_wait": "Appel privé : en attente que le lien soit ouvert", "n_code": "Appel privé · code de vérification",
           "n_code_body": "Dites-vous ces 4 images : {code}. Si elles diffèrent, raccrochez.",
           "n_in": "Appel privé de {who}", "n_in_keys": "Super+Alt+A répond · Super+Alt+H refuse",
           "unproven": '{who} (clé pas encore prouvée)', "unknown": "quelqu'un qui n'est pas dans tes contacts", "n_fail": "L'appel privé n'a pas pu être passé",
           "n_end": "Appel privé terminé", "ended": "Appel privé terminé.",
           "win_title": "Appel privé", "win_code": "Code de vérification (dites-le à voix haute ; s'il diffère, raccrochez)",
           "win_video_keys": "c + Entrée : caméra · w + Entrée : partager une fenêtre", "win_cam_on": "● Votre caméra est allumée : l’autre partie vous voit.", "win_share_on": "● Vous partagez : l’autre partie le voit.", "win_peer_cam": "La caméra de l’autre personne est allumée.", "win_peer_share": "L’autre personne partage son écran.",
           "win_paste": "Le texte collé n'a pas été pris : tape ta réponse.",
           "win_keys": "h + Entrée : raccrocher · m + Entrée : couper le micro", "win_wait": "En attente…", "win_on": "En appel",
           "n_reconnecting": "Appel privé : connexion perdue, reconnexion…", "n_reconnected": "Appel privé : connexion rétablie",
           "win_reconnecting": "Connexion perdue : reconnexion…", "lost": "La connexion a été perdue et n'a pas pu être rétablie.",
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
    "ca": {"n_in_link": "Trucada privada pel teu enllaç de trucada", "via_link": "algú amb el teu enllaç de trucada",
           "mylink_in_clip": "El teu enllaç de trucada és al porta-retalls (i a la pantalla, amb el codi QR). Qui el tingui et pot trucar des d'un navegador.",
           "q_mail": "Enviar per correu un enllaç de trucada privada a {who} ({addr})? Només aquesta persona l'obre; la trucada va xifrada.",
           "q_ring": "Fer sonar la trucada privada a l'OSYR de {who}?",
           "subject": "{who} et convida a una trucada privada",
           "body": "{who} et convida a una trucada de veu privada. Aquest correu l'ha enviat {who} des del seu propi compte de correu.\n\nS'obre al navegador del mòbil o de l'ordinador: no cal instal·lar res ni registrar-se. Obre l'enllaç, prem «Comença» i parla.\n\n{link}\n\nVàlid {dur}, un sol ús.\nEn connectar, les dues pantalles mostren 4 dibuixos: digueu-los en veu alta; si no coincideixen, penja.\nMai et demanarem dades, contrasenyes ni pagaments.\nSi no esperaves aquesta trucada, ignora aquest correu.\n",
           "share": "El meu enllaç de trucada privada (de {who}). S'obre al navegador: no cal instal·lar res ni registrar-se; prem «Trucar».\n\n{link}\n\nFunciona fins que el canviï. En connectar, les dues pantalles mostren 4 dibuixos: digueu-los en veu alta; si no coincideixen, penja.\nMai et demanarem dades, contrasenyes ni pagaments.\n",
           "dur_h1": "1 hora", "dur_hn": "{n} hores", "dur_mn": "{n} minuts",
           "n_wait": "Trucada privada: esperant que s'obri l'enllaç", "n_code": "Trucada privada · codi de comprovació",
           "n_code_body": "Digueu-vos aquests 4 dibuixos: {code}. Si no coincideixen, penjeu.",
           "n_in": "Trucada privada de {who}", "n_in_keys": "Super+Alt+A contesta · Super+Alt+H rebutja",
           "unproven": '{who} (encara sense comprovar que és la seva clau)', "unknown": "algú que no és als teus contactes", "n_fail": "La trucada privada no s'ha pogut fer",
           "n_end": "Trucada privada acabada", "ended": "Trucada privada acabada.",
           "win_title": "Trucada privada", "win_code": "Codi de comprovació (digueu-lo en veu alta; si no coincideix, penja)",
           "win_video_keys": "c + Retorn: càmera · w + Retorn: compartir una finestra", "win_cam_on": "● La teva càmera està encesa: l’altra part et veu.", "win_share_on": "● Estàs compartint: l’altra part ho veu.", "win_peer_cam": "La càmera de l’altra persona està encesa.", "win_peer_share": "L’altra persona està compartint la pantalla.",
           "win_paste": "No s'ha acceptat el text enganxat: escriu la resposta.",
           "win_keys": "h + Retorn: penjar · m + Retorn: silenciar", "win_wait": "Esperant…", "win_on": "En trucada",
           "n_reconnecting": "Trucada privada: s'ha perdut la connexió, reconnectant…", "n_reconnected": "Trucada privada: connexió recuperada",
           "win_reconnecting": "Connexió perduda: reconnectant…", "lost": "S'ha perdut la connexió i no s'ha pogut recuperar.",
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
    "de": {"n_in_link": "Privater Anruf über deinen Anruf-Link", "via_link": "jemand mit deinem Anruf-Link",
           "mylink_in_clip": "Dein Anruf-Link liegt in der Zwischenablage (und auf dem Bildschirm, mit QR-Code). Wer ihn hat, kann dich aus einem Browser anrufen.",
           "q_mail": "Einen Link zu einem privaten Anruf per Mail an {who} ({addr}) senden? Nur diese Person öffnet ihn; der Anruf ist Ende-zu-Ende-verschlüsselt.",
           "q_ring": "Den privaten Anruf auf dem OSYR von {who} klingeln lassen?",
           "subject": "{who} lädt dich zu einem privaten Anruf ein",
           "body": "{who} lädt dich zu einem privaten Sprachanruf ein. {who} hat diese Mail vom eigenen Mailkonto gesendet.\n\nEr öffnet sich im Browser von Handy oder Computer: nichts zu installieren, keine Anmeldung. Öffne den Link, tippe auf „Start“ und sprich.\n\n{link}\n\nGültig {dur}, nur einmal nutzbar.\nNach dem Verbinden zeigen beide Bildschirme 4 Bilder: sagt sie euch laut; wenn sie sich unterscheiden, leg auf.\nWir fragen dich nie nach persönlichen Daten, Passwörtern oder Zahlungen.\nWenn du diesen Anruf nicht erwartet hast, ignoriere diese Mail.\n",
           "share": "Mein Link für private Anrufe (von {who}). Er öffnet sich im Browser: nichts zu installieren, keine Anmeldung; tippe auf „Anrufen“.\n\n{link}\n\nEr gilt, bis ich ihn ändere. Nach dem Verbinden zeigen beide Bildschirme 4 Bilder: sagt sie euch laut; wenn sie sich unterscheiden, leg auf.\nWir fragen dich nie nach persönlichen Daten, Passwörtern oder Zahlungen.\n",
           "dur_h1": "1 Stunde", "dur_hn": "{n} Stunden", "dur_mn": "{n} Minuten",
           "n_wait": "Privater Anruf: warte, bis der Link geöffnet wird", "n_code": "Privater Anruf · Prüfcode",
           "n_code_body": "Sagt euch diese 4 Bilder: {code}. Wenn sie sich unterscheiden, legt auf.",
           "n_in": "Privater Anruf von {who}", "n_in_keys": "Super+Alt+A nimmt ab · Super+Alt+H lehnt ab",
           "unproven": '{who} (Schlüssel noch nicht bestätigt)', "unknown": "jemand, der nicht in deinen Kontakten ist", "n_fail": "Der private Anruf kam nicht zustande",
           "n_end": "Privater Anruf beendet", "ended": "Privater Anruf beendet.",
           "win_title": "Privater Anruf", "win_code": "Prüfcode (laut sagen; wenn er sich unterscheidet, auflegen)",
           "win_video_keys": "c + Enter: Kamera · w + Enter: ein Fenster teilen", "win_cam_on": "● Ihre Kamera ist an: die andere Seite sieht Sie.", "win_share_on": "● Sie teilen: die andere Seite sieht es.", "win_peer_cam": "Die Kamera der anderen Person ist an.", "win_peer_share": "Die andere Person teilt ihren Bildschirm.",
           "win_paste": "Der eingefügte Text wurde nicht angenommen: Gib deine Antwort ein.",
           "win_keys": "h + Eingabe: auflegen · m + Eingabe: stumm", "win_wait": "Warte…", "win_on": "Im Gespräch",
           "n_reconnecting": "Privater Anruf: Verbindung verloren, verbinde neu…", "n_reconnected": "Privater Anruf: Verbindung wiederhergestellt",
           "win_reconnecting": "Verbindung verloren: verbinde neu…", "lost": "Die Verbindung ging verloren und konnte nicht wiederhergestellt werden.",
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
    "it": {"n_in_link": "Chiamata privata dal tuo link di chiamata", "via_link": "qualcuno con il tuo link di chiamata",
           "mylink_in_clip": "Il tuo link di chiamata è negli appunti (e sullo schermo, con il codice QR). Chi lo ha può chiamarti da un browser.",
           "q_mail": "Inviare per posta un link di chiamata privata a {who} ({addr})? Solo questa persona lo apre; la chiamata è cifrata end-to-end.",
           "q_ring": "Far squillare la chiamata privata sull'OSYR di {who}?",
           "subject": "{who} ti invita a una chiamata privata",
           "body": "{who} ti invita a una chiamata vocale privata. Questa mail l'ha inviata {who} dal proprio account di posta.\n\nSi apre nel browser del telefono o del computer: niente da installare, nessuna registrazione. Apri il link, premi «Inizia» e parla.\n\n{link}\n\nValido {dur}, un solo uso.\nUna volta collegati, i due schermi mostrano 4 immagini: ditele ad alta voce; se sono diverse, riaggancia.\nNon ti chiederemo mai dati personali, password o pagamenti.\nSe non aspettavi questa chiamata, ignora questa mail.\n",
           "share": "Il mio link di chiamata privata (di {who}). Si apre nel browser: niente da installare, nessuna registrazione; premi «Chiama».\n\n{link}\n\nVale finché non lo cambio. Una volta collegati, i due schermi mostrano 4 immagini: ditele ad alta voce; se sono diverse, riaggancia.\nNon ti chiederemo mai dati personali, password o pagamenti.\n",
           "dur_h1": "1 ora", "dur_hn": "{n} ore", "dur_mn": "{n} minuti",
           "n_wait": "Chiamata privata: in attesa che il link sia aperto", "n_code": "Chiamata privata · codice di verifica",
           "n_code_body": "Ditevi queste 4 immagini: {code}. Se sono diverse, riagganciate.",
           "n_in": "Chiamata privata da {who}", "n_in_keys": "Super+Alt+A risponde · Super+Alt+H rifiuta",
           "unproven": '{who} (chiave non ancora verificata)', "unknown": "qualcuno che non è nei tuoi contatti", "n_fail": "La chiamata privata non è riuscita",
           "n_end": "Chiamata privata terminata", "ended": "Chiamata privata terminata.",
           "win_title": "Chiamata privata", "win_code": "Codice di verifica (ditelo ad alta voce; se è diverso, riaggancia)",
           "win_video_keys": "c + Invio: fotocamera · w + Invio: condividi una finestra", "win_cam_on": "● La tua fotocamera è accesa: l’altra parte ti vede.", "win_share_on": "● Stai condividendo: l’altra parte lo vede.", "win_peer_cam": "La fotocamera dell’altra persona è accesa.", "win_peer_share": "L’altra persona sta condividendo lo schermo.",
           "win_paste": "Il testo incollato non è stato accettato: scrivi la risposta.",
           "win_keys": "h + Invio: riagganciare · m + Invio: silenzio", "win_wait": "In attesa…", "win_on": "In chiamata",
           "n_reconnecting": "Chiamata privata: connessione persa, riconnessione…", "n_reconnected": "Chiamata privata: connessione ripristinata",
           "win_reconnecting": "Connessione persa: riconnessione…", "lost": "La connessione si è persa e non è stato possibile ripristinarla.",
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
    "pt": {"n_in_link": "Chamada privada pela tua ligação de chamada", "via_link": "alguém com a tua ligação de chamada",
           "mylink_in_clip": "A tua ligação de chamada está na área de transferência (e no ecrã, com o código QR). Quem a tiver pode ligar-te a partir de um navegador.",
           "q_mail": "Enviar por correio uma ligação de chamada privada a {who} ({addr})? Só essa pessoa a abre; a chamada é cifrada de ponta a ponta.",
           "q_ring": "Fazer tocar a chamada privada no OSYR de {who}?",
           "subject": "{who} convida-te para uma chamada privada",
           "body": "{who} convida-te para uma chamada de voz privada. Este correio foi enviado por {who} a partir da sua própria conta de correio.\n\nAbre no navegador do telemóvel ou do computador: nada para instalar, sem registo. Abre a ligação, carrega em «Começar» e fala.\n\n{link}\n\nVálido {dur}, uma só utilização.\nAo ligar, os dois ecrãs mostram 4 desenhos: dizei-os em voz alta; se forem diferentes, desliga.\nNunca te pediremos dados, palavras-passe nem pagamentos.\nSe não esperavas esta chamada, ignora este correio.\n",
           "share": "A minha ligação de chamada privada (de {who}). Abre no navegador: nada para instalar, sem registo; carrega em «Ligar».\n\n{link}\n\nFunciona até eu a mudar. Ao ligar, os dois ecrãs mostram 4 desenhos: dizei-os em voz alta; se forem diferentes, desliga.\nNunca te pediremos dados, palavras-passe nem pagamentos.\n",
           "dur_h1": "1 hora", "dur_hn": "{n} horas", "dur_mn": "{n} minutos",
           "n_wait": "Chamada privada: à espera de que a ligação seja aberta", "n_code": "Chamada privada · código de verificação",
           "n_code_body": "Dizei estes 4 desenhos: {code}. Se forem diferentes, desligai.",
           "n_in": "Chamada privada de {who}", "n_in_keys": "Super+Alt+A atende · Super+Alt+H recusa",
           "unproven": '{who} (chave ainda não comprovada)', "unknown": "alguém que não está nos teus contactos", "n_fail": "A chamada privada não se pôde fazer",
           "n_end": "Chamada privada terminada", "ended": "Chamada privada terminada.",
           "win_title": "Chamada privada", "win_code": "Código de verificação (dizei-o em voz alta; se for diferente, desliga)",
           "win_video_keys": "c + Enter: câmara · w + Enter: partilhar uma janela", "win_cam_on": "● A sua câmara está ligada: o outro lado vê-o.", "win_share_on": "● Está a partilhar: o outro lado vê.", "win_peer_cam": "A câmara da outra pessoa está ligada.", "win_peer_share": "A outra pessoa está a partilhar o ecrã.",
           "win_paste": "O texto colado não foi aceite: escreve a resposta.",
           "win_keys": "h + Enter: desligar · m + Enter: silenciar", "win_wait": "À espera…", "win_on": "Em chamada",
           "n_reconnecting": "Chamada privada: ligação perdida, a restabelecer…", "n_reconnected": "Chamada privada: ligação restabelecida",
           "win_reconnecting": "Ligação perdida: a restabelecer…", "lost": "A ligação perdeu-se e não foi possível restabelecê-la.",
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

# a share of a window or the screen (VIDEO-CALLS-PLAN 7.2): the red band's text, and what the person is told when a
# whole-screen share is blacked out because a private window is on screen (13 Dec 2026)
SHARE_WORDS = {
    "en": {"band_share_screen": "● Sharing the whole screen with the call", "band_share_window": "● Sharing one window with the call",
           "band_share_paused": "● Sharing paused: a private window is on screen, the call sees black",
           "n_share_paused": "Screen share paused",
           "n_share_paused_body": "A private window (passwords, secrets) is on screen: the call sees a black picture until it closes.",
           "n_share_resumed": "Screen share resumed: the call sees your screen again."},
    "es": {"band_share_screen": "● Compartiendo toda la pantalla con la llamada", "band_share_window": "● Compartiendo una ventana con la llamada",
           "band_share_paused": "● Compartir en pausa: hay una ventana privada en pantalla, la llamada ve negro",
           "n_share_paused": "Compartir pantalla en pausa",
           "n_share_paused_body": "Hay una ventana privada (contraseñas, secretos) en pantalla: la llamada ve una imagen negra hasta que se cierre.",
           "n_share_resumed": "Se vuelve a compartir la pantalla: la llamada la ve otra vez."},
    "ca": {"band_share_screen": "● Compartint tota la pantalla amb la trucada", "band_share_window": "● Compartint una finestra amb la trucada",
           "band_share_paused": "● Compartició en pausa: hi ha una finestra privada a la pantalla, la trucada veu negre",
           "n_share_paused": "Compartició de pantalla en pausa",
           "n_share_paused_body": "Hi ha una finestra privada (contrasenyes, secrets) a la pantalla: la trucada veu una imatge negra fins que es tanqui.",
           "n_share_resumed": "Es torna a compartir la pantalla: la trucada la torna a veure."},
    "fr": {"band_share_screen": "● Partage de tout l’écran avec l’appel", "band_share_window": "● Partage d’une fenêtre avec l’appel",
           "band_share_paused": "● Partage en pause : une fenêtre privée est à l’écran, l’appel voit du noir",
           "n_share_paused": "Partage d’écran en pause",
           "n_share_paused_body": "Une fenêtre privée (mots de passe, secrets) est à l’écran : l’appel voit une image noire jusqu’à sa fermeture.",
           "n_share_resumed": "Partage d’écran repris : l’appel voit de nouveau votre écran."},
    "de": {"band_share_screen": "● Der ganze Bildschirm wird mit dem Anruf geteilt", "band_share_window": "● Ein Fenster wird mit dem Anruf geteilt",
           "band_share_paused": "● Teilen pausiert: ein privates Fenster ist offen, der Anruf sieht Schwarz",
           "n_share_paused": "Bildschirmfreigabe pausiert",
           "n_share_paused_body": "Ein privates Fenster (Passwörter, Geheimnisse) ist auf dem Bildschirm: der Anruf sieht ein schwarzes Bild, bis es geschlossen wird.",
           "n_share_resumed": "Bildschirmfreigabe läuft wieder: der Anruf sieht Ihren Bildschirm wieder."},
    "it": {"band_share_screen": "● Condivisione di tutto lo schermo con la chiamata", "band_share_window": "● Condivisione di una finestra con la chiamata",
           "band_share_paused": "● Condivisione in pausa: c’è una finestra privata sullo schermo, la chiamata vede nero",
           "n_share_paused": "Condivisione schermo in pausa",
           "n_share_paused_body": "C’è una finestra privata (password, segreti) sullo schermo: la chiamata vede un’immagine nera finché non si chiude.",
           "n_share_resumed": "Condivisione schermo ripresa: la chiamata vede di nuovo il tuo schermo."},
    "pt": {"band_share_screen": "● A partilhar o ecrã inteiro com a chamada", "band_share_window": "● A partilhar uma janela com a chamada",
           "band_share_paused": "● Partilha em pausa: há uma janela privada no ecrã, a chamada vê preto",
           "n_share_paused": "Partilha de ecrã em pausa",
           "n_share_paused_body": "Há uma janela privada (palavras-passe, segredos) no ecrã: a chamada vê uma imagem preta até ela fechar.",
           "n_share_resumed": "Partilha de ecrã retomada: a chamada volta a ver o seu ecrã."},
}
for _l, _w in SHARE_WORDS.items():
    WORDS[_l].update(_w)

# an invitation to a video call (ring mode, CALLS-PLAN 5.10): its subject and the first sentence of its body (the
# rest of "body" follows it); the camera still turns on only by the person's own act during the call
RING_WORDS = {
    "en": {"q_mail_video": 'Send a private VIDEO call link to {who} ({addr}) by mail? Only they open it; the call is end-to-end encrypted; your camera turns on only when you turn it on.',
           "subject_video": "{who} invites you to a private video call",
           "lead_video": "{who} invites you to a private video call."},
    "es": {"q_mail_video": '¿Enviar por correo un enlace de VIDEOLLAMADA privada a {who} ({addr})? Solo ella o él lo abre; la llamada va cifrada; tu cámara solo se enciende cuando tú la enciendas.',
           "subject_video": "{who} te invita a una videollamada privada",
           "lead_video": "{who} te invita a una videollamada privada."},
    "ca": {"q_mail_video": "Enviar per correu un enllaç de VIDEOTRUCADA privada a {who} ({addr})? Només aquesta persona l'obre; la trucada va xifrada; la teva càmera només s'encén quan tu l'encenguis.",
           "subject_video": "{who} et convida a una videotrucada privada",
           "lead_video": "{who} et convida a una videotrucada privada."},
    "fr": {"q_mail_video": "Envoyer par courrier un lien d'APPEL VIDÉO privé à {who} ({addr}) ? Seule cette personne l'ouvre ; l'appel est chiffré de bout en bout ; ta caméra ne s'allume que quand tu l'allumes.",
           "subject_video": "{who} t'invite à un appel vidéo privé",
           "lead_video": "{who} t'invite à un appel vidéo privé."},
    "de": {"q_mail_video": 'Einen Link zu einem privaten VIDEOANRUF per Mail an {who} ({addr}) senden? Nur diese Person öffnet ihn; der Anruf ist Ende-zu-Ende-verschlüsselt; deine Kamera geht nur an, wenn du sie einschaltest.',
           "subject_video": "{who} lädt dich zu einem privaten Videoanruf ein",
           "lead_video": "{who} lädt dich zu einem privaten Videoanruf ein."},
    "it": {"q_mail_video": 'Inviare per posta un link di VIDEOCHIAMATA privata a {who} ({addr})? Solo questa persona lo apre; la chiamata è cifrata end-to-end; la tua fotocamera si accende solo quando la accendi tu.',
           "subject_video": "{who} ti invita a una videochiamata privata",
           "lead_video": "{who} ti invita a una videochiamata privata."},
    "pt": {"q_mail_video": 'Enviar por correio uma ligação de VIDEOCHAMADA privada a {who} ({addr})? Só essa pessoa a abre; a chamada é cifrada de ponta a ponta; a tua câmara só liga quando tu a ligares.',
           "subject_video": "{who} convida-te para uma videochamada privada",
           "lead_video": "{who} convida-te para uma videochamada privada."},
}
for _l, _w in RING_WORDS.items():
    WORDS[_l].update(_w)

# ring mode, the receiver's half (CALLS-PLAN 5.10, R2: osyr/call/mailring.py): a ring for a mail invitation, the quiet
# notices of one that did not ring, and the consent text of `osyr call mailring on` (the plan's section 6.1, with the
# sentence of its security review, point 9, and the privacy notes for R2)
MAILRING_WORDS = {
    "en": {"n_in_mail": "Private call from {who} · verified contact", "n_in_mail_video": "Private video call from {who} · verified contact",
           "by_mail": "invitation by mail",
           "mr_missed": "Missed call from {who} (by mail)", "mr_tried": "{who} tried to call you {n} times (by mail)",
           "mr_body_link": "The invitation is still in your mail; its link works for up to an hour.",
           "mr_body_quiet": "Quiet hours: this device did not ring. The invitation is still in your mail.",
           "mr_body_muted": "Rings are muted: this device did not ring. The invitation is still in your mail.",
           "mr_body_busy": "You were in another call. The invitation is still in your mail.",
           "mr_consent_title": "Ring for call invitations in your mail?",
           "mr_consent_body": "OSYR will keep a connection open to your mail account and check every new mail as it arrives. When a call invitation comes from a verified contact, this device rings like a phone, and you can answer or decline.\n\n- Only OSYR on this device reads your mail for this, and nothing of it is shown to the assistant. Only while it rings, this device asks our call server whether the call is still waiting.\n- Your mail provider will see that this device is connected all the time. It can also tell that a mail is an OSYR call invitation, and which invitations come from the same person.\n- Invitations from people you have not verified never ring: they stay ordinary mails.\n- It rings only while you are logged in on this computer.\n- You can turn it off at any time: osyr call mailring off. Invitations always keep working as links.",
           "mr_quiet_offer": "Quiet hours: do not ring from 23:00 to 07:00?", "mr_turn_on": "Turn on ringing for mail invitations?", "mr_ended_unverified": "The call with {who} ended before it was verified."},
    "es": {"n_in_mail": "Llamada privada de {who} · contacto verificado", "n_in_mail_video": "Videollamada privada de {who} · contacto verificado",
           "by_mail": "invitación por correo",
           "mr_missed": "Llamada perdida de {who} (por correo)", "mr_tried": "{who} ha intentado llamarte {n} veces (por correo)",
           "mr_body_link": "La invitación sigue en tu correo; su enlace funciona hasta una hora.",
           "mr_body_quiet": "Horas de silencio: este dispositivo no ha sonado. La invitación sigue en tu correo.",
           "mr_body_muted": "Los avisos están silenciados: este dispositivo no ha sonado. La invitación sigue en tu correo.",
           "mr_body_busy": "Estabas en otra llamada. La invitación sigue en tu correo.",
           "mr_consent_title": "¿Sonar con las invitaciones de llamada de tu correo?",
           "mr_consent_body": "OSYR mantendrá una conexión abierta con tu cuenta de correo y mirará cada correo nuevo en cuanto llegue. Cuando llegue una invitación de llamada de un contacto verificado, este dispositivo sonará como un teléfono y podrás contestar o rechazar.\n\n- Solo OSYR, en este dispositivo, lee tu correo para esto, y nada de ello se muestra al asistente. Solo mientras suena, este dispositivo pregunta a nuestro servidor de llamadas si la llamada sigue esperando.\n- Tu proveedor de correo verá que este dispositivo está conectado todo el tiempo. También puede saber que un correo es una invitación de llamada de OSYR y qué invitaciones vienen de la misma persona.\n- Las invitaciones de personas que no has verificado nunca suenan: se quedan como correos normales.\n- Solo suena mientras tienes la sesión abierta en este ordenador.\n- Puedes apagarlo cuando quieras: osyr call mailring off. Las invitaciones siempre siguen funcionando como enlaces.",
           "mr_quiet_offer": "Horas de silencio: ¿no sonar de 23:00 a 07:00?", "mr_turn_on": "¿Activar el aviso de las invitaciones por correo?", "mr_ended_unverified": "La llamada con {who} terminó antes de comprobar quién era."},
    "ca": {"n_in_mail": "Trucada privada de {who} · contacte verificat", "n_in_mail_video": "Videotrucada privada de {who} · contacte verificat",
           "by_mail": "invitació per correu",
           "mr_missed": "Trucada perduda de {who} (per correu)", "mr_tried": "{who} ha intentat trucar-te {n} vegades (per correu)",
           "mr_body_link": "La invitació continua al teu correu; el seu enllaç funciona fins a una hora.",
           "mr_body_quiet": "Hores de silenci: aquest dispositiu no ha sonat. La invitació continua al teu correu.",
           "mr_body_muted": "Els avisos estan silenciats: aquest dispositiu no ha sonat. La invitació continua al teu correu.",
           "mr_body_busy": "Eres en una altra trucada. La invitació continua al teu correu.",
           "mr_consent_title": "Sonar amb les invitacions de trucada del teu correu?",
           "mr_consent_body": "OSYR mantindrà una connexió oberta amb el teu compte de correu i mirarà cada correu nou tan bon punt arribi. Quan arribi una invitació de trucada d'un contacte verificat, aquest dispositiu sonarà com un telèfon i podràs contestar o rebutjar.\n\n- Només OSYR, en aquest dispositiu, llegeix el teu correu per a això, i res d'això es mostra a l'assistent. Només mentre sona, aquest dispositiu pregunta al nostre servidor de trucades si la trucada encara espera.\n- El teu proveïdor de correu veurà que aquest dispositiu està connectat tota l'estona. També pot saber que un correu és una invitació de trucada d'OSYR i quines invitacions vénen de la mateixa persona.\n- Les invitacions de persones que no has verificat no sonen mai: es queden com a correus normals.\n- Només sona mentre tens la sessió oberta en aquest ordinador.\n- Pots apagar-ho quan vulguis: osyr call mailring off. Les invitacions sempre continuen funcionant com a enllaços.",
           "mr_quiet_offer": "Hores de silenci: no sonar de 23:00 a 07:00?", "mr_turn_on": "Activar l'avís de les invitacions per correu?", "mr_ended_unverified": "La trucada amb {who} ha acabat abans de comprovar qui era."},
    "fr": {"n_in_mail": "Appel privé de {who} · contact vérifié", "n_in_mail_video": "Appel vidéo privé de {who} · contact vérifié",
           "by_mail": "invitation par courrier",
           "mr_missed": "Appel manqué de {who} (par courrier)", "mr_tried": "{who} a essayé de t'appeler {n} fois (par courrier)",
           "mr_body_link": "L'invitation est toujours dans ton courrier ; son lien fonctionne jusqu'à une heure.",
           "mr_body_quiet": "Heures de silence : cet appareil n'a pas sonné. L'invitation est toujours dans ton courrier.",
           "mr_body_muted": "Les sonneries sont coupées : cet appareil n'a pas sonné. L'invitation est toujours dans ton courrier.",
           "mr_body_busy": "Tu étais dans un autre appel. L'invitation est toujours dans ton courrier.",
           "mr_consent_title": "Sonner pour les invitations d'appel de ton courrier ?",
           "mr_consent_body": "OSYR gardera une connexion ouverte avec ton compte de courrier et regardera chaque nouveau courrier dès qu'il arrive. Quand une invitation d'appel vient d'un contact vérifié, cet appareil sonne comme un téléphone, et tu peux répondre ou refuser.\n\n- Seul OSYR, sur cet appareil, lit ton courrier pour cela, et rien n'en est montré à l'assistant. Seulement pendant qu'il sonne, cet appareil demande à notre serveur d'appels si l'appel attend toujours.\n- Ton fournisseur de courrier verra que cet appareil est connecté en permanence. Il peut aussi savoir qu'un courrier est une invitation d'appel OSYR, et quelles invitations viennent de la même personne.\n- Les invitations de personnes que tu n'as pas vérifiées ne sonnent jamais : elles restent des courriers ordinaires.\n- Il ne sonne que lorsque ta session est ouverte sur cet ordinateur.\n- Tu peux l'éteindre à tout moment : osyr call mailring off. Les invitations fonctionnent toujours comme des liens.",
           "mr_quiet_offer": "Heures de silence : ne pas sonner de 23:00 à 07:00 ?", "mr_turn_on": "Activer la sonnerie pour les invitations par courrier ?", "mr_ended_unverified": "L'appel avec {who} s'est terminé avant d'être vérifié."},
    "de": {"n_in_mail": "Privater Anruf von {who} · bestätigter Kontakt", "n_in_mail_video": "Privater Videoanruf von {who} · bestätigter Kontakt",
           "by_mail": "Einladung per Mail",
           "mr_missed": "Verpasster Anruf von {who} (per Mail)", "mr_tried": "{who} hat {n}-mal versucht, dich anzurufen (per Mail)",
           "mr_body_link": "Die Einladung ist noch in deiner Mail; ihr Link funktioniert bis zu einer Stunde.",
           "mr_body_quiet": "Ruhezeit: dieses Gerät hat nicht geklingelt. Die Einladung ist noch in deiner Mail.",
           "mr_body_muted": "Klingeln ist stummgeschaltet: dieses Gerät hat nicht geklingelt. Die Einladung ist noch in deiner Mail.",
           "mr_body_busy": "Du warst in einem anderen Anruf. Die Einladung ist noch in deiner Mail.",
           "mr_consent_title": "Bei Anrufeinladungen in deiner Mail klingeln?",
           "mr_consent_body": "OSYR hält eine Verbindung zu deinem Mailkonto offen und prüft jede neue Mail, sobald sie ankommt. Kommt eine Anrufeinladung von einem bestätigten Kontakt, klingelt dieses Gerät wie ein Telefon, und du kannst annehmen oder ablehnen.\n\n- Nur OSYR auf diesem Gerät liest dafür deine Mail, und nichts davon wird dem Assistenten gezeigt. Nur während es klingelt, fragt dieses Gerät unseren Anrufserver, ob der Anruf noch wartet.\n- Dein Mailanbieter sieht, dass dieses Gerät ständig verbunden ist. Er kann auch erkennen, dass eine Mail eine OSYR-Anrufeinladung ist und welche Einladungen von derselben Person kommen.\n- Einladungen von Personen, die du nicht bestätigt hast, klingeln nie: sie bleiben gewöhnliche Mails.\n- Es klingelt nur, solange du an diesem Computer angemeldet bist.\n- Du kannst es jederzeit ausschalten: osyr call mailring off. Einladungen funktionieren immer weiter als Links.",
           "mr_quiet_offer": "Ruhezeit: von 23:00 bis 07:00 nicht klingeln?", "mr_turn_on": "Klingeln für Einladungen per Mail einschalten?", "mr_ended_unverified": "Der Anruf mit {who} endete, bevor er bestätigt war."},
    "it": {"n_in_mail": "Chiamata privata da {who} · contatto verificato", "n_in_mail_video": "Videochiamata privata da {who} · contatto verificato",
           "by_mail": "invito per posta",
           "mr_missed": "Chiamata persa da {who} (per posta)", "mr_tried": "{who} ha provato a chiamarti {n} volte (per posta)",
           "mr_body_link": "L'invito è ancora nella tua posta; il suo link funziona fino a un'ora.",
           "mr_body_quiet": "Ore di silenzio: questo dispositivo non ha squillato. L'invito è ancora nella tua posta.",
           "mr_body_muted": "Gli squilli sono silenziati: questo dispositivo non ha squillato. L'invito è ancora nella tua posta.",
           "mr_body_busy": "Eri in un'altra chiamata. L'invito è ancora nella tua posta.",
           "mr_consent_title": "Squillare per gli inviti di chiamata nella tua posta?",
           "mr_consent_body": "OSYR terrà aperta una connessione con il tuo account di posta e guarderà ogni nuova mail appena arriva. Quando arriva un invito di chiamata da un contatto verificato, questo dispositivo squilla come un telefono e puoi rispondere o rifiutare.\n\n- Solo OSYR, su questo dispositivo, legge la tua posta per questo, e niente di essa viene mostrato all'assistente. Solo mentre squilla, questo dispositivo chiede al nostro server delle chiamate se la chiamata è ancora in attesa.\n- Il tuo fornitore di posta vedrà che questo dispositivo è sempre connesso. Può anche capire che una mail è un invito di chiamata OSYR e quali inviti vengono dalla stessa persona.\n- Gli inviti di persone che non hai verificato non squillano mai: restano mail normali.\n- Squilla solo mentre hai la sessione aperta su questo computer.\n- Puoi spegnerlo in qualsiasi momento: osyr call mailring off. Gli inviti continuano sempre a funzionare come link.",
           "mr_quiet_offer": "Ore di silenzio: non squillare dalle 23:00 alle 07:00?", "mr_turn_on": "Attivare lo squillo per gli inviti per posta?", "mr_ended_unverified": "La chiamata con {who} è finita prima di essere verificata."},
    "pt": {"n_in_mail": "Chamada privada de {who} · contacto verificado", "n_in_mail_video": "Videochamada privada de {who} · contacto verificado",
           "by_mail": "convite por correio",
           "mr_missed": "Chamada perdida de {who} (por correio)", "mr_tried": "{who} tentou ligar-te {n} vezes (por correio)",
           "mr_body_link": "O convite continua no teu correio; a sua ligação funciona até uma hora.",
           "mr_body_quiet": "Horas de silêncio: este dispositivo não tocou. O convite continua no teu correio.",
           "mr_body_muted": "Os toques estão silenciados: este dispositivo não tocou. O convite continua no teu correio.",
           "mr_body_busy": "Estavas noutra chamada. O convite continua no teu correio.",
           "mr_consent_title": "Tocar com os convites de chamada do teu correio?",
           "mr_consent_body": "O OSYR vai manter uma ligação aberta à tua conta de correio e ver cada correio novo assim que chega. Quando chega um convite de chamada de um contacto verificado, este dispositivo toca como um telefone e podes atender ou recusar.\n\n- Só o OSYR, neste dispositivo, lê o teu correio para isto, e nada dele é mostrado ao assistente. Só enquanto toca, este dispositivo pergunta ao nosso servidor de chamadas se a chamada ainda está à espera.\n- O teu fornecedor de correio verá que este dispositivo está sempre ligado. Também pode saber que um correio é um convite de chamada do OSYR e que convites vêm da mesma pessoa.\n- Os convites de pessoas que não verificaste nunca tocam: ficam como correios normais.\n- Só toca enquanto tens a sessão aberta neste computador.\n- Podes desligá-lo quando quiseres: osyr call mailring off. Os convites continuam sempre a funcionar como ligações.",
           "mr_quiet_offer": "Horas de silêncio: não tocar das 23:00 às 07:00?", "mr_turn_on": "Ligar o toque para os convites por correio?", "mr_ended_unverified": "A chamada com {who} terminou antes de ser verificada."},
}
for _l, _w in MAILRING_WORDS.items():
    WORDS[_l].update(_w)


def band_seen():
    """(generation, monotonic seconds) of the red band's last beat for a call's share (osyr-recbar writes it once the
    band shows that share, above fullscreen windows, and do-not-disturb is as it should be), or (None, None)."""
    from .. import camera
    return camera.call_band_seen()


def _brief_notice(title, body, tag):
    notify.send(title, body, "normal", BRIEF_MS, replace=tag, app="OSYR camera")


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


def video_token(what, pid, nonce=None):
    """The token of the person's own yes to a camera or a share for the call of this process (VIDEO-CALLS-PLAN 7.3):
    made only by OSYR's processes from the runtime folder's secret salt, after the person's key or terminal yes. A
    fresh nonce each time ("<nonce>.<mac>"): the session takes each one once."""
    nonce = nonce or secrets.token_hex(8)
    return nonce + "." + store.token("video", "private", f"{what}:{pid}:{nonce}")


def video_token_ok(tok, what, pid):
    if not isinstance(tok, str) or tok.count(".") != 1:
        return False
    nonce = tok.split(".")[0]
    return bool(re.fullmatch(r"[0-9a-f]{16}", nonce)) and hmac.compare_digest(tok, video_token(what, pid, nonce))


def list_windows():
    """The windows a share may show, for the person's picker: [{"id", "title", "app_id"}] from osyr-call-capture
    (never a window of a secret: it refuses those itself). Empty when it cannot tell."""
    import subprocess
    try:
        out = subprocess.run(["osyr-call-capture", "--list-windows"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    res = []
    for line in out.splitlines()[:64]:
        try:
            w = json.loads(line)
        except ValueError:
            continue
        if isinstance(w, dict) and w.get("app_id") not in ("osyr-secret", "falken-passwords", "osyr-call-video", "osyr-call"):
            res.append({"id": str(w.get("id", ""))[:64], "title": str(w.get("title") or "")[:80], "app_id": str(w.get("app_id") or "")[:40]})
    return res


def sender_name():
    """How the person's invitations say who sends them: the name of their mail account, else its address ("" with no
    account). Read from Mail's own account file (MAIL_ACCOUNT, else ~/.config/osyr/mail/account.json); nothing else
    of it is read or kept."""
    path = os.environ.get("MAIL_ACCOUNT") or os.path.join(os.path.expanduser("~"), ".config", "osyr", "mail", "account.json")
    try:
        with open(path) as f:
            acc = json.load(f)
    except (OSError, ValueError):
        return ""
    if not isinstance(acc, dict):
        return ""
    name = " ".join(str(acc.get("name") or "").split())[:60]
    addr = str(acc.get("address") or "").strip()[:120]
    return name or addr


def duration(seconds):
    """"1 hour", "2 hours", "30 minutes" in the person's language (how long an invitation link is valid)."""
    seconds = int(seconds)
    if seconds % 3600 == 0 and seconds >= 3600:
        return words("dur_h1") if seconds == 3600 else words("dur_hn", n=seconds // 3600)
    return words("dur_mn", n=max(1, round(seconds / 60)))


def invitation(link, ttl, who=None, kind="voice"):
    """(subject, body) of the mail with a one-person link: plain text, who sends it first, what happens, validity, the
    check code in one line, never asks for data, "ignore it if you did not expect it", the link on its own line.
    kind "video" (ring mode, CALLS-PLAN 5.10): the subject and the first sentence say video call."""
    who = who if who is not None else sender_name()
    who = who or "OSYR"
    if kind != "video":
        return words("subject", who=who), words("body", who=who, link=link, dur=duration(ttl))
    body = WORDS[lang()]["body"]
    body = WORDS[lang()]["lead_video"] + body[body.index(". ") + 1:]   # (the first sentence says what kind of call)
    return words("subject_video", who=who), body.format(who=who, link=link, dur=duration(ttl))


def share_text(link, who=""):
    """The text that goes with the personal call link (plan 5.7), the link on its own line."""
    text = words("share", who=who or "x", link=link)
    if not who:
        text = re.sub(r" \([^()\n]*\bx\)", "", text, count=1)
    return text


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
        d = json.loads(store.read_secret(store.card_file()))
        if isinstance(d, dict) and HEX32.fullmatch(d.get("box", "")) and HEX64.fullmatch(d.get("key", "")) and d.get("seed"):
            return d
    except filekey.Locked:
        raise   # (there, but it does not open: never "no card", which would make a new identity)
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


def ring_seal(card, secret, my_card_string="", now=None, link=False, group=None):
    """The blob that rings the owner of `card` (parse_card; for a personal link, {"pk": the link's own key}): the link
    secret, sealed to that key. `link` makes it a link ring, as the page's: {s, t} and no card. `group` ({"ticket": hex,
    "n": members besides the host}) makes it a group ring (GROUP-CALLS-PLAN 7.3): {g: the group link, ticket, n, t, card}."""
    ct, ss = cc.xwing_encaps(card["pk"], os.urandom(64))
    key = cc._c.hkdf(ss, b"osyr-call ring v1" + ct, 32)
    nonce = os.urandom(12)
    if group:
        from . import groupcrypto
        body = {"g": groupcrypto.group_link_string(secret), "ticket": group["ticket"], "n": int(group["n"]),
                "t": int(now or time.time())}
    else:
        body = {"s": cc.link_string(secret), "t": int(now or time.time())}
    if not link:
        body["card"] = my_card_string
    pt = json.dumps(body, separators=(",", ":")).encode()
    box = cc._c._encrypt(key, nonce, pt, bytes([RING_TAG]) + ct)
    return base64.b64encode(bytes([RING_TAG]) + ct + nonce + box).decode()


def ring_open(c, blob, now=None, link=False):
    """{"s": link secret bytes, "t", "card": caller's card string, "link": bool, "mark"} or None (not for this key,
    broken, too old). `c["seed"]` is the key it is opened with: the card's, or with `link` the personal link's own
    (plan 5.7). A ring that opens with the link's key is a link ring by construction: no card, whatever it says."""
    try:
        raw = base64.b64decode(blob, validate=True)
        if raw[0] != RING_TAG or len(raw) < 1 + cc.XWING_CT + 12 + 16:
            return None
        ct, nonce, box = raw[1:1 + cc.XWING_CT], raw[1 + cc.XWING_CT:13 + cc.XWING_CT], raw[13 + cc.XWING_CT:]
        ss = cc.xwing_decaps(ct, cc.from_b64url(c["seed"], 32))
        key = cc._c.hkdf(ss, b"osyr-call ring v1" + ct, 32)
        pt = json.loads(cc._c._decrypt(key, nonce, box[:-16], box[-16:], bytes([RING_TAG]) + ct))
        age = (now or time.time()) - int(pt["t"])
        if not -RING_SKEW <= age <= (LINK_RING_MAX_AGE if link else RING_MAX_AGE):   # (too old, or from the future beyond a clock's drift)
            return None
        if "g" in pt and not link:      # a group call (GROUP-CALLS-PLAN 7.3): its link, a ticket that skips the lobby
            from . import groupcrypto
            if not (isinstance(pt.get("ticket"), str) and HEX64.fullmatch(pt["ticket"]) and type(pt.get("n")) is int
                    and 1 <= pt["n"] <= 24):
                return None
            return {"s": groupcrypto.parse_group_link(pt["g"]), "t": int(pt["t"]), "card": str(pt.get("card") or ""),
                    "mark": hashlib.sha256(ct).hexdigest(), "link": False, "group": True, "ticket": pt["ticket"],
                    "n": pt["n"]}
        return {"s": cc.parse_link(pt["s"]), "t": int(pt["t"]), "card": "" if link else str(pt.get("card") or ""),
                "mark": hashlib.sha256(ct).hexdigest(), "link": bool(link)}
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
    for name in trust._more_file():   # (another device of a contact, 5.10: the same cards trust.py counts)
        for text in trust.more_cards(name):
            got = parse_card(text)
            if got and got["pk"] == want["pk"]:
                return str(name)[:60]
    return ""


# --- The personal call link (plan 5.7) ---------------------------------------------------------------------

def link_commit(pk):
    """What the link itself says about its key: the first LINK_COMMIT bytes of SHA-256 of the link's public key. The
    page refuses a link card whose key does not match, so a link id taken over by someone else (who knows the link
    but not the owner's key) can never ring anybody but the owner."""
    return hashlib.sha256(pk).digest()[:LINK_COMMIT]


def mylink_derive(secret, commit):
    """(link id hex, link key) of a personal link: its secret (32 bytes) and its key commitment (LINK_COMMIT)."""
    ikm = secret + commit
    return cc._c.hkdf(ikm, b"osyr-call link id v2", 16).hex(), cc._c.hkdf(ikm, b"osyr-call link key v2", 32)


def mylink_string(server_url, secret, commit):
    return page_url(server_url) + "#" + MYLINK_PREFIX + cc.b64url(secret) + "." + cc.b64url(commit)


def parse_mylink(text):
    """(secret, commit) of a personal link (a URL or "r2.<L>.<C>"), or None."""
    frag = (text or "").strip().split("#", 1)[-1]
    if not frag.startswith(MYLINK_PREFIX):
        return None
    try:
        a, b = frag[len(MYLINK_PREFIX):].split(".")
        return cc.from_b64url(a, 32), cc.from_b64url(b, LINK_COMMIT)
    except Exception:  # noqa: BLE001
        return None


def link_card_seal(key, lid, pk, name="", hours=None):
    """nonce || AES-256-GCM of {pk, name, hours}: what the server keeps for the page and cannot read."""
    nonce = os.urandom(12)
    pt = json.dumps({"pk": cc.b64url(pk), "name": (name or "")[:40], "hours": hours}, separators=(",", ":")).encode()
    return cc.b64url(nonce + cc._c._encrypt(key, nonce, pt, LINK_CARD_AAD + bytes.fromhex(lid)))


def link_card_open(key, lid, blob, commit):
    """{"pk", "name", "hours"} or None (also when its key is not the one the link commits to)."""
    try:
        raw = cc.from_b64url(blob)
        d = json.loads(cc._c._decrypt(key, raw[:12], raw[12:-16], raw[-16:], LINK_CARD_AAD + bytes.fromhex(lid)))
        pk = cc.from_b64url(d["pk"], cc.XWING_PK)
        if not hmac.compare_digest(link_commit(pk), commit):
            return None
        return {"pk": pk, "name": str(d.get("name") or "")[:40], "hours": d.get("hours")}
    except Exception:  # noqa: BLE001
        return None


def mylink_keys(ml):
    """Everything of a stored link: {"secret", "seed", "pk", "commit", "lid", "key", "own"}. `seed` is the link's own
    X-Wing key (rings through the link are sealed to it, never to the card's); `own` proves to the server that the
    link id is this person's (link.set), also after the server forgot the mailbox."""
    secret, seed = cc.from_b64url(ml["secret"], 32), cc.from_b64url(ml["seed"], 32)
    pk = cc.xwing_keygen(seed)
    commit = link_commit(pk)
    lid, key = mylink_derive(secret, commit)
    return {"secret": secret, "seed": seed, "pk": pk, "commit": commit, "lid": lid, "key": key,
            "own": cc._c.hkdf(seed, b"osyr-call link owner v1", 16).hex()}


def mylink_new(name="", hours=None):
    secret, seed = os.urandom(32), os.urandom(32)
    ml = {"secret": cc.b64url(secret), "seed": cc.b64url(seed), "name": name, "hours": hours}
    ml["lid"] = mylink_keys(ml)["lid"]
    return ml


def mylink_file():
    return os.path.join(store.secrets_dir(), "mylink.json")


def mylink_load():
    """{"secret", "seed" (b64url), "lid", "name", "hours", and "prev" (the link before a rotation still in progress)}
    or None (no link, or turned off)."""
    try:
        d = json.loads(store.read_secret(mylink_file()))
        if isinstance(d, dict) and d.get("secret") and d.get("seed") and HEX32.fullmatch(str(d.get("lid", ""))):
            return d
    except filekey.Locked:
        raise   # (there, but it does not open: never "no link")
    except (OSError, ValueError):
        pass
    return None


def parse_hours(text):
    """"9-21" / "09-21" / "22-7" -> [9, 21]; None when it is not that."""
    m = re.fullmatch(r"\s*(\d{1,2})(?::00)?\s*-\s*(\d{1,2})(?::00)?\s*", text or "")
    if not m:
        return None
    a, b = int(m.group(1)), int(m.group(2))
    return [a, b] if 0 <= a <= 23 and 0 <= b <= 24 and a % 24 != b % 24 else None


def hours_ok(hours, when=None):
    """True when a link ring may ring now: no hours set, or this computer's clock is inside them (they may cross
    midnight: 22-7)."""
    if not (isinstance(hours, list) and len(hours) == 2):
        return True
    h = time.localtime(when).tm_hour
    a, b = hours[0], hours[1] % 24
    return a <= h < b if a < b else (h >= a or h < b)


def mylink_publish(server, ml, card=None):
    """Puts the link (its id and sealed card) on the server for the person's mailbox. Raises ServerError."""
    c = card or card_load()
    k = mylink_keys(ml)
    blob = link_card_seal(k["key"], k["lid"], k["pk"], ml.get("name", ""), ml.get("hours"))
    r = server.call("link.set", box=c["box"], key=c["key"], link=k["lid"], blob=blob, own=k["own"])
    if r.get("r") == "gone":           # the mailbox was forgotten (7 days unused): open it again, once
        open_box(server, c)
        r = server.call("link.set", box=c["box"], key=c["key"], link=k["lid"], blob=blob, own=k["own"])
    if r.get("r") == "limit":
        raise ServerError("limit")
    if r.get("r") != "ok":
        raise ServerError("bad")


def mylink_save(ml):
    store.private_dir(store.secrets_dir())
    store.write_private(mylink_file(), json.dumps(ml))


def mylink_make(server, new=False, name=None, hours=False):
    """The person's link (made the first time, or a new one with `new`), on the server. `name`/`hours` change those
    (hours=None clears them). Returns the stored dict. Raises ServerError. The file is written first, keeping the
    link before as "prev" (the listener still answers rings sealed to it), then the server switches, then "prev"
    goes; when the server refuses, the file goes back to what it was."""
    c = card_create(server)
    old = mylink_load()
    if old is None or new:
        ml = mylink_new((old or {}).get("name", ""), (old or {}).get("hours"))
    else:
        ml = {k: v for k, v in old.items() if k != "prev"}
    if name is not None:
        ml["name"] = name[:40]
    if hours is not False:
        ml["hours"] = hours
    if old is not None and old.get("lid") != ml["lid"]:
        ml["prev"] = {k: v for k, v in old.items() if k != "prev"}
    mylink_save(ml)
    try:
        mylink_publish(server, ml, c)
    except BaseException:
        if old is None:
            try:
                os.unlink(mylink_file())
            except OSError:
                pass
        else:
            mylink_save(old)
        raise
    ml.pop("prev", None)
    mylink_save(ml)
    return ml


def mylink_off(server):
    """Turns the personal link off: on the server first, then here. -> True when there was one."""
    c = card_load()
    had = mylink_load() is not None
    if c is not None:
        r = server.call("link.off", box=c["box"], key=c["key"])
        if r.get("r") == "limit":
            raise ServerError("limit")
    try:
        os.unlink(mylink_file())
    except OSError:
        pass
    return had


def decline_room(server, secret):
    """Tells a browser caller no: joins its room and ends it at once (the page says the call was not taken)."""
    d = cc.derive_link(secret)
    try:
        r = server.call("room.join", timeout=10, room=d["room"].hex(), join=d["join"].hex())
        if r.get("r") == "ok":
            server.call("room.end", timeout=5, room=d["room"].hex(), cap=r["cap"])
    except ServerError:
        pass


def peek_room(server, secret):
    """Ring mode (CALLS-PLAN 5.10): "waiting" while the link's room waits for its guest, else "gone" (answered,
    ended, unknown: the server never tells them apart). Read only: nothing is joined. Raises ServerError (network,
    limit, bad). A ringing device asks this every few seconds and stops at the first "gone"."""
    d = cc.derive_link(secret)
    r = server.call("room.peek", timeout=10, room=d["room"].hex(), join=d["join"].hex())
    if r.get("r") == "limit":
        raise ServerError("limit")
    if r.get("r") not in ("waiting", "gone"):
        raise ServerError("bad")
    return r["r"]


def ring_tags(name, room, recipient, kind="voice", now=None):
    """The X-OSYR-Ring values for an invitation mail to `recipient` for the room `room` (16 bytes): one per verified
    card of the contact `name` that has a pair ring key made with this device's card (ringkey.py), at most 4. []
    when this device has no card, the contact no verified card, or the keys do not open (a trace says which)."""
    try:
        mine = card_load()
        if not mine or not name:
            return []
        my_fp = trust.fingerprint(cc.xwing_keygen(cc.from_b64url(mine["seed"], 32)))
        return ringkey.tags_for(trust.ring_cards(name), my_fp, room, recipient, kind, now)
    except filekey.Locked:
        trace.record("call private", "ring tag", "CALL_KEYS_LOCKED", 0, None)
    except (OSError, ValueError):
        trace.record("call private", "ring tag", "RING_TAG_FAILED", 0, None)
    return []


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

REASONS = {"lost": "CONNECTION_LOST", "identity": "IDENTITY_FAILED", "hangup": "ended", "other": "ended_other", "not_secure": "NOT_SECURE", "no_frames": "NOT_PRIVATE",
           "ice_failed": "ICE_FAILED", "network": "NO_NETWORK", "limit": "LIMIT", "no_helper": "NO_HELPER",
           "audio": "NO_AUDIO", "helper": "HELPER_ENDED", "no_keys": "INTERNAL", "bad_input": "INTERNAL",
           "internal": "INTERNAL"}


class Session:
    """One private call, as side "a" (the one who made the link or rang) or "b" (the guest / the one rung).

    run() returns when the call is over; the reason is in .reason (a fixed word, also the trace's code)."""

    def __init__(self, side, secret, cap=None, name="", server=None, helper=None, run=None, notice=None,
                 start_time=None, stun=None, identity=None, speak=None, video=None, brief=None):
        self.side = side
        self.cap, self.name = cap, name
        self.server = server or Server()
        self.helper_cmd = helper
        self.run_dir = run or store.run_dir()
        self.notice = notice or (lambda title, body, tag: notify.send(title, body, "critical", 60000, replace=tag))
        # a short notice on the overlay layer (above fullscreen windows): the band and the bar are the lasting signs
        self.brief = brief or (notice if notice is not None else _brief_notice)
        self.stun = stun or settings()["stun"]
        self.identity = identity
        # video only with a real helper and the two video programs installed (media.py); tests pass video=True
        self.want_video = (helper is not None and media.available()) if video is None else bool(video)
        self.peer = rtc.Peer(side, secret, self._api, self._start_helper, ice=self.stun, cap=cap, identity=identity,
                             video=self.want_video)
        self.speak = speak if speak is not None else (say if settings()["say_code"] else (lambda *a: None))
        # None: no long-term keys (a link call); "pending": waiting for the other's proof; then "verified" (same key
        # as when the person confirmed the emoji), "changed" (another key: warn) or "new" (proven, not yet verified)
        self.trust = "pending" if identity else None
        self._pair = None      # the pair ring key of this call (rtc.Peer.pair_ring_key), in memory until it ends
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
        self.via = None          # "mail": a ring for a mail invitation (ring mode, 5.10), for the history
        # video (VIDEO-CALLS-PLAN 7, 8.3): what is on, in counts only; never a picture or a window title here
        self.video = {"cam": False, "share": False, "peer_cam": False, "peer_share": False, "tiles": 0}
        self.video_stats = {}
        # what is shared, for the band ("screen" or "window", never which window) and whether the whole-screen share
        # is blacked out now because a private window is on screen
        self.share_kind, self.share_paused, self._share_gen = None, False, 0
        # self.video, share_paused and _share_gen change from several threads (the person's commands, the helper's
        # events, the capture's events, the band's watch): each change and each state written under this lock
        self._vlock = threading.RLock()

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
        if not self.want_video:
            return rtc.RtcHelper.from_command(self.helper_cmd, stderr=os.path.join(self.run_dir, "rtc.err"))
        m = media.VideoMedia(title=words("win_title"),
                             on_off=self._source_ended, gate=self._gate, on_private=self._share_private)
        try:
            h = rtc.RtcHelper.from_command(list(self.helper_cmd) + m.helper_args(), stderr=os.path.join(self.run_dir, "rtc.err"),
                                           pass_fds=m.pass_fds())
        except OSError:
            m.close()
            m.after_helper_started()
            raise
        m.after_helper_started()
        # a viewer decodes only from a key frame: when it (re)starts or asks, the helper asks the other side (PLI)
        m.ask_key = lambda track, h=h: h.send({"op": "keyframe", "track": track})
        self.peer.media = m
        return h

    def _gate(self, track, nonce):
        """The marks go up first (SECURITY.md 11b): the camera waits for the bar's "● CAM call"; a share for the
        red band (osyr-recbar reads the state file written here and beats while the band is on screen): no beat
        within BAND_WAIT_S, no share (SHARE_NO_BAND). Then a short notice on the overlay layer, and a watch that
        stops the share if the band stops beating for BAND_GRACE_S (as a screen recording)."""
        from .. import camera
        if track != "camera":
            with self._vlock:
                self.video["share"] = True        # (shown at once; set back if the share does not start)
                self.share_paused = False
                self._share_gen += 1
                gen = self._share_gen
                self.write_state()
            camera.refresh_bar()
            mine = self._band_id(gen)
            t0 = time.monotonic()
            while True:
                g, mono = band_seen()
                if g == mine and mono is not None and mono >= t0:
                    break
                if time.monotonic() - t0 > BAND_WAIT_S:
                    with self._vlock:
                        if self._share_gen == gen:
                            self.video["share"] = False
                            self.write_state()
                    return False
                time.sleep(0.1)
            text = words("band_share_screen" if self.share_kind == "screen" else "band_share_window")
            self._brief(text, "", "osyr-call-share")
            threading.Thread(target=self._band_watch, args=(gen,), daemon=True).start()
            return True
        return camera.call_gate(nonce)

    def _band_id(self, gen):
        """The band generation of this process's share number gen, as the state file and osyr-recbar's beat say it."""
        return f"{os.getpid()}.{gen}"

    def _brief(self, title, body, tag):
        try:
            self.brief(title, body, tag)
        except Exception:  # noqa: BLE001 (a notice that does not show never stops the call; the band still does)
            pass

    def _band_watch(self, gen):
        """While this share lasts the band must keep beating with its generation (monotonic clock), else the share
        stops (SHARE_NO_BAND)."""
        mine = self._band_id(gen)
        while gen == self._share_gen and self.video["share"] and self.state != "ended":
            time.sleep(1)
            g, mono = band_seen()
            lost = g != mine or mono is None or time.monotonic() - mono > BAND_GRACE_S
            if lost and gen == self._share_gen and self.video["share"]:
                self.on_video("off", {"track": "screen", "why": "SHARE_NO_BAND"})
                return

    def _share_private(self, track, on):
        """The capture blacks out a whole-screen share while a private window is on screen (or no longer): the person
        is told (a short notice, the band) and the trace says so; never a silent black share."""
        with self._vlock:
            if track != "screen" or not self.video["share"] or bool(on) == self.share_paused:
                return
            self.share_paused = bool(on)
            self.write_state()
        self.trace("share", "SHARE_PAUSED_PRIVATE" if on else "SHARE_RESUMED")
        if on:
            self._brief(words("n_share_paused"), words("n_share_paused_body"), "osyr-call-share")
        else:
            self._brief(words("n_share_resumed"), "", "osyr-call-share")

    def _source_ended(self, track, why):
        self.on_video("off", {"track": track, "why": why})

    # state file (for the bar, Talk, osyr call status); never the link, the secret or an address
    def write_state(self):
        with self._vlock:
            self._write_state()

    def _write_state(self):
        c = {"state": self.state, "peer": self.name or "guest", "kind": "private", "muted": self.muted,
             "seconds": int(time.time() - self.connected_at) if self.connected_at else 0, "trust": self.trust,
             "video": dict(self.video, possible=self.video_possible())}
        if self.video["share"]:      # (the band's words and generation: osyr-recbar, camera.call_band)
            c["share_kind"], c["share_paused"] = self.share_kind or "window", self.share_paused
            c["band"] = self._band_id(self._share_gen)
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
            try:
                self.trust = trust.state(self.name, self.identity["peer"]) if self.name else "new"
            except filekey.Locked:   # (the verified contacts do not open: shown as not verified, nothing saved)
                self.trust = "new"
                self.trace("identity", "CALL_KEYS_LOCKED")
            except OSError:          # (a changed key whose mark could not be written: warned as changed all the same)
                self.trust = "changed"
                self.trace("identity", "CALL_TRUST_WRITE_FAILED")
            self._pair = self.peer.pair_ring_key()
            if self.trust == "verified":
                self.keep_pair_key()
            self.write_state()
            self.trace("identity", "OK", self.trust)
            self.tell_code()
        elif kind == "state" and data == "connected" and not self.connected_at:
            self.connected_at = time.time()
            self.state, self.answered = "active", True
            self.write_state()
            self.trace("connected", "OK")
        elif kind == "state" and data == "reconnecting":      # plan 5.8: the path broke, a new one is being made
            self.state = "reconnecting"
            self.write_state()
            self.trace("reconnecting", "RECONNECTING")
            self.notice(words("n_reconnecting"), "", "osyr-call-private")
        elif kind == "state" and data == "reconnected":
            self.state = "active"
            self.write_state()
            self.trace("reconnected", "OK")
            self.notice(words("n_reconnected"), "", "osyr-call-private")
        elif kind == "guard":
            self.trace("guard", "OK")
        elif kind == "stats" and isinstance(data, dict):
            self.stats = {k: data.get(k) for k in ("sent", "opened", "dropped", "rtp_ext", "ext_ids")}
            v = data.get("video")
            if isinstance(v, dict):
                self.video_stats = {t: {k: (v.get(t) or {}).get(k) for k in ("sent", "opened", "dropped", "keyframes")}
                                    for t in ("camera", "screen")}
        elif kind == "video_peer":
            self.on_video("peer", data)
        elif kind == "video" and isinstance(data, dict):
            if data.get("dir") == "recv":
                t = "peer_cam" if data["track"] == "camera" else "peer_share"
                with self._vlock:
                    self.video[t] = bool(data.get("on")) or self.video[t]
                    self.video["tiles"] = sum(1 for k in ("peer_cam", "peer_share") if self.video[k])
                    self.write_state()
            elif not data.get("on") and self.video["cam" if data["track"] == "camera" else "share"]:
                self.on_video("off", {"track": data["track"], "why": "VIDEO_NOT_PRIVATE"})
        elif kind == "video_error" and isinstance(data, dict):
            if data.get("dir") != "recv" and data.get("why") in ("source", "encoder"):
                self.on_video("off", {"track": data["track"], "why": "VIDEO_FAILED"})

    def keep_pair_key(self):
        """Ring mode (CALLS-PLAN 5.10): keeps this call's pair ring key for the other card, only once that card is
        verified (at once for a verified contact, else when the person confirms the emoji). Traced by code only."""
        if self._pair is None or not self.identity:
            return
        try:
            kept = trust.remember_pair(self.identity["peer"], self.identity["pk"], self._pair)
            self.trace("pair key", "OK" if kept else "PAIRKEY_NOT_VERIFIED")
        except filekey.Locked:
            self.trace("pair key", "CALL_KEYS_LOCKED")
        except (OSError, ValueError):
            self.trace("pair key", "PAIRKEY_WRITE_FAILED")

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
        try:
            trust.mark(self.name, self.identity["peer"])
        except filekey.Locked:
            return {"ok": False, "code": "CALL_KEYS_LOCKED"}
        except OSError:
            self.trace("verify", "CALL_TRUST_WRITE_FAILED")
            return {"ok": False, "code": "CALL_TRUST_WRITE_FAILED"}
        self.trust = "verified"
        self.keep_pair_key()
        self.write_state()
        self.trace("verify", "OK")
        return {"ok": True, "data": {"verified": "verified", "name": self.name}}

    def video_possible(self):
        return bool(getattr(self.peer, "video_ok", False))

    def video_op(self, op, kw):
        """camera / share / video (videocli.py). ON needs the person's token, once; OFF is free."""
        if op == "video":
            return {"ok": True, "data": {"video": dict(self.video, possible=self.video_possible())}}
        on = kw.get("on") is True
        what = "cam" if op == "camera" else "share"
        if on:
            tok = kw.get("token")
            # (the token says the person's own yes came through an OSYR process that can read the runtime salt:
            # the call window's key, or the command typed at a terminal; the osyr tool refuses ON before making one)
            if tok in self.used_tokens or not video_token_ok(tok, op, os.getpid()):
                self.trace(op, "CALL_VIDEO_NO_YES")
                return {"ok": False, "code": "CALL_VIDEO_NO_YES"}
            self.used_tokens.add(tok)
            if not self.video_possible():
                self.trace(op, "VIDEO_UNAVAILABLE")
                return {"ok": False, "code": "VIDEO_UNAVAILABLE", "data": {"video": dict(self.video, possible=False)}}
            if op == "share" and kw.get("target") != "screen" and not str(kw.get("target") or "").startswith("window:"):
                return {"ok": False, "code": "SHARE_CANCELLED"}
            if op == "share":
                self.share_kind = "screen" if kw.get("target") == "screen" else "window"
        else:
            # (marked off before the helper is told: its "video off" event is then this stop, not a track the helper
            # turned off by itself, which on_event would trace as VIDEO_NOT_PRIVATE)
            with self._vlock:
                self.video[what] = False
                if op == "share":
                    self.share_paused = False
                    self._share_gen += 1
        r = self.peer.video(op, on, kw.get("target")) if hasattr(self.peer, "video") else {"ok": not on, "code": "VIDEO_UNAVAILABLE"}
        with self._vlock:
            self.video[what] = bool(on and r.get("ok"))
            self.write_state()
        if op == "camera" or not on or not r.get("ok"):
            from .. import camera
            if op == "camera" and not (on and r.get("ok")):
                camera.call_gate_end()
            camera.refresh_bar()
        code = ("CAMERA_ON" if on else "CAMERA_OFF") if op == "camera" else \
            (("SHARE_SCREEN" if kw.get("target") == "screen" else "SHARE_WINDOW") if on else "SHARE_STOPPED")
        self.trace(op, code if r.get("ok") else r.get("code") or "VIDEO_FAILED")
        out = {"ok": bool(r.get("ok")), "data": {"video": dict(self.video, possible=self.video_possible())}}
        if not r.get("ok"):
            out["code"] = r.get("code") or "VIDEO_FAILED"
        return out

    def on_video(self, kind, data):
        """Events of the other side's video (the sealed {"t":"video"} message, tiles shown): counts only."""
        if kind == "peer":
            with self._vlock:
                self.video["peer_cam"], self.video["peer_share"] = bool(data.get("cam")), bool(data.get("share"))
        elif kind == "tiles":
            with self._vlock:
                self.video["tiles"] = int(data or 0)
        elif kind == "off":           # a track stopped by itself (not private, the source or the encoder gone):
            op = "camera" if data.get("track") == "camera" else "share"     # stopped everywhere, as a person's off
            with self._vlock:
                self.video["cam" if op == "camera" else "share"] = False
                if op == "share":
                    self.share_paused = False
                    self._share_gen += 1
                self.write_state()
            self.trace(op, str(data.get("why") or "VIDEO_FAILED"))
            try:
                if hasattr(self.peer, "video"):
                    self.peer.video(op, False)
            except Exception:  # noqa: BLE001 (the call goes on; the capture is stopped below anyway)
                pass
            m = getattr(self.peer, "media", None)
            if m is not None:        # (the source stops even when telling the helper failed: rtc.Peer.video too)
                try:
                    m.stop("camera" if op == "camera" else "screen")
                except Exception:  # noqa: BLE001
                    pass
            from .. import camera
            if op == "camera":
                camera.call_gate_end()
            self.write_state()
            camera.refresh_bar()
            return
        self.write_state()

    # control (osyr call hangup / mute / status / verify / camera / share / video)
    def handle(self, op, **kw):
        if op in ("camera", "share", "video"):
            return self.video_op(op, kw)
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
                                                  "muted": self.muted, "trust": self.trust,
                                                  "video": dict(self.video, possible=self.video_possible())}}}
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
        if self.peer.media is not None:
            self.peer.media.close()
            from .. import camera
            camera.call_gate_end()
        self.video.update(cam=False, share=False)
        self.write_state()
        if self.side == "b" and self.peer.cap is None:   # never got into the room (wrong or used link)
            self.trace("fail", self.reason.upper())
            return self.reason
        self.close_out()
        return self.reason

    def close_out(self):
        self._pair = None
        seconds = int(time.time() - self.connected_at) if self.connected_at else 0
        ok = self.reason in ("ended", "ended_other")
        self.trace("ended" if ok else "fail", (self.reason or "INTERNAL").upper(), f"sent {self.stats.get('sent')} opened {self.stats.get('opened')} "
                   f"dropped {self.stats.get('dropped')}" if self.stats else None)
        h = {"t": store.now(), "dir": "out" if self.side == "a" else "in", "peer": "private",
             "name": self.name, "answered": self.answered, "seconds": seconds, "kind": "private"}
        if self.via:
            h["via"] = self.via
        store.add_history(h)
        unproven = self.peer.id_outcome() == "missing" and self.code is not None
        who = self.name or words("unknown")
        if unproven and self.via != "mail" and self.reason == "CONNECTION_LOST":
            # both facts: it was the connection, and the other side was not verified (a hostile bye can claim "lost")
            self.notice(words("n_fail"), words("lost") + " " + words("mr_ended_unverified", who=who), "osyr-call-private")
        elif unproven and (self.via == "mail" or self.reason not in ("IDENTITY_FAILED", "NOT_SECURE", "ended")):
            # the call ended before the other side's proof came: no accusation, but say it was not verified, or an
            # impostor that ends first would leave only "call ended". A ring by mail says it however it ended; any
            # other ring also has, above and below, the lost connection, the warning and the person's own hang-up
            self.notice(words("n_end"), words("mr_ended_unverified", who=who), "osyr-call-private")
        elif self.reason == "IDENTITY_FAILED" or (unproven and self.reason == "NOT_SECURE"):
            # (NOT_SECURE before the proof: something wrong DID arrive, a malformed proof or a message that does not
            # open; the reason and the trace stay, only the notice is the warning)
            self.notice(words("n_fail"), words("identity_fail", who=who), "osyr-call-private")
        elif self.reason == "CONNECTION_LOST":
            self.notice(words("n_fail"), words("lost"), "osyr-call-private")
        elif not ok:
            self.notice(words("n_fail"), self.reason or "", "osyr-call-private")
        else:
            self.notice(words("n_end"), "", "osyr-call-private")


# --- The control socket ----------------------------------------------------------------------------------

def peer_uid(conn):
    """The uid of the process at the other end of a Unix socket (SO_PEERCRED), or None when it cannot be told."""
    try:
        raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        return struct.unpack("3i", raw)[1]
    except (OSError, AttributeError, struct.error):
        return None


class Control:
    """A Unix socket (0600, in the 0700 runtime folder) for osyr call answer | hangup | mute | status, and the mail
    watcher's ring_mail (ring mode, 5.10). Only a process of this same user is answered (its peer credentials are
    checked on every connection), whatever the socket's mode."""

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
        os.chmod(self.path, 0o600)
        self.ino = os.stat(self.path).st_ino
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
            if peer_uid(conn) != os.getuid():
                trace.record("call private", "control", "CALL_CTRL_FOREIGN")
                return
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
            if os.stat(self.path).st_ino == self.ino:   # (never another's socket that took this path since)
                os.unlink(self.path)
        except OSError:
            pass


def ask(op, run=None, wait=8, **kw):
    """Asks the running private call (or listener) to do something: (answer, None), or (None, why) with why "absent"
    (no socket, nobody listening) or what went wrong with one that is there ("timeout", "no_reply", "bad_reply", the
    error's name). 12 Dec 2026 (review): as daemon.ask, so that a call that hangs is never taken for no call."""
    path = store.private_socket(run)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(wait)
        try:
            s.connect(path)
        except (FileNotFoundError, ConnectionRefusedError):
            return None, "absent"
        s.sendall((json.dumps(dict(op=op, **kw)) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
        if not data.strip():
            return None, "no_reply"
        res = json.loads(data)
    except TimeoutError:
        return None, "timeout"
    except (ConnectionResetError, BrokenPipeError):
        return None, "no_reply"     # (it closed on us: the same as closing without a word)
    except ValueError:
        return None, "bad_reply"
    except OSError as e:
        return None, type(e).__name__
    finally:
        s.close()
    return (res, None) if isinstance(res, dict) else (None, "bad_reply")


def request(op, run=None, **kw):
    """Asks the running private call (or listener) to do something; None when there is none or it did not answer."""
    return ask(op, run, **kw)[0]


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
    """Waits on the person's mailbox; a ring shows a notice and waits for `osyr call answer`.

    It also rings for a mail invitation (ring mode, 5.10): the mail watcher (osyr/call/mailring.py) hands it one over
    the control socket (op ring_mail) when this listener runs, or runs a Listener of its own while it rings. One ring
    at a time (ring_lock): one ringing owner."""

    def __init__(self, server=None, helper=None, run=None, notice=None, card=None, answer_s=RING_ANSWER_S, speak=None,
                 peek_every=PEEK_EVERY_S):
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
        self.ring_lock = threading.Lock()
        self.ring_lock_seen = threading.Lock()
        self.mail_seen = {}           # rooms rung by a mail hand-off: sha256(room) -> time (in memory)
        self.gone = threading.Event()    # a mail ring's room is gone (room.peek): the caller hung up or it was answered
        self.peek_every = peek_every
        self.last = None         # how the last ring ended: answered, missed, refused, gone (for the tests and traces)

    def handle(self, op, **kw):
        if op == "ring_mail":
            return self.ring_mail(kw)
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
        ml = None
        for ring in r.get("rings") or []:
            self.after = max(self.after, int(ring["n"]))
            if ring.get("link"):                # through the personal link (plan 5.7): only the link's own key opens it
                ml = ml or mylink_load()
                info = None
                for m in ([ml] + ([ml["prev"]] if isinstance(ml.get("prev"), dict) else [])) if ml else []:
                    info = info or ring_open(m, ring["blob"], link=True)
                if ml is None or info is None:
                    trace.record("call private", "ring", "OLD_LINK")    # rotated, off, or not for us: never rings
                    continue
            else:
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
            if info["link"] and not hours_ok(ml.get("hours")):
                trace.record("call private", "ring", "OUT_OF_HOURS")
                decline_room(self.server, info["s"])
                continue
            self.rings_seen += 1
            n += 1
            self.ring(info)
        return n

    def ring_mail(self, kw):
        """The mail watcher hands over a ring (op ring_mail; the control socket answers only this same user). Nothing
        it says is taken on trust but the link: the card must be a verified ring card of a contact now, the name
        comes from the person's contacts, and the tag's time must still be fresh (mailring.handoff_info)."""
        from . import mailring
        info = mailring.handoff_info(kw)
        if info is None:
            trace.record("call mailring", "handoff", "MAILRING_HANDOFF_BAD")
            return {"ok": False, "code": "CALL_BAD_RING"}
        # a room rings once here too (the watcher's seen-set is on disk; this one is the listener's own, in memory)
        now = time.time()
        mark = hashlib.sha256(cc.derive_link(info["s"])["room"]).hexdigest()
        with self.ring_lock_seen:
            self.mail_seen = {k: v for k, v in self.mail_seen.items() if now - v <= mailring.SEEN_KEEP_S}
            if mark in self.mail_seen:
                trace.record("call mailring", "handoff", "MAILRING_SEEN")
                return {"ok": False, "code": "CALL_BAD_RING"}
            self.mail_seen[mark] = now
        if not self.ring_async(info):
            return {"ok": False, "code": "CALL_BUSY"}
        return {"ok": True}

    def ring_async(self, info):
        """Rings in a thread of its own; False (nothing done) when this listener is ringing or in a call already."""
        if self.session is not None or self.pending is not None or not self.ring_lock.acquire(blocking=False):
            return False

        def go():
            try:
                self._ring(info)
            except Exception:  # noqa: BLE001 (a ring that breaks is a trace, never the listener's end)
                trace.record("call private", "ring", "INTERNAL")
            finally:
                self.ring_lock.release()
        threading.Thread(target=go, daemon=True).start()
        return True

    def ring(self, info):
        with self.ring_lock:
            self._ring(info)

    def _peek_loop(self, secret, done):
        """While a mail ring rings: room.peek every peek_every seconds; the first "gone" stops the ring (and the
        asking: a forgotten room would cost a wrong guess per ask). A server that cannot tell (an old one without
        room.peek, no network, a limit) is not asked again: the ring then lasts its whole time."""
        while not done.wait(self.peek_every):
            try:
                if peek_room(self.server, secret) == "gone":
                    self.gone.set()
                    return
            except ServerError:
                return

    def _ring(self, info):
        via_link = bool(info.get("link"))
        via_mail = info.get("via") == "mail"
        # a link ring's caller is unknown whatever it says: no name, no card, no identity proof (plan 5.7); a card
        # ring's name is only claimed until the call proves the card key: the notice says so. A mail ring's name is
        # the contact whose VERIFIED card made its tag (mailring.py checked the tag; the call proves the card again)
        if via_mail:
            name = info["name"]
        else:
            name = name_of_card(info["card"]) if info["card"] and not via_link else ""
        shown = words("unproven", who=name) if name else words("unknown")
        group = bool(info.get("group"))
        self.pending = {"s": info["s"], "name": name, "card": "" if via_link else info["card"], "group": group,
                        "ticket": info.get("ticket")}
        self.answer.clear()
        self.refuse.clear()
        self.gone.clear()
        self.write_idle()
        done = threading.Event()
        if via_mail:
            video = info.get("kind") == "video"
            self.notice(words("n_in_mail_video" if video else "n_in_mail", who=name),
                        words("by_mail") + " · " + words("n_in_keys"), "osyr-call-private")
            if self.speak:
                self.speak(words("n_in_mail_video" if video else "n_in_mail", who=name))
            threading.Thread(target=self._peek_loop, args=(info["s"], done), daemon=True).start()
        elif via_link:
            self.notice(words("n_in_link"), words("via_link") + " · " + words("n_in_keys"), "osyr-call-private")
            if self.speak:
                self.speak(words("n_in_link"))
        elif group:
            from . import group as grp
            self.notice(grp.words("n_in_group", who=shown, n=info["n"]), words("n_in_keys"), "osyr-call-private")
        else:
            self.notice(words("n_in", who=shown), words("n_in_keys"), "osyr-call-private")
        trace.record("call private", "ring", "OK", None, ("group " if group else "") + ("mail" if via_mail else "link" if via_link else "known" if name else "unknown"))
        end = time.time() + self.answer_s
        while time.time() < end and not (self.answer.is_set() or self.refuse.is_set() or self.stop.is_set()
                                         or self.gone.is_set()):
            time.sleep(0.05)
        done.set()
        pending, self.pending = self.pending, None
        if not self.answer.is_set():
            h = {"t": store.now(), "dir": "in", "peer": "private", "name": name, "answered": False, "seconds": 0,
                 "kind": "private"}
            if via_mail:
                h["via"] = "mail"
            store.add_history(h)
            self.last = "gone" if self.gone.is_set() else "refused" if self.refuse.is_set() else "missed"
            if via_mail and self.gone.is_set():  # the caller hung up, or another of the person's devices answered
                trace.record("call mailring", "ring", "MAILRING_GONE")
            else:
                trace.record("call private", "ring", "MISSED" if not self.refuse.is_set() else "REFUSED")
            if via_link or (via_mail and self.refuse.is_set() and not self.gone.is_set()):
                decline_room(self.server, pending["s"])   # (the caller is told at once, not after its own wait)
            self.write_idle()
            return
        self.last = "answered"
        if pending.get("group"):
            from . import group as grp
            self.session = grp.GroupSession(pending["s"], host=False, ticket=pending["ticket"], name=grp.own_name(self.card),
                                            server=self.server, helper=self.helper, run=self.run_dir, notice=self.notice,
                                            speak=self.speak, caller=name)
        else:
            self.session = Session("b", pending["s"], name=name, server=self.server, helper=self.helper, run=self.run_dir,
                                   notice=self.notice, identity=identity_for(pending["card"], self.card), speak=self.speak)
            if via_mail:
                self.session.via = "mail"
        try:
            self.session.run()
            sess = self.session
            # the mail said "verified contact" and the call's own proof (5.6) with that card came and was WRONG
            # (rtc's id_outcome, never inferred from how the call ended): the pair ring keys of that card go (review
            # point 8). A proof that never came (a hang-up, the server's end, a stall, the network) proves nothing
            # either way: the call ends quietly and the keys stay (Session.close_out says "ended before verified")
            peer = getattr(sess, "peer", None)    # (a group call's session has none: never a mail ring)
            if via_mail and peer is not None and peer.id_outcome() == "wrong":
                try:
                    ringkey.forget_cards([info["fp"]])
                    trace.record("call mailring", "proof", "MAILRING_PROOF_FAILED")
                except (OSError, filekey.Locked):
                    trace.record("call mailring", "proof", "MAILRING_KEYS_WRITE_FAILED")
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
