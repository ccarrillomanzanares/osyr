"""After a fill of the password vault, the chat's question "send what the browser answered to <provider>?", asked in
a window of its own on the screen the person is looking at (docs/SECURITY.md, section 13; 20 Dec 2026).

Before, the question was a line in the chat's terminal, on workspace 1, while the browser had just taken the screen
on workspace 2: the person did not see it, and the next sentence they typed answered it "no". Now it is asked in the
vault's own kind of window (daemon.ask_person: a terminal of its own, app id falken-passwords, which sway floats on
the workspace on show and gives the keyboard; `osyr app type` types nothing while it is up; only the window the chat
started, with its token, can answer). The person presses a random letter for "yes, this time", another for "yes for
this site until the vault locks" (offered only when the answer is one page of the tab on show and the vault is
unlocked), or Esc for no. A key counts only when it is pressed alone: typing, as for a sentence meant for the chat,
answers nothing, and keys count only once the window has the focus and 2 s passed with no key (prompt.wait_alone).
Closed, unanswered (daemon.PROMPT_WAIT) or failed: no answer ("none"), which tells the model nothing.

"Until the vault locks": a yes for a site is kept by the chat with the identity of the vault's process (its pid and
start time, while it holds its lock file). When the vault locks, that process ends; the yes no longer matches and the
person is asked again. The site is the one the browser application gives for the tab on show (its host only), never
words of the page.
"""
import fcntl
import os

from . import daemon


class NoWindow(Exception):
    """The window cannot be shown here (no screen, no private runtime folder): the chat asks in its terminal."""


def vault_id():
    """(pid, start time) of the vault's process while it is unlocked, else None. The process holds an exclusive lock on
    vault.pid for its whole life (daemon.main): a lock that can be taken means no vault is unlocked."""
    try:
        d = daemon.runtime()
        fd = os.open(os.path.join(d, "vault.pid"), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except Exception:  # noqa: BLE001  (no session, no file: no vault)
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            pass   # (held: a vault is unlocked)
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)
            return None
        try:
            pid = int(os.read(fd, 32).decode("ascii").strip())
        except (OSError, ValueError):
            return None
    finally:
        os.close(fd)
    start = daemon.start_time(pid)
    return (pid, start) if start is not None else None


def plain_site(site):
    """The site's name as the window may show it (the letters a host name has), or ""."""
    s = str(site or "").lower()
    return s if s and len(s) <= 100 and all(c in "abcdefghijklmnopqrstuvwxyz0123456789.-:[]" for c in s) else ""


def can_show():
    """A window can be shown: the graphical session (or the tests' stand-in window)."""
    return bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("OSYR_TEST_PASSWORDS_PROMPT"))


def ask(provider, site=None, via=None, offer_site=False):
    """Asks the person in the window: "yes", "site" (yes for this site until the vault locks; only when offer_site and
    site), "no" (Esc, or a key not shown) or "none" (closed, failed, unanswered: nobody said anything). Raises NoWindow when there is no screen to show it on, or the window could not be started."""
    if not can_show():
        raise NoWindow()
    site = plain_site(site)
    choices = ["yes"] + (["site"] if offer_site and site else [])
    question = {"action": "send", "site": site, "provider": " ".join(str(provider or "")[:60].split()),
                "via": "".join(c for c in str(via or "") if c.isalnum())[:30], "choices": choices}
    said = []
    try:
        n = daemon.ask_person(question, said=said)
    except daemon.Refused:
        raise NoWindow() from None
    except Exception:  # noqa: BLE001  (vault.VaultError: no private runtime folder)
        raise NoWindow() from None
    if isinstance(n, int) and 0 <= n < len(choices):
        return choices[n]
    return "no" if said else "none"   # (a key pressed: Esc, a no; else closed, failed or left unanswered: no answer)
