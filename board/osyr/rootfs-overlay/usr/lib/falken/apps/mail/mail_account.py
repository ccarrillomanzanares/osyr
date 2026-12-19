"""Setting up the mail account, by the person and only by them (MAIL-PLAN 2).

    python3 mail_account.py          (in OSYR: osyr mail account, in a terminal window of its own)

Asks for the address, guesses the servers for the known providers (asks for them otherwise), reads the password
without echo, tries to log in to both servers and only then saves the account file (0600, in a folder of 0700).
The password is never in a command line, the environment, a log or an answer; the model never sees what is
typed here. Outlook.com and Hotmail are refused: they accept only OAuth (decided by the owner: password and
app-password accounts only).
"""
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mail_net as net  # noqa: E402
import mail_text as tx  # noqa: E402


LANGS = ("es", "en", "fr", "ca", "de", "it", "pt")
YES = {"es": "s", "en": "y", "fr": "o", "ca": "s", "de": "j", "it": "s", "pt": "s"}   # the local yes letter; y always works

# What the person is told and asked here, in their language (the model never reads this window). Server hints
# (the MailError's and the app-password help) stay English. Keys are the English sentences' names.
T = {
    "en": {
        "intro": "Mail account. The password stays on this computer, in a file only you can read.",
        "address": "Your mail address",
        "bad_address": "That is not a mail address (name@example.com).",
        "name": "Your name, as others see it on your mails",
        "servers": "Servers: {imap_host}:{imap_port} to read, {smtp_host}:{smtp_port} to send. Password: {note}.",
        "change": "Change the servers? ({yn})",
        "imap": "Server to read (IMAP, encrypted)",
        "port": "Its port",
        "smtp": "Server to send (SMTP)",
        "smtp_port": "Its port (465 encrypted, 587 with STARTTLS)",
        "bad_port": "A port is a number (993, 465, 587): nothing was saved.",
        "security": "Encrypted from the start (ssl, usual on 465) or with STARTTLS (usual on 587)?",
        "bad_security": "Only ssl or starttls: there is no unencrypted way.",
        "user": "User name on the servers",
        "password": "Password (not shown as you type): ",
        "no_password": "No password: nothing was saved.",
        "trying": "Trying to log in…",
        "refused": "The mail server refused the password. {help}",
        "unsaved": "Nothing was saved. Run osyr mail account again (or type /mail account in the chat).",
        "failed": "It did not work: {hint}",
        "unsaved_fixed": "Nothing was saved. Run osyr mail account again when it is fixed.",
        "done": "Done: the account is saved ({path}, only you can read it).",
    },
    "es": {
        "intro": "Cuenta de correo. La contraseña se queda en este ordenador, en un archivo que solo tú puedes leer.",
        "address": "Tu dirección de correo",
        "bad_address": "Eso no es una dirección de correo (nombre@ejemplo.com).",
        "name": "Tu nombre, como lo ven los demás en tus correos",
        "servers": "Servidores: {imap_host}:{imap_port} para leer, {smtp_host}:{smtp_port} para enviar. Contraseña: {note}.",
        "change": "¿Cambiar los servidores? ({yn})",
        "imap": "Servidor para leer (IMAP, cifrado)",
        "port": "Su puerto",
        "smtp": "Servidor para enviar (SMTP)",
        "smtp_port": "Su puerto (465 cifrado, 587 con STARTTLS)",
        "bad_port": "Un puerto es un número (993, 465, 587): no se guardó nada.",
        "security": "¿Cifrado desde el principio (ssl, lo habitual en el 465) o con STARTTLS (lo habitual en el 587)?",
        "bad_security": "Solo ssl o starttls: no hay forma sin cifrar.",
        "user": "Nombre de usuario en los servidores",
        "password": "Contraseña (no se ve al escribirla): ",
        "no_password": "Sin contraseña: no se guardó nada.",
        "trying": "Probando a entrar…",
        "refused": "El servidor de correo rechazó la contraseña. {help}",
        "unsaved": "No se guardó nada. Ejecuta osyr mail account otra vez (o escribe /mail account en el chat).",
        "failed": "No funcionó: {hint}",
        "unsaved_fixed": "No se guardó nada. Ejecuta osyr mail account otra vez cuando esté arreglado.",
        "done": "Hecho: la cuenta está guardada ({path}, solo tú puedes leerla).",
    },
    "fr": {
        "intro": "Compte de messagerie. Le mot de passe reste sur cet ordinateur, dans un fichier que vous seul pouvez lire.",
        "address": "Votre adresse e-mail",
        "bad_address": "Ce n'est pas une adresse e-mail (nom@exemple.com).",
        "name": "Votre nom, tel que les autres le voient sur vos e-mails",
        "servers": "Serveurs : {imap_host}:{imap_port} pour lire, {smtp_host}:{smtp_port} pour envoyer. Mot de passe : {note}.",
        "change": "Changer les serveurs ? ({yn})",
        "imap": "Serveur de lecture (IMAP, chiffré)",
        "port": "Son port",
        "smtp": "Serveur d'envoi (SMTP)",
        "smtp_port": "Son port (465 chiffré, 587 avec STARTTLS)",
        "bad_port": "Un port est un nombre (993, 465, 587) : rien n'a été enregistré.",
        "security": "Chiffré dès le début (ssl, habituel sur le 465) ou avec STARTTLS (habituel sur le 587) ?",
        "bad_security": "Seulement ssl ou starttls : il n'y a pas de mode non chiffré.",
        "user": "Nom d'utilisateur sur les serveurs",
        "password": "Mot de passe (non affiché pendant la saisie) : ",
        "no_password": "Pas de mot de passe : rien n'a été enregistré.",
        "trying": "Tentative de connexion…",
        "refused": "Le serveur de messagerie a refusé le mot de passe. {help}",
        "unsaved": "Rien n'a été enregistré. Relancez osyr mail account (ou tapez /mail account dans le chat).",
        "failed": "Cela n'a pas fonctionné : {hint}",
        "unsaved_fixed": "Rien n'a été enregistré. Relancez osyr mail account quand ce sera réglé.",
        "done": "Terminé : le compte est enregistré ({path}, vous seul pouvez le lire).",
    },
    "ca": {
        "intro": "Compte de correu. La contrasenya es queda en aquest ordinador, en un fitxer que només tu pots llegir.",
        "address": "La teva adreça de correu",
        "bad_address": "Això no és una adreça de correu (nom@exemple.com).",
        "name": "El teu nom, tal com el veuen els altres als teus correus",
        "servers": "Servidors: {imap_host}:{imap_port} per llegir, {smtp_host}:{smtp_port} per enviar. Contrasenya: {note}.",
        "change": "Vols canviar els servidors? ({yn})",
        "imap": "Servidor per llegir (IMAP, xifrat)",
        "port": "El seu port",
        "smtp": "Servidor per enviar (SMTP)",
        "smtp_port": "El seu port (465 xifrat, 587 amb STARTTLS)",
        "bad_port": "Un port és un número (993, 465, 587): no s'ha desat res.",
        "security": "Xifrat des del principi (ssl, habitual al 465) o amb STARTTLS (habitual al 587)?",
        "bad_security": "Només ssl o starttls: no hi ha manera sense xifrar.",
        "user": "Nom d'usuari als servidors",
        "password": "Contrasenya (no es veu mentre l'escrius): ",
        "no_password": "Sense contrasenya: no s'ha desat res.",
        "trying": "Provant d'entrar…",
        "refused": "El servidor de correu ha rebutjat la contrasenya. {help}",
        "unsaved": "No s'ha desat res. Torna a executar osyr mail account (o escriu /mail account al xat).",
        "failed": "No ha funcionat: {hint}",
        "unsaved_fixed": "No s'ha desat res. Torna a executar osyr mail account quan estigui arreglat.",
        "done": "Fet: el compte s'ha desat ({path}, només tu el pots llegir).",
    },
    "de": {
        "intro": "E-Mail-Konto. Das Passwort bleibt auf diesem Computer, in einer Datei, die nur Sie lesen können.",
        "address": "Ihre E-Mail-Adresse",
        "bad_address": "Das ist keine E-Mail-Adresse (name@beispiel.de).",
        "name": "Ihr Name, wie andere ihn in Ihren E-Mails sehen",
        "servers": "Server: {imap_host}:{imap_port} zum Lesen, {smtp_host}:{smtp_port} zum Senden. Passwort: {note}.",
        "change": "Die Server ändern? ({yn})",
        "imap": "Server zum Lesen (IMAP, verschlüsselt)",
        "port": "Sein Port",
        "smtp": "Server zum Senden (SMTP)",
        "smtp_port": "Sein Port (465 verschlüsselt, 587 mit STARTTLS)",
        "bad_port": "Ein Port ist eine Zahl (993, 465, 587): Es wurde nichts gespeichert.",
        "security": "Von Anfang an verschlüsselt (ssl, üblich bei 465) oder mit STARTTLS (üblich bei 587)?",
        "bad_security": "Nur ssl oder starttls: es gibt keinen unverschlüsselten Weg.",
        "user": "Benutzername auf den Servern",
        "password": "Passwort (wird beim Tippen nicht angezeigt): ",
        "no_password": "Kein Passwort: Es wurde nichts gespeichert.",
        "trying": "Anmeldung wird versucht…",
        "refused": "Der Mailserver hat das Passwort abgelehnt. {help}",
        "unsaved": "Es wurde nichts gespeichert. Starten Sie osyr mail account erneut (oder tippen Sie /mail account im Chat).",
        "failed": "Es hat nicht funktioniert: {hint}",
        "unsaved_fixed": "Es wurde nichts gespeichert. Starten Sie osyr mail account erneut, wenn es behoben ist.",
        "done": "Fertig: Das Konto ist gespeichert ({path}, nur Sie können es lesen).",
    },
    "it": {
        "intro": "Account di posta. La password resta su questo computer, in un file che solo tu puoi leggere.",
        "address": "Il tuo indirizzo e-mail",
        "bad_address": "Questo non è un indirizzo e-mail (nome@esempio.com).",
        "name": "Il tuo nome, come lo vedono gli altri nelle tue e-mail",
        "servers": "Server: {imap_host}:{imap_port} per leggere, {smtp_host}:{smtp_port} per inviare. Password: {note}.",
        "change": "Cambiare i server? ({yn})",
        "imap": "Server per leggere (IMAP, cifrato)",
        "port": "La sua porta",
        "smtp": "Server per inviare (SMTP)",
        "smtp_port": "La sua porta (465 cifrato, 587 con STARTTLS)",
        "bad_port": "Una porta è un numero (993, 465, 587): non è stato salvato nulla.",
        "security": "Cifrato fin dall'inizio (ssl, abituale sulla 465) o con STARTTLS (abituale sulla 587)?",
        "bad_security": "Solo ssl o starttls: non esiste un modo senza cifratura.",
        "user": "Nome utente sui server",
        "password": "Password (non viene mostrata mentre la scrivi): ",
        "no_password": "Nessuna password: non è stato salvato nulla.",
        "trying": "Provo ad accedere…",
        "refused": "Il server di posta ha rifiutato la password. {help}",
        "unsaved": "Non è stato salvato nulla. Esegui di nuovo osyr mail account (o scrivi /mail account nella chat).",
        "failed": "Non ha funzionato: {hint}",
        "unsaved_fixed": "Non è stato salvato nulla. Esegui di nuovo osyr mail account quando sarà risolto.",
        "done": "Fatto: l'account è salvato ({path}, solo tu puoi leggerlo).",
    },
    "pt": {
        "intro": "Conta de correio. A palavra-passe fica neste computador, num ficheiro que só você pode ler.",
        "address": "O seu endereço de correio",
        "bad_address": "Isso não é um endereço de correio (nome@exemplo.com).",
        "name": "O seu nome, como os outros o veem nos seus e-mails",
        "servers": "Servidores: {imap_host}:{imap_port} para ler, {smtp_host}:{smtp_port} para enviar. Palavra-passe: {note}.",
        "change": "Mudar os servidores? ({yn})",
        "imap": "Servidor para ler (IMAP, cifrado)",
        "port": "A sua porta",
        "smtp": "Servidor para enviar (SMTP)",
        "smtp_port": "A sua porta (465 cifrado, 587 com STARTTLS)",
        "bad_port": "Uma porta é um número (993, 465, 587): não foi guardado nada.",
        "security": "Cifrado desde o início (ssl, habitual na 465) ou com STARTTLS (habitual na 587)?",
        "bad_security": "Só ssl ou starttls: não existe forma sem cifragem.",
        "user": "Nome de utilizador nos servidores",
        "password": "Palavra-passe (não aparece enquanto escreve): ",
        "no_password": "Sem palavra-passe: não foi guardado nada.",
        "trying": "A tentar entrar…",
        "refused": "O servidor de correio recusou a palavra-passe. {help}",
        "unsaved": "Não foi guardado nada. Execute osyr mail account outra vez (ou escreva /mail account no chat).",
        "failed": "Não funcionou: {hint}",
        "unsaved_fixed": "Não foi guardado nada. Execute osyr mail account outra vez quando estiver resolvido.",
        "done": "Feito: a conta está guardada ({path}, só você pode lê-la).",
    },
}


def person_lang():
    """The person's language the way the rest of OSYR picks it: LC_ALL, then LC_MESSAGES, then LANG; English if unknown."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        v = (os.environ.get(var) or "").split(".")[0].replace("-", "_").lower()
        if v:
            return v.split("_")[0] if v.split("_")[0] in LANGS else "en"
    return "en"


def ask(prompt, default=None, read=input):
    shown = f"{prompt} [{default}]: " if default not in (None, "") else f"{prompt}: "
    try:
        got = read(shown).strip()
    except EOFError:
        raise SystemExit(1)
    return got or (default if default is not None else "")


def number(text):
    return int(text) if text.isdigit() and 0 < int(text) < 65536 else None


def setup(read=input, secret=getpass.getpass, out=print, test=net.test_login):
    """The questions, the test login and the file. Returns 0 when the account was saved."""
    lang = person_lang()
    m = T[lang]
    out(m["intro"])
    address = ""
    while not net.ADDRESS_OK(address):
        address = ask(m["address"], read=read).lower()
        if not net.ADDRESS_OK(address):
            out(m["bad_address"])
    try:
        imap_host, imap_port, smtp_host, smtp_port, security, note = net.guess_servers(address)
    except net.MailError as e:
        out(e.hint)
        return 1
    name = tx.clean(ask(m["name"], read=read))[:80]
    out(m["servers"].format(imap_host=imap_host, imap_port=imap_port, smtp_host=smtp_host,
                              smtp_port=smtp_port, note=note))
    yn = f"{YES[lang]}/N"
    if ask(m["change"].format(yn=yn), "n", read=read).lower().startswith(("y", "s", YES[lang])):
        imap_host = ask(m["imap"], imap_host, read=read)
        imap_port = number(ask(m["port"], str(imap_port), read=read))
        smtp_host = ask(m["smtp"], smtp_host, read=read)
        smtp_port = number(ask(m["smtp_port"], str(smtp_port), read=read))
        if not imap_port or not smtp_port:
            out(m["bad_port"])
            return 1
        security = ask(m["security"],
                       "ssl" if smtp_port == 465 else "starttls", read=read).lower()
        if security not in ("ssl", "starttls"):
            out(m["bad_security"])
            return 1
    username = ask(m["user"], address, read=read)
    try:
        password = secret(m["password"])
    except (EOFError, KeyboardInterrupt):
        out("")
        return 1
    if not password:
        out(m["no_password"])
        return 1
    password = net.clean_password(imap_host, password)
    acc = {"address": address, "name": name, "username": username, "password": password,
           "imap_host": imap_host, "imap_port": imap_port, "smtp_host": smtp_host, "smtp_port": smtp_port,
           "smtp_security": security}
    out(m["trying"])
    try:
        test(acc)
    except net.MailError as e:
        if e.code == "LOGIN_FAILED":
            out(m["refused"].format(help=net.app_password_help(imap_host)))
            out(m["unsaved"])
        else:
            out(m["failed"].format(hint=e.hint))
            out(m["unsaved_fixed"])
        return 1
    path = net.save_account(acc)
    out(m["done"].format(path=path))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(setup())
    except KeyboardInterrupt:
        print()
        sys.exit(1)
