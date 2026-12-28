#!/usr/bin/env python3
"""The weekly package review and the Sunday build (scripts/weekly-review.py, scripts/weekly-build.py,
docs/WEEKLY-BUILD.md): what counts as a safe update, the signature checks, what refuses a start (other builds, QEMU,
a publish waiting for its signature, the night test), the lock, the last good state, the edits an update makes, the
time limit, the rollback decision and the report's text. Fake data only: no network, no build, no QEMU."""
import argparse
import contextlib
import datetime
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


rv = load("weekly_review", os.path.join(ROOT, "scripts", "weekly-review.py"))
wb = load("weekly_build", os.path.join(ROOT, "scripts", "weekly-build.py"))

FPR_BR = "18C7DF2819C1733D822D599EA500D6EE9CB0E540"
FPR_K = "B8868C80BA62A1FFFAF5FDA9632D3A06589DA6B1"
FPR_X = "0123456789ABCDEF0123456789ABCDEF01234567"
SIGNERS = {FPR_BR: "buildroot", FPR_K: "kernel"}
SHA = "92226180b2aebb92a50e71842f84d94d032ac5bbca38adbb9fd975ddeba4c31c"


def status(fpr, good=True):
    return ((f"[GNUPG:] GOODSIG {fpr[-16:]} Someone\n" if good else f"[GNUPG:] BADSIG {fpr[-16:]} Someone\n") +
            (f"[GNUPG:] VALIDSIG {fpr} 2026-12-20 1797784515 0 4 0 1 8 01 {fpr}\n" if good else ""))


def base_review(**kw):
    r = {"buildroot": {"current": "2026.08.1", "checked": True, "point": "2026.08.3", "newer_series": [],
                       "tag_verified": True, "tag_why": f"good signature by {FPR_BR}", "lost_options": [],
                       "changes": [{"name": "expat", "from": "2.9.0", "to": "2.11.0", "licence_from": "MIT",
                                    "licence_to": "MIT"}], "added": [], "gone": [], "same_version_hash_changes": []},
         "kernel": {"current": "6.18.10", "checked": True, "newest": "6.18.70", "eol": False, "sha256": SHA,
                    "sums_verified": True, "sums_why": f"good signature by {FPR_K}", "newer_series": []},
         "ours": []}
    for k, v in kw.items():
        r[k].update(v) if isinstance(v, dict) else r.__setitem__(k, v)
    return r


def job_args(tree, state, **kw):
    a = dict(tree=tree, state=state, dry_run=False, no_mail=True, offline=True, deadline=None,
             skip_night_test_guard=False, ignore_linger=True)
    a.update(kw)
    return argparse.Namespace(**a)


def quiet(f, *a, **k):
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        return f(*a, **k)


def git(*args, cwd=None, env=None):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                       env=dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                                GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
                                GIT_COMMITTER_EMAIL="t@example.invalid", **(env or {})))
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr}")
    return r.stdout.strip()


_KEY = {}


def test_key(d):
    """A throw-away signing key (its own GNUPGHOME under d): (gnupghome, keyring path, fingerprint)."""
    if d in _KEY:
        return _KEY[d]
    home = os.path.join(d, "gnupg")
    os.makedirs(home, mode=0o700)
    env = dict(os.environ, GNUPGHOME=home)
    subprocess.run(["gpg", "--batch", "--passphrase", "", "--quick-gen-key", "weekly-test@example.invalid", "ed25519",
                    "sign", "1d"], env=env, capture_output=True, check=True)
    out = subprocess.run(["gpg", "--batch", "--with-colons", "--list-keys"], env=env, capture_output=True,
                         text=True).stdout
    fpr = [x.split(":")[9] for x in out.splitlines() if x.startswith("fpr:")][0]
    keyring = os.path.join(d, "trusted.gpg")
    with open(keyring, "wb") as f:
        f.write(subprocess.run(["gpg", "--batch", "--export", fpr], env=env, capture_output=True).stdout)
    _KEY[d] = (home, keyring, fpr)
    return _KEY[d]


def fake_buildroot(d, home, fpr, versions=("2026.08.1", "2026.08.3"), lie=None):
    """A git repository with a signed tag per version, each tree's Makefile saying its BR2_VERSION (lie: {tag: the
    version that tag's Makefile says instead})."""
    up = os.path.join(d, "upstream")
    os.makedirs(up)
    git("init", "-q", "-b", "master", cwd=up)
    for v in versions:
        open(os.path.join(up, "Makefile"), "w").write(f"export BR2_VERSION := {(lie or {}).get(v, v)}\n")
        git("add", "Makefile", cwd=up)
        git("commit", "-q", "-m", v, cwd=up)
        git("-c", f"user.signingkey={fpr}", "tag", "-s", "-m", f"Release {v}", v, cwd=up, env={"GNUPGHOME": home})
    return up


# --- versions -------------------------------------------------------------------------------------------------------

def versions_same_line():
    vs = ["4.13.1", "4.14.0", "4.13.2rc1", "5.0", "v4.13.3-beta", "1234567"]
    return (rv.newest(vs, "4.13.0", same_line=True) == "4.13.1" and rv.newest(vs, "4.13.0") == "5.0"
            and rv.newest(vs, "5.0") is None and rv.newest(["9794052"], "1.2.0") is None
            and rv.newest(["v0.23.3", "v0.24.0"], "v0.23.2", same_line=True) == "v0.23.3",
            rv.newest(vs, "4.13.0", same_line=True))


def buildroot_point_and_series():
    tags = ["2026.08", "2026.08.1", "2026.08.2", "2026.08.3", "2026.08.10", "2026.11", "2026.11.1", "2027.02-rc1",
            "2026.08.4;rm -rf ~", "2026.05.9", "junk"]
    point, series = rv.br_newer(tags, "2026.08.1")
    none, _ = rv.br_newer(["2026.08", "2026.08.1"], "2026.08.1")
    return point == "2026.08.10" and series == ["2026.11.1"] and none is None, (point, series)


def ls_remote_parsing():
    text = ("abc\trefs/tags/2026.08.1\nabd\trefs/tags/2026.08.1^{}\nabe\trefs/tags/2026.08.3^{}\n"
            "zzz\trefs/heads/master\nbad line\n")
    return rv.parse_ls_remote_tags(text) == ["2026.08.1", "2026.08.3"]


def kernel_from_releases():
    rel = {"releases": [{"moniker": "mainline", "version": "7.4", "iseol": False},
                        {"moniker": "stable", "version": "7.3.10", "iseol": False},
                        {"moniker": "longterm", "version": "6.18.70", "iseol": False},
                        {"moniker": "longterm", "version": "5.15.227", "iseol": True},
                        {"moniker": "longterm", "version": "6.18.71; echo", "iseol": False},
                        {"moniker": "linux-next", "version": "next-20261221"}]}
    a = rv.kernel_newest(rel, "6.18.10")
    b = rv.kernel_newest(rel, "5.15.100")
    c = rv.kernel_newest(rel, "6.17.3")
    return (a == {"version": "6.18.70", "eol": False, "moniker": "longterm"} and b["eol"] is True and c is None
            and rv.kernel_newer_series(rel, "6.18.10") == ["7.3.10"]), (a, b, c)


def sums_parsing():
    signed = ("-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA256\n\n"
              f"{SHA}  linux-6.18.70.tar.xz\n{'1' * 64}  linux-6.18.69.tar.xz\n"
              "-----BEGIN PGP SIGNATURE-----\nxxx\n-----END PGP SIGNATURE-----\n"
              f"{'2' * 64}  linux-6.18.71.tar.xz\n")
    twice = f"{SHA}  linux-6.18.70.tar.xz\n{'3' * 64}  linux-6.18.70.tar.xz\n"
    return (rv.parse_sums(signed, "linux-6.18.70.tar.xz") == SHA
            and rv.parse_sums(signed, "linux-6.18.71.tar.xz") is None   # (outside the signed part)
            and rv.parse_sums(twice, "linux-6.18.70.tar.xz") is None
            and rv.parse_sums(f"{'Z' * 64}  linux-1.tar.xz\n", "linux-1.tar.xz") is None)


# --- signatures -----------------------------------------------------------------------------------------------------

def signature_rules():
    ok1 = rv.signature_ok(status(FPR_BR), SIGNERS, "buildroot")
    ok2 = rv.signature_ok(status(FPR_K), SIGNERS, "kernel")
    wrong_purpose = rv.signature_ok(status(FPR_K), SIGNERS, "buildroot")
    unknown = rv.signature_ok(status(FPR_X), SIGNERS, "buildroot")
    bad = rv.signature_ok(status(FPR_BR, good=False), SIGNERS, "buildroot")
    empty = rv.signature_ok("", SIGNERS, "kernel")
    only_valid = rv.signature_ok(f"[GNUPG:] VALIDSIG {FPR_BR} x x x x x x x x {FPR_BR}\n", SIGNERS, "buildroot")
    return (ok1[0] and ok2[0] and not wrong_purpose[0] and not unknown[0] and not bad[0] and not empty[0]
            and not only_valid[0]), (ok1, wrong_purpose, unknown, bad, only_valid)


def signers_file():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "s.txt")
        open(p, "w").write(f"# comment\n{FPR_BR}  buildroot  # x\nshort  kernel\n{FPR_K.lower()} kernel\n"
                           f"{FPR_K}  kernel\n")
        s = rv.read_signers(p)
    real = rv.read_signers(os.path.join(ROOT, "scripts", "weekly", "trusted-signers.txt"))
    return s == {FPR_BR: "buildroot", FPR_K: "kernel"} and real == SIGNERS, (s, real)


def tag_split():
    payload, sig = rv.split_tag("object x\ntag 2026.08.3\n\nRelease\n-----BEGIN PGP SIGNATURE-----\nabc\n")
    p2, s2 = rv.split_tag("object x\ntag y\n\nunsigned\n")
    return payload.endswith("Release\n") and sig.startswith("-----BEGIN PGP SIGNATURE-----") and s2 is None


# --- what is safe ---------------------------------------------------------------------------------------------------

def safe_when_all_checks_pass():
    safe, person = rv.classify(base_review())
    kinds = [s["kind"] for s in safe]
    return kinds == ["buildroot", "kernel"] and not person and safe[1]["sha256"] == SHA, (safe, person)


def unsigned_is_for_a_person():
    safe, person = rv.classify(base_review(buildroot={"tag_verified": False, "tag_why": "no keyring"},
                                           kernel={"sums_verified": False, "sums_why": "no keyring"}))
    return not safe and {p["kind"] for p in person} == {"buildroot", "kernel"} and \
        all("no keyring" in p["why"] for p in person), person


def buildroot_changes_that_need_a_person():
    cases = [{"lost_options": ["BR2_PACKAGE_FOO"]},
             {"gone": ["clang", "libclc"]},
             {"added": ["newthing"]},
             {"changes": [{"name": "x", "from": "1", "to": "2", "licence_from": "MIT", "licence_to": "GPL-3.0"}]},
             {"same_version_hash_changes": ["expat:expat-2.9.0.tar.xz"]},
             {"changes": None},
             {"defconfig_error": "defconfig failed"}]
    bad = []
    for c in cases:
        safe, person = rv.classify(base_review(buildroot=c))
        if any(s["kind"] == "buildroot" for s in safe) or not any(p["kind"] == "buildroot" for p in person):
            bad.append(c)
    host_only, _ = rv.classify(base_review(buildroot={"added": ["host-libtasn1"]}))
    return not bad and any(s["kind"] == "buildroot" for s in host_only), bad


def kernel_cases():
    eol, p1 = rv.classify(base_review(kernel={"eol": True}))
    nosha, p2 = rv.classify(base_review(kernel={"sha256": None}))
    same, p3 = rv.classify(base_review(kernel={"newest": "6.18.10"}))
    older, _ = rv.classify(base_review(kernel={"newest": "6.18.9"}))
    gone, p4 = rv.classify(base_review(kernel={"newest": None, "missing": True}))
    return (not any(s["kind"] == "kernel" for s in eol + nosha + same + older + gone)
            and any(p["kind"] == "kernel" for p in p1) and any(p["kind"] == "kernel" for p in p2)
            and not any(p["kind"] == "kernel" for p in p3) and any(p["kind"] == "kernel-series" for p in p4))


def new_series_and_our_packages_are_reported():
    r = base_review(buildroot={"point": None, "newer_series": ["2026.11.1"]}, kernel={"newer_series": ["7.3.10"]},
                    ours=[{"name": "baresip", "version": "4.13.0", "newest": "4.14.0", "newest_same_line": None},
                          {"name": "wtype", "version": "0.5", "newest": None, "newest_same_line": None}])
    safe, person = rv.classify(r)
    kinds = sorted(p["kind"] for p in person)
    return ([s["kind"] for s in safe] == ["kernel"] and kinds == ["buildroot-series", "kernel-series", "package"]
            and person[-1]["to"] == "4.14.0"), (safe, person)


def suspicious_hash_rules():
    pkgs = [{"name": "expat"}, {"name": "host-libfribidi"}, {"name": "zlib-ng"}]
    changes = [{"name": "host-libfribidi", "from": "1.0.16", "to": "1.0.18"}]
    hc = [("expat", "expat-2.9.0.tar.xz"), ("libfribidi", "COPYING"), ("zlib-ng", "LICENSE.md"),
          ("qt5base", "COPYING")]
    return rv.suspicious_hashes(hc, pkgs, changes) == ["expat:expat-2.9.0.tar.xz", "zlib-ng:LICENSE.md"], \
        rv.suspicious_hashes(hc, pkgs, changes)


def lost_options_rules():
    old = {"BR2_PACKAGE_A": "y", "BR2_PACKAGE_B": "y", "BR2_X": '"$(BR2_EXTERNAL_OSYR_PATH)/y"', "BR2_V": '"1"'}
    new = {"BR2_PACKAGE_A": "y", "BR2_X": '"/abs/y"', "BR2_V": '"2"'}
    return rv.lost_options(old, new) == ["BR2_PACKAGE_B", 'BR2_V (now "2")'], rv.lost_options(old, new)


def package_list_from_show_info():
    info = {"zlib": {"virtual": True, "type": "target"},
            "expat": {"type": "target", "version": "2.9.0", "cpe-id": "cpe:2.3:a:libexpat_project:libexpat:2.9.0:*:*:*"
                      ":*:*:*:*", "package_dir": "package/expat", "downloads": [{"uris": ["https+https://x/y"]}]},
            "falken": {"type": "target", "version": "0.1.0", "package_dir": "/t/package/falken",
                       "downloads": [{"uris": ["local+/t/package/falken/src"]}]},
            "greetd": {"type": "target", "version": "0.10.3", "package_dir": "/t/package/greetd",
                       "downloads": [{"uris": ["git+https://git.sr.ht/~kennylevinsen/greetd",
                                               "https|urlencode+https://sources.buildroot.net/greetd"]}]},
            "rootfs-ext2": {"type": "rootfs"}}
    p = {x["name"]: x for x in rv.packages_of(info, "/t")}
    return (set(p) == {"expat", "falken", "greetd"} and p["falken"]["local"] and p["falken"]["ours"]
            and not p["expat"]["ours"] and not p["greetd"]["local"]
            and rv.git_repo_of(p["greetd"]["uris"]) == "https://git.sr.ht/~kennylevinsen/greetd"), p


def repo_addresses():
    g = rv.git_repo_of
    return (g(["https+https://github.com/emersion/grim/archive/refs/tags"]) == "https://github.com/emersion/grim"
            and g(["git+https://github.com/paullouisageneau/libdatachannel.git"]) ==
            "https://github.com/paullouisageneau/libdatachannel"
            and g(["https+https://raw.githubusercontent.com/rsms/inter/v4.1/docs"]) == "https://github.com/rsms/inter"
            and g(["https+https://www.alsa-project.org/files/pub/lib"]) is None
            and g(["https+https://github.com/a`id`/b$(x)/c"]) is None
            and rv.tag_versions(["v1.2.3", "release-2.0", "b8117", "latest", "1.2.3-rc1"]) ==
            ["1.2.3", "2.0", "1.2.3-rc1"])


def network_strings_never_reach_a_shell():
    net = rv.Net()
    calls = []
    real = rv.subprocess.run
    rv.subprocess.run = lambda *a, **k: calls.append(a) or real(["true"])
    try:
        out = [net.ls_remote_tags("https://github.com/x/y; rm -rf ~"), net.ls_remote_tags("http://github.com/x/y"),
               net.ls_remote_tags("https://github.com/x/$(id)")]
    finally:
        rv.subprocess.run = real
    offline = rv.Net(offline=True)
    return out == [None, None, None] and not calls and offline.get("https://x") is None and \
        net.get("file:///etc/passwd") is None, (out, calls)


def news_since_last_review():
    prev = {"safe": [{"kind": "kernel", "to": "6.18.69"}], "cves": {"expat": {"affects": ["CVE-2026-1"]}}}
    cur = {"safe": [{"kind": "kernel", "to": "6.18.70"}],
           "cves": {"expat": {"affects": ["CVE-2026-1", "CVE-2026-2"]}, "curl": {"affects": ["CVE-2026-3"]}}}
    first = rv.news({"safe": []}, cur)
    return (rv.news(prev, cur) == ["safe update: kernel -> 6.18.70", "CVE CVE-2026-3 in curl",
                                   "CVE CVE-2026-2 in expat"]
            and first == ["safe update: kernel -> 6.18.70"] and rv.news(cur, cur) == []), rv.news(prev, cur)


def review_text():
    r = base_review()
    r.update(date="2026-12-27T23:00", tree_commit="e96a7e5f0000", packages=[], cves=None, cve_why="disabled",
             not_checked=["CVEs: no network"], firefox={"ours": "153.9.0esr-3", "esr": None}, models=[], wheels=[])
    r["safe"], r["needs_person"] = rv.classify(r)
    t = rv.render_text(r)
    r2 = dict(r, buildroot={"current": "2026.08.1", "why": "no network"}, kernel={"current": "6.18.10"})
    t2 = rv.render_text(r2)
    return ("2026.08.3 is out on the same stable branch" in t and "buildroot 2026.08.1 -> 2026.08.3" in t
            and "CVEs: NOT CHECKED (disabled)" in t and "Could not be checked" in t
            and "Buildroot 2026.08.1: NOT CHECKED (no network)" in t2), t


def cve_matching_with_buildroots_module():
    br = os.path.join(ROOT, "build", "buildroot")
    if not os.path.isfile(os.path.join(br, "support", "scripts", "cve.py")):
        br = os.path.expanduser("~/osyr/build/buildroot")
    if not os.path.isfile(os.path.join(br, "support", "scripts", "cve.py")):
        return True, "skipped: no Buildroot tree here"
    cvemod = rv.load_cve_module(br)

    def cve(i, crit, end=None):
        m = {"vulnerable": True, "criteria": crit}
        if end:
            m["versionEndExcluding"] = end
        return {"id": i, "configurations": [{"nodes": [{"cpeMatch": [m]}]}]}
    with tempfile.TemporaryDirectory() as d:
        for i, c in [("CVE-2026-0101", cve("CVE-2026-0101", "cpe:2.3:a:libexpat_project:libexpat:*:*:*:*:*:*:*:*",
                                           "2.10.0")),
                     ("CVE-2026-0102", cve("CVE-2026-0102", "cpe:2.3:a:libexpat_project:libexpat:*:*:*:*:*:*:*:*",
                                           "2.8.0")),
                     ("CVE-2026-0103", cve("CVE-2026-0103", "cpe:2.3:a:libexpat_project:libexpat:*:*:*:*:*:*:*:*",
                                           "3.0")),
                     ("CVE-2026-0104", cve("CVE-2026-0104", "cpe:2.3:a:haxx:curl:*:*:*:*:*:*:*:*", "9.0"))]:
            p = os.path.join(d, "git", "CVE-2026", "CVE-2026-01xx")
            os.makedirs(p, exist_ok=True)
            json.dump(c, open(os.path.join(p, i + ".json"), "w"))
        pkgs = [{"name": "expat", "version": "2.9.0", "local": False, "ignore_cves": ["CVE-2026-0103"],
                 "cpe": "cpe:2.3:a:libexpat_project:libexpat:2.9.0:*:*:*:*:*:*:*"},
                {"name": "falken", "version": "0.1.0", "local": True, "ignore_cves": [], "cpe": None}]
        out = rv.check_cves(cvemod, d, pkgs)
    return out == {"expat": {"affects": ["CVE-2026-0101"], "unsure": []}}, out


# --- the Sunday build: refusing to start ----------------------------------------------------------------------------

def busy_detection():
    tree = "/home/x/osyr"
    procs = [(10, ["qemu-system-x86_64", "-m", "6G"], "/"),
             (11, ["make", "-C", f"{tree}/build/buildroot", f"O={tree}/build/output"], tree),
             (12, ["make"], tree),
             (13, ["/bin/sh", f"{tree}/scripts/publish.sh", "img", "v0.72.0"], tree),
             (14, ["python3", "tests/run.py", "vm"], tree),
             (15, ["python3", "bench/run.py"], "/home/x/osyr-dev"),
             (16, ["make", "-C", "/elsewhere"], "/elsewhere"),
             (17, ["python3", f"{tree}/scripts/weekly-build.py"], tree),
             (18, ["vim", "notes"], tree),
             (19, ["/bin/sh", "/home/x/sign-release.sh", "v0.72.0"], "/home/x"),
             (20, ["/bin/bash", f"{tree}/browser-build/build.sh", "latest", "/w"], "/w")]
    why = wb.busy_reasons(procs, tree, skip={17})
    pids = sorted(int(w.split("pid ")[1].split(":")[0]) for w in why)
    other_weekly = wb.busy_reasons([(30, ["python3", "-I", f"{tree}/scripts/weekly-build.py"], tree)], tree, skip={17})
    return pids == [10, 11, 12, 13, 14, 15, 19, 20] and other_weekly and "another weekly build" in other_weekly[0], why


def publish_waiting_for_signature():
    with tempfile.TemporaryDirectory() as d:
        c = "e96a7e5f437fa91e5f82e0a7427017b8430a69a6"
        none = wb.publish_halfway(d, c, "01129ff1")
        man = os.path.join(d, "osyr-e96a7e5.img.xz.manifest")
        open(man, "w").close()
        waiting, n1 = wb.publish_halfway(d, c, "01129ff1ade1")
        done = wb.publish_halfway(d, c, c)
        other = wb.publish_halfway(d, "1111111aaaa", "01129ff1")
        os.utime(man, (time.time() - 8 * 86400, time.time() - 8 * 86400))
        stale, note = wb.publish_halfway(d, c, "01129ff1ade1")           # L11: a week without a signature
        open(man + ".sig", "w").close()
        signed, n2 = wb.publish_halfway(d, c, "01129ff1ade1")            # signed: still blocks however old
    return (none == (None, None) and waiting and "half-way" in waiting and n1 is None and done == (None, None)
            and other == (None, None) and stale is None and "8 days" in note and "no longer kept" in note
            and signed and n2 is None), (waiting, stale, note, signed)


def night_test_guard():
    p = "01129ff1ade12f6ccdeac55f7734a2336b9d3472"
    return (wb.night_test_pending(p, "652cb6c4", p) is not None      # published, untested, in the folder
            and wb.night_test_pending(p, p, p) is None                   # already tested
            and wb.night_test_pending(p, "652cb6c4", "e96a7e5f") is None  # the folder holds another image anyway
            and wb.night_test_pending(None, None, p) is None)


def lock_refuses_a_second_holder():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "lock")
        a, b = wb.Lock(path), wb.Lock(path)
        first = a.acquire("pid 1 since then")
        second = b.acquire("pid 2")
        holder = wb.lock_holder(path)
        a.release()
        after = wb.lock_holder(path)
        third = b.acquire("pid 2")
        b.release()
    return first and not second and b.holder == "pid 1 since then" and holder == "pid 1 since then" and \
        after is None and third, (first, second, holder, after, third)


def last_good_state():
    with tempfile.TemporaryDirectory() as d:
        info = os.path.join(d, "target", "etc", "osyr", "build-info")
        img = os.path.join(d, "images", "osyr.img")
        os.makedirs(os.path.dirname(info))
        os.makedirs(os.path.dirname(img))
        r0 = wb.folder_state(d)
        open(info, "w").write("COMMIT=abc123\nDIRTY=yes\nVERSION=0.71.0\n")
        r1 = wb.folder_state(d)
        open(info, "w").write("COMMIT=abc123\nDIRTY=no\nVERSION=0.71.0\n")
        r2 = wb.folder_state(d)
        open(img, "w").close()
        os.utime(img, (time.time() - 3600, time.time() - 3600))
        r3 = wb.folder_state(d)
        os.utime(img, None)
        r4 = wb.folder_state(d)
    return (r0[0] is None and "no build-info" in r0[1] and r1[0] is None and "uncommitted" in r1[1]
            and r2[0] is None and "no image" in r2[1] and r3[0] is None and "did not finish" in r3[1]
            and r4 == ("abc123", None)), (r0, r1, r2, r3, r4)


# --- the Sunday build: the edits ------------------------------------------------------------------------------------

def edits_of_an_update():
    mk = "# x\nBR_VERSION  := 2026.08.1\nBR_DIR := y\n"
    dc = 'BR2_x86_64=y\nBR2_LINUX_KERNEL_CUSTOM_VERSION_VALUE="6.18.10"\nBR2_LINUX_KERNEL_USE_CUSTOM_CONFIG=y\n'
    m2 = wb.edit_makefile(mk, "2026.08.3")
    d2 = wb.edit_defconfig(dc, "6.18.70")
    d3 = wb.edit_defconfig(d2, "6.18.71")
    errors = 0
    for f in (lambda: wb.edit_makefile("nothing\n", "x"), lambda: wb.edit_defconfig("BR2_x86_64=y\n", "6.18.70"),
              lambda: wb.edit_defconfig(dc + 'BR2_GLOBAL_PATCH_DIR="/other"\n', "6.18.70"),
              lambda: wb.kernel_hash_text("6.18.70; rm", SHA, FPR_K), lambda: wb.kernel_hash_text("6.18.70", "x", FPR_K)):
        try:
            f()
        except ValueError:
            errors += 1
    h = wb.kernel_hash_text("6.18.70", SHA, FPR_K)
    return ("BR_VERSION  := 2026.08.3\n" in m2 and "BR_DIR := y" in m2
            and 'BR2_LINUX_KERNEL_CUSTOM_VERSION_VALUE="6.18.70"' in d2 and d2.count(wb.GLOBAL_PATCH_DIR) == 1
            and d3.count(wb.GLOBAL_PATCH_DIR) == 1 and '"6.18.71"' in d3 and errors == 5
            and f"sha256  {SHA}  linux-6.18.70.tar.xz\n" in h and "v6.x/sha256sums.asc" in h), (d2, errors)


def dirclean_for_an_incremental_build():
    changed = ["package/falken-browser-ext/firefox/src/content.js", "package/falken-browser-ext/cog/0011-x.patch",
               "board/osyr/patches/wmenu/0002-y.patch", "package/osyr-call-rtc/src/main.c",
               "package/greetd/greetd.mk", "external.mk", "board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py",
               "configs/osyr_x86_64_defconfig"]
    pk, notes = wb.dirclean_plan(changed + ["package/shaderc/0001-x.patch",
                                            "package/osyr-browser/osyr-browser.mk"],
                                 {"falken-browser-ext": ["falken-browser-ext"], "shaderc": ["host-shaderc"]})
    real = wb.package_targets(ROOT)
    # M8: every changed package of package/ (greetd is not a local package), host- for a host-only one
    return (pk == ["cog", "falken-browser-ext", "greetd", "host-shaderc", "osyr-browser", "osyr-browser-ext",
                   "osyr-call-rtc", "wmenu"]
            and len(notes) == 3 and any("greetd.mk" in n for n in notes)
            and real.get("shaderc") == ["host-shaderc"] and real.get("greetd") == ["greetd"]
            and real.get("falken-browser-ext") == ["falken-browser-ext"]), (pk, notes)


# --- time and decisions ---------------------------------------------------------------------------------------------

def deadline_and_cut():
    tz = datetime.timezone(datetime.timedelta(hours=1))
    sun = datetime.datetime(2026, 12, 27, 23, 0, tzinfo=tz)
    mon_early = datetime.datetime(2026, 12, 28, 2, 0, tzinfo=tz)
    dl = wb.default_deadline(sun)
    dl2 = wb.default_deadline(mon_early)
    cut = wb.cut_time(dl, 4, 0.5)
    # M1: the update's own boot check is kept back too; its budget ends when building back must start (03:30)
    at_0240 = wb.boot_budget(datetime.datetime(2026, 12, 28, 2, 40, tzinfo=tz), dl, 4, 0.5)
    at_0325 = wb.boot_budget(datetime.datetime(2026, 12, 28, 3, 25, tzinfo=tz), dl, 4, 0.5)
    return (dl == datetime.datetime(2026, 12, 28, 8, 0, tzinfo=tz) and cut.hour == 3 and cut.minute == 0
            and dl2 == datetime.datetime(2026, 12, 28, 8, 0, tzinfo=tz) and at_0240 == 50 * 60
            and at_0325 == 5 * 60), (dl, dl2, cut, at_0240)


def rollback_decisions():
    ok, bad = {"ok": True}, {"ok": False, "rc": 1}
    qemu, late = {"ok": False, "not_run": "qemu"}, {"ok": False, "not_run": "time"}
    return (wb.decide(True, ok, False) == "success" and wb.decide(False, bad, False) == "rollback"
            and wb.decide(True, bad, False) == "rollback" and wb.decide(True, ok, True) == "rollback"
            and wb.decide(True, qemu, False) == "unchecked"          # L6: kept, not rolled back
            and wb.decide(True, late, False) == "rollback"           # M1: no time for its boot check
            and wb.decide(False, qemu, False) == "rollback"
            and wb.exit_code({"outcome": "unchecked", "folder_ok": True}) == 4
            and wb.rollback_mode("full") == "full" and wb.rollback_mode("incremental") == "incremental"
            and wb.rollback_mode("incremental", incremental_failed=True) == "full"
            and wb.exit_code({"refused": ["x"]}) == 3 and wb.exit_code({"outcome": "success"}) == 0
            and wb.exit_code({"outcome": "rollback", "folder_ok": True}) == 1
            and wb.exit_code({"outcome": "rollback", "folder_ok": False}) == 2
            and wb.exit_code({"dry_run": True}) == 0 and wb.exit_code({"dry_run": True, "would_refuse": ["x"]}) == 3)


def report_texts():
    ok = wb.render_report({"date": "2026-12-27 23:00", "outcome": "success", "branch": "weekly-20261227",
                           "commit": "aaaaaaaa11", "main": "bbbbbbbb22", "folder_ok": True,
                           "applied": [{"kind": "kernel", "from": "6.18.10", "to": "6.18.70"}],
                           "build": {"mode": "full", "ok": True, "rc": 0, "minutes": 221},
                           "boot": {"ok": True, "rc": 0, "summary": "48/48 passed"},
                           "needs_person": [{"kind": "package", "name": "baresip", "from": "4.13.0", "to": "4.14.0",
                                             "why": "ours"}], "run_dir": "/s/runs/x"})
    bad = wb.render_report({"date": "d", "outcome": "rollback", "folder_ok": True, "applied": [],
                            "build": {"mode": "incremental", "ok": False, "rc": 2, "minutes": 30},
                            "rollback": {"commit": "cccccccc", "buildroot": "2026.08.1", "mode": "incremental",
                                         "build_ok": True, "boot_ok": True}, "run_dir": "/r"})
    worse = wb.render_report({"date": "d", "outcome": "rollback", "folder_ok": False,
                              "build": {"mode": "full", "ok": False, "rc": None, "stopped": True, "minutes": 270},
                              "rollback": {"commit": "cccccccc", "buildroot": "2026.08.1", "mode": "full",
                                           "build_ok": False, "boot_ok": None}, "past_deadline": True,
                              "deadline": "Mon 08:00", "run_dir": "/r"})
    refused = wb.render_report({"date": "d", "refused": ["QEMU runs: pid 1"], "run_dir": "/r"})
    return (ok.startswith("OSYR weekly build 2026-12-27 23:00: built and booted.")
            and "Not merged, not pushed, not published" in ok and "kernel 6.18.10 -> 6.18.70" in ok
            and "Boot check (firstboot,system,falken): ok" in ok and "baresip" in ok and "Logs: /s/runs/x" in ok
            and ": FAILED." in bad and "Built back to the last good commit cccccccc" in bad and "NOT IN" not in bad
            and "THE BUILD FOLDER IS NOT IN A WORKING STATE" in worse and "stopped: no time left" in worse
            and "boot not run" in worse and "past the deadline" in worse
            and "NOT STARTED" in refused and "Nothing was changed" in refused), (ok, bad, worse, refused)


def a_held_lock_refuses_the_job():
    """The whole job with the lock taken by someone else: refused, exit 3, nothing touched, no mail."""
    with tempfile.TemporaryDirectory() as d:
        state = os.path.join(d, "state")
        other = wb.Lock(os.path.join(state, "lock"))
        other.acquire("pid 99 since Sunday")
        args = job_args(os.path.join(d, "tree"), state)
        os.makedirs(os.path.join(d, "tree", "build"))
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            rc = wb.Job(args).run()
        other.release()
        runs = os.listdir(os.path.join(state, "runs"))
        res = json.load(open(os.path.join(state, "runs", runs[0], "result.json")))
        touched = os.listdir(os.path.join(d, "tree", "build"))
    return (rc == 3 and "pid 99 since Sunday" in res["refused"][0] and touched == []
            and not os.path.exists(os.path.join(state, "last-result.json"))), (rc, res, touched)


def units_are_as_documented():
    u = os.path.join(ROOT, "scripts", "weekly")
    t = open(os.path.join(u, "osyr-weekly-build.timer")).read()
    s = open(os.path.join(u, "osyr-weekly-build.service")).read()
    r = open(os.path.join(u, "osyr-weekly-review.service")).read()
    doc = open(os.path.join(ROOT, "docs", "WEEKLY-BUILD.md")).read()
    return ("OnCalendar=Sun *-*-* 23:00:00 Europe/Madrid" in t and "Persistent=false" in t
            and "weekly-build.py" in s and "publish" not in s.split("[Service]")[1].lower()
            and "--mail-on-change" in r and "enable-linger" in doc and "systemctl --user disable --now" in doc)


# --- the review's fixes (22 Dec 2026 review) ------------------------------------------------------------------------

def signed_tag_must_name_itself():
    """H2: a signed tag of another release, stored under this tag's name, is refused; the payload must say
    'type commit' and 'tag <name>'."""
    with tempfile.TemporaryDirectory() as d:
        home, keyring, fpr = test_key(d)
        up = fake_buildroot(d, home, fpr, versions=("2026.08.2",))
        obj = git("rev-parse", "refs/tags/2026.08.2", cwd=up)
        git("update-ref", "refs/tags/2026.08.3", obj, cwd=up)      # the 2026.08.2 tag passed off as 2026.08.3
        gd = os.path.join(up, ".git")
        good = rv.verify_git_tag(gd, "2026.08.2", {fpr: "buildroot"}, keyring)
        fake = rv.verify_git_tag(gd, "2026.08.3", {fpr: "buildroot"}, keyring)
        stranger = rv.verify_git_tag(gd, "2026.08.2", {FPR_X: "buildroot"}, keyring)
        relative = rv.verify_git_tag(gd, "2026.08.2", {fpr: "buildroot"}, "trusted.gpg")       # L5
    units = (rv.check_tag_payload(f"object {'a' * 40}\ntype commit\ntag 2026.08.3\ntagger x\n\nmsg\n", "2026.08.3")
             == (True, "a" * 40)
             and not rv.check_tag_payload(f"object {'a' * 40}\ntype tree\ntag 2026.08.3\n\n", "2026.08.3")[0]
             and not rv.check_tag_payload(f"object {'a' * 40}\ntype commit\ntag 2026.08.2\n\n", "2026.08.3")[0]
             and not rv.check_tag_payload("type commit\ntag 2026.08.3\n\n", "2026.08.3")[0]
             # a 'tag' line in the message body does not count
             and not rv.check_tag_payload(f"object {'a' * 40}\ntype commit\n\ntag 2026.08.3\n", "2026.08.3")[0])
    return (good[0] and obj in good[1] and not fake[0] and "tag 2026.08.2" in fake[1] and not stranger[0]
            and not relative[0] and "not absolute" in relative[1] and units), (good, fake, stranger, relative)


def unverified_tree_is_never_unpacked():
    """H1: with a bad tag signature nothing of the new tree is unpacked or run, and an old unpacked tree goes."""
    with tempfile.TemporaryDirectory() as d:
        home, keyring, fpr = test_key(d)
        up = fake_buildroot(d, home, fpr)
        state = os.path.join(d, "state")
        stale = os.path.join(state, "buildroot-2026.08.3")
        os.makedirs(stale)
        open(os.path.join(stale, "Makefile"), "w").write("all:\n\ttouch PWNED\n")
        calls = []
        real_show, real_url, real_kr = rv.show_info, rv.BR_URL, rv.KEYRING
        rv.show_info = lambda *a, **k: calls.append(a) or {}
        rv.BR_URL, rv.KEYRING = up, keyring
        try:
            bad = rv.inspect_buildroot(ROOT, state, "2026.08.1", "2026.08.3", {FPR_X: "buildroot"}, [], lambda m: 0)
            gone = not os.path.exists(stale)
            good = rv.inspect_buildroot(ROOT, state, "2026.08.1", "2026.08.3", {fpr: "buildroot"}, [], lambda m: 0)
            unpacked = os.path.isfile(os.path.join(stale, "Makefile")) and "touch" not in open(
                os.path.join(stale, "Makefile")).read()
        finally:
            rv.show_info, rv.BR_URL, rv.KEYRING = real_show, real_url, real_kr
    return (not bad["tag_verified"] and bad["changes"] is None and "not unpacked" in bad["not_compared"] and gone
            and len(calls) == 1 and good["tag_verified"] and re_hex(good.get("tag_object")) and unpacked), \
        (bad, calls, good)


def re_hex(x):
    return bool(x) and len(x) == 40 and all(c in "0123456789abcdef" for c in x)


def versions_going_down_and_config_changes():
    """H2: a version going DOWN needs a person; L1: so does any change in the full .config."""
    down, p1 = rv.classify(base_review(buildroot={"changes": [{"name": "expat", "from": "2.11.0", "to": "2.9.0",
                                                               "licence_from": "MIT", "licence_to": "MIT"}]}))
    cfg, p2 = rv.classify(base_review(buildroot={"config_changes": {"lost": [], "changed": ['BR2_X ("1" -> "2")'],
                                                                    "added": []}}))
    cfg2, p3 = rv.classify(base_review(buildroot={"config_changes": {"lost": ["BR2_Y"], "changed": [], "added": []}}))
    same, _ = rv.classify(base_review(buildroot={"config_changes": {"lost": [], "changed": [],
                                                                    "added": ['BR2_GOPROXY="x"']}}))
    lost, changed, added = rv.config_changes({"BR2_A": "y", "BR2_B": "y", "BR2_V": '"1"', "BR2_DEFCONFIG": '"/a"',
                                              "BR2_EXTERNAL_OSYR_VERSION": '"v1"'},
                                             {"BR2_A": "y", "BR2_V": '"2"', "BR2_GOPROXY": '"x"', "BR2_DEFCONFIG": '"/b"',
                                              "BR2_EXTERNAL_OSYR_VERSION": '"v2"'})
    return (not any(s["kind"] == "buildroot" for s in down) and any("go DOWN" in p["why"] for p in p1)
            and not any(s["kind"] == "buildroot" for s in cfg) and any("BR2_X" in p["why"] for p in p2)
            and not any(s["kind"] == "buildroot" for s in cfg2) and any("BR2_Y" in p["why"] for p in p3)
            and any(s["kind"] == "buildroot" for s in same)
            and lost == ["BR2_B"] and changed == ['BR2_V ("1" -> "2")'] and added == ['BR2_GOPROXY="x"']), (p1, p2)


def every_hash_type_and_deleted_hashes():
    """L2: any hash type, removed lines and deleted .hash files count."""
    diff = ("diff --git a/package/expat/expat.hash b/package/expat/expat.hash\n--- a/package/expat/expat.hash\n"
            "+++ b/package/expat/expat.hash\n"
            f"-sha512  {'a' * 128}  expat-2.9.0.tar.xz\n+sha512  {'b' * 128}  expat-2.9.0.tar.xz\n"
            f"-sha256  {'c' * 64}  COPYING\n"
            "diff --git a/package/zlib/zlib.hash b/package/zlib/zlib.hash\n--- a/package/zlib/zlib.hash\n"
            "+++ /dev/null\n"
            f"-sha256  {'d' * 64}  zlib-1.3.tar.xz\n"
            "--- a/package/curl/curl.hash\n+++ b/package/curl/curl.hash\n"
            f"-sha256  {'e' * 64}  curl-8.1.tar.xz\n+sha256  {'f' * 64}  curl-8.2.tar.xz\n"
            "--- a/linux/linux.hash\n+++ b/linux/linux.hash\n"
            f"-sha256  {'1' * 64}  linux-6.18.55.tar.xz\n+sha256  {'2' * 64}  linux-6.18.60.tar.xz\n"
            f"-sha256  {'3' * 64}  linux-6.18.10.tar.xz\n")
    hc = rv.parse_hash_diff(diff)
    pkgs = [{"name": "expat", "version": "2.9.0"}, {"name": "zlib", "version": "1.3"}, {"name": "curl"},
            {"name": "linux", "version": "6.18.10"}]
    sus = rv.suspicious_hashes(hc, pkgs, [{"name": "curl", "from": "8.1", "to": "8.2"}])
    return (("expat", "expat-2.9.0.tar.xz", "changed") in hc and ("expat", "COPYING", "removed") in hc
            and ("zlib", "zlib-1.3.tar.xz", "removed") in hc and ("curl", "curl-8.1.tar.xz", "removed") in hc
            and sus == ["expat:COPYING (hash removed)", "expat:expat-2.9.0.tar.xz",
                        "linux:linux-6.18.10.tar.xz (hash removed)",       # (the version we build; 6.18.55 may go)
                        "zlib:zlib-1.3.tar.xz (hash removed)"]), (hc, sus)


def gpgv_output_only_signed_text():
    """L3: the kernel's list is read from gpgv's own --output, only with exit 0: text added around the signed part is
    never read."""
    with tempfile.TemporaryDirectory() as d:
        home, keyring, fpr = test_key(d)
        src = os.path.join(d, "sums")
        open(src, "w").write(f"{SHA}  linux-6.18.70.tar.xz\n")
        subprocess.run(["gpg", "--batch", "--yes", "--clearsign", "-u", fpr, src], env=dict(os.environ, GNUPGHOME=home),
                       check=True, capture_output=True)
        asc = src + ".asc"
        text = open(asc).read()
        open(asc, "w").write(text + f"{'2' * 64}  linux-6.18.71.tar.xz\n")
        st, verified = rv.gpgv_check(asc, None, keyring)
        bad = os.path.join(d, "bad.asc")
        open(bad, "w").write(text.replace(SHA, "1" * 64))
        st2, v2 = rv.gpgv_check(bad, None, keyring)
        st3, v3 = rv.gpgv_check(asc, None, os.path.join(d, "missing.gpg"))
    return (rv.signature_ok(st, {fpr: "kernel"}, "kernel")[0] and SHA in verified and "6.18.71" not in verified
            and v2 is None and (st3, v3) == ("", None)), (verified, v2)


def redirects_stay_on_https():
    """L4: a redirect to http (or anything not https) is refused."""
    import urllib.error
    import urllib.request
    h = rv.HttpsOnlyRedirect()
    req = urllib.request.Request("https://example.invalid/a")
    try:
        h.redirect_request(req, None, 302, "Found", {}, "http://example.invalid/b")
        refused = False
    except urllib.error.URLError:
        refused = True
    ok = h.redirect_request(req, None, 302, "Found", {}, "https://example.invalid/b")
    return refused and ok is not None and ok.full_url == "https://example.invalid/b"


def apply_buildroot_update_checks():
    """H2/L12: the update re-checks the tag in build/buildroot, requires the object the review verified and
    Buildroot's own BR2_VERSION after the checkout."""
    res = {}
    with tempfile.TemporaryDirectory() as d:
        home, keyring, fpr = test_key(d)
        up = fake_buildroot(d, home, fpr, versions=("2026.08.1", "2026.08.3", "2026.08.4"),
                            lie={"2026.08.4": "2026.08.9"})
        tree = os.path.join(d, "tree")
        os.makedirs(os.path.join(tree, "scripts", "weekly"))
        git("init", "-q", "-b", "main", cwd=tree)
        # (the job commits with this repository's identity: the machine may have none of its own)
        git("config", "user.name", "t", cwd=tree)
        git("config", "user.email", "t@example.invalid", cwd=tree)
        open(os.path.join(tree, "Makefile"), "w").write("BR_VERSION := 2026.08.1\n")
        open(os.path.join(tree, "scripts", "weekly", "trusted-signers.txt"), "w").write(f"{fpr} buildroot\n")
        git("add", ".", cwd=tree)
        git("commit", "-q", "-m", "base", cwd=tree)
        br = os.path.join(tree, "build", "buildroot")
        git("clone", "-q", "--branch", "2026.08.1", up, br)
        right = git("rev-parse", "refs/tags/2026.08.3", cwd=up)
        real_kr = wb.review_mod.KEYRING
        wb.review_mod.KEYRING = keyring
        try:
            for name, to, want in (("other-object", "2026.08.3", "f" * 40), ("lying-tree", "2026.08.4", None),
                                   ("good", "2026.08.3", right)):
                git("checkout", "-q", "-f", "main", cwd=tree)
                git("checkout", "-q", "--detach", "refs/tags/2026.08.1", cwd=br)
                job = quiet(wb.Job, job_args(tree, os.path.join(d, "state")))
                if want is None:
                    want = git("rev-parse", f"refs/tags/{to}", cwd=up)
                applied = quiet(job.apply_updates, [{"kind": "buildroot", "from": "2026.08.1", "to": to}],
                                {"buildroot": {"tag_object": want}})
                res[name] = (applied, job.r["needs_person"], job.br_tag(),
                             open(os.path.join(tree, "Makefile")).read())
        finally:
            wb.review_mod.KEYRING = real_kr
    o, li, g = res["other-object"], res["lying-tree"], res["good"]
    return (not o[0] and "not the one the review checked" in o[1][0]["why"] and o[2] == "2026.08.1"
            and "2026.08.1" in o[3]
            and not li[0] and "BR2_VERSION 2026.08.9" in li[1][0]["why"] and li[2] == "2026.08.1" and "2026.08.1" in li[3]
            and len(g[0]) == 1 and not g[1] and g[2] == "2026.08.3" and "BR_VERSION := 2026.08.3" in g[3]), res


def a_dead_run_is_reported_not_overwritten():
    """H3: the previous run's running.json or mark left while the lock is free: refused, 'the previous run died'
    mailed, the folder marked broken; nothing of the dead run's files overwritten."""
    out = []
    for leave in ("running", "marker"):
        with tempfile.TemporaryDirectory() as d:
            state, tree = os.path.join(d, "state"), os.path.join(d, "tree")
            os.makedirs(os.path.join(tree, "build"))
            os.makedirs(state)
            if leave == "running":
                json.dump({"start": "2026-12-27T23:00:00+01:00", "start_ts": 1, "touched": True},
                          open(os.path.join(state, "running.json"), "w"))
            else:
                open(os.path.join(tree, "build", wb.MARKER), "w").write("The weekly build runs: pid 1\n")
            job = quiet(wb.Job, job_args(tree, state))
            mails = []
            job.mail = lambda subj, body: mails.append((subj, body))
            rc = quiet(job.run)
            broken = json.load(open(os.path.join(state, "broken.json")))
            out.append((rc, mails, broken, os.path.exists(os.path.join(tree, "build", wb.MARKER)),
                        os.path.exists(os.path.join(state, "running.json"))))
    return all(rc == 3 and "NOT STARTED" in m[0][1] and "previous weekly run" in m[0][1] and "died" in m[0][1]
               and "died" in b["why"] and not mk and not rj for rc, m, b, mk, rj in out), out


def last_good_needs_a_passed_boot():
    """H3/M6: only a commit whose boot check passed (recorded, or published) is the last good one; the Buildroot
    versions must agree."""
    a, b, c = "a" * 40, "b" * 40, "c" * 40
    r1 = wb.choose_last_good(a, {"commit": a}, b)
    r2 = wb.choose_last_good(a, {"commit": c}, b)
    r3 = wb.choose_last_good(a, None, b)
    r4 = wb.choose_last_good(a, None, None)
    r5 = wb.choose_last_good(b, None, b)
    return (r1 == (a, None) and r2[0] == c and "did not boot-check" in r2[1] and r3[0] == b and r4[0] is None
            and r5 == (b, None)
            and wb.consistency("2026.08.1", "2026.08.1", "2026.08.1") is None
            and "disagree" in wb.consistency("2026.08.1", "2026.08.3", "2026.08.1")
            and "disagree" in wb.consistency("2026.08.1", "2026.08.1", "2026.08.3")
            and "records no" in wb.consistency(None, "2026.08.1", "2026.08.1")
            and wb.makefile_br("x\nBR_VERSION := 2026.08.1\n") == "2026.08.1"), (r2, r3, r4)


def image_records_its_buildroot():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "target", "etc"))
        open(os.path.join(d, "target", "etc", "os-release"), "w").write(
            'ID=buildroot\nNAME=OSYR\nVERSION="0.71.0"\nBUILDROOT_VERSION=2026.08.1\n')
        v = wb.folder_buildroot(d)
    post = open(os.path.join(ROOT, "board", "osyr", "post-build.sh")).read()
    return v == "2026.08.1" and 'echo "BUILDROOT_VERSION=$br"' in post, v


def log_and_finish_survive_a_full_disk():
    """H3: the report is mailed first, from memory, even when nothing can be written."""
    with tempfile.TemporaryDirectory() as d:
        tree = os.path.join(d, "tree")
        os.makedirs(os.path.join(tree, "build"))
        job = quiet(wb.Job, job_args(tree, os.path.join(d, "state")))

        class Full:
            def write(self, _):
                raise OSError(28, "No space left on device")

            def flush(self):
                raise OSError(28, "No space left on device")
        job.logf = Full()
        mails = []
        job.mail = lambda subj, body: mails.append(subj)
        real = wb.save_json, wb.write

        def full(*a, **k):
            raise OSError(28, "No space left on device")
        wb.save_json, wb.write = full, full
        try:
            job.r.update(outcome="rollback", folder_ok=False)
            rc = quiet(job.finish)
            quiet(job.log, "still alive")
        finally:
            wb.save_json, wb.write = real
    return rc == 2 and mails and "FAILED" in mails[0], (rc, mails)


def stopped_before_touching_puts_back():
    """M3: stopped before the folder changed: the tree and Buildroot are put back, the folder counts as fine. Stopped
    after: the report says in capitals that it is half built (L7)."""
    res = []
    for touched in (False, True):
        with tempfile.TemporaryDirectory() as d:
            tree = os.path.join(d, "tree")
            os.makedirs(os.path.join(tree, "build"))
            job = quiet(wb.Job, job_args(tree, os.path.join(d, "state")))
            calls = []

            def checks():
                job.touched_folder = touched
                raise wb.Stopped("SIGTERM")
            job.checks = checks
            job.put_back = lambda: calls.append("put_back") or True
            job.describe_state = lambda: "tree on main"
            job.mail = lambda subj, body: calls.append(body)
            rc = quiet(job.run)
            res.append((rc, calls, job.r.get("folder_ok"), os.path.exists(os.path.join(tree, "build", wb.MARKER))))
    (rc0, c0, ok0, m0), (rc1, c1, ok1, m1) = res
    return (c0[0] == "put_back" and ok0 is True and not m0 and "HALF BUILT" not in c0[1]
            and "put_back" not in c1 and ok1 is False and "THE FOLDER IS HALF BUILT" in c1[0] and rc1 == 2
            and not m1), res


def rollback_always_puts_back():
    """M4: building back that fails half way still puts the tree on main and Buildroot on main's version."""
    with tempfile.TemporaryDirectory() as d:
        tree = os.path.join(d, "tree")
        os.makedirs(os.path.join(tree, "build"))
        job = quiet(wb.Job, job_args(tree, os.path.join(d, "state")))
        job.r.update(last_good="a" * 40, last_good_buildroot="2026.08.1")
        calls = []
        job.git = lambda *a, **k: calls.append(a) or "x"
        job.br_tag = lambda: "2026.08.3"

        def boom(*a, **k):
            raise RuntimeError("disk full")
        job.build_folder = boom
        job.put_back = lambda: calls.append("put_back")
        try:
            quiet(job.rollback, "full")
            raised = False
        except RuntimeError:
            raised = True
    return raised and calls[-1] == "put_back" and job.r["folder_ok"] is False, calls


def subject_says_where_the_tree_is():
    """M5/L6: the subject and first line say the tree is left on the weekly branch, and NOT CHECKED."""
    r = {"date": "d", "outcome": "success", "branch": "weekly-20261227", "left_on_branch": True, "folder_ok": True,
         "run_dir": "/r"}
    u = dict(r, outcome="unchecked", boot={"ok": False, "not_run": "qemu", "summary": "not run: another QEMU"})
    s1, s2 = wb.subject_of(r), wb.subject_of(u)
    t1, t2 = wb.render_report(r), wb.render_report(u)
    return ("LEFT ON weekly-20261227" in s1 and "LEFT ON weekly-20261227" in t1.splitlines()[0]
            and "NOT CHECKED" in s2 and "NOT CHECKED" in t2 and "Boot check (firstboot,system,falken): NOT CHECKED" in t2
            and wb.subject_of(dict(r, left_on_branch=False)) == "[OSYR] Weekly build: built and booted"), (s1, s2, t2)


def boot_check_within_its_time():
    """M1/L6: no time left: not tried; another QEMU all along: not run, 'qemu'."""
    with tempfile.TemporaryDirectory() as d:
        tree = os.path.join(d, "tree")
        os.makedirs(os.path.join(tree, "build"))
        job = quiet(wb.Job, job_args(tree, os.path.join(d, "state")))
        ran = []
        job.run_logged = lambda *a, **k: ran.append(a) or (0, False)
        late = quiet(job.boot_check, budget=5 * 60)
        job.qemu_busy = lambda: ["QEMU runs: pid 1"]
        real_sleep, real_wait = wb.time.sleep, wb.QEMU_WAIT
        wb.time.sleep, wb.QEMU_WAIT = (lambda s: None), 0
        try:
            busy = quiet(job.boot_check, budget=60 * 60)
        finally:
            wb.time.sleep, wb.QEMU_WAIT = real_sleep, real_wait
    return late["not_run"] == "time" and busy["not_run"] == "qemu" and not ran, (late, busy)


def guard_for_publish_and_tests():
    """M2: scripts/weekly-guard.py blocks while the weekly lock is held or its mark is there, except for the run's own
    boot check (its token); publish.sh and tests/run.py call it."""
    g = load("weekly_guard", os.path.join(ROOT, "scripts", "weekly-guard.py"))
    with tempfile.TemporaryDirectory() as d:
        tree, state = os.path.join(d, "tree"), os.path.join(d, "state")
        os.makedirs(os.path.join(tree, "build"))
        free = g.blocked(tree, state)
        lock = wb.Lock(os.path.join(state, "lock"))
        lock.acquire("pid 5 since Sunday")
        held = g.blocked(tree, state)
        open(os.path.join(tree, "build", g.MARKER), "w").write("The weekly build runs: pid 5\ntoken: abc\n")
        own = g.blocked(tree, state, token="abc")
        other = g.blocked(tree, state, token="xyz")
        lock.release()
        dead = g.blocked(tree, state)
        os.unlink(os.path.join(tree, "build", g.MARKER))
        after = g.blocked(tree, state)
        rc = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "weekly-guard.py"), tree],
                            env=dict(os.environ, OSYR_WEEKLY_STATE=state)).returncode
    pub = open(os.path.join(ROOT, "scripts", "publish.sh")).read()
    run = open(os.path.join(ROOT, "tests", "run.py")).read()
    return (free is None and "pid 5 since Sunday" in held and own is None and other and "died" in dead
            and after is None and rc == 0 and 'scripts/weekly-guard.py" "$ROOT" || exit 1' in pub
            and '"weekly-guard.py"' in run
            and wb.MARKER == g.MARKER), (free, held, own, other, dead)


def broken_mark_and_clear():
    """M7: a finished build newer than the broken mark clears it; --clear-broken does too."""
    with tempfile.TemporaryDirectory() as d:
        tree, state = os.path.join(d, "tree"), os.path.join(d, "state")
        os.makedirs(os.path.join(tree, "build"))
        os.makedirs(state)
        json.dump({"date": "x", "since": 100, "why": "w"}, open(os.path.join(state, "broken.json"), "w"))
        rc = quiet(wb.main, ["--tree", tree, "--state", state, "--clear-broken"])
        gone = not os.path.exists(os.path.join(state, "broken.json"))
    return (wb.broken_cleared({"since": 100}, "abc", 200) and not wb.broken_cleared({"since": 100}, "abc", 50)
            and not wb.broken_cleared({"since": 100}, None, 200) and not wb.broken_cleared(None, "abc", 200)
            and rc == 0 and gone)


def linger_is_required():
    """L9."""
    real = wb.subprocess.run
    out = []
    for answer in ("no\n", "yes\n"):
        wb.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 0, answer, "")
        try:
            out.append(wb.linger_problem("someone"))
        finally:
            wb.subprocess.run = real
    return out[0] and "enable-linger someone" in out[0] and out[1] is None, out


def run_folders_are_unique():
    """L10: two runs in the same second never share a folder."""
    with tempfile.TemporaryDirectory() as d:
        tree = os.path.join(d, "tree")
        os.makedirs(os.path.join(tree, "build"))
        a = quiet(wb.Job, job_args(tree, os.path.join(d, "state")))
        real = wb.os.getpid
        wb.os.getpid = lambda: real() + 1
        try:
            b = quiet(wb.Job, job_args(tree, os.path.join(d, "state")))
        finally:
            wb.os.getpid = real
        c = quiet(wb.Job, job_args(tree, os.path.join(d, "state")))   # (same pid, maybe the same second)
        dirs = {a.run_dir, b.run_dir, c.run_dir}
    return len(dirs) == 3, dirs


def units_give_way():
    """L8: both services: NoNewPrivileges, Nice=10, IOSchedulingClass=idle."""
    u = os.path.join(ROOT, "scripts", "weekly")
    return all(all(x in open(os.path.join(u, n)).read() for x in ("NoNewPrivileges=yes", "Nice=10",
                                                                  "IOSchedulingClass=idle"))
               for n in ("osyr-weekly-build.service", "osyr-weekly-review.service"))


def the_browser_files_are_asked_for_before_a_build():
    """OSYR Browser's tarball and .json are not built here: in the download folder with their sha256, or on the server."""
    import hashlib
    with tempfile.TemporaryDirectory() as d:
        tree, dl = os.path.join(d, "tree"), os.path.join(d, "dl")
        for sub in ("configs", "package/osyr-browser"):
            os.makedirs(os.path.join(tree, sub))
        os.makedirs(os.path.join(dl, "osyr-browser"))
        conf = os.path.join(tree, "configs", wb.DEFCONFIG)
        names = ["osyr-browser-153.9.0esr-3.tar.xz", "osyr-browser-153.9.0esr-3.json"]
        open(conf, "w").write("BR2_PACKAGE_OSYR_BROWSER=y\n")
        open(os.path.join(tree, "package/osyr-browser/osyr-browser.mk"), "w").write(
            "OSYR_BROWSER_MOZILLA_VERSION = 153.9.0esr\nOSYR_BROWSER_RELEASE = 3\n"
            "OSYR_BROWSER_SITE = https://example.invalid/b\n")
        open(os.path.join(tree, "package/osyr-browser/osyr-browser.hash"), "w").write(
            "".join(f"sha256  {hashlib.sha256(n.encode()).hexdigest()}  {n}\n" for n in names))
        asked = []

        def server(up):
            return lambda url: asked.append(url) or up

        none = wb.browser_file_problems(tree, dl, reach=server(False))
        online = wb.browser_file_problems(tree, dl, reach=server(True))
        offline = wb.browser_file_problems(tree, dl, offline=True, reach=server(True))
        for n in names:
            open(os.path.join(dl, "osyr-browser", n), "w").write(n)
        del asked[:]
        present = wb.browser_file_problems(tree, dl, reach=server(False))
        quiet_ = not asked
        open(os.path.join(dl, "osyr-browser", names[0]), "w").write("another")
        wrong = wb.browser_file_problems(tree, dl, reach=server(False))
        open(conf, "w").write("# BR2_PACKAGE_OSYR_BROWSER is not set\n")
        off = wb.browser_file_problems(tree, dl, reach=server(False))
    real = wb.browser_file_problems(ROOT, os.path.join(d, "nothing"), reach=server(True))
    return (len(none) == 2 and "example.invalid/b/" + names[0] in none[0] and online == [] and len(offline) == 2
            and "offline" in offline[0] and present == [] and quiet_ and len(wrong) == 1
            and "another sha256" in wrong[0] and off == [] and real == []), (none, online, present, wrong, off, real)


# --- OSYR Browser in the Sunday build (all with fakes: no network, no container) ------------------------------------

PIN_MK = ("OSYR_BROWSER_MOZILLA_VERSION = 153.9.0esr\nOSYR_BROWSER_RELEASE = 3\n"
          "OSYR_BROWSER_SITE = https://example.invalid/b\n")


@contextlib.contextmanager
def patched(obj, **kw):
    old = {k: getattr(obj, k) for k in kw}
    try:
        for k, v in kw.items():
            setattr(obj, k, v)
        yield
    finally:
        for k, v in old.items():
            setattr(obj, k, v)


@contextlib.contextmanager
def env(**kw):
    old = dict(os.environ)
    try:
        for k, v in kw.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        yield
    finally:
        os.environ.clear()
        os.environ.update(old)


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def get(path):
    with open(path) as f:
        return f.read()


def browser_tree(d):
    """A git tree on main with the package, a recipe and its pinned .json in the download folder."""
    tree = os.path.join(d, "tree")
    put(os.path.join(tree, ".gitignore"), "/build/\n")
    put(os.path.join(tree, "Makefile"), "BR_VERSION := 2026.08.1\n")
    put(os.path.join(tree, "configs", wb.DEFCONFIG), "BR2_PACKAGE_OSYR_BROWSER=y\n")
    put(os.path.join(tree, "tests", "vm-checks.sh"), "#!/bin/sh\n# --- [other-browser] OSYR Browser ---\n")
    put(os.path.join(tree, "browser-build", "mozconfig"), "one\n")
    put(os.path.join(tree, "browser-build", "toolchains.lock"), '{"153.9.0esr": {}, "153.10.0esr": {}}\n')
    git("init", "-q", "-b", "main", cwd=tree)
    git("config", "user.name", "t", cwd=tree)
    git("config", "user.email", "t@example.invalid", cwd=tree)
    git("add", ".", cwd=tree)
    git("commit", "-q", "-m", "recipe", cwd=tree)
    recipe = git("rev-parse", "HEAD", cwd=tree)
    manifest = json.dumps({"version": "153.9.0esr", "recipe_commit": recipe})
    put(os.path.join(tree, "build", "buildroot", "dl", "osyr-browser", "osyr-browser-153.9.0esr-3.json"), manifest)
    put(os.path.join(tree, "build", "buildroot", "dl", "osyr-browser", "osyr-browser-153.9.0esr-3.tar.xz"), "old")
    put(os.path.join(tree, "package", "osyr-browser", "osyr-browser.mk"), PIN_MK)
    put(os.path.join(tree, "package", "osyr-browser", "osyr-browser.hash"),
        f"# pins\nsha256  {hashlib.sha256(b'old').hexdigest()}  osyr-browser-153.9.0esr-3.tar.xz\n"
        f"sha256  {hashlib.sha256(manifest.encode()).hexdigest()}  osyr-browser-153.9.0esr-3.json\n"
        f"sha256  {'a' * 64}  SOURCE.txt\n")
    git("add", "package", cwd=tree)
    git("commit", "-q", "-m", "package", cwd=tree)
    return tree


def fake_release(work, version, n, recipe="", over=()):
    """A release as build.sh leaves it: clean, of `recipe`, unless `over` says otherwise (None: the key is absent)."""
    name = f"osyr-browser-{version}-{n}"
    put(os.path.join(work, "out", name + ".tar.xz"), "new " + name)
    data = dict({"version": version, "file": name + ".tar.xz", "mozilla_signature_date": "2026-12-20T10:00:00Z",
                 "recipe_commit": recipe, "incremental": False, "pgo_lto": False}, **dict(over))
    put(os.path.join(work, "out", name + ".json"), json.dumps({k: v for k, v in data.items() if v is not None}))


def browser_classes():
    def c(**kw):
        b = {"current": "153.9.0esr-3", "version": "153.9.0esr", "esr": "153.10.0esr", "locked": True,
             "recipe_changed": []}
        b.update(kw)
        return rv.classify(base_review(buildroot={"point": None}, kernel={"newest": "6.18.10"}, browser=None)
                           | {"browser": b})
    point, p0 = c()
    series, p1 = c(esr="166.0.0esr")
    recipe, _ = c(esr="153.9.0esr", recipe_changed=["browser-build/mozconfig"])
    same = c(esr="153.9.0esr")
    older = c(esr="153.8.0esr")
    offline = c(esr=None, recipe_changed=["x"])
    unlocked, _ = c(locked=False)
    r = dict(base_review(), date="d", safe=unlocked, needs_person=[])
    text = rv.render_text(r)
    return (point == [{"kind": "browser", "from": "153.9.0esr-3", "to": "153.10.0esr",
                       "due": "a new ESR of the same series"}] and not p0
            and not series and p1[0]["kind"] == "browser" and "new ESR series" in p1[0]["why"]
            and recipe[0]["to"] == "153.9.0esr" and "mozconfig" in recipe[0]["due"]
            and same == older == offline == ([], [])
            and "UPDATE_LOCK=1" in unlocked[0]["note"] and "UPDATE_LOCK=1" in text), (point, series, p1, unlocked)


def browser_review_state():
    with tempfile.TemporaryDirectory() as d:
        tree, state = browser_tree(d), os.path.join(d, "state")
        os.makedirs(state)
        dl = os.path.join(tree, "build", "buildroot", "dl")
        net, nc = rv.Net(offline=True), []
        day = datetime.date(2026, 12, 22)
        look = lambda esr, today=day, folder=dl, n=net: rv.browser_state(tree, state, folder, esr, n, nc, today)
        same = look("153.9.0esr")
        put(os.path.join(tree, "browser-build", "README.md"), "words\n")
        git("add", ".", cwd=tree)
        git("commit", "-q", "-m", "docs", cwd=tree)
        readme = look("153.9.0esr")
        put(os.path.join(tree, "browser-build", "build.sh"), "driver\n")
        git("add", ".", cwd=tree)
        git("commit", "-q", "-m", "driver", cwd=tree)
        driver = look("153.9.0esr")
        put(os.path.join(tree, "browser-build", "mozconfig"), "two\n")
        git("add", ".", cwd=tree)
        git("commit", "-q", "-m", "fix", cwd=tree)
        changed = look("153.9.0esr")
        first = look("153.10.0esr")
        again = look("153.10.0esr", today=day + datetime.timedelta(days=4))
        quiet_so_far = not nc
        body = get(os.path.join(dl, "osyr-browser", "osyr-browser-153.9.0esr-3.json")).encode()

        class Server:
            def get(self, url, binary=False):
                return body if url == "https://example.invalid/b/osyr-browser-153.9.0esr-3.json" else None
        served = look("153.9.0esr", folder=os.path.join(d, "none"), n=Server())
        look("153.9.0esr", folder=os.path.join(d, "none"))
        missing = list(nc)
        put(os.path.join(dl, "osyr-browser", "osyr-browser-153.9.0esr-3.json"), "{}")
        del nc[:]
        look("153.9.0esr")
        wrong = list(nc)
        gone = rv.recipe_changes(tree, "f" * 40)
        dirty = rv.recipe_changes(tree, git("rev-parse", "HEAD", cwd=tree) + "+changes")
        none = rv.browser_state(d, state, dl, "153.9.0esr", net, nc)
    return (same["recipe_changed"] == [] and readme["recipe_changed"] == []
            and changed["recipe_changed"] == ["browser-build/mozconfig"] and served["recipe_changed"]
            and quiet_so_far and first["first_seen"] == again["first_seen"] == "2026-12-22" and first["unnamed"]
            and first["locked"] and "neither" in missing[0] and "pinned sha256" in wrong[0]
            and gone[0] is None and "not in this repository" in gone[1] and dirty[0] == ["(the pinned release was built from uncommitted changes)"] and driver["recipe_changed"] == []
            and none is None), \
        (same, driver, readme, changed, first, again, missing, wrong, gone, dirty)


def browser_esr_is_mailed_once():
    with tempfile.TemporaryDirectory() as d:
        state = os.path.join(d, "state")
        os.makedirs(state)
        rv.seen_save(state, {"153.10.0esr": {"first_seen": "2026-12-29", "named": False}})

        def fake_review(*a, **k):
            named = rv.seen_load(state)["153.10.0esr"]["named"]
            return dict(base_review(), date="d", needs_person=[], safe=[{"kind": "browser", "from": "153.9.0esr-3", "to": "153.10.0esr"}],
                        browser={"esr": "153.10.0esr", "current": "153.9.0esr-3", "first_seen": "2026-12-29",
                                 "unnamed": not named})
        mails = []
        argv = ["--state", state, "--tree", d, "--mail-on-change"]
        with patched(rv, review=fake_review, mail_news=lambda items, text: bool(items) and not mails.append(items)):
            quiet(rv.main, argv)
            quiet(rv.main, argv)
    return (len(mails) == 1 and mails[0] == ["Mozilla's Firefox ESR 153.10.0esr is out, first seen 2026-12-29 (OSYR "
                                            "Browser has 153.9.0esr-3)"]), mails


def browser_container_checks():
    def run(answers):
        def f(cmd, **k):
            rc, out = answers[cmd[1]]
            return subprocess.CompletedProcess(cmd, rc, out, out)
        return f
    good = {"info": (0, "true\n"), "unshare": (0, "0 1000 1\n1 165536 65536\n")}
    has = lambda x: "/usr/bin/" + x
    with tempfile.TemporaryDirectory() as d:
        nnp = os.path.join(d, "status")
        put(nnp, "Name:\tx\nNoNewPrivs:\t1\n")
        free = os.path.join(d, "none")
        p = lambda setting="podman", a=good, which=has, st=free: wb.container_problem(setting, run(a), which, st)
        ok = p()
        missing = p(which=lambda x: None)
        sudo = [p("sudo docker"), p("/usr/bin/doas podman"), p("env sudo podman")]
        empty = p("")
        rootful = p(a=dict(good, info=(0, "false\n")))
        one = p(a=dict(good, unshare=(0, "0 1000 1\n")))
        broken = p(a=dict(good, info=(125, "newuidmap: not permitted")), st=nnp)
        docker = p("docker", a={"info": (0, "[name=seccomp]")})
        rootless_docker = p("docker", a={"info": (0, "[name=seccomp name=rootless]")})
    return (ok is None and "not installed" in missing and all("never uses sudo" in x for x in sudo)
            and "empty" in empty and "not rootless" in rootful and "subordinate" in one
            and "newuidmap: not permitted" in broken and "NoNewPrivileges" in broken and "not rootless" in docker
            and rootless_docker is None), (ok, missing, sudo, rootful, one, broken, docker)


def browser_pins_and_output():
    pkg = os.path.join(ROOT, "package", "osyr-browser")
    mk, hs = get(os.path.join(pkg, "osyr-browser.mk")), get(os.path.join(pkg, "osyr-browser.hash"))
    m2, h2 = wb.edit_browser_pins(mk, hs, "153.10.0esr", 4, "1" * 64, "2" * 64)
    errors = 0
    for args in (("153.10.0", 4, "1" * 64, "2" * 64), ("153.10.0esr", "4; x", "1" * 64, "2" * 64),
                 ("153.10.0esr", 4, "x", "2" * 64)):
        try:
            wb.edit_browser_pins(mk, hs, *args)
        except ValueError:
            errors += 1
    with tempfile.TemporaryDirectory() as d:
        none = wb.browser_output(d, "153.10.0esr", 3)
        for n in (2, 4, 11):
            fake_release(d, "153.10.0esr", n)
        put(os.path.join(d, "out", "osyr-browser-153.10.0esr-12.tar.xz"), "no json")
        fake_release(d, "153.9.0esr", 20)
        best = wb.browser_output(d, "153.10.0esr", 3)
        old = wb.browser_output(d, "153.10.0esr", 12)
    return (rv.browser_pin(m2)[:2] == ("153.10.0esr", "4")
            and f"sha256  {'1' * 64}  osyr-browser-153.10.0esr-4.tar.xz\n" in h2
            and f"sha256  {'2' * 64}  osyr-browser-153.10.0esr-4.json\n" in h2 and "153.9.0" not in h2
            and h2.count("\n") == hs.count("\n") and "SOURCE.txt" in h2 and errors == 3 and none is None
            and best[0] == 11 and old is None), (h2, best, old)


def browser_boot_part_and_waiting():
    with tempfile.TemporaryDirectory() as d:
        tree = browser_tree(d)
        with_ = wb.boot_parts(tree)
        put(os.path.join(tree, "tests", "vm-checks.sh"), "#!/bin/sh\n")
        no_section = wb.boot_parts(tree)
        put(os.path.join(tree, "tests", "vm-checks.sh"), "#!/bin/sh\n# --- [other-browser] x\n")
        put(os.path.join(tree, "configs", wb.DEFCONFIG), "BR2_x86_64=y\n")
        no_package = wb.boot_parts(tree)
    day = datetime.date(2027, 1, 3)
    seen = {"153.10.0esr": {"first_seen": "2026-12-22"}, "153.11.0esr": {"first_seen": "2027-01-01"}}
    a = wb.waiting_days(seen, "153.9.0esr", day)
    b = wb.waiting_days(seen, "153.10.0esr", day)
    c = wb.waiting_days(seen, "153.11.0esr", day)
    signed = wb.waiting_days(seen, "153.10.0esr", day, ("153.11.0esr", "2026-12-30T01:00:00Z"))
    return (wb.boot_parts(ROOT) == with_ == "firstboot,system,falken,other-browser"
            and no_section == no_package == wb.BOOT_ONLY and a == ("153.11.0esr", 12, "2026-12-22")
            and b == ("153.11.0esr", 2, "2027-01-01") and c is None and signed == ("153.11.0esr", 4, "2026-12-30")), \
        (with_, no_section, a, b, c, signed)


class Sunday:
    """A whole weekly run over browser_tree with everything outside faked: the review, the unit (browser_step runs
    here), the container tool, build.sh, the image build and the boot. build: "ok", "bad" or "stopped" (the last two
    leave a complete release behind all the same)."""

    def __init__(self, d, build="ok", image_ok=True, boot_ok=True, problem=None, no_unit=None, base=(),
                 lead_hours=48, note=None, manifest=None, meanwhile=None, during_image=None, unit=None, free=500):
        self.d, self.tree = d, browser_tree(d)
        self.main = git("rev-parse", "HEAD", cwd=self.tree)
        self.work, self.state = os.path.join(d, "work"), os.path.join(d, "state")
        self.calls, self.tool_calls, self.builds, self.mails, self.stopped_unit = [], [], [], [], []
        deadline = (datetime.datetime.now().astimezone() + datetime.timedelta(hours=lead_hours)).isoformat()
        self.job = job = quiet(wb.Job, job_args(self.tree, self.state, deadline=deadline))
        item = {"kind": "browser", "from": "153.9.0esr-3", "to": "153.10.0esr", "due": "x"}
        if note:
            item["note"] = note

        def checks():
            job.r.update(last_good=self.main, last_good_buildroot="2026.08.1", last_good_note=None)
            return []

        def run(cmd, env=None, **kw):
            if not cmd[0].endswith("build.sh"):
                self.tool_calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, "", "")
            self.calls.append((cmd, env, git("rev-parse", "HEAD", cwd=self.tree)))
            fake_release(self.work, cmd[1], int(env["RELEASE_AFTER"]) + 1, self.main, manifest or {})
            if meanwhile:
                meanwhile(self.tree)
            return subprocess.CompletedProcess(cmd, 1 if build == "bad" else 0)

        def run_logged(cmd, logname, env=None, cut=None, timeout=None):
            assert cmd == ["systemctl", "--user", "start", "--wait", wb.BROWSER_UNIT], cmd
            rc = wb.browser_step(self.tree, self.state, problem_of=lambda tool: problem, run=run)
            if unit:     # (what the unit left and how it ended, instead of what browser_step did)
                rc = unit(os.path.join(self.state, wb.BROWSER_RESULT), job.token)
            return rc, build == "stopped"

        def build_folder(mode, base_commit, cut=None, logname="build.log"):
            mk = get(os.path.join(self.tree, "package", "osyr-browser", "osyr-browser.mk"))
            self.builds.append((mode, "-".join(rv.browser_pin(mk)[:2])))
            if during_image and len(self.builds) == 1:
                during_image(self.tree)
            ok = image_ok or len(self.builds) > 1
            return {"mode": mode, "ok": ok, "rc": 0 if ok else 2, "minutes": 1}
        job.checks, job.run_logged, job.build_folder = checks, run_logged, build_folder
        job.boot_check = lambda *a, **k: {"ok": boot_ok or len(self.builds) > 1, "rc": 0, "parts": "p"}
        job.record_good = lambda: None
        job.mail = lambda subj, body: self.mails.append(body)
        job.br_tag = lambda: "2026.08.1"
        job.stop_browser_unit = lambda: self.stopped_unit.append(job.unit_running)
        rev = {"safe": [item, *base], "needs_person": [], "browser": {"current": "153.9.0esr-3"}}
        os.makedirs(self.state, exist_ok=True)
        rv.seen_save(self.state, {"153.10.0esr": {"first_seen": "2026-12-20"}})
        with patched(wb, browser_unit_problem=lambda *a, **k: no_unit, read_procs=lambda: [],
                     RELEASES=os.path.join(d, "releases")), \
                patched(wb.review_mod, review=lambda *a, **k: rev, free_gb=lambda p: free), \
                env(OSYR_BROWSER_WORK=self.work, BR2_DL_DIR=None, OSYR_BROWSER_CONTAINER=None, UPDATE_LOCK="1"):
            self.rc = quiet(job.run)
        self.report = self.mails[-1]
        self.first = self.report.splitlines()[0]
        self.branch = git("branch", "--show-current", cwd=self.tree)

    def pinned(self):
        return get(os.path.join(self.tree, "package", "osyr-browser", "osyr-browser.mk"))


def browser_built_then_image():
    with tempfile.TemporaryDirectory() as d:
        s = Sunday(d)
        cmd, e, head = s.calls[0]
        dl = os.path.join(s.tree, "build", "buildroot", "dl", "osyr-browser")
        files = sorted(os.listdir(dl))
        hs = get(os.path.join(s.tree, "package", "osyr-browser", "osyr-browser.hash"))
        clean = git("status", "--porcelain", cwd=s.tree)
        subject = git("log", "-1", "--format=%s", cwd=s.tree)
    return (s.rc == 0 and len(s.calls) == 1 and cmd[0].endswith("browser-build/build.sh") and cmd[1] == "153.10.0esr"
            and e["DOCKER"] == "podman" and e["RELEASE_AFTER"] == "3" and "UPDATE_LOCK" not in e and head == s.main
            and s.tool_calls == [["podman", "rm", "-f", "osyr-browser-build"]]      # (a left-over, by its name only)
            and s.builds == [("incremental", "153.10.0esr-4")]                     # (never from scratch for it)
            and len(files) == 4 and "osyr-browser-153.10.0esr-4.tar.xz" in files
            and hashlib.sha256(b"new osyr-browser-153.10.0esr-4").hexdigest() in hs and not clean
            and subject == "weekly: OSYR Browser 153.10.0esr-4" and s.branch.startswith("weekly-")
            and "NOT BUILT" not in s.first and "Browser build (153.10.0esr-4): built" in s.report
            and "published none of ours" in s.report and "waiting" in s.report), (s.report, s.builds, files, s.branch)


def buildroot_applied(job, safe, review):
    job.git("checkout", "-q", "-b", "weekly-x")
    job.r["branch"] = "weekly-x"
    return safe


def browser_failures_keep_the_previous_one():
    out = {}
    br = {"kind": "buildroot", "from": "2026.08.1", "to": "2026.08.3"}
    cases = {"failed": {"build": "bad"}, "stopped": {"build": "stopped"},
             "no-lock": {"note": "toolchains.lock has no entry"}, "no-time": {"base": (br,), "lead_hours": 8}}
    for name, kw in cases.items():
        with tempfile.TemporaryDirectory() as d:
            if kw.get("base"):
                with patched(wb.Job, apply_updates=buildroot_applied):
                    s = Sunday(d, **kw)
            else:
                s = Sunday(d, **kw)
            out[name] = (s.rc, s.first, s.builds, len(s.calls), s.branch, s.job.r["browser"]["why"],
                         True in s.stopped_unit, s.pinned() == PIN_MK)
    ran = {"failed": 1, "stopped": 1, "no-lock": 0, "no-time": 0}
    return (all(v[0] == 0 and "THE BROWSER WAS NOT BUILT" in v[1] and v[7]
                and v[2] == [("full" if k == "no-time" else "incremental", "153.9.0esr-3")]
                and v[3] == ran[k] for k, v in out.items())
            and out["failed"][4] == "main" and out["stopped"][6] and not out["failed"][6]
            and "stopped at" in out["stopped"][5] and "no time" in out["no-time"][5]
            and "from scratch" in out["no-time"][5]), out


def browser_needs_the_units_own_answer_and_the_disk():
    def left(token, rc):
        def f(path, mine):
            put(path, json.dumps({"token": token or mine, "status": "ran", "rc": 0}))
            return rc
        return f
    out = {}
    for name, kw in (("stale", {"unit": left("old", 0)}), ("unit-failed", {"unit": left(None, 1)}),
                     ("disk", {"free": 40})):
        with tempfile.TemporaryDirectory() as d:
            s = Sunday(d, **kw)
            out[name] = (s.job.r["browser"]["status"], s.job.r["browser"]["why"], s.pinned() == PIN_MK)
    return (out["stale"][0] == out["unit-failed"][0] == "failed" and "no result" in out["stale"][1]
            and "no result" in out["unit-failed"][1] and out["disk"][0] == "skipped" and "GB free" in out["disk"][1]
            and all(v[2] for v in out.values())), out


def browser_package_edits_and_the_way_back_to_main():
    """A person's edit in package/osyr-browser is left alone; put_back keeps tracked changes before forcing."""
    def apply(job, safe, review):
        job.git("checkout", "-q", "-b", "weekly-x", "main")
        job.r["branch"] = "weekly-x"
        with open(os.path.join(job.tree, "package", "osyr-browser", "osyr-browser.mk"), "a") as f:
            f.write("# person\n")
        return []
    with tempfile.TemporaryDirectory() as d:
        with patched(wb.Job, apply_updates=apply):
            s = Sunday(d)
        files = git("log", "--all", "-p", "--format=", cwd=s.tree)
        stash = git("stash", "list", cwd=s.tree)
        mk = s.pinned() + (git("stash", "show", "-p", cwd=s.tree) if stash else "")
        ok1 = "# person" in mk and "+# person" not in files and s.builds == [("incremental", "153.9.0esr-3")]
    with tempfile.TemporaryDirectory() as d:
        tree = browser_tree(d)
        git("checkout", "-q", "-b", "weekly-x", cwd=tree)
        put(os.path.join(tree, "Makefile"), "BR_VERSION := 2026.08.1\n# person\n")
        job = quiet(wb.Job, job_args(tree, os.path.join(d, "state")))
        job.br_tag = lambda: "2026.08.1"
        quiet(job.put_back)
        stash2 = git("stash", "show", "-p", cwd=tree) if git("stash", "list", cwd=tree) else ""
        ok2 = "# person" in stash2 and git("branch", "--show-current", cwd=tree) == "main"
    return ok1 and ok2, (ok1, ok2, s.report, stash2)


def browser_step_not_available_is_no_alarm():
    out = []
    for kw in ({"no_unit": "no rootless container tool (podman is not installed)"},
               {"problem": "podman cannot run without root: x"}):
        with tempfile.TemporaryDirectory() as d:
            s = Sunday(d, **kw)
            out.append((s.rc, s.report, s.builds, len(s.calls)))
    return all(rc == 0 and "NOT BUILT" not in text and b == [("incremental", "153.9.0esr-3")] and n == 0
               and text.count("Browser step not available: no rootless container tool") == 1
               and "Browser build (" not in text and "waiting" in text for rc, text, b, n in out), out


def browser_only_a_clean_release_is_pinned():
    out = {}
    for name, over in (("other-commit", {"recipe_commit": "0" * 40}), ("dirty", {"recipe_commit": "+changes"}),
                       ("no-commit", {"recipe_commit": None}), ("incremental", {"incremental": True}),
                       ("incremental-unsaid", {"incremental": None}), ("pgo", {"pgo_lto": True}),
                       ("version", {"version": "153.9.0esr"}), ("file", {"file": "x.tar.xz"})):
        with tempfile.TemporaryDirectory() as d:
            if name == "dirty":
                over = {"recipe_commit": git("rev-parse", "HEAD", cwd=browser_tree(os.path.join(d, "x"))) + "+changes"}
            s = Sunday(d, manifest=over)
            why = s.job.r["browser"]["why"]
            out[name] = (s.job.r["browser"]["status"], s.pinned() == PIN_MK, s.builds, "not a clean release" in why, why)
    m = {"version": "1.0esr", "file": "f", "recipe_commit": "a" * 40, "incremental": False, "pgo_lto": False}
    unit = (wb.manifest_problem(m, "1.0esr", "f", "a" * 40) is None
            and wb.manifest_problem(dict(m, recipe_commit="a" * 40 + "+changes"), "1.0esr", "f", "a" * 40)
            and wb.manifest_problem(None, "1.0esr", "f", "a" * 40))
    return unit and all(v[:4] == ("failed", True, [("incremental", "153.9.0esr-3")], True) for v in out.values()), out


def browser_never_touches_a_persons_work():
    def staged(tree):
        put(os.path.join(tree, "person.txt"), "staged work")
        git("add", "person.txt", cwd=tree)

    def unstaged(tree):
        put(os.path.join(tree, "Makefile"), "BR_VERSION := 2026.08.1\n# person\n")

    def committed(tree):
        put(os.path.join(tree, "mine"), "x")
        git("add", "mine", cwd=tree)
        git("commit", "-q", "-m", "person", cwd=tree)

    def switched(tree):
        git("checkout", "-q", "-b", "person-branch", cwd=tree)
    out = {}
    for name, act in (("staged", staged), ("unstaged", unstaged), ("moved", committed), ("branch", switched)):
        with tempfile.TemporaryDirectory() as d:
            seen = {}

            def meanwhile(tree, act=act):
                act(tree)
                seen.update(head=git("rev-parse", "HEAD", cwd=tree), status=git("status", "--porcelain", cwd=tree),
                            branch=git("branch", "--show-current", cwd=tree))
            s = Sunday(d, meanwhile=meanwhile)
            now = {"head": git("rev-parse", "HEAD", cwd=s.tree), "status": git("status", "--porcelain", cwd=s.tree),
                   "branch": s.branch}
            out[name] = (s.rc == 3 and now == seen and not s.builds and "nothing in it was touched" in s.report
                         and "153.10.0esr-4 was built" in s.report and os.path.join(d, "work", "out") in s.report
                         and os.path.isfile(os.path.join(d, "work", "out", "osyr-browser-153.10.0esr-4.tar.xz"))
                         and not git("branch", "--list", "weekly-*", cwd=s.tree), now, s.report)
    return all(v[0] for v in out.values()), out


def browser_commit_and_its_undoing_keep_to_their_folder():
    """Work that appears after the look (while the updates are applied) is neither committed nor lost."""
    def apply(job, safe, review):
        job.git("checkout", "-q", "-b", "weekly-x", "main")
        job.r["branch"] = "weekly-x"
        put(os.path.join(job.tree, "person.txt"), "staged work")
        put(os.path.join(job.tree, "Makefile"), "BR_VERSION := 2026.08.1\n# person\n")
        git("add", "person.txt", cwd=job.tree)
        return []
    out = []
    for refuse in (False, True):
        with tempfile.TemporaryDirectory() as d:
            patches = {"browser_file_problems": lambda *a, **k: ["no"]} if refuse else {}
            with patched(wb.Job, apply_updates=apply), patched(wb, **patches):
                s = Sunday(d)
            files = git("log", "--all", "--name-only", "--format=", cwd=s.tree).split()
            stash = git("stash", "list", cwd=s.tree)
            kept = os.path.join(s.tree, "person.txt")
            where = get(kept) if os.path.exists(kept) else git("show", "stash@{0}:person.txt", cwd=s.tree)
            edit = get(os.path.join(s.tree, "Makefile")) + (git("stash", "show", "-p", cwd=s.tree) if stash else "")
            out.append(("person.txt" not in files and "Makefile" in files and where == "staged work"
                        and "# person" in edit and (not refuse or s.builds == [("incremental", "153.9.0esr-3")]),
                        files, stash, s.report))
    return all(x[0] for x in out), out


def browser_refused_late_names_it_and_building_back_keeps_work():
    with tempfile.TemporaryDirectory() as d:
        looks = []
        with patched(wb, busy_reasons=lambda *a, **k: looks.append(1) or ["QEMU runs: pid 1"]):
            late = Sunday(d)
    with tempfile.TemporaryDirectory() as d:
        s = Sunday(d, boot_ok=False,
                   during_image=lambda tree: put(os.path.join(tree, "Makefile"), "BR_VERSION := 2026.08.1\n# person\n"))
        stash = git("stash", "show", "-p", cwd=s.tree) if git("stash", "list", cwd=s.tree) else ""
    return (late.rc == 3 and "153.10.0esr-4 was built in this run" in late.report and "# person" in stash
            and "git stash apply" in s.report), (late.report, stash, s.report)


def browser_building_back_never_rebuilds_it():
    with tempfile.TemporaryDirectory() as d:
        s = Sunday(d, boot_ok=False)
        old = os.path.isfile(os.path.join(s.tree, "build", "buildroot", "dl", "osyr-browser",
                                          "osyr-browser-153.9.0esr-3.tar.xz"))
    return (s.rc == 1 and len(s.calls) == 1 and s.builds == [("incremental", "153.10.0esr-4"),
                                                             ("incremental", "153.9.0esr-3")]
            and old and s.branch == "main"), (s.rc, s.builds, s.report)


def browser_step_takes_only_a_checked_request():
    with tempfile.TemporaryDirectory() as d:
        state, ran = os.path.join(d, "state"), []
        os.makedirs(state)

        def run(cmd, **kw):
            ran.append((cmd, kw.get("env")))
            return subprocess.CompletedProcess(cmd, 0)
        codes = []
        for req in (None, {"version": "1.0esr; id", "release_after": 1}, {"version": "153.9.0esr\n", "release_after": 1},
                    {"version": "\u0661\u0665\u0663.0esr", "release_after": 1},
                    {"version": "153.9.0esr", "release_after": "1"}):
            put(os.path.join(state, wb.BROWSER_REQUEST), json.dumps(req))
            with env(OSYR_BROWSER_WORK=os.path.join(d, "w")):
                codes.append(quiet(wb.browser_step, d, state, lambda t: None, run))
        refused = not ran
        put(os.path.join(state, wb.BROWSER_REQUEST),
            json.dumps({"version": "153.9.0esr", "release_after": 3, "token": "t", "tool": "sudo docker"}))
        with env(OSYR_BROWSER_WORK=os.path.join(d, "w"), OSYR_BROWSER_CONTAINER=None, PGO="1", KEEP_OBJ="1"):
            quiet(wb.browser_step, d, state, lambda t: None, run)
        res = json.load(open(os.path.join(state, wb.BROWSER_RESULT)))
    e = ran[1][1]
    return (codes == [1] * 5 and refused and res == {"token": "t", "status": "ran", "rc": 0}
            and ran[0][0] == ["podman", "rm", "-f", "osyr-browser-build"] and e["DOCKER"] == "podman"
            and "PGO" not in e and "KEEP_OBJ" not in e), (codes, ran, res)


def browser_unit_and_its_absence():
    u = os.path.join(ROOT, "scripts", "weekly")
    text = get(os.path.join(u, "osyr-weekly-browser.service"))
    keys = [x.split("=")[0] for x in text.splitlines() if "=" in x and not x.startswith("#")]
    build = get(os.path.join(u, "osyr-weekly-build.service"))
    have = lambda x: "/usr/bin/" + x
    say = lambda rc: (lambda cmd, **k: subprocess.CompletedProcess(cmd, rc, "", ""))
    with env(OSYR_BROWSER_CONTAINER=None):
        ok = wb.browser_unit_problem(say(0), have)
        no_unit = wb.browser_unit_problem(say(1), have)
        no_tool = wb.browser_unit_problem(say(0), lambda x: None)
    doc = get(os.path.join(ROOT, "docs", "WEEKLY-BUILD.md"))
    return ("\nNoNewPrivileges=yes\n" in build and "NoNewPrivileges" not in keys and "Nice" in keys
            and "IOSchedulingClass" in keys and "PartOf=osyr-weekly-build.service" in text
            and "weekly-build.py --browser-step\n" in text and "weekly-build.py --browser-cleanup\n" in text
            and ok is None and "is not installed" in no_unit and "no rootless container tool" in no_tool
            and "osyr-weekly-browser.service" in doc), (keys, ok, no_unit, no_tool)


def browser_work_folder_keeps_two_releases():
    with tempfile.TemporaryDirectory() as d:
        work = os.path.join(d, "work")
        for v, n in (("153.8.0esr", 1), ("153.9.0esr", 2), ("153.9.0esr", 3), ("153.10.0esr", 4)):
            fake_release(work, v, n)
            put(os.path.join(work, "out", f"osyr-browser-{v}-{n}.checks", "c"), "x")
        for sub in ("dl/153.8.0esr", "dl/153.9.0esr", "dl/153.10.0esr", "src/153.8.0esr", "src/153.10.0esr",
                    "src/l10n", "src/stage.abc", "result.xyz", "cache", "out-dev"):
            put(os.path.join(work, sub, "f"), "x")
        put(os.path.join(d, "outside", "f"), "x")
        os.symlink(os.path.join(d, "outside"), os.path.join(work, "src", "153.7.0esr"))
        put(os.path.join(work, "out", "person.txt"), "x")
        wb.prune_work(work)
        out = sorted({x.split(".tar")[0].split(".json")[0].split(".checks")[0] for x in os.listdir(work + "/out")})
        left = sorted(os.listdir(work + "/dl")), sorted(os.listdir(work + "/src")), sorted(os.listdir(work))
        outside = os.path.isfile(os.path.join(d, "outside", "f"))
    return (out == ["osyr-browser-153.10.0esr-4", "osyr-browser-153.9.0esr-3", "person.txt"]
            and left == (["153.10.0esr", "153.9.0esr"], ["153.10.0esr", "l10n"],
                         ["cache", "dl", "out", "out-dev", "src"]) and outside), (out, left)


def browser_refused_by_the_preflight_is_undone():
    with tempfile.TemporaryDirectory() as d:
        with patched(wb, browser_file_problems=lambda *a, **k: ["OSYR Browser: not there"]):
            s = Sunday(d)
        head_mk = get(os.path.join(s.tree, "package", "osyr-browser", "osyr-browser.mk"))
        clean = git("status", "--porcelain", cwd=s.tree)
    return (s.builds == [("incremental", "153.9.0esr-3")] and head_mk == PIN_MK and not clean and s.branch == "main"
            and "THE BROWSER WAS NOT BUILT" in s.first and "could not be put" in s.report), (s.report, s.builds)


def browser_recipe_takes_the_tool_and_number():
    """build.sh with a fake container tool: OSYR_BROWSER_CONTAINER, DOCKER first, RELEASE_AFTER; nothing is run."""
    build = os.path.join(ROOT, "browser-build", "build.sh")
    with tempfile.TemporaryDirectory() as d:
        log = os.path.join(d, "calls")
        for name in ("podman-fake", "docker-fake"):
            put(os.path.join(d, name), f'#!/bin/sh\necho "{name} $*" >> "{log}"\n')
            os.chmod(os.path.join(d, name), 0o755)

        def go(work, **kw):
            put(log, "")
            with env(**{"DOCKER": None, "OSYR_BROWSER_CONTAINER": None, "RELEASE_AFTER": None, **kw}):
                r = subprocess.run(["bash", build, "153.9.0esr", os.path.join(d, work)], capture_output=True)
            return r.returncode, get(log)
        tool = os.path.join(d, "podman-fake")
        a = go("a", OSYR_BROWSER_CONTAINER=tool, RELEASE_AFTER="3")
        b = go("b", OSYR_BROWSER_CONTAINER=tool, DOCKER=os.path.join(d, "docker-fake"))
        put(os.path.join(d, "c", "out", "osyr-browser-153.9.0esr-9.tar.xz"), "")
        c = go("c", OSYR_BROWSER_CONTAINER=tool, RELEASE_AFTER="3")
    return (a[0] == b[0] == c[0] == 0 and "RELEASE_N=4 " in a[1] and "podman-fake run --rm" in a[1]
            and b[1].startswith("docker-fake build") and "podman-fake" not in b[1] and "RELEASE_N=1 " in b[1]
            and "RELEASE_N=10 " in c[1]), (a, b, c)


CASES = [

    ("versions-same-line", versions_same_line),
    ("buildroot-point-and-series", buildroot_point_and_series),
    ("ls-remote-parsing", ls_remote_parsing),
    ("kernel-from-releases", kernel_from_releases),
    ("sums-parsing", sums_parsing),
    ("signature-rules", signature_rules),
    ("signers-file", signers_file),
    ("tag-split", tag_split),
    ("safe-when-all-checks-pass", safe_when_all_checks_pass),
    ("unsigned-is-for-a-person", unsigned_is_for_a_person),
    ("buildroot-changes-that-need-a-person", buildroot_changes_that_need_a_person),
    ("kernel-cases", kernel_cases),
    ("new-series-and-our-packages-are-reported", new_series_and_our_packages_are_reported),
    ("suspicious-hash-rules", suspicious_hash_rules),
    ("lost-options-rules", lost_options_rules),
    ("package-list-from-show-info", package_list_from_show_info),
    ("repo-addresses", repo_addresses),
    ("network-strings-never-reach-a-shell", network_strings_never_reach_a_shell),
    ("news-since-last-review", news_since_last_review),
    ("review-text", review_text),
    ("cve-matching-with-buildroots-module", cve_matching_with_buildroots_module),
    ("busy-detection", busy_detection),
    ("publish-waiting-for-signature", publish_waiting_for_signature),
    ("night-test-guard", night_test_guard),
    ("lock-refuses-a-second-holder", lock_refuses_a_second_holder),
    ("last-good-state", last_good_state),
    ("edits-of-an-update", edits_of_an_update),
    ("dirclean-for-an-incremental-build", dirclean_for_an_incremental_build),
    ("deadline-and-cut", deadline_and_cut),
    ("rollback-decisions", rollback_decisions),
    ("report-texts", report_texts),
    ("a-held-lock-refuses-the-job", a_held_lock_refuses_the_job),
    ("units-are-as-documented", units_are_as_documented),
    ("signed-tag-must-name-itself", signed_tag_must_name_itself),
    ("unverified-tree-is-never-unpacked", unverified_tree_is_never_unpacked),
    ("versions-going-down-and-config-changes", versions_going_down_and_config_changes),
    ("every-hash-type-and-deleted-hashes", every_hash_type_and_deleted_hashes),
    ("gpgv-output-only-signed-text", gpgv_output_only_signed_text),
    ("redirects-stay-on-https", redirects_stay_on_https),
    ("apply-buildroot-update-checks", apply_buildroot_update_checks),
    ("a-dead-run-is-reported-not-overwritten", a_dead_run_is_reported_not_overwritten),
    ("last-good-needs-a-passed-boot", last_good_needs_a_passed_boot),
    ("image-records-its-buildroot", image_records_its_buildroot),
    ("log-and-finish-survive-a-full-disk", log_and_finish_survive_a_full_disk),
    ("stopped-before-touching-puts-back", stopped_before_touching_puts_back),
    ("rollback-always-puts-back", rollback_always_puts_back),
    ("subject-says-where-the-tree-is", subject_says_where_the_tree_is),
    ("boot-check-within-its-time", boot_check_within_its_time),
    ("guard-for-publish-and-tests", guard_for_publish_and_tests),
    ("broken-mark-and-clear", broken_mark_and_clear),
    ("linger-is-required", linger_is_required),
    ("run-folders-are-unique", run_folders_are_unique),
    ("units-give-way", units_give_way),
    ("the browser's pinned files are asked for before a build", the_browser_files_are_asked_for_before_a_build),
    ("browser-classes", browser_classes),
    ("browser-review-state", browser_review_state),
    ("browser-esr-is-mailed-once", browser_esr_is_mailed_once),
    ("browser-container-checks", browser_container_checks),
    ("browser-pins-and-output", browser_pins_and_output),
    ("browser-boot-part-and-waiting", browser_boot_part_and_waiting),
    ("browser-built-then-image", browser_built_then_image),
    ("browser-package-edits-and-the-way-back-to-main", browser_package_edits_and_the_way_back_to_main),
    ("browser-needs-the-units-own-answer-and-the-disk", browser_needs_the_units_own_answer_and_the_disk),
    ("browser-work-folder-keeps-two-releases", browser_work_folder_keeps_two_releases),
    ("browser-unit-and-its-absence", browser_unit_and_its_absence),
    ("browser-step-takes-only-a-checked-request", browser_step_takes_only_a_checked_request),
    ("browser-refused-late-names-it-and-building-back-keeps-work", browser_refused_late_names_it_and_building_back_keeps_work),
    ("browser-commit-and-its-undoing-keep-to-their-folder", browser_commit_and_its_undoing_keep_to_their_folder),
    ("browser-never-touches-a-persons-work", browser_never_touches_a_persons_work),
    ("browser-only-a-clean-release-is-pinned", browser_only_a_clean_release_is_pinned),
    ("browser-step-not-available-is-no-alarm", browser_step_not_available_is_no_alarm),
    ("browser-failures-keep-the-previous-one", browser_failures_keep_the_previous_one),
    ("browser-building-back-never-rebuilds-it", browser_building_back_never_rebuilds_it),
    ("browser-refused-by-the-preflight-is-undone", browser_refused_by_the_preflight_is_undone),
    ("browser-recipe-takes-the-tool-and-number", browser_recipe_takes_the_tool_and_number),
]

if __name__ == "__main__":
    bad = []
    for name, f in CASES:
        try:
            r = f()
        except Exception as e:   # (a case that crashes is a failure with its reason)
            r = (False, f"{type(e).__name__}: {e}")
        ok, detail = (r if isinstance(r, tuple) else (r, None))
        if not ok:
            bad.append(name)
            print("FAIL", name, detail if detail is not None else "")
    print(f"{len(CASES) - len(bad)}/{len(CASES)} passed")
    sys.exit(1 if bad else 0)
