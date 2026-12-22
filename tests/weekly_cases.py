#!/usr/bin/env python3
"""The weekly package review and the Sunday build (scripts/weekly-review.py, scripts/weekly-build.py,
docs/WEEKLY-BUILD.md): what counts as a safe update, the signature checks, what refuses a start (other builds, QEMU,
a publish waiting for its signature, the night test), the lock, the last good state, the edits an update makes, the
time limit, the rollback decision and the report's text. Fake data only: no network, no build, no QEMU."""
import argparse
import datetime
import importlib.util
import json
import os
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
             not_checked=["CVEs: no network"], firefox={"floor": "153.9.0esr", "esr": None}, models=[], wheels=[])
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
             (19, ["/bin/sh", "/home/x/sign-release.sh", "v0.72.0"], "/home/x")]
    why = wb.busy_reasons(procs, tree, skip={17})
    pids = sorted(int(w.split("pid ")[1].split(":")[0]) for w in why)
    other_weekly = wb.busy_reasons([(30, ["python3", "-I", f"{tree}/scripts/weekly-build.py"], tree)], tree, skip={17})
    return pids == [10, 11, 12, 13, 14, 15, 19] and other_weekly and "another weekly build" in other_weekly[0], why


def publish_waiting_for_signature():
    with tempfile.TemporaryDirectory() as d:
        c = "e96a7e5f437fa91e5f82e0a7427017b8430a69a6"
        none = wb.publish_halfway(d, c, "01129ff1")
        open(os.path.join(d, "osyr-e96a7e5.img.xz.manifest"), "w").close()
        waiting = wb.publish_halfway(d, c, "01129ff1ade1")
        done = wb.publish_halfway(d, c, c)
        old = wb.publish_halfway(d, "1111111aaaa", "01129ff1")
    return none is None and waiting and "half-way" in waiting and done is None and old is None, waiting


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
    pk, notes = wb.dirclean_plan(changed, {"falken-browser-ext", "osyr-call-rtc", "falken-tabbar"})
    real = wb.local_packages(ROOT)
    return (pk == ["cog", "falken-browser-ext", "osyr-call-rtc", "wmenu"] and len(notes) == 2
            and {"falken-browser-ext", "falken-tabbar", "osyr-pam-home"} <= real and "greetd" not in real), (pk, notes)


# --- time and decisions ---------------------------------------------------------------------------------------------

def deadline_and_cut():
    tz = datetime.timezone(datetime.timedelta(hours=1))
    sun = datetime.datetime(2026, 12, 27, 23, 0, tzinfo=tz)
    mon_early = datetime.datetime(2026, 12, 28, 2, 0, tzinfo=tz)
    dl = wb.default_deadline(sun)
    dl2 = wb.default_deadline(mon_early)
    cut = wb.cut_time(dl, 4, 0.5)
    return (dl == datetime.datetime(2026, 12, 28, 8, 0, tzinfo=tz) and cut.hour == 3 and cut.minute == 30
            and dl2 == datetime.datetime(2026, 12, 28, 8, 0, tzinfo=tz)), (dl, dl2, cut)


def rollback_decisions():
    return (wb.decide(True, True, False) == "success" and wb.decide(False, False, False) == "rollback"
            and wb.decide(True, False, False) == "rollback" and wb.decide(True, True, True) == "rollback"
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
        args = argparse.Namespace(tree=os.path.join(d, "tree"), state=state, dry_run=False, no_mail=True,
                                  offline=True, deadline=None, skip_night_test_guard=False)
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
