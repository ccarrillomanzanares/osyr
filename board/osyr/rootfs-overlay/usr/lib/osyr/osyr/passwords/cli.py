"""osyr passwords — the person's password vault (docs/PASSWORDS-PLAN.md).

    osyr passwords unlock [--fill]         the master password, typed in this terminal; the vault stays open
                                           LOCK_MINUTES (10) without use, and locks with the screen
    osyr passwords lock
    osyr passwords status
    osyr passwords list [WORDS]            sites and user names (never a password)
    osyr passwords add SITE [--user U] [--url URL]   the password is typed in this terminal
    osyr passwords generate SITE [--user U] [--url URL] [--length N] [--no-symbols]   straight into the vault
    osyr passwords show WORDS|ID           in this terminal only, after the master password; hidden at Enter
    osyr passwords copy WORDS|ID           to the clipboard for 30 seconds, marked as a password (history skips it)
    osyr passwords delete ID
    osyr passwords fill [--window]         fill the browser's sign-in form, after a key in the vault's window
    osyr passwords import FILE             a browser's CSV, or a KeePass file (.kdbx)
    osyr passwords export FILE [--format kdbx|age|csv] [--plain]   encrypted unless --plain
    osyr passwords change-master
    osyr passwords certificate import FILE  a personal digital certificate (.p12 / .pfx), its password typed here
    osyr passwords certificate list         the certificates in the vault (never their keys)
    osyr passwords certificate remove ID

The assistant may run `list`, `generate`, `fill`, `lock`, `status` and `delete` (asked); `certificate` is the
person's only (osyr-chat answers USER_ONLY for it, as for every other passwords command). Everything that shows or
takes a password needs the terminal the person typed in: the assistant's commands have none (SECURITY.md layer 3),
and osyr-chat refuses them before they start (USER_ONLY).
"""
import errno
import json
import os
import re
import signal
import socket
import stat
import subprocess
import sys
import time

from ..result import Result, fail, why_not
from . import agefile, daemon, importcsv, ossl, secure, vault

COPY_SECONDS = int(os.environ.get("OSYR_TEST_PASSWORDS_COPY_SECONDS") or 30)  # (the variable: tests only)
SHOW_SECONDS = 60
START_WAIT = 10
VAULT_PROGRAM = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                             "osyr-vault")
UNLOCK_HINT = "The vault is locked. The person unlocks it in a terminal: osyr passwords unlock (or Super+P)."
TERMINAL_ONLY = ("Only in a terminal the person types in: osyr passwords {what}. The assistant never shows, reads "
                 "or copies a password.")


# --- The vault's process ------------------------------------------------------------------------------------------

def call(req, timeout=daemon.PROMPT_WAIT + 20):
    """The unlocked vault's answer (a dict), or None when it is locked (no process)."""
    try:
        path = daemon.socket_path()
    except vault.VaultError:
        return None
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(path)
        _, uid = daemon.peer(s)
        if uid != os.getuid():
            return None
        s.sendall(json.dumps(req, ensure_ascii=False).encode("utf-8") + b"\n")
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    except OSError:
        return None
    finally:
        s.close()
    try:
        out = json.loads(buf.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if isinstance(out, dict) and out.get("code") == "LOCKED":
        return None
    return out if isinstance(out, dict) else None


def start_daemon(session):
    """Starts osyr-vault with this session's key on its standard input; True when it said it is ready."""
    try:
        p = subprocess.Popen([sys.executable, "-I", "-B", VAULT_PROGRAM], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
                             close_fds=True)
    except OSError:
        return False
    try:
        msg = bytearray(len(session.header).to_bytes(4, "big")) + session.header + session.file_key
        p.stdin.write(msg)
        p.stdin.close()
        ossl.zero(msg)
    except OSError:
        return False
    deadline = time.monotonic() + START_WAIT
    os.set_blocking(p.stdout.fileno(), False)
    got = b""
    while time.monotonic() < deadline and b"\n" not in got:
        try:
            chunk = p.stdout.read()
        except OSError:
            chunk = None
        if chunk:
            got += chunk
        elif p.poll() is not None:
            break
        else:
            time.sleep(0.02)
    p.stdout.close()
    return got.startswith(b"ready")


# --- The person's terminal --------------------------------------------------------------------------------------

def need_terminal(what):
    if not secure.on_terminal():
        return fail("USER_ONLY", TERMINAL_ONLY.format(what=what))
    return None


def master_session(create=False):
    """A Session from the master password typed in the terminal (a new vault when there is none and create);
    (session, None) or (None, Result)."""
    if not vault.exists():
        if not create:
            return None, fail("NO_VAULT", "There is no vault yet: osyr passwords add or import makes one.")
        tty = secure.terminal()
        try:
            secure.say(tty, "There is no password vault yet. Choose its master password: it is never stored, and "
                            "nobody can open the vault without it.\n")
            for _ in range(3):
                pw = secure.read_secret("New master password: ", tty)
                why = vault.check_master(pw)
                if why:
                    secure.say(tty, why + "\n")
                    ossl.zero(pw)
                    continue
                again = secure.read_secret("The same again: ", tty)
                same = again == pw
                ossl.zero(again)
                if not same:
                    secure.say(tty, "They are not the same.\n")
                    ossl.zero(pw)
                    continue
                try:
                    made = vault.create(pw)
                finally:
                    ossl.zero(pw)
                firefox_reminder()
                return made, None
            return None, fail("CANCELLED", "No vault was made.")
        finally:
            os.close(tty)
    for attempt in range(3):
        pw = secure.read_secret("Master password: ")
        if pw is None:
            return None, fail("USER_ONLY", TERMINAL_ONLY.format(what="unlock"))
        if not pw:
            return None, fail("CANCELLED", "Nothing done.")
        try:
            return vault.open_with(pw), None
        except vault.VaultError as e:
            if e.code != "WRONG_PASSWORD" or attempt == 2:
                return None, fail(e.code, e.hint)
            tty = secure.terminal()
            secure.say(tty, "That is not the master password.\n")
            os.close(tty)
        finally:
            ossl.zero(pw)
    return None, fail("WRONG_PASSWORD", "That is not the vault's master password.")


def firefox_reminder():
    """A vault was made or imported: the once-only reminder that it fills Firefox only with the assistant's use of
    Firefox on (other_browser.vault_made). Never fails."""
    try:
        from .. import other_browser
        other_browser.vault_made()
    except Exception:  # noqa: BLE001 (a reminder is a help)
        pass


def firefox_line():
    """The reminder's line for status while the switch is off and the other browser is installed, or None."""
    try:
        from .. import other_browser
        return other_browser.vault_reminder_line()
    except Exception:  # noqa: BLE001
        return None


def with_vault(req, create=False):
    """The unlocked vault's answer to req; when it is locked, the same request done here after the master password
    (only in a terminal). A Result."""
    out = call(req)
    if out is None:
        if not secure.on_terminal():
            return fail("LOCKED", UNLOCK_HINT)
        session, err = master_session(create)
        if err:
            return err
        try:
            out = daemon.Vault(session).answer(req)
        finally:
            session.close()
    return out


def as_result(out, text=None):
    if isinstance(out, Result):
        return out
    if not out.get("ok"):
        return fail(out.get("code") or "ERROR", out.get("hint"), out.get("data"))
    data = {k: v for k, v in out.items() if k not in ("ok",)}
    return Result(data=data, text=text(out) if text else None)


# --- Commands ------------------------------------------------------------------------------------------------------

def status(args):
    out = call({"op": "status"})
    line = firefox_line() if vault.exists() else None
    more = f"\n{line}" if line else ""
    if out is None:
        return Result(data={"unlocked": False, "vault": vault.exists(), "firefox_switch_off": line is not None},
                      text=("The vault is locked." if vault.exists() else "There is no vault yet.") + more)
    r = as_result(out, lambda o: f"The vault is open ({o['entries']} entries); it locks in "
                                 f"{max(1, o['locks_in'] // 60)} minutes without use." + more)
    if r.ok and isinstance(r.data, dict):
        r.data["firefox_switch_off"] = line is not None
    return r


def unlock(args):
    if call({"op": "status"}) is not None:
        r = Result(data={"unlocked": True}, text="The vault is already open.")
    else:
        err = need_terminal("unlock")
        if err:
            return err
        if getattr(args, "for_certificate", False):
            tty = secure.terminal()
            secure.say(tty, "A website asks for your digital certificate. Type the vault's master password to choose "
                            "whether to send it (Enter alone: not now).\n")
            os.close(tty)
        session, err = master_session(create=not getattr(args, "for_certificate", False))
        if err:
            return err
        try:
            if not start_daemon(session):
                return fail("NOT_STARTED", "The vault's process did not start. " + "To report it, the user runs "
                                           "osyr-diag in a terminal.")
        finally:
            session.close()
        r = Result(data={"unlocked": True, "minutes": daemon.lock_minutes()},
                   text=f"The vault is open. It locks after {daemon.lock_minutes()} minutes without use, and when "
                        "the screen locks.")
    if getattr(args, "fill", False):
        return fill(args)
    return r


def lock(args):
    out = call({"op": "lock"}, timeout=5)
    return Result(data={"locked": True}, text="The vault is locked." if out else "The vault was already locked.")


def forget_fills(args):
    """The person's own (in a terminal): forgets the fills of this session, so that the browser's results are no
    longer marked for the assistant and the screen of a filled site is looked at again (docs/PASSWORDS-PLAN.md)."""
    err = need_terminal("forget-fills")
    if err:
        return err
    from . import onscreen
    d = onscreen.folder()
    path = os.path.join(d, "filled") if d else None
    if not path or not os.path.exists(path):
        return Result(data={"forgotten": False}, text="No fill to forget in this session.")
    if not args.yes and not secure.confirm("Forget the fills of this session? The assistant will read and look at "
                                           "the browser as before, also a page that may show a password"):
        return fail("CANCELLED", "Nothing was forgotten.")
    os.unlink(path)
    try:
        os.unlink(os.path.join(d, "filled-fx"))   # (the other browser's: daemon.FX_FILLED)
    except OSError:
        pass
    try:
        from .daemon import Browser
        Browser().request({"op": "forget"}, timeout=5)
    except Exception:  # noqa: BLE001  (no browser open: nothing to tell)
        pass
    return Result(data={"forgotten": True}, text="The fills of this session are forgotten.")


def list_(args):
    out = with_vault({"op": "list", "words": " ".join(args.words or [])})
    if isinstance(out, Result):
        return out
    entries = out.get("entries") or []
    lines = [f"{e['site']:<32} {e['user'] or '-':<32} {e['id']}" for e in entries]
    return as_result(out, lambda o: "\n".join(lines) if lines else "No entries.")


def add(args):
    err = need_terminal("add")
    if err:
        return err
    tty = secure.terminal()
    try:
        pw = secure.read_secret(f"Password for {vault.site_name(args.site)}: ", tty)
        if not pw:
            return fail("CANCELLED", "Nothing added.")
        again = secure.read_secret("The same again: ", tty)
        same = again == pw
        ossl.zero(again)
        if not same:
            ossl.zero(pw)
            return fail("CANCELLED", "They are not the same: nothing added.")
    finally:
        os.close(tty)
    try:
        text = bytes(pw).decode("utf-8")
    except UnicodeDecodeError:
        return fail("BAD_ENTRY", "The password is not text.")
    finally:
        ossl.zero(pw)
    out = with_vault({"op": "add", "site": args.site, "user": args.user or "", "url": args.url,
                      "password": text}, create=True)
    del text
    return as_result(out, lambda o: f"Added: {o['entry']['site']} ({o['entry']['user'] or 'no user name'})." + (
        "" if o["entry"]["origin"] else " It is not filled in the browser: no address of it is certain. Add it "
                                        "again with --url and the address as the browser shows it."))


def generate(args):
    out = with_vault({"op": "generate", "site": args.site, "user": args.user or "", "url": args.url,
                      "length": args.length, "symbols": not args.no_symbols}, create=True)
    return as_result(out, lambda o: f"A new {o['length']}-character password for {o['entry']['site']} is in the "
                                    "vault. osyr passwords copy or fill puts it where it goes.")


def delete(args):
    if secure.on_terminal() and not args.yes and not secure.confirm(f"Delete the entry {args.id}?"):
        return fail("CANCELLED", "Nothing deleted.")
    out = with_vault({"op": "delete", "id": args.id})
    return as_result(out, lambda o: f"Deleted: {o['entry']['site']} ({o['entry']['user'] or 'no user name'}).")


def one_entry(session, words):
    content = session.load()
    found = vault.find(content, words)
    if not found:
        return None, fail("NOT_FOUND", "No entry matches: osyr passwords list.")
    if len(found) > 1:
        return None, fail("AMBIGUOUS", "More than one entry matches: give its id (osyr passwords list).",
                          {"entries": [vault.public(e) for e in found[:20]]})
    return found[0], None


SHOW_SIGNALS = (signal.SIGINT, signal.SIGQUIT, signal.SIGTSTP, signal.SIGTERM, signal.SIGHUP)
WIPE = "\r\x1b[2K\x1b[1A\x1b[2K\x1b[1A\x1b[2K\x1b[1A\x1b[2K\r"


class Interrupted(Exception):
    pass


def show(args):
    """The password, in this terminal only, after the master password (even when the vault is open); hidden again
    when the person presses Enter, or after a minute."""
    err = need_terminal("show")
    if err:
        return err
    if args.json:
        return fail("USER_ONLY", "show writes only to the terminal, never as output.")
    session, err = master_session()
    if err:
        return err
    try:
        entry, err = one_entry(session, " ".join(args.words))
        if err:
            return err
        tty = secure.terminal()
        # While it is shown, nothing takes a picture of the screen for the assistant (onscreen.py)
        from .daemon import runtime
        marker = os.path.join(runtime(), f"shown.{os.getpid()}")
        os.close(os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600))
        stopped = []

        def stop(signum, frame):
            stopped.append(signum)
            raise Interrupted()
        # Ctrl+C, Ctrl+\ and Ctrl+Z do nothing while it is shown (Enter hides it); SIGTERM and SIGHUP end the
        # command, after the password is wiped from the screen
        before = {sig: signal.getsignal(sig) for sig in SHOW_SIGNALS}
        for sig in (signal.SIGINT, signal.SIGQUIT, signal.SIGTSTP):
            signal.signal(sig, signal.SIG_IGN)
        for sig in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, stop)
        try:
            secure.say(tty, f"{entry['site']}  {entry.get('user') or ''}\n")
            secure.say(tty, f"  {entry['password']}\n")
            secure.say(tty, "(Enter hides it)")
            import select
            r, _, _ = select.select([tty], [], [], SHOW_SECONDS)
            if r:
                os.read(tty, 4096)
        except Interrupted:
            pass
        finally:
            # Wiped first, the marker last: up to the line of the site, written over, so it is not left on the screen
            for sig in (signal.SIGTERM, signal.SIGHUP):
                signal.signal(sig, signal.SIG_IGN)   # (a second signal does not cut the wipe)
            try:
                secure.say(tty, WIPE)
            except OSError:
                pass   # (the terminal is gone: nothing is on a screen)
            os.close(tty)
            try:
                os.unlink(marker)
            except OSError:
                pass
            for sig, handler in before.items():
                signal.signal(sig, handler)
        if stopped:
            entry = None
            raise SystemExit(128 + stopped[0])   # (the session is closed on the way out)
        entry = None
        return Result(data={"shown": True}, text="Hidden again.")
    finally:
        session.close()


def wl_copy():
    custom = os.environ.get("OSYR_TEST_WL_COPY")
    return json.loads(custom) if custom else ["wl-copy", "--foreground", "--sensitive", "--type", "text/plain"]


def to_clipboard(secret):
    """Puts secret (a bytearray) on the clipboard through wl-copy, marked as a password (--sensitive: the
    x-kde-passwordManagerHint type, which a clipboard history skips), and clears it after COPY_SECONDS: wl-copy
    serves it while it runs, and a small watcher ends it then (the clipboard empties when its owner ends)."""
    try:
        p = subprocess.Popen(wl_copy(), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    except OSError:
        return False
    try:
        p.stdin.write(secret)
        p.stdin.close()
    except OSError:
        return False
    started = daemon.start_time(p.pid)
    pid = os.fork()
    if pid == 0:
        try:
            os.setsid()
            if os.fork() == 0:
                for fd in range(3, 256):
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                time.sleep(COPY_SECONDS)
                # (the same process, not another that took its number since)
                if started is not None and daemon.start_time(p.pid) == started:
                    try:
                        os.kill(p.pid, signal.SIGTERM)
                    except OSError:
                        pass
        finally:
            os._exit(0)
    os.waitpid(pid, 0)
    return True


def copy(args):
    err = need_terminal("copy")
    if err:
        return err
    session, err = master_session()
    if err:
        return err
    try:
        entry, err = one_entry(session, " ".join(args.words))
        if err:
            return err
        secret = bytearray(entry["password"].encode("utf-8"))
        entry = None
        try:
            if not to_clipboard(secret):
                return fail("NO_CLIPBOARD", "The clipboard is not there (wl-copy, in the graphical session).")
        finally:
            ossl.zero(secret)
        return Result(data={"copied": True, "seconds": COPY_SECONDS},
                      text=f"Copied. The clipboard is cleared in {COPY_SECONDS} seconds.")
    finally:
        session.close()


# What the person sees when a fill they asked for with the key (Super+P) does not happen: every refusal, in plain
# words (the owner's laptop, 21 Dec 2026: refusals with nothing on screen). Their own no (Esc) shows nothing.
FILL_NOTICES = {
    "OTHER_BROWSER": daemon.OTHER_BROWSER_UNSURE,   # (or the vault's own words for the case: OTHER_BROWSER_NOTICES)
    "NO_BROWSER": "Nothing was filled: no browser page the vault can fill was found. Click in the browser's sign-in "
                  "page and press the key again.",
    "PAGE_NOT_READY": "Nothing was filled: the page is not ready yet. Wait until it has loaded and press the key again.",
    "PAGE_NOT_ANSWERING": "Nothing was filled: the page does not answer. It may still be loading: try again in a moment.",
    "PAGE_GONE": "Nothing was filled: the page was closed or changed.",
    "NO_LOGIN_FORM": "Nothing was filled: this page has no sign-in form the vault can fill.",
    "NO_ENTRY_FOR_SITE": "Nothing was filled: the vault has no password for {site}. To add one: osyr passwords add "
                         "in a terminal.",
    "BUSY": "Nothing was filled: the vault is already asking you something. Answer its window first.",
    "NOT_FILLED": "Nothing was filled: the page changed before the fill.",
    "MAYBE_FILLED": daemon.MAYBE_FILLED,
    "NOT_KEPT": daemon.NOT_KEPT,
    "NOT_FOUND": "Nothing was filled: that entry was deleted meanwhile.",
    "LOCKED": "Nothing was filled: the vault is locked. To open it: osyr passwords unlock in a terminal.",
    # (a security refusal: never an invitation to press the key again)
    "LINK_NOT_OURS": "Nothing was filled and no password was sent: the program the browser talks to the vault "
                     "through is not OSYR's own. Restart the computer; if this comes back, report it (/report in the "
                     "chat).",
}
FILL_NOTICE_QUIET = {"CANCELLED", "DECLINED", "UNANSWERED"}   # (the person's own no, or the vault locked meanwhile)
FILL_NOTICE_GAP = 3.0   # seconds: the same notice again within it (a held key) is not shown again


def near_words(near, count, names=True, site=""):
    """What to add to NO_ENTRY_FOR_SITE: entries saved for another ADDRESS (the same host with or without www., another
    scheme or port; or another host of the same registered domain, only counted). names=True: the person's notice or
    own terminal: the address(es) and the caution that this page's address is another one; else only how many (the
    assistant sees site names only when it lists them, and that asks first after outside content). Never advice to add the
    password for the page in front: a look-alike address is what phishing is."""
    near = [vault.clean_site(n) for n in (near or []) if isinstance(n, str)][:5]
    count = count if isinstance(count, int) and count > 0 else len(near)
    if not count:
        return ""
    if not names or not near:
        return (f" {count} {'entry is' if count == 1 else 'entries are'} saved for other addresses: see osyr passwords "
                "list in a terminal.")
    here = vault.clean_site(site)
    more = f" ({count - len(near)} more under the same domain.)" if count > len(near) else ""
    return (" Saved for another address: " + ", ".join(near) + "." + more
            + (f" This page is {here}: a different address." if here else " This page has a different address.")
            + " Only if you are sure it is the same service, add it with osyr passwords add; if the address looks odd, "
              "do not type your password.")


def fill_notice(out):
    """Shows the notice for a refused fill; one at a time (it takes the place of the one before), and the same one
    not again within FILL_NOTICE_GAP seconds. True if shown."""
    code = str(out.get("code") or "ERROR")
    if code in FILL_NOTICE_QUIET:
        return False
    site = str((out.get("data") or {}).get("site") or "this site")[:200]
    text = FILL_NOTICES.get(code, "Nothing was filled" + (f": {out['hint']}" if out.get("hint") else f" ({code}).")
                            ).replace("{site}", site)
    if code == "NO_ENTRY_FOR_SITE":
        text += near_words((out.get("data") or {}).get("near"), (out.get("data") or {}).get("near_count"), True, site)
    if code == "OTHER_BROWSER" and out.get("hint") in daemon.OTHER_BROWSER_NOTICES:
        text = out["hint"]   # (the other browser's case, in the vault's own words: docs/OTHER-BROWSER-PHASE-B.md 11.7)
    stamp = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", f"osyr-passwords-notice-{os.getuid()}")
    try:
        with open(stamp, encoding="utf-8") as fh:
            last_text, last_t = fh.read().rsplit("\n", 1)
        if last_text == text and 0 <= time.time() - float(last_t) < FILL_NOTICE_GAP:
            return False
    except (OSError, ValueError):
        pass
    try:
        fd = os.open(stamp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"{text}\n{time.time()}")
    except OSError:
        pass
    try:
        from .. import notify
        return bool(notify.send("OSYR passwords", text, "normal", replace="passwords-fill", app="OSYR passwords"))
    except Exception:  # noqa: BLE001 (a notice is a help: the answer says it too)
        return False


def fill(args):
    # The vault names near sites only to the person: their key (Super+P: the notice OSYR shows) or a terminal of their
    # own. Never when the chat runs it (OSYR_CHAT_SESSION is set, and its commands have no terminal anyway).
    mine = not os.environ.get("OSYR_CHAT_SESSION")
    names = mine and (bool(getattr(args, "window", False) or getattr(args, "fill", False)) or secure.on_terminal())
    out = call({"op": "fill", "tab": getattr(args, "tab", None), "names": names})
    if out is None:
        if secure.on_terminal():
            session, err = master_session(create=False)
            if err:
                return err
            try:
                if not start_daemon(session):
                    return fail("NOT_STARTED", "The vault's process did not start.")
            finally:
                session.close()
            out = call({"op": "fill", "tab": getattr(args, "tab", None), "names": names})
        elif getattr(args, "window", False) and os.environ.get("WAYLAND_DISPLAY"):
            # (Super+P with the vault locked: the master password is typed in a window of the vault's own)
            try:
                from .. import a11y   # (the person's look and accessibility options, as every terminal)
                subprocess.Popen(a11y.terminal("--log-level=error", "--app-id=falken-passwords", "--title",
                                               "OSYR passwords", "--window-size-chars=72x10", "osyr", "passwords",
                                               "unlock", "--fill"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
            except OSError:
                fill_notice({"code": "LOCKED"})
                return fail("LOCKED", UNLOCK_HINT)
            return Result(data={"unlock_window": True}, text="Type the master password in the vault's window.")
        if out is None:
            return fail("LOCKED", UNLOCK_HINT)
    if isinstance(out, dict) and not out.get("ok") and (getattr(args, "window", False) or getattr(args, "fill", False)):
        # (the person's key, Super+P, or the vault's own window after it: nothing shows the answer but a notice)
        fill_notice(out)
    if isinstance(out, dict) and out.get("code") == "NO_ENTRY_FOR_SITE":
        data = out.get("data") or {}
        near, count = data.pop("near", None), data.pop("near_count", None)
        out = dict(out, data=data, hint=(out.get("hint") or "") + near_words(near, count, names and secure.on_terminal(), data.get("site") or ""))
    return as_result(out, lambda o: f"Filled the sign-in for {o['site']} ({o['user']}). Nothing was sent: the "
                                    "page's button signs in.")


def read_input_file(path_):
    try:
        fd = os.open(path_, os.O_RDONLY | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as fh:
            data = fh.read(64 << 20)
    except OSError as e:
        return None, fail("NOT_FOUND", f"{path_}: {e.strerror}")
    return data, None


def import_text(o, kind):
    """What an import did, in plain words and in numbers only (nothing of any entry)."""
    t = (f"{o['added']} passwords imported from the {kind} file. {o['skipped']} were already there. "
         f"{o.get('named', 0)} had no title or address and were named \"no name 1\", \"no name 2\" and so on. "
         f"{o.get('unread', 0)} could not be read and were left out.")
    if o.get("nopassword"):
        t += f" {o['nopassword']} had no password and were left out."
    return t


def import_(args):
    err = need_terminal("import")
    if err:
        return err
    data, err = read_input_file(args.file)
    if err:
        return err
    if data.startswith(b"\x03\xd9\xa2\x9a"):
        from . import kdbx
        pw = secure.read_secret("The KeePass file's password: ")
        try:
            items = kdbx.read(data, pw)
        except kdbx.KdbxError as e:
            return fail(e.code, {"WRONG_PASSWORD": "That is not the file's password.",
                                 "UNSUPPORTED": "This KeePass file is of a kind OSYR does not read: save it as "
                                                "KDBX 4 in KeePassXC, or export it as CSV."}.get(e.code,
                                                                                                "The file is damaged."))
        finally:
            ossl.zero(pw)
        items = [{"site": i.get("title") or i.get("url"), "url": i.get("url"), "user": i.get("username"),
                  "password": i.get("password"), "notes": i.get("notes"), "otp": i.get("otp"),
                  "group": i.get("group")} for i in items]
        kind = "KeePass"
    elif data.startswith(agefile.INTRO):
        pw = secure.read_secret("The vault file's password: ")
        try:
            items = vault.parse(agefile.decrypt(pw, data))["entries"]
        except (agefile.AgeError, vault.VaultError):
            return fail("WRONG_PASSWORD", "That file does not open with that password.")
        finally:
            ossl.zero(pw)
        kind = "OSYR vault"
    else:
        try:
            items = importcsv.read(data)
        except importcsv.CsvError as e:
            return fail("NOT_A_PASSWORD_FILE", str(e) + " OSYR reads a browser's CSV and KeePass (.kdbx) files.")
        kind = "CSV"
    out = with_vault({"op": "import", "entries": items}, create=True)
    items = data = None
    r = as_result(out, lambda o: import_text(o, kind))
    if r.ok:
        firefox_reminder()
    if r.ok and kind == "CSV":
        r.hint = (f"{args.file} holds your passwords in plain text: delete it now that they are in the vault "
                  f"(rm {args.file}), and empty the Trash if it went there.")
    return r


def writable_place(path):
    """None when a new file can be made at `path`; else the reason, in words. Looked at before any password is asked:
    the folder must exist, be one the person can write in, and not be on a read-only disk."""
    folder = os.path.dirname(os.path.abspath(path))
    if os.path.isdir(path):
        return why_not(OSError(errno.EISDIR, ""))
    if not os.path.isdir(folder):
        return why_not(OSError(errno.ENOENT, ""))
    try:
        if os.statvfs(folder).f_flag & os.ST_RDONLY:
            return why_not(OSError(errno.EROFS, ""))
    except OSError:
        pass
    if not os.access(folder, os.W_OK | os.X_OK):
        return why_not(OSError(errno.EACCES, ""))
    return None


def cannot_write(path, reason, partial=False):
    more = (" A hidden file named ." + os.path.basename(path)[:60] + "...tmp, with part of it, may be left in that "
            "folder: the next export there removes it, or delete it." if partial else "")
    return fail("CANNOT_WRITE", f"{path} cannot be written: {reason}. Choose another place, for example your "
                                f"Documents folder.{more}", {"file": path, "reason": reason})


TEMP_NAME = re.compile(r"\..{1,60}\.([1-9][0-9]{0,9})\.[0-9a-f]{8}\.tmp\Z", re.S)   # write_new_file's temporary files


def clear_stale_temps(folder):
    """Removes what an export killed partway left in `folder`: its own temporary files (TEMP_NAME) that are regular
    files of this person's and whose process is gone. They may hold every password in plain text. Never follows a
    link, never touches anything else. Never fails."""
    try:
        dfd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        return
    try:
        for name in os.listdir(dfd):
            m = TEMP_NAME.fullmatch(name)
            if not m or int(m.group(1)) == os.getpid() or os.path.exists(f"/proc/{m.group(1)}"):
                continue
            try:
                st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
                if stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid():
                    os.unlink(name, dir_fd=dfd)
            except OSError:
                pass
    except OSError:
        pass
    finally:
        os.close(dfd)


RENAME_NOREPLACE = 1


def rename_noreplace(src, dst):
    """renameat2(RENAME_NOREPLACE): src becomes dst only if dst does not exist (FileExistsError otherwise). OSError
    ENOSYS/EINVAL/ENOTSUP when the system or the file system does not do it."""
    import ctypes
    import ctypes.util
    try:
        libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
        fn = libc.renameat2
    except (OSError, AttributeError):
        raise OSError(errno.ENOSYS, "no renameat2")
    AT_FDCWD = -100
    if fn(AT_FDCWD, os.fsencode(src), AT_FDCWD, os.fsencode(dst), RENAME_NOREPLACE) != 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e), dst)


def copy_exclusive(data, path):
    """The last way, where neither a hard link nor renameat2 works: the file made only if it does not exist
    (O_CREAT|O_EXCL|O_NOFOLLOW) and written; removed again if the writing fails."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise


NO_LINKS = (errno.EPERM, errno.ENOTSUP, errno.EMLINK, errno.ENOSYS, errno.EXDEV)


def write_new_file(path, data):
    """Writes `data` to a new file at `path` (mode 0600), never over one that exists and never leaving half a file:
    it goes to a temporary name in the same folder and is put in place whole (a hard link; on FAT and exFAT, which
    have none, renameat2 RENAME_NOREPLACE, or else an exclusive create of the file). Raises FileExistsError if it
    exists; other OSErrors are the caller's to report. The temporary file is removed on any failure, and what an
    export killed partway left in that folder is removed first (clear_stale_temps)."""
    folder, base = os.path.split(os.path.abspath(path))
    clear_stale_temps(folder)
    tmp = os.path.join(folder, f".{base[:60]}.{os.getpid()}.{os.urandom(4).hex()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.link(tmp, path)       # fails if the name appeared meanwhile: nothing is overwritten
        except FileExistsError:
            raise
        except OSError as e:
            if e.errno not in NO_LINKS:
                raise
            try:
                rename_noreplace(tmp, path)   # (FileExistsError if the name appeared meanwhile)
                return
            except FileExistsError:
                raise
            except OSError as e2:
                if e2.errno not in (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP, errno.EPERM):
                    raise
            copy_exclusive(data, path)
    except BaseException as e:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        except OSError:
            if isinstance(e, OSError):
                e.osyr_left = tmp   # (the caller says a hidden file may be left: cannot_write's partial)
        raise
    try:
        os.unlink(tmp)   # (the file is in place: a temporary name that cannot be removed does not undo that)
    except OSError:
        pass


def export(args):
    err = need_terminal("export")
    if err:
        return err
    fmt = args.format or ("csv" if args.file.lower().endswith(".csv") else
                          "age" if args.file.lower().endswith(".age") else "kdbx")
    if fmt == "csv" and not args.plain:
        return fail("PLAIN_NOT_ASKED", "A CSV file holds every password in plain text. Run it again with --plain "
                                       "if that is what you want; without it, export as kdbx (KeePass) or age.")
    if os.path.lexists(args.file):
        return fail("EXISTS", f"{args.file} exists: choose another name.")
    why = writable_place(args.file)
    if why:
        return cannot_write(args.file, why)
    session, err = master_session()
    if err:
        return err
    try:
        if fmt == "age":
            with vault.locked():
                data = vault.read_file()
        else:
            content = session.load()
            if fmt == "csv":
                if not secure.confirm(f"Write all {len(content['entries'])} passwords in plain text to "
                                      f"{args.file}?"):
                    return fail("CANCELLED", "Nothing written.")
                data = importcsv.write(content["entries"])
            elif fmt == "kdbx":
                from . import kdbx
                tty = secure.terminal()
                try:
                    pw = secure.read_secret("A password for the KeePass file: ", tty)
                    again = secure.read_secret("The same again: ", tty)
                finally:
                    os.close(tty)
                same = pw == again
                ossl.zero(again)
                if not pw or not same:
                    ossl.zero(pw)
                    return fail("CANCELLED", "They are not the same: nothing written.")
                try:
                    data = kdbx.write([{"title": e.get("site", ""), "url": e.get("origin", ""),
                                        "username": e.get("user", ""), "password": e.get("password", ""),
                                        "notes": e.get("notes", ""), "otp": e.get("otp", ""),
                                        "group": e.get("group", "")} for e in content["entries"]], pw)
                finally:
                    ossl.zero(pw)
            else:
                return fail("USAGE", "The formats are kdbx, age and csv.")
            certs = len(vault.certificates(content))
            content = None
        try:
            write_new_file(args.file, data)
        except FileExistsError:
            return fail("EXISTS", f"{args.file} exists: choose another name.")
        except OSError as e:
            return cannot_write(args.file, why_not(e), partial=bool(getattr(e, "osyr_left", None)))
        finally:
            if isinstance(data, bytearray):
                ossl.zero(data)
        left_out = "" if fmt == "age" or not certs else (
            f" Your {certs} digital certificate{'s are' if certs > 1 else ' is'} not in it: only an age export (a copy "
            "of the vault) keeps them.")
        return Result(data={"file": args.file, "format": fmt},
                      text={"age": f"Written {args.file}: a copy of the vault (age; it opens with the master "
                                   "password).",
                            "kdbx": f"Written {args.file} (KeePass KDBX 4, with the password you chose).",
                            "csv": f"Written {args.file} in plain text. Delete it as soon as it is used."}[fmt]
                      + left_out)
    finally:
        session.close()


def change_master(args):
    err = need_terminal("change-master")
    if err:
        return err
    session, err = master_session()
    if err:
        return err
    tty = secure.terminal()
    try:
        pw = secure.read_secret("New master password: ", tty)
        why = vault.check_master(pw)
        if why:
            ossl.zero(pw)
            return fail("WEAK_PASSWORD", why)
        again = secure.read_secret("The same again: ", tty)
        same = pw == again
        ossl.zero(again)
        if not same:
            ossl.zero(pw)
            return fail("CANCELLED", "They are not the same: nothing changed.")
        call({"op": "lock"}, timeout=5)
        new = vault.rekey(session, pw)
        new.close()
        ossl.zero(pw)
    finally:
        os.close(tty)
        session.close()
    return Result(data={"changed": True}, text="The master password is changed; the vault is locked.")


# --- Personal certificates (docs/PASSWORDS-PLAN.md, section 6) ----------------------------------------------------

EXPIRES_SOON_DAYS = 30


def day(iso):
    return str(iso or "")[:10] or "?"


def cert_import(args):
    """A .p12 / .pfx file into the vault: its password is typed here, once, and never kept; the certificate and its
    key are kept in the vault (encrypted with the master password), as PEM."""
    err = need_terminal("certificate import")
    if err:
        return err
    data, err = read_input_file(args.file)
    if err:
        return err
    from . import pkcs12
    pw = secure.read_secret("The certificate file's password: ")
    if pw is None:
        return fail("USER_ONLY", TERMINAL_ONLY.format(what="certificate import"))
    try:
        cert = pkcs12.read(data, pw)
    except pkcs12.Pkcs12Error as e:
        return fail(e.code, e.hint)
    except ossl.Unavailable:
        return fail("NO_CRYPTO", "This system has no OpenSSL library to read the file.")
    finally:
        ossl.zero(pw)
        data = None
    try:
        f = cert.facts
        state = pkcs12.state(f)
        if state == "expired":
            return fail("CERTIFICATE_EXPIRED", f"This certificate expired on {day(f['not_after'])}: no site accepts it "
                                               f"any more. Ask {f['issuer']} for a new one, and import that.",
                        {"name": f["name"], "not_after": f["not_after"]})
        if state == "not_yet":
            return fail("CERTIFICATE_NOT_YET_VALID", f"This certificate is valid only from {day(f['not_before'])}: "
                                                     "import it from that day.", {"not_before": f["not_before"]})
        key = bytes(cert.key_pem).decode("ascii")
        out = with_vault({"op": "certificate-add", "certificate": cert.cert_pem, "chain": cert.chain_pem,
                          "key": key}, create=True)
        key = None
    finally:
        cert.close()
    if isinstance(out, Result):
        return out
    if not out.get("ok"):
        return as_result(out)
    c = out["certificate"]
    notes = []
    left = (time.mktime(time.strptime(day(c["not_after"]), "%Y-%m-%d")) - time.time()) / 86400 \
        if c.get("not_after") else 999
    if left < EXPIRES_SOON_DAYS:
        notes.append(f"It expires in {max(0, int(left))} days: renew it soon.")
    if not c.get("client_auth"):
        notes.append("It does not say it is meant for identifying you to websites: some sites may refuse it.")
    r = Result(data={"certificate": c},
               text=f"Imported: {c['name']} (issued by {c['issuer']}), valid until {day(c['not_after'])}. When a "
                    "site asks for it, OSYR asks you first, in a window of the vault: once for each site in each "
                    "tab. " + " ".join(notes))
    r.hint = f"{args.file} is still where it was (its password protects it). Keep it as your copy, or delete it."
    return r


def cert_list(args):
    err = need_terminal("certificate list")
    if err:
        return err
    out = with_vault({"op": "certificates"})
    if isinstance(out, Result):
        return out
    certs = out.get("certificates") or []
    lines = [f"{c['id']}  {c['name']}  (issued by {c['issuer']}; valid until {day(c['not_after'])}"
             + (", EXPIRED" if c["state"] == "expired" else ", not valid yet" if c["state"] == "not_yet" else "")
             + ")" for c in certs]
    return as_result(out, lambda o: "\n".join(lines) if lines else "No certificates in the vault.")


def cert_remove(args):
    err = need_terminal("certificate remove")
    if err:
        return err
    if not args.yes and not secure.confirm(f"Remove the certificate {args.id} from the vault?"):
        return fail("CANCELLED", "Nothing removed.")
    out = with_vault({"op": "certificate-remove", "id": args.id})
    return as_result(out, lambda o: f"Removed: {o['certificate']['name']}. Tabs that already sent it keep it until "
                                    "they close.")


def hardened(fn):
    """Every passwords command runs with its memory not dumpable and not readable by the user's other programs:
    it may hold the master password, the file key or a password (secure.harden; no mlockall here)."""
    def run(args):
        secure.harden(lock_memory=False)
        return fn(args)
    run.__name__ = fn.__name__
    return run


def register(sub):
    p = sub.add_parser("passwords", help="your password vault (shown and copied only in your own terminal)")
    s = p.add_subparsers(dest="action", required=True)
    u = s.add_parser("unlock", help="open the vault with its master password, typed here")
    u.add_argument("--fill", action="store_true", help="then fill the browser's sign-in form")
    u.add_argument("--for-certificate", action="store_true", help=argparse_suppress())
    u.set_defaults(func=hardened(unlock))
    s.add_parser("lock", help="lock the vault now").set_defaults(func=hardened(lock))
    ff = s.add_parser("forget-fills", help="forget this session's fills (the browser is no longer marked)")
    ff.add_argument("--yes", action="store_true", help="do not ask")
    ff.set_defaults(func=hardened(forget_fills))
    s.add_parser("status", help="locked or open").set_defaults(func=hardened(status))
    ls = s.add_parser("list", help="the sites and user names in the vault (never a password)")
    ls.add_argument("words", nargs="*")
    ls.set_defaults(func=hardened(list_))
    a = s.add_parser("add", help="add a password, typed here")
    a.add_argument("site")
    a.add_argument("--user")
    a.add_argument("--url")
    a.set_defaults(func=hardened(add))
    g = s.add_parser("generate", help="make a new strong password, straight into the vault")
    g.add_argument("site")
    g.add_argument("--user")
    g.add_argument("--url")
    g.add_argument("--length", type=int, default=vault.GEN_LENGTH)
    g.add_argument("--no-symbols", action="store_true")
    g.set_defaults(func=hardened(generate))
    sh = s.add_parser("show", help="show a password in this terminal (after the master password)")
    sh.add_argument("words", nargs="+")
    sh.set_defaults(func=hardened(show))
    c = s.add_parser("copy", help=f"copy a password for {COPY_SECONDS} seconds (after the master password)")
    c.add_argument("words", nargs="+")
    c.set_defaults(func=hardened(copy))
    d = s.add_parser("delete", help="delete an entry by its id (see list)")
    d.add_argument("id")
    d.add_argument("--yes", action="store_true", help=argparse_suppress())
    d.set_defaults(func=hardened(delete))
    f = s.add_parser("fill", help="fill the browser's sign-in form (you confirm with a key)")
    f.add_argument("--tab", help=argparse_suppress())
    f.add_argument("--window", action="store_true", help=argparse_suppress())
    f.set_defaults(func=hardened(fill))
    i = s.add_parser("import", help="import a browser's CSV or a KeePass (.kdbx) file")
    i.add_argument("file")
    i.set_defaults(func=hardened(import_))
    e = s.add_parser("export", help="export the vault (KeePass or age, encrypted; CSV only with --plain)")
    e.add_argument("file")
    e.add_argument("--format", choices=("kdbx", "age", "csv"))
    e.add_argument("--plain", action="store_true", help="write the passwords in plain text (CSV)")
    e.set_defaults(func=hardened(export))
    s.add_parser("change-master", help="change the master password").set_defaults(func=hardened(change_master))
    ce = s.add_parser("certificate", help="your personal digital certificates (.p12), for sites that ask for one")
    cs = ce.add_subparsers(dest="cert_action", required=True)
    ci = cs.add_parser("import", help="import a .p12 / .pfx file; its password is typed here, once")
    ci.add_argument("file")
    ci.set_defaults(func=hardened(cert_import))
    cs.add_parser("list", help="the certificates in the vault (never their keys)").set_defaults(func=hardened(cert_list))
    cr = cs.add_parser("remove", help="remove a certificate by its id (see list)")
    cr.add_argument("id")
    cr.add_argument("--yes", action="store_true", help=argparse_suppress())
    cr.set_defaults(func=hardened(cert_remove))


def argparse_suppress():
    import argparse
    return argparse.SUPPRESS
