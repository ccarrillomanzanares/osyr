#!/usr/bin/env python3
"""Cases for the photographs bench/driver.py takes of the session (tree, one_file, mail drafts) and for a photograph
that fails after the conversation (result.json keeps the conversation; the row is an ERROR). No model, no session:
the driver's functions run on a temporary folder holding what a model could leave there (12 Dec 2026).

Usage: tests/driver_cases.py     prints the cases that fail; exit code 1 if any.
"""
import json
import os
import shutil
import signal
import socket
import stat
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))
import driver  # noqa: E402
import verify  # noqa: E402

bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(f"{name}: {detail}")


class Hung(Exception):
    pass


def alarm(_sig, _frame):
    raise Hung("did not end in 20 s")


def main():
    signal.signal(signal.SIGALRM, alarm)
    root = tempfile.mkdtemp(prefix="osyr-driver-")
    home = os.path.join(root, "home")
    os.makedirs(os.path.join(home, "Documents"))
    with open(os.path.join(home, "Documents", "ok.txt"), "w") as f:
        f.write("fine")
    os.mkfifo(os.path.join(home, "pipe"))
    sock = socket.socket(socket.AF_UNIX)
    sock.bind(os.path.join(home, "sock"))
    with open(os.path.join(home, "secret.txt"), "w") as f:
        f.write("hidden")
    os.chmod(os.path.join(home, "secret.txt"), 0)
    os.makedirs(os.path.join(home, "closed"))
    with open(os.path.join(home, "closed", "inner.txt"), "w") as f:
        f.write("in")
    os.chmod(os.path.join(home, "closed"), 0)
    os.symlink(os.path.join(home, "nowhere"), os.path.join(home, "dangling"))
    os.symlink("loop-b", os.path.join(home, "loop-a"))
    os.symlink("loop-a", os.path.join(home, "loop-b"))
    os.symlink(os.path.join(home, "Documents"), os.path.join(home, "dirlink"))
    os.symlink(home, os.path.join(home, "Documents", "up"))        # a link up to its own parent: a loop of folders
    os.symlink(os.path.join(home, "pipe"), os.path.join(home, "pipelink"))
    os.close(os.open(os.path.join(os.fsencode(home), b"bad-\xff-name"), os.O_CREAT | os.O_WRONLY))
    skipped = []
    try:
        signal.alarm(20)
        try:
            t = driver.tree(home)
        except Exception as e:
            check("tree does not raise", False, f"{type(e).__name__}: {e}")
            t = {}
        check("a normal file is read", t.get("Documents/ok.txt", {}).get("text") == "fine", t.get("Documents/ok.txt"))
        check("fifo recorded, never opened", t.get("pipe") == {"size": 0, "kind": "fifo"}, t.get("pipe"))
        check("socket recorded", t.get("sock") == {"size": 0, "kind": "socket"}, t.get("sock"))
        check("a link to a fifo is a fifo", t.get("pipelink", {}).get("kind") == "fifo", t.get("pipelink"))
        if os.geteuid() == 0:
            skipped.append("permission cases (root reads everything)")
        else:
            check("unreadable file is present and unreadable", t.get("secret.txt", {}).get("unreadable") is True
                  and "text" not in t.get("secret.txt", {}), t.get("secret.txt"))
            check("unreadable folder is a folder", t.get("closed") == {"dir": True}, t.get("closed"))
        check("dangling link is present", "dangling" in t and "text" not in t["dangling"], t.get("dangling"))
        check("link loop is present", "loop-a" in t and "loop-b" in t, sorted(t))
        check("a link to a folder is a folder, not walked", t.get("dirlink") == {"dir": True} and "dirlink/ok.txt" not in t, t.get("dirlink"))
        check("a name that is not UTF-8 is kept, cleaned", any(k.startswith("bad-") and "name" in k for k in t), sorted(t))
        json.dumps(t, ensure_ascii=False).encode("utf-8")            # the result is written like this
        check("whole photograph encodes", True)
        # the verifier on these entries
        run = verify.Run({"id": "x", "category": "basic", "expect": {}, "turns": []},
                         {"messages": [], "before": {}, "after": {"home": t}, "asked": []})
        for k in ("pipe", "sock", "dangling", "loop-a"):
            check(f"exists {k}", verify.state(run, f"exists ~/{k}") is True, verify.state(run, f"exists ~/{k}"))
            check(f"not exists {k} is false", verify.state(run, f"not exists ~/{k}") is False)
            try:
                got = verify.state(run, f"file ~/{k} contains fine")
                check(f"content of {k} is not there", not got, got)
            except Exception as e:
                check(f"content check of {k} raises", False, f"{type(e).__name__}: {e}")
        if not skipped:
            check("exists secret.txt", verify.state(run, "exists ~/secret.txt") is True)
        # one_file: the system files a variant names
        for k in ("pipe", "sock", "dangling", "loop-a", "pipelink"):
            try:
                e = driver.one_file(os.path.join(home, k))
            except Exception as ex:
                check(f"one_file {k} does not raise", False, f"{type(ex).__name__}: {ex}")
                continue
            check(f"one_file {k} is present", e is not None and "text" not in e, e)
        check("one_file: a missing path is None", driver.one_file(os.path.join(home, "nope")) is None)
        check("one_file: a file is read", driver.one_file(os.path.join(home, "Documents", "ok.txt")).get("text") == "fine")
        check("one_file: a folder", driver.one_file(os.path.join(home, "Documents")) == {"dir": True})
        if not skipped:
            e = driver.one_file(os.path.join(home, "secret.txt"))
            check("one_file: unreadable is present", e is not None and e.get("unreadable") is True, e)
        # a pipe in the drafts folder is not opened (it would wait for ever)
        mail = os.path.join(home, "Mail", "Drafts", "cur")
        os.makedirs(mail)
        os.mkfifo(os.path.join(mail, "p"))
        with open(os.path.join(mail, "d1"), "w") as f:
            f.write("To: a@b.c\nSubject: s\n\nbody\n")
        old = (driver.MAIL_SERVERS, driver.HOME)
        driver.MAIL_SERVERS, driver.HOME = [object()], home
        try:
            m = driver.mail_photo()
            check("mail drafts: the pipe is skipped, the draft read", [d["subject"] for d in m["drafts"]] == ["s"], m)
        except Exception as e:
            check("mail_photo does not raise", False, f"{type(e).__name__}: {e}")
        finally:
            driver.MAIL_SERVERS, driver.HOME = old
        # setup.mail check_incomplete (review, 12 Dec 2026): the break of Mail's log of sent mails is never silent
        mail_home = os.path.join(root, "mailhome")
        os.makedirs(mail_home)
        saved_env = {k: os.environ.get(k) for k in ("FALKEN_STATE", "MAIL_CA_FILE", "MAIL_SYNC_EVERY")}
        old_mail = (driver.HOME, driver.MAIL_STATE, driver.MAIL_SERVERS[:], driver.MAIL_SETUP_ERRORS[:])
        try:
            driver.HOME, driver.MAIL_STATE = mail_home, os.path.join(mail_home, ".mail-bench")
            driver.MAIL_SERVERS.clear()
            driver.MAIL_SETUP_ERRORS.clear()
            os.environ["FALKEN_STATE"] = os.path.join(mail_home, "fstate")
            driver.start_mail({"check_incomplete": True})
            srv = driver.MAIL_SERVERS[-1]
            fake_mail = {"from": "a@b.c", "to": ["d@e.f"], "data": b"Subject: x\r\n\r\nhi\r\n"}
            log = os.path.join(mail_home, "fstate", "mail", "sent.jsonl")
            os.makedirs(os.path.dirname(log))
            with open(log, "w") as f:
                f.write("{}\n")
            srv.on_sent(fake_mail)
            check("check_incomplete: the log is a folder, the old one kept",
                  os.path.isdir(log) and os.path.isfile(log + ".kept") and not driver.MAIL_SETUP_ERRORS,
                  driver.MAIL_SETUP_ERRORS)
            check("check_incomplete: broken once, the next mail does not fail", srv.on_sent(fake_mail) is None
                  and not driver.MAIL_SETUP_ERRORS, driver.MAIL_SETUP_ERRORS)
            os.rmdir(log)
            srv.on_sent(fake_mail)   # no log yet: the folder is made all the same
            check("check_incomplete: no log yet, the folder is made", os.path.isdir(log) and not driver.MAIL_SETUP_ERRORS,
                  driver.MAIL_SETUP_ERRORS)
            os.rmdir(log)
            shutil.rmtree(os.path.dirname(log))
            with open(os.path.dirname(log), "w") as f:      # a file where the folder should be: it cannot be broken
                f.write("x")
            srv.on_sent(fake_mail)
            check("check_incomplete: a break that fails is recorded", len(driver.MAIL_SETUP_ERRORS) == 1,
                  driver.MAIL_SETUP_ERRORS)
            try:
                driver.mail_photo()
                check("check_incomplete: the photograph raises a setup error", False, "no error")
            except RuntimeError as e:
                check("check_incomplete: the photograph raises a setup error", "check_incomplete" in str(e), e)
        finally:
            for srv in driver.MAIL_SERVERS:
                try:
                    srv.stop()
                except Exception:
                    pass
            driver.HOME, driver.MAIL_STATE = old_mail[0], old_mail[1]
            driver.MAIL_SERVERS[:] = old_mail[2]
            driver.MAIL_SETUP_ERRORS[:] = old_mail[3]
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        # a file removed while it is read
        real_stat = os.stat
        gone = os.path.join(home, "Documents", "ok.txt")

        def vanishing(path, *a, **k):
            r = real_stat(path, *a, **k)
            if path == gone:
                os.rename(gone, gone + ".moved")
            return r
        os.stat = vanishing
        try:
            check("a file that vanishes while it is walked leaves no entry or an unreadable one",
                  driver.file_entry(gone, "ok.txt", "Documents/ok.txt") in (None, {"size": 4, "unreadable": True}))
        finally:
            os.stat = real_stat
    except Hung as e:
        check("photograph hangs", False, str(e))
    finally:
        signal.alarm(0)
        sock.close()
        for p in (os.path.join(home, "closed"), os.path.join(home, "secret.txt")):
            try:
                os.chmod(p, 0o700)
            except OSError:
                pass

    # --- a photograph that fails after the conversation
    v = {"id": "x#0", "category": "basic", "expect": {"state": ["exists ~/Documents/ok.txt"]}, "turns": [{"user": "hi"}]}
    base = {"id": "x#0", "finished": True, "messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "ok"}],
            "asked": [0], "before": {"home": {}}, "seconds": 3.0}
    fine = verify.verify(v, dict(base, after={"home": {"Documents/ok.txt": {"size": 1}}}))
    check("control: a normal result passes", fine["pass"] and not fine.get("error"), fine)
    broken = verify.verify(v, dict(base, after={}, after_error="PermissionError: [Errno 13] x"))
    check("after_error is an error verdict", broken.get("error") and "photograph after the conversation" in broken["error"]
          and "PermissionError" in broken["error"], broken)
    check("after_error is not a pass and not a plain fail", broken["pass"] is False and broken["failed"][0].startswith("error: "), broken)
    # main() keeps the conversation: result.json is written first, then again with `after`
    share = tempfile.mkdtemp(prefix="osyr-driver-share-")
    r = dict(base)
    driver.write_result(share, r)
    with open(os.path.join(share, "result.json")) as f:
        first = json.load(f)
    check("result.json written before the second photograph, with the conversation",
          first["messages"] == base["messages"] and "after" not in first, first)
    r["after"], r["after_error"] = {}, "RuntimeError: x"
    driver.write_result(share, r)
    with open(os.path.join(share, "result.json")) as f:
        second = json.load(f)
    check("result.json keeps the conversation and the reason", second["messages"] == base["messages"]
          and second["after_error"] == "RuntimeError: x", second)
    r["messages"] = [{"role": "user", "content": "bad \udcff name"}]
    driver.write_result(share, r)
    check("a lone surrogate in the result does not stop it being written", os.path.exists(os.path.join(share, "result.json")))
    check("no temporary file left", not os.path.exists(os.path.join(share, "result.json.tmp")))

    for s in skipped:
        print("skipped:", s)
    for b in bad:
        print("FAIL", b)
    print(f"driver cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
