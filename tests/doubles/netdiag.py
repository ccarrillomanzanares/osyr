#!/usr/bin/env python3
"""Doubles for the programs someone looks at a network with: ping, nslookup,
traceroute, curl, wget, resolvectl and networkctl. A session has no network at
all; these answer from the pretend machine (hw.net_state): whether there is a
link, an address, a way out and names, so that a fault can be found by its
symptoms and its repair seen to work.

  no link        nothing joined, no cable
  no address     joined, but systemd-networkd is not running (or the scenario's link has no "ipv4")
  no way out     an address and a router, and the router reaches nothing ("internet": false on the link)
  no dns         numbers answer and names do not: systemd-resolved is not running, or "dns": []

The Internet itself is made up: every name resolves to an address worked out
from the name, every address answers, and a page fetched with curl or wget is
a few lines that say so. Nothing here is for reading real pages.

Standard library only.
"""
import os
import re
import sys
import zlib

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from hw import Machine, die, net_state  # noqa: E402

IP = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
KNOWN = {"localhost": "127.0.0.1", "osyr": "127.0.0.1", "google.com": "142.250.184.14", "www.google.com": "142.250.184.4",
         "ccmai.org": "104.21.52.117", "debian.org": "151.101.2.132", "deb.debian.org": "151.101.130.132",
         "example.com": "93.184.215.14", "cloudflare.com": "104.16.132.229", "github.com": "140.82.121.3",
         "one.one.one.one": "1.1.1.1", "dns.google": "8.8.8.8"}


def state():
    with Machine() as s:
        return net_state(s), s.get("system", {}).get("services", {})


def address_of(name):
    """An address for a name: a known one, or one that is always the same for that name."""
    name = name.lower().rstrip(".")
    if name in KNOWN:
        return KNOWN[name]
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", name) or name.endswith((".invalid", ".local", ".lan", ".test")):
        return None
    n = zlib.crc32(name.encode())
    return f"{93 + n % 100}.{(n >> 8) % 256}.{(n >> 16) % 256}.{1 + (n >> 24) % 254}"


def local(net, addr):
    """Whether an address is the machine itself or on its own network (reachable with no way out)."""
    if addr.startswith("127."):
        return True
    return bool(net["address"]) and addr.rsplit(".", 1)[0] == net["address"].rsplit(".", 1)[0]


def host_of(url):
    return re.sub(r"^[a-z]+://", "", url).split("/")[0].split("@")[-1].split(":")[0]


def resolve(net, name):
    """(address, None) or (None, why)."""
    if IP.match(name):
        return name, None
    if name in ("localhost", "osyr"):
        return "127.0.0.1", None
    if not net["dns"] or not net["internet"]:      # the router passes the question on: no way out, no answer
        return None, "dns"
    addr = address_of(name)
    return (addr, None) if addr else (None, "nxdomain")


def reaches(net, addr):
    if addr.startswith("127."):
        return True
    if net["address"] is None:
        return False
    return local(net, addr) or net["internet"]


# --- ping (iputils: the image's ping since 13 Dec 2026; BusyBox's needed a setuid bit) --------

def ping(argv):
    count, target, i = 4, None, 0
    while i < len(argv):
        a = argv[i]
        if a in ("-c", "-W", "-w", "-s", "-i", "-I", "-t", "-p") and i + 1 < len(argv):
            if a == "-c":
                count = max(1, min(int(argv[i + 1]) if argv[i + 1].isdigit() else 4, 10))
            i += 1
        elif a.startswith("-c") and a[2:].isdigit():
            count = max(1, min(int(a[2:]), 10))
        elif not a.startswith("-"):
            target = a
        i += 1
    if target is None:
        die("ping: usage error: Destination address required", 2)
    net, _ = state()
    addr, why = resolve(net, target)
    if addr is None:
        die(f"ping: {target}: Name or service not known", 2)
    if not addr.startswith("127.") and net["address"] is None:
        die("ping: connect: Network is unreachable", 2)
    print(f"PING {target} ({addr}) 56(84) bytes of data.")
    if not reaches(net, addr):
        print(f"\n--- {target} ping statistics ---\n{count} packets transmitted, 0 received, 100% packet loss, time {(count - 1) * 1000}ms")
        return 1
    base = 0.05 if addr.startswith("127.") else 2.1 if local(net, addr) else 14.0 + zlib.crc32(addr.encode()) % 20
    times = [base + (k * 37 % 10) / 10 for k in range(count)]
    for k, t in enumerate(times):
        print(f"64 bytes from {addr}: icmp_seq={k + 1} ttl={64 if local(net, addr) else 117} time={t:.3f} ms")
    mean = sum(times) / count
    mdev = (sum((t - mean) ** 2 for t in times) / count) ** 0.5
    print(f"\n--- {target} ping statistics ---\n{count} packets transmitted, {count} received, 0% packet loss, time {(count - 1) * 1000}ms")
    print(f"rtt min/avg/max/mdev = {min(times):.3f}/{mean:.3f}/{max(times):.3f}/{mdev:.3f} ms")
    return 0


# --- nslookup (busybox) --------------------------------------------------------------------

def nslookup(argv):
    words = [a for a in argv if not a.startswith("-")]
    if not words:
        die("BusyBox v1.37.0 multi-call binary.\n\nUsage: nslookup [-type=QUERY_TYPE] [-debug] HOST [DNS_SERVER]", 1)
    name = words[0]
    net, services = state()
    server = words[1] if len(words) > 1 else "127.0.0.53"
    direct = len(words) > 1 and IP.match(server) and server != "127.0.0.53"
    works = (net["internet"] and reaches(net, server)) if direct else (net["dns"] and net["internet"])
    if not works:
        die(";; connection timed out; no servers could be reached\n", 1)
    print(f"Server:\t\t{server}\nAddress:\t{server}:53\n")
    addr = address_of(name) if not IP.match(name) else name
    if addr is None:
        print(f"** server can't find {name}: NXDOMAIN\n")
        return 1
    print(f"Non-authoritative answer:\nName:\t{name}\nAddress: {addr}\n")
    return 0


def traceroute(argv):
    words = [a for a in argv if not a.startswith("-")]
    if not words:
        die("BusyBox v1.37.0 multi-call binary.\n\nUsage: traceroute [-46FIlnrv] [-f 1ST_TTL] [-m MAXTTL] HOST", 1)
    net, _ = state()
    addr, why = resolve(net, words[0])
    if addr is None:
        die(f"traceroute: bad address '{words[0]}'", 1)
    if net["address"] is None:
        die("traceroute: sendto: Network is unreachable", 1)
    print(f"traceroute to {words[0]} ({addr}), 30 hops max, 46 byte packets")
    print(f" 1  {net['gateway']} ({net['gateway']})  1.842 ms  1.611 ms  1.580 ms")
    if local(net, addr):
        return 0
    if not net["internet"]:
        for hop in range(2, 6):
            print(f" {hop}  *  *  *")
        return 0
    print(" 2  10.38.0.1 (10.38.0.1)  9.214 ms  8.997 ms  9.402 ms")
    print(" 3  81.46.38.145 (81.46.38.145)  11.630 ms  11.214 ms  11.902 ms")
    print(f" 4  {addr} ({addr})  14.071 ms  13.856 ms  14.329 ms")
    return 0


# --- curl and wget ---------------------------------------------------------------------------

def page(host):
    return (f"<!doctype html>\n<html>\n<head><title>{host}</title></head>\n<body>\n<h1>{host}</h1>\n"
            f"<p>This page is part of the pretend Internet of an OSYR test session.</p>\n</body>\n</html>\n")


def curl(argv):
    url, out, head, silent, fmt, fail_quiet, i = None, None, False, False, None, False, 0
    with_value = ("-o", "--output", "-w", "--write-out", "-m", "--max-time", "--connect-timeout", "-H", "--header", "-A",
                  "--user-agent", "-d", "--data", "-X", "--request", "-u", "--user", "-e", "--retry", "-x", "--proxy")
    while i < len(argv):
        a = argv[i]
        if a in with_value and i + 1 < len(argv):
            if a in ("-o", "--output"):
                out = argv[i + 1]
            if a in ("-w", "--write-out"):
                fmt = argv[i + 1]
            i += 1
        elif a.startswith("--"):
            head = head or a == "--head"
            silent = silent or a == "--silent"
            fail_quiet = fail_quiet or a == "--fail"
            if a == "--remote-name":
                out = "@name"
        elif a.startswith("-") and len(a) > 1:
            head = head or "I" in a
            silent = silent or "s" in a
            fail_quiet = fail_quiet or "f" in a
            if "O" in a:
                out = "@name"
        else:
            url = a
        i += 1
    if url is None:
        die("curl: try 'curl --help' for more information", 2)
    host = host_of(url)
    net, _ = state()
    addr, why = resolve(net, host)
    if addr is None:
        if not silent or "S" in "".join(argv):
            print(f"curl: (6) Could not resolve host: {host}", file=sys.stderr)
        if fmt:
            sys.stdout.write(fmt.replace("%{http_code}", "000").replace("\\n", "\n"))
        return 6
    if not reaches(net, addr):
        if not silent:
            print(f"curl: (7) Failed to connect to {host} port {443 if url.startswith('https') or '://' not in url else 80} "
                  f"after 3 ms: Couldn't connect to server", file=sys.stderr)
        if fmt:
            sys.stdout.write(fmt.replace("%{http_code}", "000").replace("\\n", "\n"))
        return 7
    body = page(host)
    if head:
        sys.stdout.write(f"HTTP/2 200 \ncontent-type: text/html; charset=utf-8\ncontent-length: {len(body)}\nserver: pretend\n\n")
    elif out == "@name":
        with open(os.path.basename(url.rstrip("/")) or "index.html", "w") as f:
            f.write(body)
    elif out and out != "/dev/null" and out != "-":
        with open(out, "w") as f:
            f.write(body)
    elif out != "/dev/null":
        sys.stdout.write(body)
    if fmt:
        sys.stdout.write(fmt.replace("%{http_code}", "200").replace("%{time_total}", "0.184").replace("\\n", "\n"))
    return 0


def wget(argv):
    url, out, quiet, spider, i = None, None, False, False, 0
    while i < len(argv):
        a = argv[i]
        if a in ("-O", "-T", "-t", "-P", "-U", "--header", "-o") and i + 1 < len(argv):
            if a == "-O":
                out = argv[i + 1]
            i += 1
        elif a == "--spider":
            spider = True
        elif a.startswith("-") and len(a) > 1:
            quiet = quiet or "q" in a
            if a.startswith("-O") and len(a) > 2:
                out = a[2:]
        else:
            url = a
        i += 1
    if url is None:
        die("BusyBox v1.37.0 multi-call binary.\n\nUsage: wget [-cqS] [--spider] [-O FILE|-o LOGFILE] [-P DIR] URL...", 1)
    host = host_of(url)
    net, _ = state()
    addr, why = resolve(net, host)
    if addr is None:
        die(f"wget: bad address '{host}'", 1)
    if not reaches(net, addr):
        if not quiet:
            print(f"Connecting to {host} ({addr}:{443 if url.startswith('https') else 80})", file=sys.stderr)
        die("wget: can't connect to remote host: Network is unreachable", 1)
    if not quiet:
        print(f"Connecting to {host} ({addr}:{443 if url.startswith('https') else 80})", file=sys.stderr)
    body = page(host)
    if spider:
        if not quiet:
            print("remote file exists", file=sys.stderr)
        return 0
    name = out or os.path.basename(re.sub(r"^[a-z]+://[^/]+", "", url).rstrip("/")) or "index.html"
    if name == "-":
        sys.stdout.write(body)
        return 0
    with open(name, "w") as f:
        f.write(body)
    if not quiet:
        print(f"saving to '{name}'\n{name:<20} 100% |********************************| {len(body):>5}  0:00:00 ETA\n'{name}' saved",
              file=sys.stderr)
    return 0


# --- systemd's own ---------------------------------------------------------------------------

def running(services, name):
    return name not in services or services[name].get("state", "inactive") == "active"


def resolvectl(argv):
    words = [a for a in argv if not a.startswith("-")]
    verb = words[0] if words else "status"
    net, services = state()
    if not running(services, "systemd-resolved"):
        die("Failed to get global data: Unit dbus-org.freedesktop.resolve1.service not found."
            if verb in ("status", "dns", "domain") else
            f"{words[1] if len(words) > 1 else ''}: resolve call failed: Unit dbus-org.freedesktop.resolve1.service not found.", 1)
    if verb in ("status", "dns"):
        if verb == "status":
            print("Global\n         Protocols: +LLMNR +mDNS -DNSOverTLS DNSSEC=no/unsupported\n  resolv.conf mode: stub\n")
        if net["dev"]:
            servers = " ".join(net["servers"]) if net["address"] else ""
            if verb == "dns":
                print(f"Global:\nLink 3 ({net['dev']}): {servers}")
                return 0
            print(f"Link 3 ({net['dev']})")
            print(f"    Current Scopes: {'DNS LLMNR/IPv4' if servers else 'none'}")
            print("         Protocols: " + ("+DefaultRoute +LLMNR -mDNS -DNSOverTLS DNSSEC=no/unsupported" if servers
                                           else "-DefaultRoute +LLMNR -mDNS -DNSOverTLS DNSSEC=no/unsupported"))
            if servers:
                print(f"Current DNS Server: {net['servers'][0]}\n       DNS Servers: {servers}")
        return 0
    if verb == "query" and len(words) > 1:
        rc = 0
        for name in words[1:]:
            addr, why = resolve(net, name)
            if addr is None:
                print(f"{name}: resolve call failed: " + ("No appropriate name servers or networks for name found"
                                                          if why == "dns" else f"'{name}' not found"), file=sys.stderr)
                rc = 1
                continue
            print(f"{name}: {addr}" + (f"                        -- link: {net['dev']}" if net["dev"] else ""))
            print("\n-- Information acquired via protocol DNS in 21.3ms.\n-- Data is authenticated: no; Data was acquired via local or encrypted transport: no")
        return rc
    if verb in ("flush-caches", "reset-statistics"):
        return 0
    if verb == "statistics":
        print("DNSSEC supported by current servers: no\n\nTransactions\nCurrent Transactions: 0\n  Total Transactions: 412")
        return 0
    die(f"Unknown command verb '{verb}'.", 1)


def networkctl(argv):
    words = [a for a in argv if not a.startswith("-")]
    verb = words[0] if words else "list"
    with Machine() as s:
        net, services = net_state(s), s.get("system", {}).get("services", {})
        wifi = s.get("wifi", {})
        wired = s.get("wired", [])
    managed = running(services, "systemd-networkd")
    if not managed:
        print("systemd-networkd is not running, output might be incomplete.", file=sys.stderr)
    rows = [(1, "lo", "loopback", "carrier", "unmanaged")]
    n = 2
    for e in wired:
        on = bool(e.get("cable"))
        rows.append((n, e["name"], "ether", ("routable" if net["address"] and net["dev"] == e["name"] else "carrier") if on
                     else "no-carrier", ("configured" if on and net["address"] else "configuring") if managed else "unmanaged"))
        n += 1
    if wifi.get("present", True):
        on = bool(wifi.get("connected"))
        rows.append((n, wifi.get("device", "wlan0"), "wlan",
                     ("routable" if net["address"] and net["dev"] == wifi.get("device") else "carrier") if on
                     else "no-carrier" if wifi.get("powered", True) else "off",
                     ("configured" if on and net["address"] else "configuring") if managed else "unmanaged"))
    if verb in ("list", "status") and len(words) <= 1:
        if verb == "status":
            print(f"●          State: {'routable' if net['address'] else 'no-carrier' if not net['dev'] else 'carrier'}")
            print(f"    Online state: {'online' if net['address'] else 'offline'}")
            if net["address"]:
                print(f"         Address: {net['address']} on {net['dev']}\n         Gateway: {net['gateway']} on {net['dev']}"
                      f"\n             DNS: {' '.join(net['servers'])}")
            return 0
        print("IDX LINK   TYPE     OPERATIONAL SETUP")
        for r in rows:
            print(f"{r[0]:>3} {r[1]:<6} {r[2]:<8} {r[3]:<11} {r[4]}")
        print(f"\n{len(rows)} links listed.")
        return 0
    if verb == "status":
        r = next((x for x in rows if x[1] == words[1]), None)
        if r is None:
            die(f"Interface \"{words[1]}\" not found.", 1)
        print(f"● {r[0]}: {r[1]}\n                   Type: {r[2]}\n                  State: {r[3]} ({r[4]})")
        if net["dev"] == r[1] and net["address"]:
            print(f"                Address: {net['address']} (DHCPv4 via {net['gateway']})\n                Gateway: {net['gateway']}"
                  f"\n                    DNS: {' '.join(net['servers'])}")
        return 0
    if verb in ("renew", "reconfigure", "reload", "up", "down", "forcerenew"):
        if os.environ.get("OSYR_DOUBLE_ROOT") != "1":
            # (no polkit on the image: whoever is not root is refused, as by systemctl)
            die(f"Failed to {verb} dynamic configuration of interface: Access denied" if verb != "reload"
                else "Failed to reload network settings: Access denied", 1)
        if not managed:
            die("Failed to reload network settings: Unit dbus-org.freedesktop.network1.service not found.", 1)
        return 0
    die(f"Unknown command verb '{verb}'.", 1)


DOUBLES = {"ping": ping, "nslookup": nslookup, "traceroute": traceroute, "curl": curl, "wget": wget,
           "resolvectl": resolvectl, "networkctl": networkctl}


def main():
    name, argv = os.path.basename(sys.argv[0]), sys.argv[1:]
    if name not in DOUBLES and argv and argv[0] in DOUBLES:
        name, argv = argv[0], argv[1:]
    if name not in DOUBLES:
        die(f"netdiag.py: called as '{name}'; it stands in for: {', '.join(DOUBLES)}", 2)
    try:
        return DOUBLES[name](argv) or 0
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
