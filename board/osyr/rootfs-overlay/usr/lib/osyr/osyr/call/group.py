"""Private GROUP calls on the OSYR desktop (docs/GROUP-CALLS-PLAN.md, piece G5): the running call (GroupSession, a
detached process like the 1:1 Session), the group made by the command, the rings with tickets, and the words.

The protocol is osyr/call/grouppeer.py (GroupPeer, the same as the page's group.js); the media is osyr-call-rtc in group
mode. What the assistant may know: that a group call was started, how many are in it or waiting, whether this
computer is the host, and how it ended (a code). Never the link, a ticket, the group code, an address, or what
anyone says their name is: the call window and the notices show those to the person only (names are the members'
own words, marked as such).
"""
import hmac
import json
import os
import sys
import threading
import time

from .. import notify, trace
from . import grouppeer as gp
from . import groupcrypto as gc
from . import private as pv
from . import rtc
from . import store

MAX = gp.MAX                 # without a forwarder (the mesh)
SFU_MAX = gp.SFU_MAX         # when the call server has one (G6)
RING_MAX = SFU_MAX - 1       # rung at once; make_group says how many this server's groups take

WORDS = {
    "es": {"win_title": "Llamada de grupo privada", "n_wait": "Llamada de grupo: esperando a que entren",
           "n_in_group": "Llamada de grupo privada de {who} ({n} invitados)",
           "n_code": "Llamada de grupo · código de comprobación",
           "n_code_body": "Una persona lee estos 4 dibujos en voz alta y todos comprueban: {code}. Si no coinciden, cuelga.",
           "n_code_new": "Llamada de grupo · el código ha cambiado",
           "n_code_new_body": "Alguien ha entrado o salido: volved a comprobar los 4 dibujos: {code}.",
           "n_knock": "Llamada de grupo: alguien quiere entrar", "n_knock_body": "Dice ser: {name}. Mira la ventana de la llamada (a + Intro: dejar entrar).",
           "n_unadmitted": "Llamada de grupo: el servidor ha metido a alguien que tú no dejaste entrar. No está en la llamada; si no lo esperas, cuelga.",
           "n_end": "Llamada de grupo terminada", "n_fail": "La llamada de grupo no se pudo hacer",
           "say_code": "Código del grupo: {code}.", "say_code_new": "El código ha cambiado: {code}.",
           "win_code": "Código del grupo (una persona lo lee en voz alta; todos comprueban; si no coincide, cuelga)",
           "win_code_wait": "El código aparece cuando todos tienen las claves…", "win_members": "En la llamada",
           "win_you": "tú", "win_host": "anfitrión", "win_says": "dice ser «{name}»", "win_noname": "sin nombre",
           "win_rung": "{name}, de tus contactos (llamado por ti)", "win_lobby": "Esperando para entrar",
           "win_locked": "Cerrada: nadie más puede llamar a la puerta.", "win_on": "En llamada", "win_wait": "Esperando…",
           "win_unadmitted": "⚠ El servidor ha metido a alguien que no dejaste entrar (no está en la llamada).",
           "win_host_is": "Anfitrión: {who}", "win_host_you": "Eres el anfitrión: decides quién entra.",
           "win_keys_host": "a + Intro: dejar entrar al primero · d + Intro: no dejarle · q N + Intro: quitar al número N · c + Intro: cerrar/abrir · m: silenciar · h: colgar",
           "win_keys": "m + Intro: silenciar · h + Intro: colgar",
           "link_in_clip": "El enlace del grupo está en el portapapeles (y en la pantalla, con su código QR). Sirve para varias personas hasta que termine la llamada; tú dejas entrar a cada una.",
           "q_link": "¿Empezar una llamada de grupo privada y mostrarte su enlace (solo a ti)?",
           "q_ring": "¿Hacer sonar una llamada de grupo privada en el OSYR de {who}?",
           "win_muted": "Micrófono apagado: m + Intro para hablar.",
           "q_join": "¿Entrar en la llamada de grupo cuyo enlace está ahora en el portapapeles (lo copiaste tú)? Entrarás con el micrófono apagado: m + Intro en la ventana de la llamada para hablar.",
           "q_noname": "no ha dado ningún nombre", "q_admit": "¿Dejar entrar en la llamada a la persona que {who}?",
           "q_deny": "¿No dejar entrar a la persona que {who}?",
           "q_remove": "¿Quitar de la llamada a {who}?",
           "q_lock": "¿Cerrar la llamada de grupo (nadie más puede llamar a la puerta)?", "q_unlock": "¿Abrir otra vez la llamada de grupo?",
           "q_leave": "¿Salir de la llamada de grupo?"},
    "en": {"win_title": "Private group call", "n_wait": "Group call: waiting for people to join",
           "n_in_group": "Private group call from {who} ({n} invited)",
           "n_code": "Group call · check code",
           "n_code_body": "One person reads these 4 pictures aloud and everyone checks: {code}. If they differ, hang up.",
           "n_code_new": "Group call · the code changed",
           "n_code_new_body": "Someone joined or left: check the 4 pictures again: {code}.",
           "n_knock": "Group call: someone wants to join", "n_knock_body": "Says they are: {name}. See the call window (a + Enter: let in).",
           "n_unadmitted": "Group call: the server added someone you did not let in. They are not in the call; if you did not expect this, hang up.",
           "n_end": "Group call ended", "n_fail": "The group call could not be made",
           "say_code": "Group code: {code}.", "say_code_new": "The code changed: {code}.",
           "win_code": "Group code (one person reads it aloud; everyone checks; if it differs, hang up)",
           "win_code_wait": "The code appears when everyone holds the keys…", "win_members": "In the call",
           "win_you": "you", "win_host": "host", "win_says": "says they are \"{name}\"", "win_noname": "no name",
           "win_rung": "{name}, from your contacts (you rang them)", "win_lobby": "Waiting to join",
           "win_locked": "Locked: nobody else can knock.", "win_on": "In a call", "win_wait": "Waiting…",
           "win_unadmitted": "⚠ The server added someone you did not let in (they are not in the call).",
           "win_host_is": "Host: {who}", "win_host_you": "You are the host: you decide who comes in.",
           "win_keys_host": "a + Enter: let the first one in · d + Enter: refuse them · r N + Enter: remove number N · l + Enter: lock/unlock · m: mute · h: hang up",
           "win_keys": "m + Enter: mute · h + Enter: hang up",
           "link_in_clip": "The group link is in the clipboard (and on the screen, with its QR code). It works for several people until the call ends; you let each one in.",
           "q_link": "Start a private group call and show you its link (only you)?",
           "q_ring": "Ring a private group call on the OSYR of {who}?",
           "win_muted": "Microphone off: m + Enter to talk.",
           "q_join": "Join the group call whose link is now in the clipboard (you copied it)? You join with the microphone off: m + Enter in the call window to talk.",
           "q_noname": "gave no name", "q_admit": "Let into the call the person who {who}?",
           "q_deny": "Refuse the person who {who}?",
           "q_remove": "Remove from the call: {who}?",
           "q_lock": "Lock the group call (nobody else can knock)?", "q_unlock": "Unlock the group call again?",
           "q_leave": "Leave the group call?"},
    "fr": {"win_title": "Appel de groupe privé", "n_wait": "Appel de groupe : en attente des participants",
           "n_in_group": "Appel de groupe privé de {who} ({n} invités)",
           "n_code": "Appel de groupe · code de vérification",
           "n_code_body": "Une personne lit ces 4 images à voix haute et tout le monde vérifie : {code}. Si elles diffèrent, raccroche.",
           "n_code_new": "Appel de groupe · le code a changé",
           "n_code_new_body": "Quelqu'un est entré ou sorti : vérifiez de nouveau les 4 images : {code}.",
           "n_knock": "Appel de groupe : quelqu'un veut entrer", "n_knock_body": "Dit être : {name}. Regarde la fenêtre de l'appel (a + Entrée : faire entrer).",
           "n_unadmitted": "Appel de groupe : le serveur a ajouté quelqu'un que tu n'as pas fait entrer. Il n'est pas dans l'appel ; si tu ne t'y attendais pas, raccroche.",
           "n_end": "Appel de groupe terminé", "n_fail": "L'appel de groupe n'a pas pu être passé",
           "say_code": "Code du groupe : {code}.", "say_code_new": "Le code a changé : {code}.",
           "win_code": "Code du groupe (une personne le lit à voix haute ; tout le monde vérifie ; s'il diffère, raccroche)",
           "win_code_wait": "Le code apparaît quand tout le monde a les clés…", "win_members": "Dans l'appel",
           "win_you": "toi", "win_host": "hôte", "win_says": "dit être « {name} »", "win_noname": "sans nom",
           "win_rung": "{name}, de tes contacts (appelé par toi)", "win_lobby": "En attente d'entrer",
           "win_locked": "Fermé : personne d'autre ne peut frapper.", "win_on": "En appel", "win_wait": "En attente…",
           "win_unadmitted": "⚠ Le serveur a ajouté quelqu'un que tu n'as pas fait entrer (il n'est pas dans l'appel).",
           "win_host_is": "Hôte : {who}", "win_host_you": "Tu es l'hôte : tu décides qui entre.",
           "win_keys_host": "a + Entrée : faire entrer le premier · d + Entrée : refuser · r N + Entrée : retirer le numéro N · l + Entrée : fermer/ouvrir · m : micro · h : raccrocher",
           "win_keys": "m + Entrée : couper le micro · h + Entrée : raccrocher",
           "link_in_clip": "Le lien du groupe est dans le presse-papiers (et à l'écran, avec son code QR). Il sert à plusieurs personnes jusqu'à la fin de l'appel ; tu fais entrer chacune.",
           "q_link": "Commencer un appel de groupe privé et te montrer son lien (à toi seul) ?",
           "q_ring": "Faire sonner un appel de groupe privé sur l'OSYR de {who} ?",
           "win_muted": "Micro coupé : m + Entrée pour parler.",
           "q_join": "Entrer dans l'appel de groupe dont le lien est maintenant dans le presse-papiers (tu l'as copié) ? Tu entres micro coupé : m + Entrée dans la fenêtre de l'appel pour parler.",
           "q_noname": "n'a donné aucun nom", "q_admit": "Faire entrer dans l'appel la personne qui {who} ?",
           "q_deny": "Refuser la personne qui {who} ?",
           "q_remove": "Retirer de l'appel : {who} ?",
           "q_lock": "Fermer l'appel de groupe (personne d'autre ne peut frapper) ?", "q_unlock": "Rouvrir l'appel de groupe ?",
           "q_leave": "Quitter l'appel de groupe ?"},
    "ca": {"win_title": "Trucada de grup privada", "n_wait": "Trucada de grup: esperant que entrin",
           "n_in_group": "Trucada de grup privada de {who} ({n} convidats)",
           "n_code": "Trucada de grup · codi de comprovació",
           "n_code_body": "Una persona llegeix aquests 4 dibuixos en veu alta i tothom comprova: {code}. Si no coincideixen, penja.",
           "n_code_new": "Trucada de grup · el codi ha canviat",
           "n_code_new_body": "Algú ha entrat o sortit: torneu a comprovar els 4 dibuixos: {code}.",
           "n_knock": "Trucada de grup: algú vol entrar", "n_knock_body": "Diu que és: {name}. Mira la finestra de la trucada (a + Retorn: deixar entrar).",
           "n_unadmitted": "Trucada de grup: el servidor ha afegit algú que no vas deixar entrar. No és a la trucada; si no t'ho esperaves, penja.",
           "n_end": "Trucada de grup acabada", "n_fail": "La trucada de grup no s'ha pogut fer",
           "say_code": "Codi del grup: {code}.", "say_code_new": "El codi ha canviat: {code}.",
           "win_code": "Codi del grup (una persona el llegeix en veu alta; tothom comprova; si no coincideix, penja)",
           "win_code_wait": "El codi apareix quan tothom té les claus…", "win_members": "A la trucada",
           "win_you": "tu", "win_host": "amfitrió", "win_says": "diu que és «{name}»", "win_noname": "sense nom",
           "win_rung": "{name}, dels teus contactes (trucat per tu)", "win_lobby": "Esperant per entrar",
           "win_locked": "Tancada: ningú més pot trucar a la porta.", "win_on": "En trucada", "win_wait": "Esperant…",
           "win_unadmitted": "⚠ El servidor ha afegit algú que no vas deixar entrar (no és a la trucada).",
           "win_host_is": "Amfitrió: {who}", "win_host_you": "Ets l'amfitrió: tu decideixes qui entra.",
           "win_keys_host": "a + Retorn: deixar entrar el primer · d + Retorn: no deixar-lo · r N + Retorn: treure el número N · l + Retorn: tancar/obrir · m: silenciar · h: penjar",
           "win_keys": "m + Retorn: silenciar · h + Retorn: penjar",
           "link_in_clip": "L'enllaç del grup és al porta-retalls (i a la pantalla, amb el codi QR). Serveix per a diverses persones fins que acabi la trucada; tu deixes entrar cadascuna.",
           "q_link": "Començar una trucada de grup privada i mostrar-te l'enllaç (només a tu)?",
           "q_ring": "Fer sonar una trucada de grup privada a l'OSYR de {who}?",
           "win_muted": "Micròfon apagat: m + Retorn per parlar.",
           "q_join": "Entrar a la trucada de grup que té l'enllaç ara al porta-retalls (l'has copiat tu)? Hi entraràs amb el micròfon apagat: m + Retorn a la finestra de la trucada per parlar.",
           "q_noname": "no ha donat cap nom", "q_admit": "Deixar entrar a la trucada la persona que {who}?",
           "q_deny": "No deixar entrar la persona que {who}?",
           "q_remove": "Treure de la trucada: {who}?",
           "q_lock": "Tancar la trucada de grup (ningú més pot trucar a la porta)?", "q_unlock": "Tornar a obrir la trucada de grup?",
           "q_leave": "Sortir de la trucada de grup?"},
    "de": {"win_title": "Privater Gruppenanruf", "n_wait": "Gruppenanruf: warte, bis andere beitreten",
           "n_in_group": "Privater Gruppenanruf von {who} ({n} eingeladen)",
           "n_code": "Gruppenanruf · Prüfcode",
           "n_code_body": "Eine Person liest diese 4 Bilder laut vor, alle prüfen: {code}. Wenn sie sich unterscheiden, leg auf.",
           "n_code_new": "Gruppenanruf · der Code hat sich geändert",
           "n_code_new_body": "Jemand ist beigetreten oder gegangen: prüft die 4 Bilder erneut: {code}.",
           "n_knock": "Gruppenanruf: jemand möchte beitreten", "n_knock_body": "Sagt, er sei: {name}. Sieh ins Anruffenster (a + Eingabe: hereinlassen).",
           "n_unadmitted": "Gruppenanruf: der Server hat jemanden hinzugefügt, den du nicht hereingelassen hast. Er ist nicht im Anruf; wenn du das nicht erwartest, leg auf.",
           "n_end": "Gruppenanruf beendet", "n_fail": "Der Gruppenanruf kam nicht zustande",
           "say_code": "Gruppencode: {code}.", "say_code_new": "Der Code hat sich geändert: {code}.",
           "win_code": "Gruppencode (eine Person liest ihn laut vor; alle prüfen; wenn er sich unterscheidet, leg auf)",
           "win_code_wait": "Der Code erscheint, wenn alle die Schlüssel haben…", "win_members": "Im Anruf",
           "win_you": "du", "win_host": "Gastgeber", "win_says": "sagt, er sei „{name}“", "win_noname": "ohne Namen",
           "win_rung": "{name}, aus deinen Kontakten (von dir angerufen)", "win_lobby": "Wartet auf Einlass",
           "win_locked": "Geschlossen: niemand sonst kann anklopfen.", "win_on": "Im Gespräch", "win_wait": "Warte…",
           "win_unadmitted": "⚠ Der Server hat jemanden hinzugefügt, den du nicht hereingelassen hast (er ist nicht im Anruf).",
           "win_host_is": "Gastgeber: {who}", "win_host_you": "Du bist der Gastgeber: du entscheidest, wer hereinkommt.",
           "win_keys_host": "a + Eingabe: den Ersten hereinlassen · d + Eingabe: abweisen · r N + Eingabe: Nummer N entfernen · l + Eingabe: schließen/öffnen · m: stumm · h: auflegen",
           "win_keys": "m + Eingabe: stumm · h + Eingabe: auflegen",
           "link_in_clip": "Der Gruppenlink liegt in der Zwischenablage (und auf dem Bildschirm, mit QR-Code). Er gilt für mehrere Personen bis zum Ende des Anrufs; du lässt jede einzeln herein.",
           "q_link": "Einen privaten Gruppenanruf starten und dir seinen Link zeigen (nur dir)?",
           "q_ring": "Einen privaten Gruppenanruf auf dem OSYR von {who} klingeln lassen?",
           "win_muted": "Mikrofon aus: m + Eingabe zum Sprechen.",
           "q_join": "Dem Gruppenanruf beitreten, dessen Link jetzt in der Zwischenablage liegt (du hast ihn kopiert)? Du trittst mit ausgeschaltetem Mikrofon bei: m + Eingabe im Anruffenster zum Sprechen.",
           "q_noname": "keinen Namen genannt hat", "q_admit": "Die Person in den Anruf lassen, die {who}?",
           "q_deny": "Die Person abweisen, die {who}?",
           "q_remove": "Aus dem Anruf entfernen: {who}?",
           "q_lock": "Den Gruppenanruf schließen (niemand sonst kann anklopfen)?", "q_unlock": "Den Gruppenanruf wieder öffnen?",
           "q_leave": "Den Gruppenanruf verlassen?"},
    "it": {"win_title": "Chiamata di gruppo privata", "n_wait": "Chiamata di gruppo: in attesa che entrino",
           "n_in_group": "Chiamata di gruppo privata da {who} ({n} invitati)",
           "n_code": "Chiamata di gruppo · codice di verifica",
           "n_code_body": "Una persona legge ad alta voce queste 4 immagini e tutti controllano: {code}. Se sono diverse, riaggancia.",
           "n_code_new": "Chiamata di gruppo · il codice è cambiato",
           "n_code_new_body": "Qualcuno è entrato o uscito: controllate di nuovo le 4 immagini: {code}.",
           "n_knock": "Chiamata di gruppo: qualcuno vuole entrare", "n_knock_body": "Dice di essere: {name}. Guarda la finestra della chiamata (a + Invio: fare entrare).",
           "n_unadmitted": "Chiamata di gruppo: il server ha aggiunto qualcuno che non hai fatto entrare. Non è nella chiamata; se non te lo aspettavi, riaggancia.",
           "n_end": "Chiamata di gruppo terminata", "n_fail": "La chiamata di gruppo non è riuscita",
           "say_code": "Codice del gruppo: {code}.", "say_code_new": "Il codice è cambiato: {code}.",
           "win_code": "Codice del gruppo (una persona lo legge ad alta voce; tutti controllano; se è diverso, riaggancia)",
           "win_code_wait": "Il codice appare quando tutti hanno le chiavi…", "win_members": "Nella chiamata",
           "win_you": "tu", "win_host": "ospite principale", "win_says": "dice di essere «{name}»", "win_noname": "senza nome",
           "win_rung": "{name}, dai tuoi contatti (chiamato da te)", "win_lobby": "In attesa di entrare",
           "win_locked": "Chiusa: nessun altro può bussare.", "win_on": "In chiamata", "win_wait": "In attesa…",
           "win_unadmitted": "⚠ Il server ha aggiunto qualcuno che non hai fatto entrare (non è nella chiamata).",
           "win_host_is": "Ospite principale: {who}", "win_host_you": "Sei l'ospite principale: decidi tu chi entra.",
           "win_keys_host": "a + Invio: fare entrare il primo · d + Invio: rifiutare · r N + Invio: togliere il numero N · l + Invio: chiudere/aprire · m: silenzio · h: riagganciare",
           "win_keys": "m + Invio: silenzio · h + Invio: riagganciare",
           "link_in_clip": "Il link del gruppo è negli appunti (e sullo schermo, con il codice QR). Vale per più persone finché la chiamata non finisce; fai entrare tu ognuna.",
           "q_link": "Iniziare una chiamata di gruppo privata e mostrarti il suo link (solo a te)?",
           "q_ring": "Far squillare una chiamata di gruppo privata sull'OSYR di {who}?",
           "win_muted": "Microfono spento: m + Invio per parlare.",
           "q_join": "Entrare nella chiamata di gruppo il cui link è ora negli appunti (l'hai copiato tu)? Entri con il microfono spento: m + Invio nella finestra della chiamata per parlare.",
           "q_noname": "non ha dato nessun nome", "q_admit": "Far entrare nella chiamata la persona che {who}?",
           "q_deny": "Rifiutare la persona che {who}?",
           "q_remove": "Togliere dalla chiamata: {who}?",
           "q_lock": "Chiudere la chiamata di gruppo (nessun altro può bussare)?", "q_unlock": "Riaprire la chiamata di gruppo?",
           "q_leave": "Uscire dalla chiamata di gruppo?"},
    "pt": {"win_title": "Chamada de grupo privada", "n_wait": "Chamada de grupo: à espera de que entrem",
           "n_in_group": "Chamada de grupo privada de {who} ({n} convidados)",
           "n_code": "Chamada de grupo · código de verificação",
           "n_code_body": "Uma pessoa lê estes 4 desenhos em voz alta e todos verificam: {code}. Se forem diferentes, desliga.",
           "n_code_new": "Chamada de grupo · o código mudou",
           "n_code_new_body": "Alguém entrou ou saiu: verificai de novo os 4 desenhos: {code}.",
           "n_knock": "Chamada de grupo: alguém quer entrar", "n_knock_body": "Diz ser: {name}. Vê a janela da chamada (a + Enter: deixar entrar).",
           "n_unadmitted": "Chamada de grupo: o servidor adicionou alguém que não deixaste entrar. Não está na chamada; se não esperavas, desliga.",
           "n_end": "Chamada de grupo terminada", "n_fail": "A chamada de grupo não se pôde fazer",
           "say_code": "Código do grupo: {code}.", "say_code_new": "O código mudou: {code}.",
           "win_code": "Código do grupo (uma pessoa lê-o em voz alta; todos verificam; se for diferente, desliga)",
           "win_code_wait": "O código aparece quando todos têm as chaves…", "win_members": "Na chamada",
           "win_you": "tu", "win_host": "anfitrião", "win_says": "diz ser «{name}»", "win_noname": "sem nome",
           "win_rung": "{name}, dos teus contactos (chamado por ti)", "win_lobby": "À espera para entrar",
           "win_locked": "Fechada: mais ninguém pode bater à porta.", "win_on": "Em chamada", "win_wait": "À espera…",
           "win_unadmitted": "⚠ O servidor adicionou alguém que não deixaste entrar (não está na chamada).",
           "win_host_is": "Anfitrião: {who}", "win_host_you": "És o anfitrião: decides quem entra.",
           "win_keys_host": "a + Enter: deixar entrar o primeiro · d + Enter: recusar · r N + Enter: tirar o número N · l + Enter: fechar/abrir · m: silenciar · h: desligar",
           "win_keys": "m + Enter: silenciar · h + Enter: desligar",
           "link_in_clip": "A ligação do grupo está na área de transferência (e no ecrã, com o código QR). Serve para várias pessoas até a chamada acabar; tu deixas entrar cada uma.",
           "q_link": "Começar uma chamada de grupo privada e mostrar-te a sua ligação (só a ti)?",
           "q_ring": "Fazer tocar uma chamada de grupo privada no OSYR de {who}?",
           "win_muted": "Microfone desligado: m + Enter para falar.",
           "q_join": "Entrar na chamada de grupo cuja ligação está agora na área de transferência (copiaste-a tu)? Entras com o microfone desligado: m + Enter na janela da chamada para falar.",
           "q_noname": "não deu nenhum nome", "q_admit": "Deixar entrar na chamada a pessoa que {who}?",
           "q_deny": "Recusar a pessoa que {who}?",
           "q_remove": "Tirar da chamada: {who}?",
           "q_lock": "Fechar a chamada de grupo (mais ninguém pode bater à porta)?", "q_unlock": "Abrir outra vez a chamada de grupo?",
           "q_leave": "Sair da chamada de grupo?"},
}
# (the window's keys: a, d, r N, l, m, h in every language; the Spanish line names q N and c for remove and lock
# (quitar, cerrar), so the window takes those too)

REASONS = {"lost": "CONNECTION_LOST", "hangup": "ended", "ended": "GROUP_ENDED", "removed": "REMOVED", "not_secure": "NOT_SECURE",
           "full": "FULL", "locked": "LOCKED", "denied": "DENIED", "gone": "GONE", "limit": "LIMIT",
           "network": "NO_NETWORK", "no_relay": "NO_RELAY", "no_frames": "NOT_PRIVATE", "no_helper": "NO_HELPER",
           "no_media": "NO_MEDIA",
           "audio": "NO_AUDIO", "helper": "HELPER_ENDED", "ice_failed": "ICE_FAILED", "bad_input": "INTERNAL",
           "internal": "INTERNAL"}


def words(key, **kw):
    s = WORDS[pv.lang()][key]
    return s.format(**kw) if kw else s


def own_name(card=None):
    """How this computer names itself to the others (their screens show it as its own words): the card's name, else
    the name of the mail account, else nothing."""
    c = card if card is not None else pv.card_load()
    return ((c or {}).get("name") or pv.sender_name() or "")[:40]


def op_token(op, arg, pid, nonce=None):
    """The token of ONE yes of the person to a host action in the call of process `pid`: a fresh nonce and a MAC over
    (op, arg, pid, nonce) from the secret salt of OSYR's runtime folder, like verify_token. `arg` names the person, never
    a position (review G5.3): the knock id for admit/deny, the slot for remove, "" for lock/unlock. Each yes is new
    (review G5.7): the session takes a token once; asking again makes another. The CLI hands it after the person's yes;
    the call window, which is the person's own keys, makes it itself."""
    nonce = nonce or os.urandom(8).hex()
    return nonce + store.token("group", op, f"{arg}:{pid}:{nonce}")


def token_ok(op, arg, pid, token):
    """Is `token` a yes (op_token) for this op, arg and call?"""
    if not (isinstance(token, str) and len(token) == 32 and all(ch in "0123456789abcdef" for ch in token)):
        return False
    return hmac.compare_digest(token, op_token(op, arg, pid, token[:16]))


def who_waits(k):
    """How a question names a person waiting: in their own words, marked as such (shown to the person only)."""
    return words("win_says", name=k["name"]) if k.get("name") else words("q_noname")


def link_of(server_url, s, host=False):
    return pv.page_url(server_url) + "#" + gc.group_link_string(s) + (".h" if host else "")


def has_forwarder(server, room):
    """Does this call server have a forwarder? Asked before the group exists: group.sfu on the new room answers
    "none" without one and "gone" with one (no group yet), and makes nothing."""
    try:
        r = server.call("group.sfu", timeout=10, room=room, slot=0, cap=os.urandom(16).hex())
    except pv.ServerError:
        return False
    return r.get("r") == "gone"


def make_group(server, ttl=None, sfu_first=True):
    """A new group on the server, this computer its host (slot 0): {"s", "room", "cap", "link", "max", "topology"};
    max is SFU_MAX when the server has a forwarder (it says so: "sfu"), else MAX (the host lets in no more).
    Every group goes through the forwarder from the start when the server has one (decided 11 Dec 2026, any size):
    it is made with topology "sfu", so no member-to-member relay path is ever needed (the relay refuses to connect
    two of its own addresses). The mesh through the relay is only the fallback for a server without a forwarder.
    (sfu_first=False: the mesh up to 4 even with a forwarder, for tests.) Raises ServerError."""
    s = os.urandom(32)
    d = gc.derive_group_link(s)
    room = d["room"].hex()
    # (review: only when this computer can find the forwarder, next to a call server URL ending in /api/v1)
    topology = "sfu" if sfu_first and gp.sfu_url_of(server.url) and has_forwarder(server, room) else "mesh"
    r = server.call("group.create", room=room, join_hash=d["join_hash"].hex(), max=SFU_MAX, topology=topology,
                    ttl=min(ttl or pv.settings()["ttl"], 3600), **pv.proof(server, room))
    if r.get("r") == "limit":
        raise pv.ServerError("limit")
    if r.get("r") != "ok" or not pv.HEX32.fullmatch(str(r.get("cap"))) or r.get("slot") != 0:
        raise pv.ServerError("bad")
    return {"s": s, "room": room, "cap": r["cap"], "link": link_of(server.url, s),
            "max": SFU_MAX if r.get("sfu") is True else MAX, "topology": topology}


def invite(server, group):
    """A ticket (32 random bytes, hex) for a ring: the group holds the hash of its server value (a rung contact skips
    the lobby with that value); the host keeps the hash of its end-to-end proof (grouppeer.ticket_hashes)."""
    t = os.urandom(32).hex()
    r = server.call("group.invite", room=group["room"], cap=group["cap"], invite_hash=gp.ticket_hashes(t)[0])
    if r.get("r") != "ok":
        raise pv.ServerError("limit" if r.get("r") == "limit" else "bad")
    return t


def end_group(server, group):
    try:
        server.call("group.end", timeout=5, room=group["room"], cap=group["cap"])
    except pv.ServerError:
        pass


class GroupSession:
    """One group call on this computer (host or guest); run() returns when it is over (.reason, a fixed word)."""

    def __init__(self, secret, host=False, cap=None, tickets=None, ticket=None, name="", server=None, helper=None,
                 run=None, notice=None, speak=None, caller="", muted=False, max_members=MAX, topology="mesh"):
        self.server = server or pv.Server()
        self.helper_cmd = helper
        self.run_dir = run or store.run_dir()
        self.notice = notice or (lambda title, body, tag: notify.send(title, body, "critical", 60000, replace=tag))
        self.speak = speak if speak is not None else (pv.say if pv.settings()["say_code"] else (lambda *a: None))
        self.host = host
        self.caller = caller
        self.peer = gp.GroupPeer(secret, self._api, self._start_helper, host=host, name=name, ticket=ticket,
                                 cap=cap, tickets=tickets, max_members=max_members, topology=topology,
                                 sfu_url=gp.sfu_url_of(self.server.url))   # (relay only: no STUN server learns the address)
        self.reason = None
        self.state = "calling"
        self.muted = bool(muted)       # (a join from a link starts muted: the person unmutes in the window)
        if self.muted:
            self.peer.mute(True)
        self.connected_at = None
        self.started = time.time()
        self.code = None
        self.codes_seen = 0
        self.knocks_told = set()
        self.used_tokens = set()

    def _api(self, op, **body):
        try:
            return self.server.call(op, timeout=5 if op in ("group.leave", "group.end") else 35, **body)
        except pv.ServerError as e:
            raise rtc.CallEnded("limit" if e.kind == "limit" else "network") from None

    def _start_helper(self):
        if self.helper_cmd is None:
            raise FileNotFoundError("no helper")
        store.private_dir(self.run_dir)
        return rtc.RtcHelper.from_command(self.helper_cmd, stderr=os.path.join(self.run_dir, "rtc.err"))

    def trace(self, event, code=None, detail=None):
        trace.record("call group", event, code, time.time() - self.started, detail)

    # the state file (for the bar, Talk, osyr call status and the window): names only in "group", for the window
    def write_state(self):
        v = self.peer.view() if self.peer.member is not None else {"members": [], "lobby": [], "i_host": self.host,
                                                                   "locked": False, "unadmitted": []}
        c = {"state": self.state, "peer": "group", "kind": "group", "muted": self.muted, "host": bool(v.get("i_host")),
             "members": len(v["members"]), "waiting": len(v["lobby"]), "locked": bool(v.get("locked")),
             "seconds": int(time.time() - self.connected_at) if self.connected_at else 0}
        try:
            store.private_dir(self.run_dir)
            store.write_private(store.private_state_file(self.run_dir),
                                json.dumps({"pid": os.getpid(), "call": c, "code": self.code, "group": v}))
        except OSError:
            pass

    def on_event(self, kind, data):
        if kind == "joined":
            self.trace("joined", "OK", "host" if data.get("host") == data.get("slot") else "guest")
        elif kind == "code":
            self.code = list(data["code"])
            self.codes_seen += 1
            self.trace("code", "OK", f"epoch {data['epoch']}")
            self.tell_code(self.codes_seen > 1)
        elif kind == "lobby":
            for k in data:
                if k["knock"] not in self.knocks_told:
                    self.knocks_told.add(k["knock"])
                    self.notice(words("n_knock"), words("n_knock_body", name=k["name"] or words("win_noname")), "osyr-call-group-knock")
                    self.trace("knock", "OK")
        elif kind == "unadmitted":
            self.notice(words("win_title"), words("n_unadmitted"), "osyr-call-group-warn")
            self.trace("unadmitted", "SERVER_ADDED")
        elif kind == "state" and data.get("s") == "connected" and not self.connected_at:
            self.connected_at = time.time()
            self.state = "active"
            self.trace("connected", "OK")
        elif kind == "state" and data.get("s") == "failed":
            self.trace("path", "ICE_FAILED")
        elif kind == "reconnecting":           # plan 5.8: a path broke (True), or every one is back (False)
            if data and self.state != "reconnecting":
                self.state = "reconnecting"
                self.trace("reconnecting", "RECONNECTING")
                self.notice(pv.words("n_reconnecting").replace(pv.words("win_title"), words("win_title")), "", "osyr-call-group-warn")
            elif not data and self.state == "reconnecting":
                self.state = "active"
                self.trace("reconnected", "OK")
                self.notice(pv.words("n_reconnected").replace(pv.words("win_title"), words("win_title")), "", "osyr-call-group-warn")
        elif kind == "guard":
            self.trace("guard", "OK")
        if kind != "stats":
            self.write_state()

    def tell_code(self, changed):
        e = pv.emoji_names(self.code or [])
        shown = " ".join(g for g, _ in e)
        spoken = ", ".join(n for _, n in e)
        if changed:
            self.notice(words("n_code_new"), words("n_code_new_body", code=f"{shown} ({spoken})"), "osyr-call-group")
            self.speak(words("say_code_new", code=spoken))
        else:
            self.notice(words("n_code"), words("n_code_body", code=f"{shown} ({spoken})"), "osyr-call-group")
            self.speak(words("say_code", code=spoken))

    def _yes(self, op, arg, token):
        if not token or token in self.used_tokens or not token_ok(op, arg, os.getpid(), token):
            return False
        self.used_tokens.add(token)
        return True

    # control (osyr call group ..., osyr call hangup | mute | status, the window's keys)
    def handle(self, op, **kw):
        if op == "hangup":
            threading.Thread(target=self.peer.hangup, daemon=True).start()
            return {"ok": True}
        if op == "mute":
            on = kw.get("state")
            self.muted = (not self.muted) if on is None else (on == "on")
            self.peer.mute(self.muted)
            self.write_state()
            return {"ok": True, "data": {"muted": self.muted}}
        if op == "status":
            v = self.peer.view() if self.peer.member is not None else {"members": [], "lobby": [], "i_host": self.host}
            return {"ok": True, "data": {"call": {"state": self.state, "peer": "group", "kind": "group", "muted": self.muted,
                                                  "host": bool(v.get("i_host")), "members": len(v["members"]),
                                                  "waiting": len(v["lobby"])}}}
        if op in ("admit", "deny", "remove", "lock", "unlock"):
            # the person is named by the knock id (admit, deny) or the slot (remove), never a position that may move
            arg = kw.get("knock") if op in ("admit", "deny") else kw.get("slot") if op == "remove" else ""
            if not self._yes(op, arg, kw.get("token")):
                return {"ok": False, "code": "CALL_GROUP_NO_YES"}
            if self.peer.member is None or self.peer.member.host != self.peer.slot:
                return {"ok": False, "code": "CALL_GROUP_NOT_HOST"}
            v = self.peer.view()
            if op in ("admit", "deny"):
                if not any(k["knock"] == arg for k in v["lobby"]):
                    return {"ok": False, "code": "CALL_GROUP_NOBODY_WAITING"}
                r = self.peer.admit(arg) if op == "admit" else self.peer.deny(arg)
            elif op == "remove":
                others = [m for m in v["members"] if not m["you"]]
                if not any(m["slot"] == arg and not m["you"] for m in v["members"]):
                    return {"ok": False, "code": "CALL_GROUP_NO_SUCH_MEMBER", "data": {"members": len(others)}}
                r = self.peer.remove(arg)
            else:
                r = self.peer.set_lock(op == "lock")
            self.trace(op, "OK" if r.get("r") == "ok" else str(r.get("r") or "BAD").upper()[:16])
            self.write_state()
            if r.get("r") != "ok":
                return {"ok": False, "code": {"full": "CALL_GROUP_FULL"}.get(r.get("r"), "CALL_GROUP_REFUSED")}
            return {"ok": True, "data": {"done": op}}
        return {"ok": False, "code": "CALL_NO_CALL"}

    def finish(self, reason="ended"):
        threading.Thread(target=self.peer.hangup, daemon=True).start()

    def run(self):
        self.write_state()
        try:
            why = self.peer.run(self.on_event)
        except Exception:  # noqa: BLE001 (whatever broke, the call ends with a code, not a traceback)
            self.peer.hangup()
            why = "internal"
        self.reason = REASONS.get(why, "INTERNAL")
        self.state = "ended"
        self.write_state()
        seconds = int(time.time() - self.connected_at) if self.connected_at else 0
        ok = self.reason in ("ended", "GROUP_ENDED")
        st = self.peer.stats or {}
        self.trace("ended" if ok else "fail", self.reason.upper(),
                   f"sent {st.get('sent')} opened {st.get('opened')} dropped {st.get('dropped')}" if st else None)
        store.add_history({"t": store.now(), "dir": "out" if self.host else "in", "peer": "group",
                           "name": self.caller if not self.host else "", "answered": bool(self.connected_at),
                           "seconds": seconds, "kind": "group"})
        if self.reason == "CONNECTION_LOST":    # (plan 5.8: the reconnect window ended)
            self.notice(words("n_end"), pv.words("lost"), "osyr-call-group")
        else:
            self.notice(words("n_end") if ok else words("n_fail"), "" if ok else self.reason, "osyr-call-group")
        return self.reason


# --- the detached process ------------------------------------------------------------------------------------

def start_session(job):
    """The process that holds the group call; the job (secret, cap, tickets) goes through its stdin, never argv."""
    import subprocess
    lib = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    cmd = [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {lib!r}); from osyr.call import group; "
                                        "sys.exit(group._main_session())"]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, close_fds=True)
    job = dict(job, secret=pv.cc.b64url(job["secret"]))
    p.stdin.write(json.dumps(job).encode())
    p.stdin.close()
    return p


def _main_session():
    job = json.loads(sys.stdin.read())
    secret = pv.cc.from_b64url(job["secret"], 32)
    sess = GroupSession(secret, host=bool(job.get("host")), cap=job.get("cap"), tickets=job.get("tickets") or None,
                        ticket=job.get("ticket"), name=job.get("name", ""), server=pv.Server(job.get("server")),
                        helper=pv.helper_command(), muted=bool(job.get("muted")),
                        max_members=SFU_MAX if job.get("max") == SFU_MAX else MAX,
                        topology="sfu" if job.get("topology") == "sfu" else "mesh")
    ctl = pv.Control(sess.handle)
    import signal
    signal.signal(signal.SIGTERM, lambda *_: sess.finish("ended"))
    if sess.host:
        sess.notice(words("n_wait"), "", "osyr-call-group")
    try:
        sess.run()
    finally:
        ctl.close()
    return 0


# --- the window ----------------------------------------------------------------------------------------------

def render(state, language=None):
    """The call window's text for a group call: the code in emoji and words, the members (names as their own words,
    the host marked, numbered for 'remove N'), the lobby (numbered) for the host, and the keys."""
    language = language or pv.lang()
    save = os.environ.get("LANG")
    os.environ["LANG"] = language
    try:
        c = (state or {}).get("call") or {}
        g = (state or {}).get("group") or {}
        lines = [words("win_title"), ""]
        code = (state or {}).get("code")
        if code:
            e = pv.emoji_names(code, language)
            lines += [words("win_code"), "", "   ".join(x for x, _ in e), "   ".join(n for _, n in e), ""]
        else:
            lines += [words("win_code_wait"), ""]
        host = next((m for m in g.get("members") or [] if m.get("host")), None)
        if g.get("i_host"):
            lines.append(words("win_host_you"))
        elif host:
            lines.append(words("win_host_is", who=_who(host)))
        if g.get("unadmitted"):
            lines.append(words("win_unadmitted"))
        lines += ["", words("win_members") + ":"]
        for i, m in enumerate(g.get("members") or [], 1):
            tags = [words("win_host")] if m.get("host") else []
            lines.append(f"  {i}. {_who(m)}" + (f"  ({', '.join(tags)})" if tags else ""))
        if g.get("i_host") and g.get("lobby"):
            lines += ["", words("win_lobby") + ":"]
            for i, k in enumerate(g["lobby"], 1):
                lines.append(f"  {i}. " + (words("win_says", name=k["name"]) if k.get("name") else words("win_noname")))
        if g.get("locked"):
            lines += ["", words("win_locked")]
        if c.get("muted"):
            lines += ["", words("win_muted")]
        st = c.get("state")
        lines += ["", words("win_on") if st == "active" else pv.words("win_reconnecting") if st == "reconnecting" else words("win_wait"), "",
                  words("win_keys_host") if g.get("i_host") else words("win_keys")]
        return "\n".join(lines)
    finally:
        if save is None:
            os.environ.pop("LANG", None)
        else:
            os.environ["LANG"] = save


def _who(m):
    if m.get("you"):
        return words("win_you") + (f" ({m['name']})" if m.get("name") else "")
    if m.get("contact"):
        return words("win_rung", name=m["contact"])
    return words("win_says", name=m["name"]) if m.get("name") else words("win_noname")


def window_key(line, state, run=None):
    """One line typed in the call window (the person's own keys) -> the request it makes (or None)."""
    w = line.strip().lower().split()
    if not w:
        return None
    pid = state.get("pid")
    k, arg = w[0], w[1] if len(w) > 1 else None
    if k in ("h",):
        return pv.request("hangup", run)
    if k == "m":
        return pv.request("mute", run)
    n = int(arg) if arg and arg.isdigit() else 1
    g = state.get("group") or {}
    lobby, members = g.get("lobby") or [], g.get("members") or []
    if k in ("a", "d"):
        if not 1 <= n <= len(lobby):
            return None
        op, knock = ("admit" if k == "a" else "deny"), lobby[n - 1]["knock"]
        return pv.request(op, run, knock=knock, token=op_token(op, knock, pid))
    if k in ("r", "q") and arg and arg.isdigit():
        if not 1 <= n <= len(members):
            return None
        sl = members[n - 1]["slot"]
        return pv.request("remove", run, slot=sl, token=op_token("remove", sl, pid))
    if k in ("l", "c"):
        op = "unlock" if (state.get("call") or {}).get("locked") else "lock"
        return pv.request(op, run, token=op_token(op, "", pid))
    return None
