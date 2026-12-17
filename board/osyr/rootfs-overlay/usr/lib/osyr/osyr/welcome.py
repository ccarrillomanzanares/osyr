"""osyr ui welcome — what the chat shows when it opens (docs/LOOK-PLAN.md, "The chat's start screen").

Three start screens the person chooses, like the look (osyr ui theme):
- summary (the default, "your day at a glance"): a greeting by the time of day with the person's name and the date,
  then up to three cards (TODAY: the next agenda entries; MAIL: the new mails of the local copy; THIS COMPUTER: the
  battery and the version, or an update waiting), then one line and the prompt;
- greeting: "Hello, <name>.", one sentence on what the assistant is, and four example requests;
- brand: OSYR in large letters, one line on what it is, and only the claims that are true on this computer now
  (the model is local; the home or its disk is encrypted).
Under the prompt, one dim line: which assistant answers, and the keys (/help, Super+Space).

The setting lives in ~/.config/osyr/welcome.conf (WELCOME=summary|greeting|brand), read strictly: anything else is
the default. `osyr ui welcome` shows it, `osyr ui welcome <name>` sets it (from the next chat).

The cards read only what is already on this computer, never the network nor a service: the agenda's file
(~/Calendar/agenda.ics, through the Agenda application's own reader), the mail's local copy (~/Mail/Inbox and Mail's
index, the time of the last copy), the battery (osyr/power.py), the version (osyr/login.py) and the update check's
stored answer (/var/lib/osyr/update-notified, written by the daily check). Each card is gathered in a thread of its
own; what is not ready within BUDGET seconds (0.5) is left out, and a card that fails is left out and traced (the
chat's log: event "welcome_card"), never shown as an error. No card has empty boxes: a card with nothing to say is
not drawn, and with no card at all the screen says so in one line and offers three example requests.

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
        "morning": "Good morning", "afternoon": "Good afternoon", "evening": "Good evening",
        "today": "TODAY", "mail": "MAIL", "computer": "THIS COMPUTER", "tomorrow": "Tomorrow",
        "new_one": "1 new", "new_many": "{n} new", "mail_none": "Nothing new", "checked": "Checked {when}",
        "battery": "Battery {p} %", "charging": "charging", "update": "Update available: /update",
        "restart": "Restart to finish the update",
        "read_offer": "Shall I read it to you, or do we start with something else?",
        "what_now": "What shall we do?", "empty": "Nothing waiting for you right now.", "try": "Try asking:",
        "examples": ["What's the weather tomorrow?", "Put the dentist on Tuesday at five",
                     "Turn the volume down a bit"],
        "local": "Assistant on this computer", "remote": "Assistant: {name}",
        "nothing_leaves": "nothing leaves this computer",
        "k_help": "/help everything", "k_talk": "Super+Space talk", "k_f1": "Super+F1 help",
        "hello": "Hello, {name}.", "hello_plain": "Hello.",
        "intro": "I am this computer's assistant. Tell me what you need, in your own words.",
        "try_label": "TRY ASKING ME",
        "chips": ["What do I have tomorrow?", "Summarise the PDF I just downloaded",
                  "Turn the brightness down and play music", "Call Luis"],
        "tagline": "Your computer, with an assistant that lives inside it.",
        "does": "It understands what you ask and does it right here.",
        "stays": "Your things do not leave this computer.",
        "c_local": "Local model", "c_disk": "Encrypted disk", "c_cloud": "No account, no cloud",
        "brand_hint": "Hello, {name}. What shall we do?", "brand_hint_plain": "Hello. What shall we do?",
        "no_network": "No network yet: I am using the model on this computer (/ai {name} tries it again).",
        "not_answering": "{name} is not answering: I am using the model on this computer (/ai {name} tries it again).",
        "gathering": "One moment: I am putting it together...",
        "read_failed": "I could not put it together now: ask me again in a moment.",
    },
    "es": {
        "morning": "Buenos días", "afternoon": "Buenas tardes", "evening": "Buenas noches",
        "today": "HOY", "mail": "CORREO", "computer": "ESTE ORDENADOR", "tomorrow": "Mañana",
        "new_one": "1 nuevo", "new_many": "{n} nuevos", "mail_none": "Nada nuevo", "checked": "Revisado {when}",
        "battery": "Batería {p} %", "charging": "cargando", "update": "Actualización disponible: /update",
        "restart": "Reinicia para terminar la actualización",
        "read_offer": "¿Te lo leo, o empezamos con otra cosa?",
        "what_now": "¿Qué hacemos?", "empty": "Ahora mismo no tienes nada pendiente.", "try": "Prueba a pedir:",
        "examples": ["¿Qué tiempo hará mañana?", "Pon el dentista el martes a las cinco", "Baja un poco el volumen"],
        "local": "Asistente en este ordenador", "remote": "Asistente: {name}",
        "nothing_leaves": "nada sale de este ordenador",
        "k_help": "/help todo", "k_talk": "Super+Space hablar", "k_f1": "Super+F1 ayuda",
        "hello": "Hola, {name}.", "hello_plain": "Hola.",
        "intro": "Soy el asistente de este ordenador. Dime lo que necesitas, con tus palabras.",
        "try_label": "PRUEBA A PEDIRME",
        "chips": ["¿Qué tengo mañana?", "Resume el PDF que acabo de descargar", "Baja el brillo y pon música",
                  "Llama a Luis"],
        "tagline": "Tu ordenador, con un asistente que vive dentro.",
        "does": "Entiende lo que pides y lo hace aquí mismo.",
        "stays": "Tus cosas no salen de este ordenador.",
        "c_local": "Modelo local", "c_disk": "Disco cifrado", "c_cloud": "Sin cuenta, sin nube",
        "brand_hint": "Hola, {name}. ¿Qué hacemos?", "brand_hint_plain": "Hola. ¿Qué hacemos?",
        "no_network": "Aún no hay red: uso el modelo de este ordenador (/ai {name} lo vuelve a intentar).",
        "not_answering": "{name} no responde: uso el modelo de este ordenador (/ai {name} lo vuelve a intentar).",
        "gathering": "Un momento: lo estoy preparando...",
        "read_failed": "Ahora no he podido prepararlo: pídemelo otra vez dentro de un momento.",
    },
    "fr": {
        "morning": "Bonjour", "afternoon": "Bonjour", "evening": "Bonsoir",
        "today": "AUJOURD'HUI", "mail": "COURRIER", "computer": "CET ORDINATEUR", "tomorrow": "Demain",
        "new_one": "1 nouveau", "new_many": "{n} nouveaux", "mail_none": "Rien de nouveau", "checked": "Relevé {when}",
        "battery": "Batterie {p} %", "charging": "en charge", "update": "Mise à jour disponible : /update",
        "restart": "Redémarre pour finir la mise à jour",
        "read_offer": "Je te le lis, ou on commence par autre chose ?",
        "what_now": "On fait quoi ?", "empty": "Rien ne t'attend pour l'instant.", "try": "Essaie de demander :",
        "examples": ["Quel temps fera-t-il demain ?", "Mets le dentiste mardi à cinq heures",
                     "Baisse un peu le volume"],
        "local": "Assistant sur cet ordinateur", "remote": "Assistant : {name}",
        "nothing_leaves": "rien ne quitte cet ordinateur",
        "k_help": "/help tout", "k_talk": "Super+Space parler", "k_f1": "Super+F1 aide",
        "hello": "Bonjour, {name}.", "hello_plain": "Bonjour.",
        "intro": "Je suis l'assistant de cet ordinateur. Dis-moi ce dont tu as besoin, avec tes mots.",
        "try_label": "ESSAIE DE ME DEMANDER",
        "chips": ["Qu'est-ce que j'ai demain ?", "Résume le PDF que je viens de télécharger",
                  "Baisse la luminosité et mets de la musique", "Appelle Luis"],
        "tagline": "Ton ordinateur, avec un assistant qui vit dedans.",
        "does": "Il comprend ce que tu demandes et le fait ici même.",
        "stays": "Tes affaires ne quittent pas cet ordinateur.",
        "c_local": "Modèle local", "c_disk": "Disque chiffré", "c_cloud": "Sans compte, sans nuage",
        "brand_hint": "Bonjour, {name}. On fait quoi ?", "brand_hint_plain": "Bonjour. On fait quoi ?",
        "no_network": "Pas encore de réseau : j'utilise le modèle de cet ordinateur (/ai {name} réessaie).",
        "not_answering": "{name} ne répond pas : j'utilise le modèle de cet ordinateur (/ai {name} réessaie).",
        "gathering": "Un instant : je le prépare...",
        "read_failed": "Je n'ai pas pu le préparer : redemande-moi dans un moment.",
    },
    "ca": {
        "morning": "Bon dia", "afternoon": "Bona tarda", "evening": "Bona nit",
        "today": "AVUI", "mail": "CORREU", "computer": "AQUEST ORDINADOR", "tomorrow": "Demà",
        "new_one": "1 de nou", "new_many": "{n} de nous", "mail_none": "Res de nou", "checked": "Revisat {when}",
        "battery": "Bateria {p} %", "charging": "carregant", "update": "Actualització disponible: /update",
        "restart": "Reinicia per acabar l'actualització",
        "read_offer": "T'ho llegeixo, o comencem amb una altra cosa?",
        "what_now": "Què fem?", "empty": "Ara mateix no tens res pendent.", "try": "Prova de demanar:",
        "examples": ["Quin temps farà demà?", "Posa el dentista dimarts a les cinc", "Abaixa una mica el volum"],
        "local": "Assistent en aquest ordinador", "remote": "Assistent: {name}",
        "nothing_leaves": "res no surt d'aquest ordinador",
        "k_help": "/help tot", "k_talk": "Super+Space parlar", "k_f1": "Super+F1 ajuda",
        "hello": "Hola, {name}.", "hello_plain": "Hola.",
        "intro": "Soc l'assistent d'aquest ordinador. Digues-me què necessites, amb les teves paraules.",
        "try_label": "PROVA DE DEMANAR-ME",
        "chips": ["Què tinc demà?", "Resumeix el PDF que acabo de baixar", "Abaixa la brillantor i posa música",
                  "Truca al Luis"],
        "tagline": "El teu ordinador, amb un assistent que hi viu a dins.",
        "does": "Entén el que demanes i ho fa aquí mateix.",
        "stays": "Les teves coses no surten d'aquest ordinador.",
        "c_local": "Model local", "c_disk": "Disc xifrat", "c_cloud": "Sense compte, sense núvol",
        "brand_hint": "Hola, {name}. Què fem?", "brand_hint_plain": "Hola. Què fem?",
        "no_network": "Encara no hi ha xarxa: faig servir el model d'aquest ordinador (/ai {name} ho torna a provar).",
        "not_answering": "{name} no respon: faig servir el model d'aquest ordinador (/ai {name} ho torna a provar).",
        "gathering": "Un moment: ho estic preparant...",
        "read_failed": "Ara no ho he pogut preparar: torna-m'ho a demanar d'aquí a una estona.",
    },
    "de": {
        "morning": "Guten Morgen", "afternoon": "Guten Tag", "evening": "Guten Abend",
        "today": "HEUTE", "mail": "MAIL", "computer": "DIESER COMPUTER", "tomorrow": "Morgen",
        "new_one": "1 neue", "new_many": "{n} neue", "mail_none": "Nichts Neues", "checked": "Abgerufen {when}",
        "battery": "Akku {p} %", "charging": "lädt", "update": "Update verfügbar: /update",
        "restart": "Neu starten, um das Update abzuschließen",
        "read_offer": "Soll ich es dir vorlesen, oder fangen wir mit etwas anderem an?",
        "what_now": "Was machen wir?", "empty": "Gerade wartet nichts auf dich.", "try": "Frag zum Beispiel:",
        "examples": ["Wie wird das Wetter morgen?", "Trag den Zahnarzt am Dienstag um fünf ein",
                     "Mach die Lautstärke etwas leiser"],
        "local": "Assistent auf diesem Computer", "remote": "Assistent: {name}",
        "nothing_leaves": "nichts verlässt diesen Computer",
        "k_help": "/help alles", "k_talk": "Super+Space sprechen", "k_f1": "Super+F1 Hilfe",
        "hello": "Hallo, {name}.", "hello_plain": "Hallo.",
        "intro": "Ich bin der Assistent dieses Computers. Sag mir in deinen Worten, was du brauchst.",
        "try_label": "FRAG MICH ZUM BEISPIEL",
        "chips": ["Was habe ich morgen?", "Fass das PDF zusammen, das ich gerade geladen habe",
                  "Mach den Bildschirm dunkler und spiel Musik", "Ruf Luis an"],
        "tagline": "Dein Computer, mit einem Assistenten, der in ihm wohnt.",
        "does": "Er versteht, was du fragst, und erledigt es genau hier.",
        "stays": "Deine Sachen verlassen diesen Computer nicht.",
        "c_local": "Lokales Modell", "c_disk": "Verschlüsselte Platte", "c_cloud": "Kein Konto, keine Cloud",
        "brand_hint": "Hallo, {name}. Was machen wir?", "brand_hint_plain": "Hallo. Was machen wir?",
        "no_network": "Noch kein Netzwerk: Ich nutze das Modell auf diesem Computer (/ai {name} versucht es erneut).",
        "not_answering": "{name} antwortet nicht: Ich nutze das Modell auf diesem Computer (/ai {name} versucht es "
                         "erneut).",
        "gathering": "Einen Moment: Ich stelle es zusammen...",
        "read_failed": "Ich konnte es gerade nicht zusammenstellen: Frag mich gleich noch einmal.",
    },
    "it": {
        "morning": "Buongiorno", "afternoon": "Buon pomeriggio", "evening": "Buonasera",
        "today": "OGGI", "mail": "POSTA", "computer": "QUESTO COMPUTER", "tomorrow": "Domani",
        "new_one": "1 nuova", "new_many": "{n} nuove", "mail_none": "Niente di nuovo", "checked": "Controllata {when}",
        "battery": "Batteria {p} %", "charging": "in carica", "update": "Aggiornamento disponibile: /update",
        "restart": "Riavvia per finire l'aggiornamento",
        "read_offer": "Te lo leggo, o iniziamo con qualcos'altro?",
        "what_now": "Cosa facciamo?", "empty": "Per ora non c'è niente in sospeso.", "try": "Prova a chiedere:",
        "examples": ["Che tempo farà domani?", "Metti il dentista martedì alle cinque", "Abbassa un po' il volume"],
        "local": "Assistente su questo computer", "remote": "Assistente: {name}",
        "nothing_leaves": "niente esce da questo computer",
        "k_help": "/help tutto", "k_talk": "Super+Space parlare", "k_f1": "Super+F1 aiuto",
        "hello": "Ciao, {name}.", "hello_plain": "Ciao.",
        "intro": "Sono l'assistente di questo computer. Dimmi cosa ti serve, con parole tue.",
        "try_label": "PROVA A CHIEDERMI",
        "chips": ["Cosa ho domani?", "Riassumi il PDF che ho appena scaricato", "Abbassa la luminosità e metti musica",
                  "Chiama Luis"],
        "tagline": "Il tuo computer, con un assistente che ci vive dentro.",
        "does": "Capisce quello che chiedi e lo fa proprio qui.",
        "stays": "Le tue cose non escono da questo computer.",
        "c_local": "Modello locale", "c_disk": "Disco cifrato", "c_cloud": "Nessun account, nessun cloud",
        "brand_hint": "Ciao, {name}. Cosa facciamo?", "brand_hint_plain": "Ciao. Cosa facciamo?",
        "no_network": "Ancora niente rete: uso il modello di questo computer (/ai {name} riprova).",
        "not_answering": "{name} non risponde: uso il modello di questo computer (/ai {name} riprova).",
        "gathering": "Un momento: lo sto preparando...",
        "read_failed": "Ora non sono riuscito a prepararlo: chiedimelo di nuovo tra un momento.",
    },
    "pt": {
        "morning": "Bom dia", "afternoon": "Boa tarde", "evening": "Boa noite",
        "today": "HOJE", "mail": "CORREIO", "computer": "ESTE COMPUTADOR", "tomorrow": "Amanhã",
        "new_one": "1 novo", "new_many": "{n} novos", "mail_none": "Nada de novo", "checked": "Verificado {when}",
        "battery": "Bateria {p} %", "charging": "a carregar", "update": "Atualização disponível: /update",
        "restart": "Reinicia para concluir a atualização",
        "read_offer": "Leio-te isto, ou começamos por outra coisa?",
        "what_now": "O que fazemos?", "empty": "Agora não tens nada pendente.", "try": "Experimenta pedir:",
        "examples": ["Como vai estar o tempo amanhã?", "Marca o dentista na terça às cinco", "Baixa um pouco o volume"],
        "local": "Assistente neste computador", "remote": "Assistente: {name}",
        "nothing_leaves": "nada sai deste computador",
        "k_help": "/help tudo", "k_talk": "Super+Space falar", "k_f1": "Super+F1 ajuda",
        "hello": "Olá, {name}.", "hello_plain": "Olá.",
        "intro": "Sou o assistente deste computador. Diz-me o que precisas, por palavras tuas.",
        "try_label": "EXPERIMENTA PEDIR-ME",
        "chips": ["O que tenho amanhã?", "Resume o PDF que acabei de descarregar", "Baixa o brilho e põe música",
                  "Liga ao Luis"],
        "tagline": "O teu computador, com um assistente que vive lá dentro.",
        "does": "Percebe o que pedes e fá-lo aqui mesmo.",
        "stays": "As tuas coisas não saem deste computador.",
        "c_local": "Modelo local", "c_disk": "Disco cifrado", "c_cloud": "Sem conta, sem nuvem",
        "brand_hint": "Olá, {name}. O que fazemos?", "brand_hint_plain": "Olá. O que fazemos?",
        "no_network": "Ainda não há rede: estou a usar o modelo deste computador (/ai {name} tenta outra vez).",
        "not_answering": "{name} não responde: estou a usar o modelo deste computador (/ai {name} tenta outra vez).",
        "gathering": "Um momento: estou a preparar isto...",
        "read_failed": "Agora não consegui preparar isto: pede-me outra vez daqui a pouco.",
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
               text=f"Start screen: {NAMES[v]} (from the next chat).")
    r.trace = f"welcome={v}"
    return r


def register(s):
    w = s.add_parser("welcome", help="what the chat shows when it opens: summary (default), greeting or brand")
    w.add_argument("value", nargs="?", help="summary, greeting or brand")
    w.set_defaults(func=welcome_cmd)


# --- Measuring text in terminal cells ----------------------------------------------------------------------------

def cell(ch):
    """Columns a character takes: 0 for a combining or format mark, 2 for a wide one (CJK, most emoji), else 1."""
    if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def width(text):
    return sum(cell(ch) for ch in text)


def cut(text, n):
    """The text in at most n columns, with … when something was cut."""
    if n <= 0:
        return ""
    if width(text) <= n:
        return text
    out, w = [], 0
    for ch in text:
        c = cell(ch)
        if w + c > n - 1:
            break
        out.append(ch)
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
    characters, line breaks; spaces collapsed."""
    text = "".join(ch if unicodedata.category(ch)[0] != "C" and ch not in "  " else " "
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
            self.marks = dict.fromkeys(("label", "dim", "bold", "border", "dot", "brand"), "")
        elif theme in ("dark", "light"):
            self.marks = {"label": "\033[1m" + acc, "dim": "\033[2m", "bold": "\033[1m", "border": "\033[90m",
                          "dot": "\033[32m", "brand": "\033[1m" + acc}
        elif theme == "contrast":   # (no dim, no grey: full contrast; the terminal's own white and yellow)
            self.marks = {"label": "\033[1m", "dim": "", "bold": "\033[1m", "border": "", "dot": "\033[1;32m",
                          "brand": "\033[1m"}
        else:                       # classic: the green phosphor terminal's own colours, bold and dim
            self.marks = {"label": "\033[1m", "dim": "\033[2m", "bold": "\033[1m", "border": "\033[2m",
                          "dot": "\033[1m", "brand": "\033[1m"}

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
    else the login name with a capital (not the stick's 'osyr'), else ''."""
    try:
        entry = entry or pwd.getpwuid(os.getuid())
    except KeyError:
        return ""
    full = safe(str(entry.pw_gecos or "").split(",")[0], 40)
    if full:
        return full
    login = str(entry.pw_name or "")
    if login in FACTORY or not login:
        return ""
    return safe(login[:1].upper() + login[1:], 40) if re.fullmatch(r"[a-z][a-z0-9_-]*", login) else safe(login, 40)


def part_of_day(now):
    h = now.hour
    return "morning" if 5 <= h < 12 else "afternoon" if 12 <= h < 20 else "evening"


def date_text(lang, now):
    from . import login
    return login.date_only(lang_of(lang), now.timetuple())


def short_date(lang, d):
    from . import login
    return f"{d.day} {login.MONTHS.get(lang_of(lang), login.MONTHS['en'])[d.month - 1][:3]}"


def clock(t):
    return f"{t.hour}:{t.minute:02d}"


# --- The cards' data: local only -------------------------------------------------------------------------------

def agenda_card(lang, now):
    """TODAY: the next two entries of today and tomorrow (what is still to come today, then tomorrow), from the
    agenda's file through the Agenda application's own reader. None when there are none."""
    from . import remind
    app = remind.agenda_app()
    if app is None:
        return None
    cal, err = app.load()
    if err is not None:
        raise ValueError(f"agenda {getattr(err, 'code', 'unreadable')}")
    day0 = datetime.combine(now.date(), datetime.min.time())
    lines = []
    for s, ev in app.occurrences_in(app.all_events(cal), day0, day0 + timedelta(days=2)):
        title = safe(ev.get("title"), 80)
        if not title:
            continue
        today = s.date() == now.date()
        if ev.get("all_day"):
            if s.date() < now.date():
                continue
            lines.append(title if today else f"{said('tomorrow', lang)} {title}")
        else:
            if s + (ev.get("length") or timedelta(0)) <= now and s < now:
                continue          # (over already)
            if s < now and not ev.get("length"):
                continue
            lines.append(f"{clock(s)} {title}" if today else f"{said('tomorrow', lang)} {clock(s)} {title}")
        if len(lines) == 2:
            break
    return lines or None


def mail_paths():
    home = os.path.expanduser("~")
    mail_dir = os.path.abspath(os.environ.get("MAIL_DIR") or os.path.join(home, "Mail"))
    account = os.environ.get("MAIL_ACCOUNT") or os.path.join(home, ".config", "osyr", "mail", "account.json")
    state = os.environ.get("FALKEN_STATE") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state"), "falken")
    return mail_dir, account, os.path.join(state, "mail", "index.json")


def mail_card(lang, now):
    """MAIL: the unread mails of the Inbox copied in the last MAIL_DAYS days (the local copy: Maildir flags and the
    time each file arrived), and when the copy was last brought up to date. None without a mail account."""
    mail_dir, account, index = mail_paths()
    if not os.path.lexists(account):
        return None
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
    lines = [said("mail_none", lang) if n == 0 else said("new_one", lang) if n == 1 else said("new_many", lang, n=n)]
    try:
        with open(index, encoding="utf-8") as f:
            idx = json.load(f)
        last = max(float(idx.get("synced") or 0), float(idx.get("checked") or 0))
    except FileNotFoundError:
        last = 0
    if last > 0:
        t = datetime.fromtimestamp(last)
        lines.append(said("checked", lang, when=clock(t) if t.date() == now.date() else short_date(lang, t)))
    return lines


def is_admin():
    import grp
    try:
        wheel = grp.getgrnam("wheel").gr_gid
    except KeyError:
        return False
    return wheel in os.getgroups() or os.getegid() == wheel


def computer_card(lang, now):
    """THIS COMPUTER: the battery (osyr/power.py) and the version (osyr/login.py), or the update waiting: the daily
    check's stored answer (update-notified names a newer code than the one installed) and the restart an update
    asked for; both only for an administrator (who can do /update). None on a computer without a battery and with
    no update news."""
    from . import login, power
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
                news = said("update", lang)
    if bat is None and news is None:
        return None
    lines = []
    if bat is not None:
        line = said("battery", lang, p=bat["percent"])
        if (bat.get("status") or "").lower() == "charging":
            line += f" · {said('charging', lang)}"
        lines.append(line)
    if news:
        lines.append(news)
    if len(lines) < 2:
        lines.append(login.osyr_version())
    return lines


CARDS = (("today", agenda_card), ("mail", mail_card), ("computer", computer_card))


class Gather:
    """The cards, each in a thread of its own, started at once (the chat starts it before it waits for the model);
    take() waits until BUDGET seconds after the start in all and returns what is ready. A card that fails or is late
    is traced (trace(event, **fields)) and left out."""

    def __init__(self, lang, now=None, trace=None, budget=None, cards=None):
        self.lang, self.now = lang_of(lang), now or datetime.now()
        self.trace = trace or (lambda event, **kw: None)
        self.budget = BUDGET if budget is None else budget
        self.start = time.monotonic()
        self.got, self.threads = {}, {}
        for name, fn in (CARDS if cards is None else cards):
            th = threading.Thread(target=self._run, args=(name, fn), daemon=True)
            self.threads[name] = th
            th.start()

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
            elif got[0] == "error":
                self.trace("welcome_card", card=name, outcome="failed", error=got[1], seconds=round(got[2], 3))
            elif got[1]:
                out[name] = [safe(x, 200) for x in got[1][:2]]
        return out


# --- Drawing ------------------------------------------------------------------------------------------------------

def block_width(cols):
    return max(20, min(int(cols or 80), MAX_WIDTH))


def two_sides(left, right, w, st, left_kind="", right_kind="dim"):
    """One line with `left` at the start and `right` at the end of w columns; the right one is dropped if both do
    not fit, the left one cut."""
    if right and width(left) + 2 + width(right) <= w:
        return st(left_kind, left) + " " * (w - width(left) - width(right)) + st(right_kind, right)
    return st(left_kind, cut(left, w))


def box(label, lines, inner, st, rows):
    """A card: a thin rounded border, the label, its lines; `rows` lines inside in all (the tallest card's)."""
    top = st("border", "╭" + "─" * (inner + 2) + "╮")
    bottom = st("border", "╰" + "─" * (inner + 2) + "╯")
    side = st("border", "│")
    body = [st("label", pad(cut(label, inner), inner))]
    body += [pad(cut(x, inner), inner) for x in lines]
    body += [" " * inner] * (rows - len(body))
    return [top] + [f"{side} {x} {side}" for x in body] + [bottom]


def cards_block(cards, lang, w, st):
    """The cards side by side in boxes, or as plain lines under SIDE_BY_SIDE columns."""
    order = [(said(k, lang), cards[k]) for k in ("today", "mail", "computer") if k in cards]
    if not order:
        return []
    if w < SIDE_BY_SIDE:
        out = []
        for label, lines in order:
            text = " · ".join(lines)
            out.append(st("label", label) + "  " + cut(text, max(1, w - width(label) - 2)))
        return out
    each = (w - GAP * 2) // 3
    inner = each - 4
    rows = 1 + max(len(lines) for _, lines in order)
    drawn = [box(label, lines, inner, st, rows) for label, lines in order]
    return [(" " * GAP).join(d[i] for d in drawn) for i in range(rows + 2)]


def footer(lang, provider, w, st, keys=("k_help", "k_talk"), private=False):
    """The line under the prompt: a green dot and which assistant answers; the keys on the right."""
    local = bool((provider or {}).get("local", True))
    who = said("local", lang) if local else said("remote", lang, name=safe((provider or {}).get("name"), 30))
    if private and local:
        who += " · " + said("nothing_leaves", lang)
    dot = "● "
    keys = list(keys)
    while keys:   # (the keys from the last one dropped until they fit beside it)
        right = " · ".join(said(k, lang) for k in keys)
        if width(dot + who) + 2 + width(right) <= w:
            return (st("dot", "●") + " " + st("dim", who) + " " * (w - width(dot + who) - width(right))
                    + st("dim", right))
        keys.pop()
    return st("dot", "●") + " " + st("dim", cut(who, w - 2))


def summary(lang, name, now, cards, cols, st):
    """Design B, 'your day at a glance'. (lines above the prompt, offered): offered is True when the screen asks
    "Shall I read it to you" (there is agenda or mail to read)."""
    w = block_width(cols)
    hello = said(part_of_day(now), lang) + (f", {name}." if name else ".")
    lines = [two_sides(hello, date_text(lang, now), w, st, "bold"), ""]
    drawn = cards_block(cards, lang, w, st)
    offered = False
    if drawn:
        lines += drawn + [""]
        offered = "today" in cards or "mail" in cards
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


def brand(lang, name, cols, st, provider, encrypted):
    """Design C: OSYR in large letters, centred; one line on what it is; the claims true here; the hint."""
    w = block_width(cols)
    local = bool((provider or {}).get("local", True))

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
    if local:   # (said only when it is true: a remote provider gets what is written)
        lines += [centre(x, "dim") for x in wrap(said("stays", lang), w)]
    claims = [said(k, lang) for k, true in (("c_local", local), ("c_disk", encrypted), ("c_cloud", local)) if true]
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


def screen(kind, lang, name, now, cols, st, provider, cards=None, encrypted=False):
    """(lines above the prompt, the footer line, offered) of the chosen start screen."""
    lang = lang_of(lang)
    w = block_width(cols)
    offered = False
    if kind == "greeting":
        lines = greeting(lang, name, cols, st)
        foot = footer(lang, provider, w, st, ("k_help", "k_talk", "k_f1"), private=True)
    elif kind == "brand":
        lines = brand(lang, name, cols, st, provider, encrypted)
        foot = footer(lang, provider, w, st, ("k_help", "k_talk", "k_f1"))
    else:
        lines, offered = summary(lang, name, now, cards or {}, cols, st)
        foot = footer(lang, provider, w, st)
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
