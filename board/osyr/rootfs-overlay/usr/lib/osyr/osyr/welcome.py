"""osyr ui welcome — what the chat shows when it opens (docs/LOOK-PLAN.md, "The chat's start screen").

Three start screens the person chooses, like the look (osyr ui theme):
- summary (the default, "your day at a glance"): a greeting by the time of day with the person's name and the date,
  then always three cards, also on a new, empty computer (TODAY: the next agenda entries, or "Nothing today or
  tomorrow" and an example request; MAIL: the new mails of the local copy, or "Nothing new" with when it was last
  checked, or "Not checked yet", or "No mail account yet" and /mail account; THIS COMPUTER: the assistant that
  answers (a remote provider named as the bar names it, the local model by its short name), the network as the bar
  shows it, the battery, the version or an update waiting), then one line and the prompt;
- greeting: "Hello, <name>.", one sentence on what the assistant is, and four example requests;
- brand: OSYR in large letters, one line on what it is, and only the claims that are true on this computer now
  (the model is local; the home or its disk is encrypted).
Under the prompt, one dim line: which assistant answers, and the keys (/help, Super+Space).

The setting lives in ~/.config/osyr/welcome.conf (WELCOME=summary|greeting|brand), read strictly: anything else is
the default. `osyr ui welcome` shows it, `osyr ui welcome <name>` sets it (from the next chat).

The cards read only what is already on this computer, never a request out of it: the agenda's file
(~/Calendar/agenda.ics, through the Agenda application's own reader), the mail's local copy (~/Mail/Inbox and Mail's
index, the time of the last copy), the battery (osyr/power.py), the version (osyr/login.py) and the update check's
stored answer (/var/lib/osyr/update-notified, written by the daily check), the local model's name (llama.conf,
osyr/ai.py assistant_label) and the network (osyr/net.py connection, the bar's: two local programs, `ip` and busctl
asking the iwd service over D-Bus, NET_TIMEOUT seconds each). Each card is gathered in a thread of its own (the network
too); what is not ready within BUDGET seconds (0.5) is left out, and a card that fails is left out and traced (the
chat's log: event "welcome_card"), never shown as an error; so is a part that could not be told (outcome "partial":
the network, the assistant's name). At
most LINES (3) lines in a card. With no card at all (all late or failed) the screen says so in one line and offers
three example requests.

Everything is measured in terminal cells (display width: accents take one, CJK and other wide characters two), so
the boxes stay square with any name or title; text from outside (an agenda title, the account's name) is cleaned of
anything that drives the terminal. Colours come from the look (osyr/theme.py): the accent in dark and light, bold and
the terminal's own colours in high contrast and classic, nothing at all without a colour terminal (NO_COLOR, TERM
dumb, not a terminal). Narrower than SIDE_BY_SIDE columns, the cards become plain lines.

Texts in the seven languages of OSYR (TEXTS); the language is the chat's (LANG).
"""
import json
import os
import pwd
import re
import threading
import time
import unicodedata
from datetime import datetime, timedelta

from . import yesno
from .result import Result, fail

SCREENS = ("summary", "greeting", "brand")
DEFAULT = "summary"
LANGS = ("en", "es", "fr", "ca", "de", "it", "pt")


def _budget():
    try:
        v = float(os.environ.get("OSYR_WELCOME_BUDGET", "0.5"))
    except ValueError:
        return 0.5
    return min(max(v, 0.0), 5.0)


BUDGET = _budget()      # seconds the cards may take in all (counted from when the chat starts gathering them)
MAX_WIDTH = 120         # the screen's block never grows wider than this many columns
SIDE_BY_SIDE = 70       # from this many columns the cards are boxes side by side; under it, plain lines
MAIL_DAYS = 3           # an unread mail copied in these last days is "new" (as the morning brief counts them)
GAP = 2                 # columns between two cards

TEXTS = {
    "en": {
        "agenda_empty": "Nothing today or tomorrow", "agenda_empty_short": "Free today", "hint_try": 'Try: "{x}"',
        "mail_none": "No mail account yet", "mail_none_short": "No mail account", "mail_add": "Add one: /mail account",
        "mail_nothing": "Nothing new",
        "mail_unchecked": "Not checked yet", "update_short": "Update: /update", "quoted": '"{x}"',
        "morning": "Good morning", "afternoon": "Good afternoon", "evening": "Good evening",
        "today": "TODAY", "mail": "MAIL", "computer": "THIS COMPUTER", "tomorrow": "Tomorrow",
        "new_one": "1 new", "new_many": "{n} new", "checked": "Checked {when}",
        "battery": "Battery {p} %", "charging": "charging", "update": "Update available: /update",
        "restart": "Restart to finish the update",
        "update_image": "New OSYR version available",
        "read_offer": "Shall I read it to you, or do we start with something else?",
        "what_now": "What shall we do?", "empty": "Nothing waiting for you right now.", "try": "Try asking:",
        "examples": ["What's the weather tomorrow?", "Put the dentist on Tuesday at five",
                     "Turn the volume down a bit"],
        "local": "Assistant on this computer", "remote": "Assistant: {name}",
        "local_second": "Assistant on this computer + server",
        "nothing_leaves": "conversations stay on this computer",
        "k_help": "/help everything", "k_talk": "Super+Space talk", "k_f1": "Super+F1 help",
        "hello": "Hello, {name}.", "hello_plain": "Hello.",
        "intro": "I am this computer's assistant. Tell me what you need, in your own words.",
        "try_label": "TRY ASKING ME",
        "chips": ["What do I have tomorrow?", "Summarise the PDF I just downloaded",
                  "Turn the brightness down and play music", "Call Luis"],
        "tagline": "Your computer, with an assistant that lives inside it.",
        "does": "It understands what you ask and does it right here.",
        "stays": "Your conversations stay on this computer.",
        "c_local": "Local model", "c_disk": "Encrypted disk", "c_account": "No online account needed",
        "brand_hint": "Hello, {name}. What shall we do?", "brand_hint_plain": "Hello. What shall we do?",
        "no_network": "No network yet: I am using the model on this computer (/ai {name} tries it again).",
        "not_answering": "{name} is not answering: I am using the model on this computer (/ai {name} tries it again).",
        "read_failed": "I could not put it together now: ask me again in a moment.",
        "read_today": "Today: {items}.",
        "read_tomorrow": "Tomorrow: {items}.",
        "read_mail_one": "You have 1 new mail.",
        "read_mail_many": "You have {n} new mails.",
    },
    "es": {
        "agenda_empty": "Nada hoy ni mañana", "agenda_empty_short": "Hoy libre", "hint_try": 'Prueba: "{x}"',
        "mail_none": "Aún no hay cuenta de correo", "mail_none_short": "Sin cuenta de correo",
        "mail_add": "Añádela: /mail account", "mail_nothing": "Nada nuevo",
        "mail_unchecked": "Aún sin revisar", "update_short": "Actualizar: /update", "quoted": '"{x}"',
        "morning": "Buenos días", "afternoon": "Buenas tardes", "evening": "Buenas noches",
        "today": "HOY", "mail": "CORREO", "computer": "ESTE ORDENADOR", "tomorrow": "Mañana",
        "new_one": "1 nuevo", "new_many": "{n} nuevos", "checked": "Revisado {when}",
        "battery": "Batería {p} %", "charging": "cargando", "update": "Actualización disponible: /update",
        "restart": "Reinicia para terminar la actualización",
        "update_image": "Hay una versión nueva de OSYR",
        "read_offer": "¿Te lo leo, o empezamos con otra cosa?",
        "what_now": "¿Qué hacemos?", "empty": "Ahora mismo no tienes nada pendiente.", "try": "Prueba a pedir:",
        "examples": ["¿Qué tiempo hará mañana?", "Pon el dentista el martes a las cinco", "Baja un poco el volumen"],
        "local": "Asistente en este ordenador", "remote": "Asistente: {name}",
        "local_second": "Asistente en este ordenador + servidor",
        "nothing_leaves": "las conversaciones se quedan en este ordenador",
        "k_help": "/help todo", "k_talk": "Super+Space hablar", "k_f1": "Super+F1 ayuda",
        "hello": "Hola, {name}.", "hello_plain": "Hola.",
        "intro": "Soy el asistente de este ordenador. Dime lo que necesitas, con tus palabras.",
        "try_label": "PRUEBA A PEDIRME",
        "chips": ["¿Qué tengo mañana?", "Resume el PDF que acabo de descargar", "Baja el brillo y pon música",
                  "Llama a Luis"],
        "tagline": "Tu ordenador, con un asistente que vive dentro.",
        "does": "Entiende lo que pides y lo hace aquí mismo.",
        "stays": "Tus conversaciones se quedan en este ordenador.",
        "c_local": "Modelo local", "c_disk": "Disco cifrado", "c_account": "Sin cuenta en internet",
        "brand_hint": "Hola, {name}. ¿Qué hacemos?", "brand_hint_plain": "Hola. ¿Qué hacemos?",
        "no_network": "Aún no hay red: uso el modelo de este ordenador (/ai {name} lo vuelve a intentar).",
        "not_answering": "{name} no responde: uso el modelo de este ordenador (/ai {name} lo vuelve a intentar).",
        "read_failed": "Ahora no he podido prepararlo: pídemelo otra vez dentro de un momento.",
        "read_today": "Hoy: {items}.",
        "read_tomorrow": "Mañana: {items}.",
        "read_mail_one": "Tienes 1 correo nuevo.",
        "read_mail_many": "Tienes {n} correos nuevos.",
    },
    "fr": {
        "agenda_empty": "Rien aujourd'hui ni demain", "agenda_empty_short": "Libre aujourd'hui", "hint_try": "Essaie : « {x} »",
        "mail_none": "Pas encore de compte mail", "mail_none_short": "Pas de compte mail",
        "mail_add": "Ajoute-le : /mail account", "mail_nothing": "Rien de nouveau",
        "mail_unchecked": "Pas encore relevé", "update_short": "Mise à jour : /update", "quoted": '« {x} »',
        "morning": "Bonjour", "afternoon": "Bonjour", "evening": "Bonsoir",
        "today": "AUJOURD'HUI", "mail": "COURRIER", "computer": "CET ORDINATEUR", "tomorrow": "Demain",
        "new_one": "1 nouveau", "new_many": "{n} nouveaux", "checked": "Relevé {when}",
        "battery": "Batterie {p} %", "charging": "en charge", "update": "Mise à jour disponible : /update",
        "restart": "Redémarre pour finir la mise à jour",
        "update_image": "Nouvelle version d'OSYR disponible",
        "read_offer": "Je te le lis, ou on commence par autre chose ?",
        "what_now": "On fait quoi ?", "empty": "Rien ne t'attend pour l'instant.", "try": "Essaie de demander :",
        "examples": ["Quel temps fera-t-il demain ?", "Mets le dentiste mardi à cinq heures",
                     "Baisse un peu le volume"],
        "local": "Assistant sur cet ordinateur", "remote": "Assistant : {name}",
        "local_second": "Assistant sur cet ordinateur + serveur",
        "nothing_leaves": "les conversations restent sur cet ordinateur",
        "k_help": "/help tout", "k_talk": "Super+Space parler", "k_f1": "Super+F1 aide",
        "hello": "Bonjour, {name}.", "hello_plain": "Bonjour.",
        "intro": "Je suis l'assistant de cet ordinateur. Dis-moi ce dont tu as besoin, avec tes mots.",
        "try_label": "ESSAIE DE ME DEMANDER",
        "chips": ["Qu'est-ce que j'ai demain ?", "Résume le PDF que je viens de télécharger",
                  "Baisse la luminosité et mets de la musique", "Appelle Luis"],
        "tagline": "Ton ordinateur, avec un assistant qui vit dedans.",
        "does": "Il comprend ce que tu demandes et le fait ici même.",
        "stays": "Tes conversations restent sur cet ordinateur.",
        "c_local": "Modèle local", "c_disk": "Disque chiffré", "c_account": "Sans compte en ligne",
        "brand_hint": "Bonjour, {name}. On fait quoi ?", "brand_hint_plain": "Bonjour. On fait quoi ?",
        "no_network": "Pas encore de réseau : j'utilise le modèle de cet ordinateur (/ai {name} réessaie).",
        "not_answering": "{name} ne répond pas : j'utilise le modèle de cet ordinateur (/ai {name} réessaie).",
        "read_failed": "Je n'ai pas pu le préparer : redemande-moi dans un moment.",
        "read_today": "Aujourd'hui : {items}.",
        "read_tomorrow": "Demain : {items}.",
        "read_mail_one": "Tu as 1 nouveau courriel.",
        "read_mail_many": "Tu as {n} nouveaux courriels.",
    },
    "ca": {
        "agenda_empty": "Res avui ni demà", "agenda_empty_short": "Avui lliure", "hint_try": 'Prova: "{x}"',
        "mail_none": "Encara no hi ha compte de correu", "mail_none_short": "Sense compte",
        "mail_add": "Afegeix-lo: /mail account", "mail_nothing": "Res de nou",
        "mail_unchecked": "Encara sense revisar", "update_short": "Actualitzar: /update", "quoted": '"{x}"',
        "morning": "Bon dia", "afternoon": "Bona tarda", "evening": "Bona nit",
        "today": "AVUI", "mail": "CORREU", "computer": "AQUEST ORDINADOR", "tomorrow": "Demà",
        "new_one": "1 nou", "new_many": "{n} nous", "checked": "Revisat {when}",
        "battery": "Bateria {p} %", "charging": "carregant", "update": "Actualització disponible: /update",
        "restart": "Reinicia per acabar l'actualització",
        "update_image": "Hi ha una versió nova d'OSYR",
        "read_offer": "T'ho llegeixo, o comencem amb una altra cosa?",
        "what_now": "Què fem?", "empty": "Ara mateix no tens res pendent.", "try": "Prova de demanar:",
        "examples": ["Quin temps farà demà?", "Posa el dentista dimarts a les cinc", "Abaixa una mica el volum"],
        "local": "Assistent en aquest ordinador", "remote": "Assistent: {name}",
        "local_second": "Assistent en aquest ordinador + servidor",
        "nothing_leaves": "les converses es queden en aquest ordinador",
        "k_help": "/help tot", "k_talk": "Super+Space parlar", "k_f1": "Super+F1 ajuda",
        "hello": "Hola, {name}.", "hello_plain": "Hola.",
        "intro": "Soc l'assistent d'aquest ordinador. Digues-me què necessites, amb les teves paraules.",
        "try_label": "PROVA DE DEMANAR-ME",
        "chips": ["Què tinc demà?", "Resumeix el PDF que acabo de baixar", "Abaixa la brillantor i posa música",
                  "Truca al Luis"],
        "tagline": "El teu ordinador, amb un assistent que hi viu a dins.",
        "does": "Entén el que demanes i ho fa aquí mateix.",
        "stays": "Les teves converses es queden en aquest ordinador.",
        "c_local": "Model local", "c_disk": "Disc xifrat", "c_account": "Sense compte a internet",
        "brand_hint": "Hola, {name}. Què fem?", "brand_hint_plain": "Hola. Què fem?",
        "no_network": "Encara no hi ha xarxa: faig servir el model d'aquest ordinador (/ai {name} ho torna a provar).",
        "not_answering": "{name} no respon: faig servir el model d'aquest ordinador (/ai {name} ho torna a provar).",
        "read_failed": "Ara no ho he pogut preparar: torna-m'ho a demanar d'aquí a una estona.",
        "read_today": "Avui: {items}.",
        "read_tomorrow": "Demà: {items}.",
        "read_mail_one": "Tens 1 correu nou.",
        "read_mail_many": "Tens {n} correus nous.",
    },
    "de": {
        "agenda_empty": "Nichts heute oder morgen", "agenda_empty_short": "Heute frei", "hint_try": "Versuch: „{x}“",
        "mail_none": "Noch kein Mailkonto", "mail_none_short": "Kein Mailkonto", "mail_add": "Einrichten: /mail account",
        "mail_nothing": "Nichts Neues",
        "mail_unchecked": "Noch nicht abgerufen", "update_short": "Update: /update", "quoted": '„{x}“',
        "morning": "Guten Morgen", "afternoon": "Guten Tag", "evening": "Guten Abend",
        "today": "HEUTE", "mail": "MAIL", "computer": "DIESER COMPUTER", "tomorrow": "Morgen",
        "new_one": "1 neue", "new_many": "{n} neue", "checked": "Abgerufen {when}",
        "battery": "Akku {p} %", "charging": "lädt", "update": "Update verfügbar: /update",
        "restart": "Neu starten, um das Update abzuschließen",
        "update_image": "Neue OSYR-Version verfügbar",
        "read_offer": "Soll ich es dir vorlesen, oder fangen wir mit etwas anderem an?",
        "what_now": "Was machen wir?", "empty": "Gerade wartet nichts auf dich.", "try": "Frag zum Beispiel:",
        "examples": ["Wie wird das Wetter morgen?", "Trag den Zahnarzt am Dienstag um fünf ein",
                     "Mach die Lautstärke etwas leiser"],
        "local": "Assistent auf diesem Computer", "remote": "Assistent: {name}",
        "local_second": "Assistent auf diesem Computer + Server",
        "nothing_leaves": "Gespräche bleiben auf diesem Computer",
        "k_help": "/help alles", "k_talk": "Super+Space sprechen", "k_f1": "Super+F1 Hilfe",
        "hello": "Hallo, {name}.", "hello_plain": "Hallo.",
        "intro": "Ich bin der Assistent dieses Computers. Sag mir in deinen Worten, was du brauchst.",
        "try_label": "FRAG MICH ZUM BEISPIEL",
        "chips": ["Was habe ich morgen?", "Fass das PDF zusammen, das ich gerade geladen habe",
                  "Mach den Bildschirm dunkler und spiel Musik", "Ruf Luis an"],
        "tagline": "Dein Computer, mit einem Assistenten, der in ihm wohnt.",
        "does": "Er versteht, was du fragst, und erledigt es genau hier.",
        "stays": "Deine Gespräche bleiben auf diesem Computer.",
        "c_local": "Lokales Modell", "c_disk": "Verschlüsselte Platte", "c_account": "Kein Online-Konto nötig",
        "brand_hint": "Hallo, {name}. Was machen wir?", "brand_hint_plain": "Hallo. Was machen wir?",
        "no_network": "Noch kein Netzwerk: Ich nutze das Modell auf diesem Computer (/ai {name} versucht es erneut).",
        "not_answering": "{name} antwortet nicht: Ich nutze das Modell auf diesem Computer (/ai {name} versucht es "
                         "erneut).",
        "read_failed": "Ich konnte es gerade nicht zusammenstellen: Frag mich gleich noch einmal.",
        "read_today": "Heute: {items}.",
        "read_tomorrow": "Morgen: {items}.",
        "read_mail_one": "Du hast 1 neue Mail.",
        "read_mail_many": "Du hast {n} neue Mails.",
    },
    "it": {
        "agenda_empty": "Niente oggi né domani", "agenda_empty_short": "Oggi libero", "hint_try": 'Prova: "{x}"',
        "mail_none": "Ancora nessun account di posta", "mail_none_short": "Nessun account email",
        "mail_add": "Aggiungilo: /mail account", "mail_nothing": "Niente di nuovo",
        "mail_unchecked": "Ancora da controllare", "update_short": "Aggiorna: /update", "quoted": '"{x}"',
        "morning": "Buongiorno", "afternoon": "Buon pomeriggio", "evening": "Buonasera",
        "today": "OGGI", "mail": "POSTA", "computer": "QUESTO COMPUTER", "tomorrow": "Domani",
        "new_one": "1 nuova", "new_many": "{n} nuove", "checked": "Controllata {when}",
        "battery": "Batteria {p} %", "charging": "in carica", "update": "Aggiornamento disponibile: /update",
        "restart": "Riavvia per finire l'aggiornamento",
        "update_image": "Nuova versione di OSYR disponibile",
        "read_offer": "Te lo leggo, o iniziamo con qualcos'altro?",
        "what_now": "Cosa facciamo?", "empty": "Per ora non c'è niente in sospeso.", "try": "Prova a chiedere:",
        "examples": ["Che tempo farà domani?", "Metti il dentista martedì alle cinque", "Abbassa un po' il volume"],
        "local": "Assistente su questo computer", "remote": "Assistente: {name}",
        "local_second": "Assistente su questo computer + server",
        "nothing_leaves": "le conversazioni restano su questo computer",
        "k_help": "/help tutto", "k_talk": "Super+Space parlare", "k_f1": "Super+F1 aiuto",
        "hello": "Ciao, {name}.", "hello_plain": "Ciao.",
        "intro": "Sono l'assistente di questo computer. Dimmi cosa ti serve, con parole tue.",
        "try_label": "PROVA A CHIEDERMI",
        "chips": ["Cosa ho domani?", "Riassumi il PDF che ho appena scaricato", "Abbassa la luminosità e metti musica",
                  "Chiama Luis"],
        "tagline": "Il tuo computer, con un assistente che ci vive dentro.",
        "does": "Capisce quello che chiedi e lo fa proprio qui.",
        "stays": "Le tue conversazioni restano su questo computer.",
        "c_local": "Modello locale", "c_disk": "Disco cifrato", "c_account": "Nessun account online",
        "brand_hint": "Ciao, {name}. Cosa facciamo?", "brand_hint_plain": "Ciao. Cosa facciamo?",
        "no_network": "Ancora niente rete: uso il modello di questo computer (/ai {name} riprova).",
        "not_answering": "{name} non risponde: uso il modello di questo computer (/ai {name} riprova).",
        "read_failed": "Ora non sono riuscito a prepararlo: chiedimelo di nuovo tra un momento.",
        "read_today": "Oggi: {items}.",
        "read_tomorrow": "Domani: {items}.",
        "read_mail_one": "Hai 1 nuova email.",
        "read_mail_many": "Hai {n} nuove email.",
    },
    "pt": {
        "agenda_empty": "Nada hoje nem amanhã", "agenda_empty_short": "Hoje livre", "hint_try": 'Experimenta: "{x}"',
        "mail_none": "Ainda sem conta de correio", "mail_none_short": "Sem conta de correio",
        "mail_add": "Adiciona-a: /mail account", "mail_nothing": "Nada de novo",
        "mail_unchecked": "Ainda não verificado", "update_short": "Atualizar: /update", "quoted": '"{x}"',
        "morning": "Bom dia", "afternoon": "Boa tarde", "evening": "Boa noite",
        "today": "HOJE", "mail": "CORREIO", "computer": "ESTE COMPUTADOR", "tomorrow": "Amanhã",
        "new_one": "1 novo", "new_many": "{n} novos", "checked": "Verificado {when}",
        "battery": "Bateria {p} %", "charging": "a carregar", "update": "Atualização disponível: /update",
        "restart": "Reinicia para concluir a atualização",
        "update_image": "Nova versão do OSYR disponível",
        "read_offer": "Leio-te isto, ou começamos por outra coisa?",
        "what_now": "O que fazemos?", "empty": "Agora não tens nada pendente.", "try": "Experimenta pedir:",
        "examples": ["Como vai estar o tempo amanhã?", "Marca o dentista na terça às cinco", "Baixa um pouco o volume"],
        "local": "Assistente neste computador", "remote": "Assistente: {name}",
        "local_second": "Assistente neste computador + servidor",
        "nothing_leaves": "as conversas ficam neste computador",
        "k_help": "/help tudo", "k_talk": "Super+Space falar", "k_f1": "Super+F1 ajuda",
        "hello": "Olá, {name}.", "hello_plain": "Olá.",
        "intro": "Sou o assistente deste computador. Diz-me o que precisas, por palavras tuas.",
        "try_label": "EXPERIMENTA PEDIR-ME",
        "chips": ["O que tenho amanhã?", "Resume o PDF que acabei de descarregar", "Baixa o brilho e põe música",
                  "Liga ao Luis"],
        "tagline": "O teu computador, com um assistente que vive lá dentro.",
        "does": "Percebe o que pedes e fá-lo aqui mesmo.",
        "stays": "As tuas conversas ficam neste computador.",
        "c_local": "Modelo local", "c_disk": "Disco cifrado", "c_account": "Sem conta online",
        "brand_hint": "Olá, {name}. O que fazemos?", "brand_hint_plain": "Olá. O que fazemos?",
        "no_network": "Ainda não há rede: estou a usar o modelo deste computador (/ai {name} tenta outra vez).",
        "not_answering": "{name} não responde: estou a usar o modelo deste computador (/ai {name} tenta outra vez).",
        "read_failed": "Agora não consegui preparar isto: pede-me outra vez daqui a pouco.",
        "read_today": "Hoje: {items}.",
        "read_tomorrow": "Amanhã: {items}.",
        "read_mail_one": "Tens 1 email novo.",
        "read_mail_many": "Tens {n} emails novos.",
    },
}


def lang_of(code):
    code = (code or "")[:2].lower()
    return code if code in TEXTS else "en"


def said(key, lang, **kw):
    t = TEXTS[lang_of(lang)][key]
    return t.format(**kw) if isinstance(t, str) and kw else t


# --- The setting -------------------------------------------------------------------------------------------------

def conf_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "osyr", "welcome.conf")


def load():
    """The chosen start screen: summary, greeting or brand; read strictly, anything else is the default."""
    got = DEFAULT
    try:
        with open(conf_path(), encoding="utf-8") as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k == "WELCOME" and v in SCREENS:
                    got = v
    except (OSError, UnicodeDecodeError):
        pass
    return got


def save(name):
    from . import theme
    theme.atomic_write(conf_path(), "# OSYR — the chat's start screen (written by 'osyr ui welcome'; changed by it, "
                                    f"not by hand)\nWELCOME={name}\n")


NAMES = {"summary": "summary (your day at a glance)", "greeting": "greeting (example requests)",
         "brand": "brand (OSYR in large letters)"}


def welcome_cmd(args):
    cur = load()
    v = (getattr(args, "value", None) or "").strip().lower()
    if not v:
        return Result(True, "OK", {"welcome": cur, "screens": list(SCREENS)},
                      text=f"Start screen: {NAMES[cur]}. Others: {', '.join(s for s in SCREENS if s != cur)}.")
    if v not in SCREENS:
        return fail("UI_UNKNOWN_WELCOME", "Use: osyr ui welcome summary|greeting|brand",
                    {"value": v[:40], "screens": list(SCREENS)})
    save(v)
    r = Result(True, "OK", {"welcome": v, "screens": list(SCREENS)},
               text=f"Start screen: {NAMES[v]}; the next chat opens with it.")
    r.trace = f"welcome={v}"
    return r


def register(s):
    w = s.add_parser("welcome", help="what the chat shows when it opens: summary (default), greeting or brand")
    w.add_argument("value", nargs="?", help="summary, greeting or brand")
    w.set_defaults(func=welcome_cmd)


# --- Measuring text in terminal cells ----------------------------------------------------------------------------

ZWJ, VS15, VS16 = "\u200d", "\ufe0e", "\ufe0f"


def cell(ch):
    """Columns a character takes: 0 for a combining or format mark, 2 for a wide one (CJK, most emoji), else 1."""
    if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def clusters(text):
    """(characters, columns) of each thing a terminal draws as one: a character with its marks, an emoji with its
    presentation selector (VS16 makes a narrow symbol such as ☎ two columns), a ZWJ sequence (one emoji)."""
    cur, w, joined = "", 0, False
    for ch in text:
        c = cell(ch)
        if cur and (joined or (c == 0 and ch != "\t")):
            cur += ch
            if ch == VS16 and w == 1:
                w = 2
            joined = ch == ZWJ
            continue
        if cur:
            yield cur, w
        cur, w, joined = ch, c, ch == ZWJ
    if cur:
        yield cur, w


def width(text):
    return sum(w for _, w in clusters(text))


def cut(text, n):
    """The text in at most n columns, with … when something was cut (never inside an emoji or a letter's marks)."""
    if n <= 0:
        return ""
    if width(text) <= n:
        return text
    out, w = [], 0
    for part, c in clusters(text):
        if w + c > n - 1:
            break
        out.append(part)
        w += c
    return "".join(out) + "…"


def pad(text, n):
    return text + " " * max(0, n - width(text))


def wrap(text, n):
    """Words in lines of at most n columns (a word longer than a line is cut)."""
    lines, cur = [], ""
    for word in text.split():
        if not cur:
            cur = cut(word, n)
        elif width(cur) + 1 + width(word) <= n:
            cur += " " + word
        else:
            lines.append(cur)
            cur = cut(word, n)
    if cur:
        lines.append(cur)
    return lines or [""]


def safe(text, most=200):
    """Text from outside (an agenda title, the account's name) without what drives the terminal: control and format
    characters (the bidirectional ones among them), line breaks; spaces collapsed. The joiner of an emoji sequence
    (ZWJ) stays, and the emoji's presentation selectors, which are marks."""
    text = "".join(ch if ch == ZWJ or (unicodedata.category(ch)[0] != "C" and ch not in "  ") else " "
                   for ch in str(text or "")[:most * 4])
    return " ".join(text.split())[:most]


# --- Colours: the look's --------------------------------------------------------------------------------------------

def colour_wanted(stream=None, env=None):
    env = os.environ if env is None else env
    stream = stream if stream is not None else __import__("sys").stdout
    try:
        tty = stream.isatty()
    except (AttributeError, ValueError):
        tty = False
    return bool(tty and env.get("TERM", "dumb") not in ("", "dumb") and "NO_COLOR" not in env)


class Style:
    """The marks of the start screen in one look. theme: dark, light, contrast or classic; colour False: plain text."""
    RESET = "\033[0m"

    def __init__(self, colour=True, theme="dark", accent="blue", truecolor=False):
        self.colour, self.theme, self.accent, self.truecolor = colour, theme, accent, truecolor
        acc = ""
        if colour and theme in ("dark", "light"):
            if truecolor:
                from . import theme as looks
                hexrgb = looks.ACCENTS.get(accent, looks.ACCENTS["blue"])[0 if theme == "dark" else 1]
                acc = "\033[38;2;{};{};{}m".format(*(int(hexrgb[i:i + 2], 16) for i in (0, 2, 4)))
            else:
                acc = "\033[34m"
        if not colour:
            self.marks = dict.fromkeys(("label", "dim", "bold", "border", "dot", "brand", "dot_good", "dot_warn",
                                        "dot_bad"), "")
        elif theme in ("dark", "light"):
            self.marks = {"label": "\033[1m" + acc, "dim": "\033[2m", "bold": "\033[1m", "border": "\033[90m",
                          "dot": "\033[32m", "brand": "\033[1m" + acc,
                          # (the assistant's dot, as the bar's: green, amber, red; osyr/ai.py dot_tone)
                          "dot_good": "\033[32m", "dot_warn": "\033[33m", "dot_bad": "\033[31m"}
        elif theme == "contrast":   # (no dim, no grey: full contrast; the terminal's own white and yellow)
            self.marks = {"label": "\033[1m", "dim": "", "bold": "\033[1m", "border": "", "dot": "\033[1;32m",
                          "brand": "\033[1m", "dot_good": "\033[1;33m", "dot_warn": "\033[1;33m",
                          "dot_bad": "\033[1;33m"}   # (as the bar's high contrast: one yellow dot, the words say)
        else:                       # classic: the green phosphor terminal's own colours, bold and dim
            self.marks = {"label": "\033[1m", "dim": "\033[2m", "bold": "\033[1m", "border": "\033[2m",
                          "dot": "\033[1m", "brand": "\033[1m",
                          "dot_good": "\033[1m", "dot_warn": "\033[1m", "dot_bad": "\033[1m"}

    def keep(self, text, clean):
        """The text for the terminal: this style's own marks kept, everything else through `clean` (the chat's: no
        character that drives the terminal gets through, whatever a title or a name holds)."""
        marks = sorted({m for m in self.marks.values() if m} | {self.RESET}, key=len, reverse=True)
        pattern = re.compile("(" + "|".join(re.escape(m) for m in marks) + ")")
        return "".join(part if part in marks else clean(part) for part in pattern.split(text))

    def __call__(self, kind, text):
        m = self.marks.get(kind, "")
        return f"{m}{text}{self.RESET}" if m and text else text


def style_for(stream=None, env=None):
    """The style of the look on screen (osyr ui theme), or plain text without a colour terminal."""
    env = os.environ if env is None else env
    colour = colour_wanted(stream, env)
    look, accent = "dark", "blue"
    try:
        from . import theme
        eff = theme.effective()
        look, accent = eff["theme"], eff["accent"]
    except Exception:  # noqa: BLE001 (a look that cannot be read: the default one)
        pass
    truecolor = env.get("COLORTERM", "") in ("truecolor", "24bit") or env.get("TERM", "").startswith("foot")
    return Style(colour, look, accent, truecolor)


# --- Who, and when ---------------------------------------------------------------------------------------------

FACTORY = ("osyr", "root")   # account names that are not a person's name (the USB stick's account)


def display_name(entry=None):
    """The person's name for the greeting: the account's full name (the first field of its comment in /etc/passwd),
    else the login name with a capital, else ''. Never for the stick's own accounts (FACTORY): their comment is the
    image's ("OSYR user", board/osyr/users.txt), not a person's name."""
    try:
        entry = entry or pwd.getpwuid(os.getuid())
    except KeyError:
        return ""
    login = str(entry.pw_name or "")
    if login in FACTORY or not login:
        return ""
    full = safe(str(entry.pw_gecos or "").split(",")[0], 40)
    if full:
        return full
    return safe(login[:1].upper() + login[1:], 40) if re.fullmatch(r"[a-z][a-z0-9_-]*", login) else safe(login, 40)


def part_of_day(now):
    h = now.hour
    return "morning" if 5 <= h < 12 else "afternoon" if 12 <= h < 20 else "evening"


def date_text(lang, now):
    from . import login
    return login.date_only(lang_of(lang), now.timetuple())


SHORT_MONTHS = {"fr": {6: "juin", 7: "juil."}}   # (where the first three letters would make two months one)


def short_date(lang, d):
    from . import login
    lang = lang_of(lang)
    short = SHORT_MONTHS.get(lang, {}).get(d.month)
    return f"{d.day} {short or login.MONTHS.get(lang, login.MONTHS['en'])[d.month - 1][:3]}"


def clock(t):
    return f"{t.hour}:{t.minute:02d}"


# --- The cards' data: local only -------------------------------------------------------------------------------

class Card(list):
    """A card's lines (at most LINES are drawn) and what "Shall I read it to you?" says of it (read): made from the
    same data, at the same time, so what is read is what the card showed, in full. A card with nothing to read (an
    empty agenda, no new mail, the computer's own lines) has read ''."""

    def __init__(self, lines, read=""):
        super().__init__(lines)
        self.read = read


class Line(str):
    """One line of a card. short (and alts, shorter still): the same said in fewer columns, drawn when the line does
    not fit (narrow boxes, the one-line layout); hint: a dim suggestion (an example request, the command that sets
    something up), wrapped over the card's free rows instead of cut; whole: words of it never cut nor split over two
    rows (a command: /mail account, /update). head and tails: a line made of a part that may be cut (a wifi
    network's name) and one that never is (the battery: tails, its forms from the longest; the first that leaves the
    head some room is drawn)."""

    def __new__(cls, text, short=None, hint=False, whole="", alts=(), head="", tails=()):
        obj = super().__new__(cls, text)
        obj.short = str(short or text)
        obj.hint = bool(hint)
        obj.whole = str(whole or "")
        obj.alts = tuple(str(a) for a in alts)
        obj.head = str(head or "")
        obj.tails = tuple(str(t) for t in tails)
        return obj


def cleaned(line):
    """A card's line through safe(), with everything it says in fewer columns, whether it is a hint and what of it
    stays whole."""
    g = lambda k, d="": getattr(line, k, d)  # noqa: E731
    return Line(safe(line, 200), safe(g("short", line), 200), g("hint", False), safe(g("whole"), 200),
                tuple(safe(a, 200) for a in g("alts", ())), safe(g("head"), 200), tuple(safe(t, 200) for t in g("tails", ())))


LINES = 3          # lines inside a card at most, under its label (calm: the first thing a new person sees)
SHOWN = {"today": 2}   # (the agenda shows its next two entries; reading says them all)


AGENDA_MOST = 12   # entries of today and tomorrow read aloud at most (the card shows two)

def empty_agenda(lang):
    """TODAY with nothing ahead today or tomorrow (all the card reads): says so, and a dim example of a request that
    fills it (nothing to read)."""
    return Card([Line(said("agenda_empty", lang), said("agenda_empty_short", lang)),
                 Line(said("hint_try", lang, x=said("examples", lang)[1]),
                      said("quoted", lang, x=said("examples", lang)[1]), hint=True)])


def agenda_card(lang, now):
    """TODAY: the entries still to come today, then tomorrow's (the card shows the first two; reading says them
    all, up to AGENDA_MOST), from the agenda's file through the Agenda application's own reader. With none, the
    empty agenda's card (empty_agenda); None only when the Agenda application itself is not there."""
    from . import remind
    app = remind.agenda_app()
    if app is None:
        return None
    cal, err = app.load()
    if err is not None:
        raise ValueError(f"agenda {getattr(err, 'code', 'unreadable')}")
    day0 = datetime.combine(now.date(), datetime.min.time())
    days = {True: [], False: []}   # today's entries, tomorrow's
    for s, ev in app.occurrences_in(app.all_events(cal), day0, day0 + timedelta(days=2)):
        title = safe(ev.get("title"), 80)
        if not title:
            continue
        today = s.date() == now.date()
        if ev.get("all_day"):
            if s.date() < now.date():
                continue
            days[today].append(title)
        else:
            if s + (ev.get("length") or timedelta(0)) <= now and s < now:
                continue          # (over already)
            if s < now and not ev.get("length"):
                continue
            days[today].append(f"{clock(s)} {title}")
        if len(days[True]) + len(days[False]) == AGENDA_MOST:
            break
    if not days[True] and not days[False]:
        return empty_agenda(lang)
    lines = days[True] + [f"{said('tomorrow', lang)} {x}" for x in days[False]]
    read = [said(key, lang, items="; ".join(days[today])) for key, today in (("read_today", True),
                                                                            ("read_tomorrow", False)) if days[today]]
    return Card(lines, " ".join(read))


def mail_paths():
    home = os.path.expanduser("~")
    mail_dir = os.path.abspath(os.environ.get("MAIL_DIR") or os.path.join(home, "Mail"))
    account = os.environ.get("MAIL_ACCOUNT") or os.path.join(home, ".config", "osyr", "mail", "account.json")
    state = os.environ.get("FALKEN_STATE") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state"), "falken")
    return mail_dir, account, os.path.join(state, "mail", "index.json")


def mail_card(lang, now):
    """MAIL: the unread mails of the Inbox copied in the last MAIL_DAYS days (the local copy: Maildir flags and the
    time each file arrived), or "Nothing new" ("Not checked yet" when the copy was never brought up to date: no
    index, or no time in it), and when the copy was last brought up to date. Without a mail
    account: says so, and the command that sets one up (/mail account, the chat's own). Only new mail is read."""
    mail_dir, account, index = mail_paths()
    if not os.path.lexists(account):
        return Card([Line(said("mail_none", lang), said("mail_none_short", lang)),
                     Line(said("mail_add", lang), "/mail account", hint=True, whole="/mail account")])
    since = (datetime.combine(now.date(), datetime.min.time()) - timedelta(days=MAIL_DAYS - 1)).timestamp()
    n = 0
    for sub in ("new", "cur"):
        try:
            entries = os.scandir(os.path.join(mail_dir, "Inbox", sub))
        except FileNotFoundError:
            continue
        with entries:
            for e in entries:
                if e.name.startswith(".") or e.name.endswith(".tmp"):
                    continue
                info = e.name.partition(":")[2]
                if "S" in (info[2:] if info.startswith("2,") else ""):
                    continue
                try:
                    if e.stat(follow_symlinks=False).st_mtime >= since:
                        n += 1
                except FileNotFoundError:
                    continue
    never = False   # (no index, or one with no time in it: the mail was never brought here)
    try:   # (when the copy was brought up to date: an index that cannot be read only leaves that line out)
        with open(index, encoding="utf-8") as f:
            idx = json.load(f)
        last = max(float(idx.get("synced") or 0), float(idx.get("checked") or 0))
        t = datetime.fromtimestamp(last) if last > 0 else None
        never = t is None
    except FileNotFoundError:
        t, never = None, True
    except (OSError, ValueError, TypeError, AttributeError, OverflowError):
        t = None
    if n == 0:
        lines = [said("mail_unchecked" if never else "mail_nothing", lang)]
    else:
        lines = [said("new_one", lang) if n == 1 else said("new_many", lang, n=n)]
    if t is not None:
        lines.append(said("checked", lang, when=clock(t) if t.date() == now.date() else short_date(lang, t)))
    return Card(lines, "" if n == 0 else said("read_mail_one", lang) if n == 1 else said("read_mail_many", lang, n=n))


def is_admin():
    import grp
    try:
        wheel = grp.getgrnam("wheel").gr_gid
    except KeyError:
        return False
    return wheel in os.getgroups() or os.getegid() == wheel


def computer_card(lang, now):
    """THIS COMPUTER, what is read here (the assistant's line is added when the screen is drawn, from the provider
    the chat uses then, and the network's from network_part): the battery (osyr/power.py; no line without one), the
    version (osyr/login.py) and the update waiting: the daily check's stored answer (update-notified names a newer
    code than the one installed) and the restart an update asked for; both only for an administrator (who can do
    /update). /update is offered only where it can bring the new version: an installed computer
    (update.code_notify's own distinction: there /update applies the new image too); on the USB stick the line only
    says a new version is out, since it may need a new image. Always a card: the version at least."""
    from . import login, power, theme
    bat = power.battery()
    news = None
    if is_admin():
        from . import update
        if os.path.exists(update.REBOOT_MARK):
            news = said("restart", lang)
        else:
            try:
                with open(update.NOTIFIED) as f:
                    key = f.read().strip()
            except FileNotFoundError:
                key = ""
            if key and key != (update.installed_commit() or ""):
                from . import slots
                news = said("update" if os.path.exists(slots.INSTALL_INFO) else "update_image", lang)
    lines = []
    if bat is not None:
        charging = (bat.get("status") or "").lower() == "charging"
        tail = f" · {said('charging', lang)}" if charging else ""
        short = f"{theme.bar_words(lang_of(lang))['bat']} {bat['percent']} %"
        lines.append(Line(said("battery", lang, p=bat["percent"]) + tail, short + tail, alts=(short,) if tail else ()))
    version = login.osyr_version()
    if news and "/update" in news:
        lines.append(Line(f"{version} · {news}", news, whole="/update", alts=(said("update_short", lang),)))
    else:
        lines.append(Line(f"{version} · {news}", news) if news else Line(version))
    card = Card(lines)
    card.battery = bat is not None
    return card


NET_TIMEOUT = 1.0   # seconds for each local question about the network (ip, iwd over D-Bus) at the start screen


def network_part(lang, now):
    """How this computer is connected, in the bar's own words (osyr/net.py connection, theme.bar_words: "Wi-Fi
    <network>", "Cable", "Offline"): two local programs (`ip`, and busctl asking iwd), NET_TIMEOUT seconds each,
    never a request out of the computer. Strict: what cannot be told (ip failing, iwd silent while the wifi has an
    address) is no line, never "Offline". Gathered on its own, so a slow answer drops only this line; why it could
    not be told is kept (Card.why) and traced by Gather."""
    from . import net, theme
    why = []
    kind, ssid = net.connection(timeout=NET_TIMEOUT, strict=True, why=why)
    words = theme.bar_words(lang_of(lang))
    text = {"wifi": f"{words['wifi']} {safe(ssid, 40)}", "eth": words["wired"], "off": words["nonet"]}.get(kind)
    card = Card([Line(text)] if text else [])
    card.why = "; ".join(why)
    return card


def with_network(card, part):
    """The computer's card with the network's line: beside the battery ("Wi-Fi Home · Battery 82 %"), else on a
    line of its own before the version."""
    out = Card(card, card.read)
    out.battery = getattr(card, "battery", False)
    if not part:
        return out
    netline = part[0]
    if out.battery and len(out) > 1:   # (the battery is never cut: the network's name gives way)
        bat = out[0]
        short = getattr(bat, "short", bat)
        out[0] = Line(f"{netline} · {bat}", f"{netline} · {short}", head=netline,
                      tails=(short,) + tuple(getattr(bat, "alts", ())))
    else:
        out.insert(0, netline)
    return out


def assistant_name(provider, trace=None):
    """The assistant's name (osyr/ai.py assistant_label, one function): a remote provider as the bar names it ('VPS
    QWEN4 35B'), the local model by its file's short name ('Qwen3.5 4B'; the bar names no local model); '' when
    unknown. A name that cannot be worked out is traced (welcome_card, card computer) and the provider's own name is
    used (none for the local model)."""
    from . import ai
    p = provider or {}
    try:
        return safe(ai.assistant_label(p), 40)
    except Exception as e:  # noqa: BLE001 (a name that cannot be worked out: the provider's own, or none)
        (trace or (lambda event, **kw: None))("welcome_card", card="computer", outcome="no assistant name",
                                              error=f"{type(e).__name__}: {e}"[:200])
        return "" if p.get("local", True) else safe(p.get("name"), 30)


def assistant_line(lang, provider, name=None):
    """THIS COMPUTER's first line: "Assistant: <name>" (short: the name alone; name: assistant_name's), or "Assistant
    on this computer" when the local model's name is not known. Never a claim that things stay here."""
    name = assistant_name(provider) if name is None else name
    if not name:
        return Line(said("local", lang))
    return Line(said("remote", lang, name=name), name)


CARDS = (("today", agenda_card), ("mail", mail_card), ("computer", computer_card), ("network", network_part))


class Gather:
    """The cards, each in a thread of its own, started at once (the chat starts it before it waits for the model);
    take() waits until BUDGET seconds after the start in all and returns what is ready. A card that fails or is late
    is traced (trace(event, **fields)) and left out."""

    def __init__(self, lang, now=None, trace=None, budget=None, cards=None):
        self.lang, self.now = lang_of(lang), now or datetime.now()
        self.trace = trace or (lambda event, **kw: None)
        self.budget = BUDGET if budget is None else budget
        self.start = time.monotonic()
        self.got, self.threads, self.read = {}, {}, {}
        for name, fn in (CARDS if cards is None else cards):
            try:
                th = threading.Thread(target=self._run, args=(name, fn), daemon=True)
                th.start()
            except RuntimeError as e:   # (no thread to be had: that card is left out, traced)
                self.trace("welcome_card", card=name, outcome="not started", error=str(e)[:200])
                continue
            self.threads[name] = th

    def _run(self, name, fn):
        t0 = time.monotonic()
        try:
            self.got[name] = ("ok", fn(self.lang, self.now), time.monotonic() - t0)
        except Exception as e:  # noqa: BLE001 (a card that fails is left out, never the chat)
            self.got[name] = ("error", f"{type(e).__name__}: {e}"[:200], time.monotonic() - t0)

    def take(self):
        end = self.start + self.budget
        for th in self.threads.values():
            th.join(max(0.0, end - time.monotonic()))
        out = {}
        for name in self.threads:
            got = self.got.get(name)
            if got is None:
                self.trace("welcome_card", card=name, outcome="late", budget_s=self.budget)
                continue
            if got[0] == "error":
                self.trace("welcome_card", card=name, outcome="failed", error=got[1], seconds=round(got[2], 3))
                continue
            if getattr(got[1], "why", ""):   # (a part that could not be told: what it was, in the log)
                self.trace("welcome_card", card=name, outcome="partial", error=safe(got[1].why, 300),
                           seconds=round(got[2], 3))
            if got[1]:
                self.read[name] = safe(getattr(got[1], "read", ""), 2000)
                card = Card([cleaned(x) for x in got[1][:SHOWN.get(name, LINES)]], self.read[name])
                card.battery = getattr(got[1], "battery", False)
                out[name] = card
        part = out.pop("network", None)   # (not a card: a line of the computer's)
        if "computer" in out:
            out["computer"] = with_network(out["computer"], part)
        return out

    def read_text(self, shown):
        """What "Shall I read it to you?" reads: the agenda and the mail of the cards shown (take()'s), in full (an
        empty agenda and "Nothing new" have nothing to read)."""
        return " ".join(self.read[k] for k in ("today", "mail") if k in shown and self.read.get(k))


# --- Drawing ------------------------------------------------------------------------------------------------------

def block_width(cols):
    return max(20, min(int(cols or 80), MAX_WIDTH))


def two_sides(left, right, w, st, left_kind="", right_kind="dim"):
    """One line with `left` at the start and `right` at the end of w columns; the right one is dropped if both do
    not fit, the left one cut."""
    if right and width(left) + 2 + width(right) <= w:
        return st(left_kind, left) + " " * (w - width(left) - width(right)) + st(right_kind, right)
    return st(left_kind, cut(left, w))


def fit_one(ln, inner):
    """One line of a card in `inner` columns: the first of its forms that fits (the line, short, alts); else, with a
    head and tails, the head cut to the room the tail leaves (the battery whole); else the last form cut, its whole
    words (/update) kept and what comes before them cut."""
    forms = [str(ln), getattr(ln, "short", str(ln)), *getattr(ln, "alts", ())]
    for f in forms:
        if width(f) <= inner:
            return f
    head, tails = getattr(ln, "head", ""), getattr(ln, "tails", ())
    if head and tails:
        for t in tails:
            room = inner - width(" · " + t)
            if room >= 6:
                return cut(head, room).replace(" …", "…") + " · " + t
        t = min(tails, key=width)
        return t if width(t) <= inner else cut(t, inner)
    last, whole = forms[-1], getattr(ln, "whole", "")
    if whole and whole in last and width(whole) < inner:
        i = last.index(whole)
        rest = last[i:]
        if width(rest) <= inner:
            return cut(last[:i], inner - width(rest)) + rest if inner - width(rest) >= 2 else rest
        return cut(whole, inner)
    return cut(last, inner)


def one_line(lines, room):
    """A card's lines as one row of `room` columns (under SIDE_BY_SIDE). Each line said short; while the row is too
    long: first the longest part that may be cut is cut (left out when under 6 columns would remain); then the parts
    never cut (an update with /update, /mail account, a battery) take their shorter forms; then the battery is left
    out (the bar shows it) so that an update notice or a command is never lost; never cut inside them."""
    parts = []   # [forms, form index, kind]: kind "free" (may be cut), "battery" or "whole" (never cut)
    for x in lines:
        if getattr(x, "head", "") and getattr(x, "tails", ()):
            parts += [[[x.head], 0, "free"], [list(x.tails), 0, "battery"]]
        elif getattr(x, "whole", ""):
            forms = [str(x)] if getattr(x, "hint", False) else [getattr(x, "short", str(x)), *getattr(x, "alts", ())]
            parts.append([forms + [x.whole], 0, "whole"])
        else:
            parts.append([[str(x) if getattr(x, "hint", False) else getattr(x, "short", str(x))], 0, "free"])

    def text():
        return " · ".join(p[0][p[1]] for p in parts if p[0][p[1]])

    def too_long():
        return width(text()) > room
    while too_long():
        free = [p for p in parts if p[2] == "free" and p[0][0]]
        if not free:
            break
        p = max(free, key=lambda q: width(q[0][0]))
        left = width(p[0][0]) - (width(text()) - room)
        p[0][0] = cut(p[0][0], left) if left >= 6 else ""
    while too_long():
        more = [p for p in parts if p[2] != "free" and p[1] + 1 < len(p[0])]
        if not more:
            break
        p = max(more, key=lambda q: width(q[0][q[1]]))
        p[1] += 1
    for kind in ("battery", "whole"):
        for p in parts:
            if too_long() and p[2] == kind:
                p[0], p[1] = [""], 0
    return cut(text(), room)


def fit(lines, inner, most=LINES):
    """A card's lines in `inner` columns, at most `most`: [(text, dim)]. A line too long says it in fewer columns
    (Line.short) or is cut; a hint is wrapped over the free rows, its `whole` words never split (in its fewer
    columns when the long one does not fit them), its last row ending in … if it still had to stop."""
    out = []
    for ln in lines:
        text = str(ln)
        if getattr(ln, "hint", False):
            free = max(1, most - len(out))
            whole = getattr(ln, "whole", "")
            glue = whole.replace(" ", "\0")   # (its spaces held while wrapping: one word)
            for cand in (text, getattr(ln, "short", text)):
                rows = [r.replace("\0", " ") for r in wrap(cand.replace(whole, glue) if whole else cand, inner)]
                if len(rows) <= free:
                    break
            out += [(x, True) for x in rows]
        else:
            out.append((fit_one(ln, inner), False))
    if len(out) > most:
        out = out[:most]
        t, dim = out[-1]
        out[-1] = (t + "…" if width(t) < inner else cut(t + "  ", inner), dim)
    return out


def box(label, lines, inner, st, rows):
    """A card: a thin rounded border, the label, its lines (fit()'s: (text, dim)); `rows` lines inside in all (the
    tallest card's)."""
    top = st("border", "╭" + "─" * (inner + 2) + "╮")
    bottom = st("border", "╰" + "─" * (inner + 2) + "╯")
    side = st("border", "│")
    body = [st("label", pad(cut(label, inner), inner))]
    body += [st("dim" if dim else "", pad(x, inner)) for x, dim in lines]
    body += [" " * inner] * (rows - len(body))
    return [top] + [f"{side} {x} {side}" for x in body] + [bottom]


def cards_block(cards, lang, w, st):
    """The cards side by side in boxes, or as plain lines under SIDE_BY_SIDE columns (each line said short there:
    "TODAY  Agenda empty · Try: ...")."""
    order = [(said(k, lang), cards[k]) for k in ("today", "mail", "computer") if k in cards]
    if not order:
        return []
    if w < SIDE_BY_SIDE:
        out = []
        for label, lines in order:
            out.append(st("label", label) + "  " + one_line(lines, max(1, w - width(label) - 2)))
        return out
    each = (w - GAP * 2) // 3
    inner = each - 4
    fitted = [(label, fit(lines, inner)) for label, lines in order]
    rows = 1 + max(len(lines) for _, lines in fitted)
    drawn = [box(label, lines, inner, st, rows) for label, lines in fitted]
    return [(" " * GAP).join(d[i] for d in drawn) for i in range(rows + 2)]


def footer(lang, provider, w, st, keys=("k_help", "k_talk"), private=False, claim=False, name=None, up=None,
           second=False):
    """The line under the prompt: a dot (the bar's colour for this assistant: green on this computer, amber for an
    outside provider, red when `up` says it does not answer; `up` None = not asked) and which assistant answers (the provider the chat uses now); the
    keys on the right. With claim, and only when `private` (the chat's strictly_local(): the local model chosen,
    no second provider, no fallback), it adds that conversations stay on this computer."""
    local = bool((provider or {}).get("local", True))   # (the local model: as the bar, "ready", no model name)
    who = said("local_second" if second and local and up is not False else "local", lang) if local else said("remote", lang,
                                                  name=assistant_name(provider) if name is None else name)
    if claim and private and local:
        who += " · " + said("nothing_leaves", lang)
    dot = "● "
    from . import ai
    # (up: None = not asked; True = the chat found the outside provider answering; False = it did not and the chat
    # fell back to the local model. The bar's red is the theme's own, the footer's the terminal's red: shades can differ)
    # (second: a second, outside provider is set up, so the local model's dot is amber and the words say "+ server".
    # The footer is drawn after wait_for_server(): the local model is ready by then, never "loading")
    tone = "bad" if up is False else ai.dot_tone("ready" if local else "remote", up, not second)
    keys = list(keys)
    while keys:   # (the keys from the last one dropped until they fit beside it)
        right = " · ".join(said(k, lang) for k in keys)
        if width(dot + who) + 2 + width(right) <= w:
            return (st("dot_" + tone, "●") + " " + st("dim", who) + " " * (w - width(dot + who) - width(right))
                    + st("dim", right))
        keys.pop()
    return st("dot_" + tone, "●") + " " + st("dim", cut(who, w - 2))


def summary(lang, name, now, cards, cols, st, provider=None, label=None):
    """Design B, 'your day at a glance'. (lines above the prompt, offered): offered is True when the screen asks
    "Shall I read it to you" (there are appointments or new mail to read: a card's read). THIS COMPUTER starts
    with the assistant that answers (assistant_line, the provider the chat uses now)."""
    w = block_width(cols)
    hello = said(part_of_day(now), lang) + (f", {name}." if name else ".")
    lines = [two_sides(hello, date_text(lang, now), w, st, "bold"), ""]
    if "computer" in cards:
        cards = dict(cards, computer=[assistant_line(lang, provider, label)] + list(cards["computer"])[:LINES - 1])
    drawn = cards_block(cards, lang, w, st)
    offered = False
    if drawn:
        lines += drawn + [""]
        offered = any(getattr(cards[k], "read", True) for k in ("today", "mail") if k in cards)
        lines += [st("dim", x) for x in wrap(said("read_offer" if offered else "what_now", lang), w)]
    else:
        lines += [x for x in wrap(said("empty", lang), w)]
        lines.append(st("dim", said("try", lang)))
        lines += [st("dim", "  · " + cut(x, w - 4)) for x in said("examples", lang)]
    return lines, offered


def chips(texts, w, st):
    """Example requests in bordered chips, in rows that fit w columns; as plain lines when even one chip cannot."""
    if w < 30:
        return [st("dim", "· ") + cut(t, w - 2) for t in texts]
    rows, cur, cur_w = [], [], 0
    for t in texts:
        t = cut(t, w - 4)
        cw = width(t) + 4
        if cur and cur_w + 1 + cw > w:
            rows.append(cur)
            cur, cur_w = [], 0
        cur.append(t)
        cur_w += cw + (1 if cur_w else 0)
    if cur:
        rows.append(cur)
    out = []
    for row in rows:
        out.append(" ".join(st("border", "╭" + "─" * (width(t) + 2) + "╮") for t in row))
        out.append(" ".join(st("border", "│") + f" {t} " + st("border", "│") for t in row))
        out.append(" ".join(st("border", "╰" + "─" * (width(t) + 2) + "╯") for t in row))
    return out


def greeting(lang, name, cols, st):
    """Design A: 'Hello, <name>.', what the assistant is, and four example requests in chips."""
    w = block_width(cols)
    lines = [st("bold", cut(said("hello", lang, name=name) if name else said("hello_plain", lang), w))]
    lines += [st("dim", x) for x in wrap(said("intro", lang), w)]
    lines += ["", st("label", cut(said("try_label", lang), w))]
    lines += chips(said("chips", lang), w, st)
    return lines


BIG = {   # OSYR in block letters, five rows (one cell each: drawn in every terminal font, with or without colour)
    "O": [" ███ ", "█   █", "█   █", "█   █", " ███ "],
    "S": [" ████", "█    ", " ███ ", "    █", "████ "],
    "Y": ["█   █", " █ █ ", "  █  ", "  █  ", "  █  "],
    "R": ["████ ", "█   █", "████ ", "█  █ ", "█   █"],
}


def home_encrypted(home=None):
    """True when the person's home is encrypted: its own key (fscrypt, multi-user homes) or the volume it is on
    (a dm-crypt mapping: the installed disk's encrypted /home)."""
    import fcntl
    home = home or os.path.expanduser("~")
    try:
        fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        buf = bytearray(32)
        buf[0:8] = (24).to_bytes(8, "little")
        try:
            fcntl.ioctl(fd, 0xC0096616, buf)   # FS_IOC_GET_ENCRYPTION_POLICY_EX (osyr/homekey.py)
            return True
        except OSError:
            pass
    finally:
        os.close(fd)
    best, dev = "", None
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as f:
            for line in f:
                p = line.split()
                if len(p) > 4 and (home == p[4] or home.startswith(p[4].rstrip("/") + "/")) and len(p[4]) >= len(best):
                    best, dev = p[4], p[2]
    except OSError:
        return False
    if not dev:
        return False
    try:
        with open(f"/sys/dev/block/{dev}/dm/uuid", encoding="ascii") as f:
            return f.read().startswith("CRYPT-")
    except OSError:
        return False


def brand(lang, name, cols, st, private, encrypted):
    """Design C: OSYR in large letters, centred; one line on what it is; the claims true here; the hint. What says
    that things stay here (the sentence, "Local model") only when `private` (the chat's strictly_local()): never
    with a second provider or a remote one configured, nor on a fallback."""
    w = block_width(cols)

    def centre(text, kind=""):
        return " " * max(0, (w - width(text)) // 2) + st(kind, text)
    if w >= 30:
        rows = ["  ".join(BIG[c][i] for c in "OSYR") for i in range(5)]
        lead = " " * max(0, (w - width(rows[0])) // 2)   # (one margin for all five rows: the letters stay aligned)
        big = [lead + st("brand", r.rstrip()) for r in rows]
    else:
        big = [centre("O S Y R", "brand")]
    lines = [""] + big + [""]
    lines += [centre(x, "bold") for x in wrap(said("tagline", lang), w)]
    lines += [centre(x, "dim") for x in wrap(said("does", lang), w)]
    if private:   # (said only when it is true: a remote provider, active or second, gets what is written)
        lines += [centre(x, "dim") for x in wrap(said("stays", lang), w)]
    claims = [said(k, lang) for k, true in (("c_local", private), ("c_disk", encrypted), ("c_account", True)) if true]
    if claims:
        plain = "   ".join("● " + c for c in claims)
        lines.append("")
        if width(plain) <= w:
            lines.append(" " * ((w - width(plain)) // 2) + "   ".join(st("dot", "●") + " " + c for c in claims))
        else:
            lines += [" " * max(0, (w - width("● " + c)) // 2) + st("dot", "●") + " " + cut(c, w - 2) for c in claims]
    hint = said("brand_hint", lang, name=name) if name else said("brand_hint_plain", lang)
    lines += ["", st("dim", cut(hint, w))]
    return lines


def screen(kind, lang, name, now, cols, st, provider, cards=None, encrypted=False, private=False, trace=None,
           up=None, second=False):
    """(lines above the prompt, the footer line, offered) of the chosen start screen. provider: the one the chat
    uses now (the footer names it, and the summary's THIS COMPUTER: the same name, worked out once); private: the
    chat's strictly_local(), which every claim that things stay on this computer needs; trace: the chat's log; up: the footer's dot, see footer()."""
    lang = lang_of(lang)
    w = block_width(cols)
    offered = False
    label = assistant_name(provider, trace)
    if kind == "greeting":
        lines = greeting(lang, name, cols, st)
        foot = footer(lang, provider, w, st, ("k_help", "k_talk", "k_f1"), private, claim=True, name=label,
                      up=up, second=second)
    elif kind == "brand":
        lines = brand(lang, name, cols, st, private, encrypted)
        foot = footer(lang, provider, w, st, ("k_help", "k_talk", "k_f1"), name=label, up=up, second=second)
    else:
        lines, offered = summary(lang, name, now, cards or {}, cols, st, provider, label)
        foot = footer(lang, provider, w, st, name=label, up=up, second=second)
    return lines, foot, offered


# --- The usage notice: in full once per person -------------------------------------------------------------------

def state_dir():
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "osyr")


def disclaimer_due():
    """True until this person has seen the usage notice: the first start shows it (osyr-firstboot's flag), else
    the chat shows it once and remembers it (disclaimer-seen)."""
    d = state_dir()
    return not (os.path.exists(os.path.join(d, "firstboot-done")) or os.path.exists(os.path.join(d, "disclaimer-seen")))


def disclaimer_seen():
    d = state_dir()
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "disclaimer-seen"), "w") as f:
        f.write(time.strftime("%Y-%m-%d") + "\n")


# --- Messages of the start --------------------------------------------------------------------------------------

def network_up(proc="/proc"):
    """A default route (IPv4 or IPv6): the network is up, whatever a server does."""
    try:
        with open(os.path.join(proc, "net", "route")) as f:
            if any(line.split()[1:2] == ["00000000"] for line in f.readlines()[1:]):
                return True
    except OSError:
        pass
    try:
        with open(os.path.join(proc, "net", "ipv6_route")) as f:
            return any(line.split()[:2] == ["0" * 32, "00"] and line.split()[-1] != "lo" for line in f)
    except OSError:
        return False


def fallback_said(lang, name, kind, proc="/proc"):
    """The plain sentence when a remote provider cannot be used at the start (the detail goes to the trace)."""
    key = "no_network" if kind == "network" and not network_up(proc) else "not_answering"
    return said(key, lang, name=safe(name, 30))


# --- The answer to "Shall I read it to you?" ------------------------------------------------------------------------
# Only at that question, and only as the first message: a yes (a yes word, or "read it", with nothing after it but
# politeness or "read it" words) reads the cards; a no (with "thanks" or "not now" after it) is taken quietly; anything
# else is an ordinary message for the model ("si mañana llueve…", "so what is on tomorrow", "ja oder nein"). The
# words are compared without accents and in lower case; yesno.py's words are part of them.

def _phrases(*groups):
    return {tuple(p.split()) for g in groups for p in g}


def _plain(word):
    return "".join(ch for ch in unicodedata.normalize("NFD", word) if not unicodedata.combining(ch))


READ_YES = _phrases({_plain(w) for w in yesno.YES},   # (yesno.py's own words, without accents)
                    ("ok", "okay", "okey", "vale", "claro", "sure", "yeah", "yep", "of course", "go ahead",
                     "venga", "dale", "bueno", "por supuesto", "adelante", "claro que si",
                     "d'accord", "dac", "ouais", "bien sur", "volontiers", "vas-y", "allez",
                     "d'acord", "clar", "es clar", "vinga", "endavant",
                     "klar", "na klar", "gerne", "gern", "jawohl", "genau", "los",
                     "va bene", "certo", "certamente", "volentieri", "vai",
                     "esta bem", "ta bem", "pode ser", "com certeza", "claro que sim"))
READ_IT = _phrases(("read it", "read it to me", "read it out", "read them", "read", "go on",
                    "leemelo", "leelo", "lee", "lee lo", "leemelos", "dimelo",
                    "lis-le", "lis-le-moi", "lis-les", "lis-les-moi", "lis",
                    "llegeix-m'ho", "llegeix-ho", "llegeix", "digues-m'ho",
                    "lies es vor", "lies vor", "lies es mir vor", "lies mir vor", "vorlesen",
                    "leggimelo", "leggilo", "leggi", "dimmelo",
                    "le-mo", "le", "le isso", "diz-me"))
POLITE = _phrases(("please", "thanks", "thank you", "thank you very much", "cheers",
                   "por favor", "gracias", "muchas gracias",
                   "s'il te plait", "s'il vous plait", "stp", "svp", "merci", "merci beaucoup",
                   "si us plau", "sisplau", "gracies", "moltes gracies",
                   "bitte", "danke", "danke schon", "bitte schon", "vielen dank",
                   "per favore", "grazie", "grazie mille",
                   "obrigado", "obrigada", "se faz favor", "muito obrigado", "muito obrigada"))
READ_NO = _phrases({_plain(w) for w in yesno.NO},
                   ("nope", "nah", "no way", "not now", "later", "maybe later",
                    "ahora no", "luego", "despues", "mas tarde", "otro rato",
                    "pas maintenant", "plus tard", "non merci",
                    "ara no", "despres", "mes tard",
                    "jetzt nicht", "nicht jetzt", "spater", "nee", "noe",
                    "non ora", "non adesso", "dopo", "piu tardi",
                    "agora nao", "depois", "mais tarde"))
NO_TAIL = POLITE | _phrases(("not now", "later", "maybe later", "ahora no", "luego", "despues", "mas tarde",
                             "otro rato", "pas maintenant", "plus tard", "ara no", "despres", "mes tard",
                             "jetzt nicht", "nicht jetzt", "spater", "non ora", "non adesso", "dopo", "piu tardi",
                             "agora nao", "depois", "mais tarde", "no", "non", "nein", "nao"))


def _words(text):
    text = unicodedata.normalize("NFD", str(text or "").lower().replace("’", "'"))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[.,!?¡¿;:…\"«»()]+", " ", text)
    return tuple(text.split())


def _only(words, sets):
    """True when the words are a run of phrases from `sets` (nothing else), or there are none."""
    if not words:
        return True
    for n in range(min(5, len(words)), 0, -1):
        if words[:n] in sets and _only(words[n:], sets):
            return True
    return False


def read_answer(text):
    """'yes', 'no' or None (not an answer to the question: the model gets it)."""
    words = _words(text)
    if not words or len(words) > 12:
        return None
    for n in range(min(5, len(words)), 0, -1):
        head, rest = words[:n], words[n:]
        if (head in READ_YES or head in READ_IT) and _only(rest, READ_YES | READ_IT | POLITE):
            return "yes"
        if head in READ_NO and _only(rest, NO_TAIL):
            return "no"
    return None
