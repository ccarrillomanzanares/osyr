#!/usr/bin/env python3
"""Doubles for printing and scanning: lpstat, lp, lpoptions, cancel (CUPS) and scanimage (SANE),
so that 'osyr print' and 'osyr scan' run with no printer. Nothing is printed: a job is kept in
the doubles' state, as CUPS keeps it until the printer takes it, so it can be listed,
cancelled and checked. A scan writes a small grey PNG of an A4 page's proportions.

What they answer is in the same format as CUPS 2.4 and SANE 1.4 with sane-airscan, and only
what OSYR uses. The pretend machine (tests/doubles/laptop.json, or a family's setup.machine):

  "printing": {
    "printers": [{"name": "HP_LaserJet_M110w", "model": "HP LaserJet M110w",
                  "uri": "ipp://hp.local:631/ipp/print", "color": false, "duplex": true,
                  "state": 3, "reasons": "none"}],
    "default": "HP_LaserJet_M110w",          the user's default (lpoptions -d), or null
    "jobs": [{"id": "HP_LaserJet_M110w-12", "printer": ..., "file": "report.pdf", "copies": 1,
              "pages": "1-3", "sides": "two-sided-long-edge", "color": "monochrome",
              "state": "pending" | "cancelled", "size": 1024}],
    "next": 12,
    "scanners": [{"device": "airscan:e0:EPSON ET-2850 (USB)", "vendor": "EPSON", "model": "ET-2850 (USB)"}],
    "feeder": 0,                              sheets waiting in the document feeder
    "scans": [{"device": ..., "pages": 1, "dpi": 200, "mode": "Color", "source": "Flatbed"}],
    "running": true                           false: the CUPS socket does not answer
  }

Standard library only.
"""
import os
import struct
import sys
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from hw import Machine, die  # noqa: E402

USER = os.environ.get("USER") or "osyr"


def state(s):
    return s.setdefault("printing", {"printers": [], "default": None, "jobs": [], "next": 1, "scanners": [],
                                     "scans": []})


def down(p):
    if p.get("running") is False:
        die("lpstat: Scheduler is not running.", 1)
    if p.get("refusing"):   # (CUPS running but refusing: not the same as having no printer)
        die("lpstat: Forbidden", 1)


def lpstat(argv):
    with Machine() as s:
        p = state(s)
        down(p)
        if argv == ["-e"]:
            for pr in p["printers"]:
                print(pr["name"])
            return 0
        if argv == ["-d"]:
            print(f'system default destination: {p["default"]}' if p.get("default")
                  else "no system default destination")
            return 0
        if argv[:1] == ["-o"]:
            for j in p["jobs"]:
                if j.get("state") == "pending":
                    print(f'{j["id"]:<24} {USER:<12} {j.get("size", 1024):>9}   Tue 08 Dec 2026 10:00:00 PM CET')
            return 0
    die(f"lpstat double: only -e, -d and -o are answered (got {argv})", 2)


def find(p, name):
    return next((pr for pr in p["printers"] if pr["name"] == name), None)


def lpoptions(argv):
    with Machine() as s:
        p = state(s)
        down(p)
        if argv[:1] == ["-d"] and len(argv) == 2:
            if not find(p, argv[1]):
                die(f"lpoptions: Unknown printer or class.", 1)
            p["default"] = argv[1]
            return 0
        if argv[:1] == ["-p"] and len(argv) in (2, 3):
            pr = find(p, argv[1])
            if not pr:
                die("lpoptions: Unknown printer or class.", 1)
            if argv[2:] == ["-l"]:
                print("PageSize/Media Size: *A4 Letter Legal")
                print("ColorModel/Output Mode: " + ("Gray *RGB" if pr.get("color") else "*Gray"))
                print("Duplex/2-Sided Printing: " + ("*None DuplexNoTumble DuplexTumble" if pr.get("duplex") else "*None"))
                return 0
            info = pr.get("info") or pr.get("model") or pr["name"]
            print(f"copies=1 device-uri={pr.get('uri', 'ipp://printer.local:631/ipp/print')} finishings=3 "
                  f"job-cancel-after=10800 job-hold-until=no-hold job-priority=50 job-sheets=none,none "
                  f"marker-change-time=0 number-up=1 printer-commands=none printer-info='{info}' "
                  f"printer-is-accepting-jobs=true printer-is-shared=false printer-is-temporary=true "
                  f"printer-location printer-make-and-model='{pr.get('model', info)}' "
                  f"printer-state={pr.get('state', 3)} printer-state-change-time=0 "
                  f"printer-state-reasons={pr.get('reasons', 'none')} printer-type=6 "
                  f"printer-uri-supported=ipp://localhost/printers/{pr['name']}")
            return 0
    die(f"lpoptions double: only -d NAME, -p NAME and -p NAME -l are answered (got {argv})", 2)


def lp(argv):
    opts, files, i = {"copies": 1}, [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            files += argv[i + 1:]
            break
        if a in ("-d", "-n", "-P", "-o", "-t") and i + 1 < len(argv):
            v = argv[i + 1]
            if a == "-d":
                opts["printer"] = v
            elif a == "-n":
                opts["copies"] = int(v)
            elif a == "-P":
                opts["pages"] = v
            elif a == "-t":
                opts["title"] = v
            else:
                k, _, val = v.partition("=")
                opts["sides" if k == "sides" else "color" if k == "print-color-mode" else k] = val
            i += 2
            continue
        files.append(a)
        i += 1
    with Machine() as s:
        p = state(s)
        down(p)
        name = opts.get("printer") or p.get("default")
        if not name or not find(p, name):
            die("lp: The printer or class does not exist.", 1)
        if not files or not os.path.isfile(files[0]):
            die(f"lp: Unable to access \"{files[0] if files else ''}\" - No such file or directory", 1)
        number = p.get("next", 1)
        p["next"] = number + 1
        job = {"id": f"{name}-{number}", "printer": name, "file": os.path.basename(files[0]),
               "path": os.path.realpath(files[0]), "size": os.path.getsize(files[0]), "copies": opts["copies"],
               "pages": opts.get("pages"), "sides": opts.get("sides"), "color": opts.get("color"),
               "title": opts.get("title"), "state": "pending", "time": time.time()}
        p["jobs"].append(job)
        print(f"request id is {job['id']} (1 file(s))")
    return 0


def cancel(argv):
    with Machine() as s:
        p = state(s)
        down(p)
        if argv[:1] == ["-u"]:
            for j in p["jobs"]:
                if j.get("state") == "pending":
                    j["state"] = "cancelled"
            return 0
        for a in argv:
            j = next((j for j in p["jobs"] if j["id"] == a and j.get("state") == "pending"), None)
            if not j:
                die(f'cancel: cancel-job failed: Job #{a.rpartition("-")[2]} does not exist.', 1)
            j["state"] = "cancelled"
    return 0


def png(width=170, height=240, grey=230):
    """A small grey picture: a valid PNG with nothing but the standard library."""
    raw = b"".join(b"\x00" + bytes([grey]) * width for _ in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def scanimage(argv):
    with Machine() as s:
        p = state(s)
        if argv[:1] == ["-L"]:
            fmt = argv[argv.index("-f") + 1] if "-f" in argv else None
            for sc in p.get("scanners", []):
                if fmt:
                    out = (fmt.replace("%d", sc["device"]).replace("%v", sc.get("vendor", ""))
                           .replace("%m", sc.get("model", "")).replace("%t", "eSCL network scanner")
                           .replace("%n", "\n"))
                    sys.stdout.write(out)
                else:
                    print(f"device `{sc['device']}' is a {sc.get('vendor', '')} {sc.get('model', '')} eSCL scanner")
            if not p.get("scanners"):
                print("\nNo scanners were identified.")
            return 0
        o = {"source": "Flatbed", "mode": "Color", "dpi": 300}
        i = 0
        while i < len(argv):
            a = argv[i]
            if a in ("-d", "-o", "--resolution", "--mode", "--source") and i + 1 < len(argv):
                o[{"-d": "device", "-o": "out", "--resolution": "dpi", "--mode": "mode", "--source": "source"}[a]] = argv[i + 1]
                i += 2
                continue
            if a.startswith("--batch="):
                o["batch"] = a.split("=", 1)[1]
            elif a.startswith("--batch-count="):
                o["count"] = int(a.split("=", 1)[1])
            i += 1
        sc = next((x for x in p.get("scanners", []) if x["device"] == o.get("device")), None)
        if not sc:
            die(f"scanimage: open of device {o.get('device')} failed: Invalid argument", 1)
        if sc.get("busy"):
            die("scanimage: sane_start: Device busy", 1)
        if o["source"] == "ADF":
            if not sc.get("feeder", True):
                die("scanimage: setting of option --source failed (Invalid argument)", 1)
            sheets = min(p.get("feeder", 0), o.get("count", 50))
            if not sheets:
                die("scanimage: sane_start: Document feeder out of documents", 1)
            for n in range(1, sheets + 1):
                with open(o["batch"].replace("%03d", f"{n:03d}").replace("%d", str(n)), "wb") as f:
                    f.write(png())
            p["feeder"] = 0
            pages = sheets
        else:
            with open(o["out"], "wb") as f:
                f.write(png())
            pages = 1
        p.setdefault("scans", []).append({"device": sc["device"], "pages": pages, "dpi": int(o["dpi"]),
                                          "mode": o["mode"], "source": o["source"]})
    return 0


DOUBLES = {"lpstat": lpstat, "lpoptions": lpoptions, "lp": lp, "cancel": cancel, "scanimage": scanimage}


def main():
    name, argv = os.path.basename(sys.argv[0]), sys.argv[1:]
    if name not in DOUBLES and argv and argv[0] in DOUBLES:
        name, argv = argv[0], argv[1:]
    if name not in DOUBLES:
        die(f"printing.py: called as '{name}'; it stands in for {', '.join(DOUBLES)}", 2)
    try:
        return DOUBLES[name](argv) or 0
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
