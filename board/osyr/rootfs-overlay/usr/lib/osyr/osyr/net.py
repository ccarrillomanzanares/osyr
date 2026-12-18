"""osyr net — wired network, wifi and the firewall.

Wifi is handled by iwd: state and scans are read over D-Bus with busctl
(JSON output, no text parsing); connecting uses iwctl, which carries the
agent that hands the password to iwd. osyr is in wheel, which iwd's D-Bus
policy allows to talk to it.

The firewall is nftables (osyr-firewall.service loads /etc/nftables.conf and
/etc/nftables.d/*.nft). 'net firewall' only reads it: 'nft list ruleset' through
sudo without a password (that one command: /etc/sudoers.d/zz-osyr-firewall).
"""
import argparse
import getpass
import glob
import json
import os
import re
import socket
import subprocess
import sys
import time

from . import security, wififind
from .result import REPORT, Result, fail

IWD = "net.connman.iwd"


# --- helpers -------------------------------------------------------------------

def run(args, timeout=15):
    try:
        # No input: iwctl must not sit waiting for a typed password
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, "", str(e)


def ip_json(*args, timeout=15):
    rc, out, _ = run(["ip", "-j", *args], timeout=timeout)
    try:
        return json.loads(out) if rc == 0 and out.strip() else []
    except ValueError:
        return []


def unwrap(v):
    """Strips the {"type", "data"} layers from busctl's JSON output."""
    if isinstance(v, dict) and set(v) == {"type", "data"}:
        return unwrap(v["data"])
    if isinstance(v, dict):
        return {k: unwrap(x) for k, x in v.items()}
    if isinstance(v, list):
        return [unwrap(x) for x in v]
    return v


def busctl(*args, timeout=15):
    # ("--": a name or a path that begins with a dash is not read as an option of busctl)
    rc, out, err = run(["busctl", "--system", "--json=short", "--", *args], timeout=timeout)
    if rc != 0:
        return None
    try:
        return unwrap(json.loads(out)) if out.strip() else {}
    except ValueError:
        return None


# --- iwd -------------------------------------------------------------------------

def iwd_objects(timeout=15):
    """{path: {interface: {property: value}}} or None if iwd does not respond."""
    r = busctl("call", IWD, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", timeout=timeout)
    if r is None:
        return None
    # "call" returns the list of return values; here, one: the dictionary
    return r[0] if isinstance(r, list) and r and isinstance(r[0], dict) else {}


def wifi_devices(objs):
    devs = []
    for path, ifaces in sorted(objs.items()):
        dev = ifaces.get(IWD + ".Device")
        if not dev:
            continue
        st = ifaces.get(IWD + ".Station") or {}
        net = objs.get(st.get("ConnectedNetwork", ""), {}).get(IWD + ".Network", {})
        devs.append({"path": path, "name": dev.get("Name"), "powered": dev.get("Powered"),
                     "mode": dev.get("Mode"), "state": st.get("State"),
                     "scanning": st.get("Scanning", False), "ssid": net.get("Name"),
                     "station": bool(st)})
    return devs


def pick_device(objs, name=None):
    devs = wifi_devices(objs)
    if name:
        devs = [d for d in devs if d["name"] == name]
    else:  # one in station mode before one in access point mode
        devs.sort(key=lambda d: d["mode"] != "station")
    return devs[0] if devs else None


def ensure_powered(dev):
    if dev["powered"]:
        return True
    busctl("set-property", IWD, dev["path"], IWD + ".Device", "Powered", "b", "true")
    for _ in range(20):
        objs = iwd_objects() or {}
        d = pick_device(objs, dev["name"])
        if d and d["powered"] and d["station"]:
            dev.update(d)
            return True
        time.sleep(0.25)
    return False


def no_wifi():
    if iwd_objects() is None:
        return fail("WIFI_NO_SERVICE", "Run: systemctl status iwd",
                    text="Wifi service (iwd) is not responding.")
    return fail("WIFI_NO_DEVICE", "The wifi card may not be supported. " + REPORT,
                text="No wifi device found.")


# --- status ------------------------------------------------------------------------

def internet_check():
    """DNS and Internet access, with short timeouts (it must not hang the bar).
    OSYR_INTERNET (1 or 0, or a file that holds the two answers) gives the answer in the tests, where
    the network is a double."""
    fake = os.environ.get("OSYR_INTERNET", "")
    if fake in ("0", "1"):
        return fake == "1", fake == "1"
    if fake.startswith("/"):       # a file with the two answers, "1 0": the doubles keep it (tests/doubles/hw.py)
        try:
            with open(fake) as f:
                dns, inet = f.read().split()[:2]
            return dns == "1", inet == "1"
        except (OSError, ValueError):
            return False, False
    dns = inet = False
    try:
        socket.setdefaulttimeout(3)
        addr = socket.getaddrinfo("ccmai.org", 443, proto=socket.IPPROTO_TCP)[0][4]
        dns = True
        with socket.create_connection(addr[:2], timeout=3):
            inet = True
    except OSError:
        pass
    finally:
        socket.setdefaulttimeout(None)
    return dns, inet


def iface_list(addrs=None):
    """The physical interfaces from `ip -j addr show` (or its parsed answer, addrs)."""
    out = []
    for a in ip_json("addr", "show") if addrs is None else addrs:
        name = a.get("ifname", "")
        if name == "lo" or not os.path.exists(f"/sys/class/net/{name}/device"):
            continue  # physical interfaces only
        kind = "wifi" if os.path.exists(f"/sys/class/net/{name}/wireless") else "ethernet"
        ipv4 = [f'{i["local"]}/{i["prefixlen"]}' for i in a.get("addr_info", [])
                if i.get("family") == "inet"]
        out.append({"name": name, "type": kind, "state": a.get("operstate", "").lower(),
                    "mac": a.get("address"), "ipv4": ipv4})
    return out


def looking_for(objs):
    """("Looking for "HomeNet": not seen for 270 s (4 other networks heard).", the finder's numbers) or None:
    from osyr-wififind's state file and the known networks of iwd's own objects (the file holds no names)."""
    state = wififind.read_state()
    if not state:
        return None
    names = sorted(str(o[IWD + ".KnownNetwork"].get("Name")) for o in objs.values()
                   if isinstance(o.get(IWD + ".KnownNetwork"), dict) and o[IWD + ".KnownNetwork"].get("AutoConnect") is not False)
    text = wififind.describe(state, names)
    return (text, {k: state.get(k) for k in ("since", "seen", "others", "stopped")}) if text else None


def connection(timeout=15, strict=False, why=None):
    """How this computer is connected, as the bar shows it (osyr-status) and the chat's start screen (osyr/welcome.py):
    ('wifi', ssid) | ('eth', '') | ('off', '') | ('?', ''). Local state only: `ip -j addr` and iwd's objects over
    D-Bus (busctl), each given `timeout` seconds; never a request out of the computer.
    why: a list that gets the reason when something did not answer (the callers trace it; the result is the same).
    strict (the start screen): what cannot be told is '?', never 'off': `ip` failing, or iwd not answering while a
    wifi interface has an address (the bar, as before, says 'off' then)."""
    why = [] if why is None else why
    try:
        rc, out, err = run(["ip", "-j", "addr", "show"], timeout=timeout)
        try:
            addrs = json.loads(out) if rc == 0 and out.strip() else []
        except ValueError as e:
            rc, err, addrs = 1, f"unreadable answer ({e})", []
        if rc != 0:
            why.append(f"ip: {(err or f'exit {rc}').strip()[:160]}")
            if strict:
                return "?", ""
        ifaces = iface_list(addrs)
        objs = iwd_objects(timeout=timeout)
        if objs is None:
            why.append("iwd: no answer")
            if strict and any(i["type"] == "wifi" and i["ipv4"] for i in ifaces):
                return "?", ""
            objs = {}
        for d in wifi_devices(objs):
            for i in ifaces:
                if i["name"] == d["name"]:
                    i["ssid"] = d["ssid"]
    except Exception as e:  # noqa: BLE001 (unknown: '?', shown as nothing; the reason goes to why)
        why.append(f"{type(e).__name__}: {e}"[:200])
        return "?", ""
    for i in ifaces:  # connected wifi first, then wired with an address
        if i["type"] == "wifi" and i.get("ssid") and i["ipv4"]:
            return "wifi", i["ssid"]
    for i in ifaces:
        if i["type"] == "ethernet" and i["ipv4"]:
            return "eth", ""
    return "off", ""


def status(check_internet=True):
    ifaces = iface_list()
    objs = iwd_objects() or {}
    for d in wifi_devices(objs):
        for i in ifaces:
            if i["name"] == d["name"]:
                i.update({"ssid": d["ssid"], "wifi_state": d["state"], "powered": d["powered"]})
    route = ip_json("route", "show", "default")
    default = {"iface": route[0].get("dev"), "gateway": route[0].get("gateway")} if route else None
    data = {"interfaces": ifaces, "default_route": default}
    if check_internet:
        data["dns"], data["internet"] = internet_check() if default else (False, False)

    if not ifaces:
        return fail("NET_NO_DEVICE", "The network hardware may not be supported. " + REPORT, data,
                    text="No network devices found.")
    lines = []
    for i in ifaces:
        extra = ""
        if i["type"] == "wifi":
            extra = f' "{i["ssid"]}"' if i.get("ssid") else f' ({i.get("wifi_state") or "off"})'
        lines.append(f'{i["name"]:<10} {i["type"]:<9} {i["state"]:<6} '
                     f'{", ".join(i["ipv4"]) or "-"}{extra}')
    if default is None:
        wifi = [i for i in ifaces if i["type"] == "wifi"]
        # Joined to a network (or with a cable in) and no address: scanning again is not the answer
        linked = next((i for i in ifaces if i.get("ssid") or (i["type"] == "ethernet" and i["state"] == "up")), None)
        if linked:
            where = f'the wifi network "{linked["ssid"]}"' if linked.get("ssid") else f'the cable ({linked["name"]})'
            return Result(False, "NET_NO_ADDRESS", data,
                          "The address comes from the network service: systemctl status systemd-networkd",
                          text="\n".join(lines + [f"Joined to {where}, but the computer has no address on it."]))
        hint = "Run: osyr net wifi scan" if wifi else "Plug in a network cable."
        looking = looking_for(objs) if wifi else None
        if looking:      # what the wifi finder (osyr-wififind) knows: not heard for how long, how many others heard
            data["wifi_search"] = looking[1]
            lines.append(looking[0])
        return Result(False, "NET_NO_LINK", data, hint, text="\n".join(lines + ["Not connected."]))
    if check_internet and not data["internet"]:
        if not data["dns"]:
            return Result(False, "NET_NO_DNS", data, "Names are resolved by a service: systemctl status systemd-resolved",
                          text="\n".join(lines + ["Connected, but names are not being resolved (no DNS)."]))
        return Result(False, "NET_NO_INTERNET", data, "The computer has an address and the router answers nothing from "
                      "outside: the fault may be the router's. Check it: ping -c 2 " + (default["gateway"] or "<router>"),
                      text="\n".join(lines + ["Connected, but no Internet access."]))
    tail = ["Internet: OK"] if check_internet else []
    return Result(True, "OK", data, text="\n".join(lines + tail))


# --- wifi ----------------------------------------------------------------------------

def networks(objs, dev):
    r = busctl("call", IWD, dev["path"], IWD + ".Station", "GetOrderedNetworks")
    nets = []
    for path, signal in (r[0] if isinstance(r, list) and r else []):
        n = objs.get(path, {}).get(IWD + ".Network")
        if not n:
            continue
        nets.append({"ssid": n.get("Name"), "security": n.get("Type"),
                     "signal_dbm": round(signal / 100), "known": "KnownNetwork" in n,
                     "connected": bool(n.get("Connected"))})
    return nets


def _ssid_key(ssid):
    return "".join(ch for ch in (ssid or "").lower() if ch.isalnum())


def match_ssid(nets, ssid):
    """The network asked for: exact or, failing that, the only one that matches ignoring
    case, spaces and punctuation (the model or voice writes "livebox 6s f406")."""
    exact = next((n for n in nets if n["ssid"] == ssid), None)
    if exact or not _ssid_key(ssid):
        return exact
    near = [n for n in nets if _ssid_key(n["ssid"]) == _ssid_key(ssid)]
    return near[0] if len(near) == 1 else None


def bars(dbm):
    return "▂▄▆█"[:max(1, min(4, (dbm + 90) // 10))]


def _wait_scan(dev, want, seconds):
    """Waits for Station.Scanning to be `want` (and for the station to exist)."""
    end = time.time() + seconds
    while time.time() < end:
        d = pick_device(iwd_objects() or {}, dev["name"])
        if d and d["station"] and d["scanning"] == want:
            return True
        time.sleep(0.25)
    return False


def scan(dev, tries=2):
    """Scans and returns the networks. On the first boot of a slow laptop
    (HP 15-ba, rtl8723be) the station takes a while to appear, iwd is busy with its
    own autoconnect scan (Scan answers Busy) and a full scan takes over 10 s: wait
    for it to start and to finish, and if nothing shows up, repeat."""
    nets = []
    for _ in range(tries):
        _wait_scan(dev, False, 15)  # station ready and no scan in progress
        started = busctl("call", IWD, dev["path"], IWD + ".Station", "Scan") is not None
        if started:
            _wait_scan(dev, True, 3)  # may be missed if it finishes very quickly
        _wait_scan(dev, False, 30)
        nets = networks(iwd_objects() or {}, dev)
        if nets:
            break
    return nets


def wifi_scan(args):
    objs = iwd_objects()
    dev = pick_device(objs or {}, args.device)
    if not dev:
        return no_wifi()
    if not ensure_powered(dev):
        return fail("WIFI_BLOCKED", "Check the wifi switch or airplane mode key.",
                    text="The wifi device cannot be turned on.")
    nets = scan(dev)
    data = {"device": dev["name"], "networks": nets}
    if not nets:
        return Result(True, "WIFI_NONE_FOUND", data, "Move closer to the router and scan again.",
                      text="No wifi networks found.")
    lines = [f'{"*" if n["connected"] else " "} {bars(n["signal_dbm"]):<4} '
             f'{n["security"]:<6} {n["ssid"]}' for n in nets]
    return Result(True, "OK", data, "Run: osyr net wifi connect <ssid>", text="\n".join(lines))


def wait_state(name, want, seconds):
    end = time.time() + seconds
    while time.time() < end:
        d = pick_device(iwd_objects() or {}, name)
        if d and d["state"] in want:
            return d
        time.sleep(0.5)
    return pick_device(iwd_objects() or {}, name)


def wait_ipv4(name, seconds):
    end = time.time() + seconds
    while time.time() < end:
        for a in ip_json("addr", "show", "dev", name):
            for i in a.get("addr_info", []):
                if i.get("family") == "inet":
                    return i["local"]
        time.sleep(0.5)
    return None


def auth_problem(reason):
    r = reason.lower()
    return "passphrase" in r or "auth" in r or "operation failed" in r


IWCTL_ERROR = re.compile(rb"(Operation [a-z ]+|Invalid [^\r\n]*|[^\r\n]*(?:failed|not found|Aborted)[^\r\n]*)")


def iwctl_asking(dev_name, ssid, password, timeout=45):
    """Connects with iwctl by answering its prompt ("Passphrase:") on a pseudo-terminal:
    with --passphrase the password would show in the process list (ps,
    /proc/<pid>/cmdline) while it connects. iwctl only asks in interactive mode
    and only accepts input typed letter by letter (all at once it answers
    "Operation aborted"; checked with iwd 3.12). Returns (rc, reason) like run()."""
    import pty
    import select
    try:
        pid, fd = pty.fork()
    except OSError as e:
        return 1, str(e)
    if pid == 0:  # child: interactive iwctl with the pseudo-terminal as its terminal
        try:
            os.execvpe("iwctl", ["iwctl"], dict(os.environ, TERM="dumb", COLUMNS="200"))
        finally:
            os._exit(127)

    def typed(text):
        for ch in text.encode():
            os.write(fd, bytes([ch]))
            time.sleep(0.02)

    out, phase, error, mark = b"", "start", None, 0
    deadline = time.monotonic() + timeout
    next_check = 0
    try:
        while time.monotonic() < deadline:
            if select.select([fd], [], [], 0.3)[0]:
                try:
                    chunk = os.read(fd, 4096)
                except OSError:  # EIO: iwctl has finished
                    break
                if not chunk:
                    break
                out += chunk
            if phase == "start" and b"[iwd]" in out:
                q = ssid.replace("\\", "\\\\").replace('"', '\\"')
                typed(f'station {dev_name} connect "{q}"\r')
                phase, mark = "connect", len(out)
            elif phase == "connect" and b"Passphrase:" in out[mark:]:
                time.sleep(0.2)
                typed(password + "\r")
                phase, mark = "sent", len(out)
            if phase in ("connect", "sent"):
                m = IWCTL_ERROR.search(re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", out[mark:]))
                if m:
                    error = m.group(1).decode(errors="replace").strip()
                    break
                if time.monotonic() >= next_check:  # no error: already connected?
                    next_check = time.monotonic() + 1
                    d = pick_device(iwd_objects() or {}, dev_name)
                    if d and d["state"] == "connected" and d["ssid"] == ssid:
                        break
        else:
            error = "timed out"
    finally:
        try:
            os.write(fd, b"quit\r")
        except OSError:
            pass
        end = time.monotonic() + 3
        done = 0
        while time.monotonic() < end:
            done, _ = os.waitpid(pid, os.WNOHANG)
            if done:
                break
            time.sleep(0.1)
        if not done:
            os.kill(pid, 9)
            os.waitpid(pid, 0)
        os.close(fd)
    if phase == "start" and not error:
        error = "iwctl did not start"
    return (1, error) if error else (0, "")


def attempt(dev, ssid, password):
    """One attempt with iwctl; returns (connected device or None, reason)."""
    if password is not None and not (8 <= len(password.encode()) <= 63
                                     or re.fullmatch(r"[0-9a-fA-F]{64}", password)):
        return None, "the passphrase must have 8 to 63 characters"
    if password is None:
        cmd = ["iwctl", "--dont-ask", "station", dev["name"], "connect", ssid]  # no credentials: fail, do not wait
        rc, out, err = run(cmd, timeout=45)
    else:
        rc, err = iwctl_asking(dev["name"], ssid, password)
        out = ""
    d = wait_state(dev["name"], ("connected",), 5 if rc else 20)
    if d and d["state"] == "connected" and d["ssid"] == ssid:
        return d, ""
    # iwctl colours its output: without ANSI codes, the last line with text
    plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", out + err)
    msg = [m.strip() for m in plain.splitlines() if m.strip()]
    return None, msg[-1] if msg else "connection failed"


def wifi_connect(args):
    objs = iwd_objects()
    dev = pick_device(objs or {}, args.device)
    if not dev:
        return no_wifi()
    if not ensure_powered(dev):
        return fail("WIFI_BLOCKED", "Check the wifi switch or airplane mode key.",
                    text="The wifi device cannot be turned on.")
    nets = networks(iwd_objects() or {}, dev)
    if not match_ssid(nets, args.ssid):
        nets = scan(dev)  # without a recent scan, iwd does not know it yet
    target = match_ssid(nets, args.ssid)
    if target is None:
        return fail("WIFI_NOT_FOUND", "Run: osyr net wifi scan", {"ssid": args.ssid},
                    text=f'Network "{args.ssid}" not found.')
    args.ssid = target["ssid"]
    if target["connected"]:
        ip = wait_ipv4(dev["name"], 1)
        return Result(True, "OK", {"ssid": args.ssid, "device": dev["name"], "ipv4": ip},
                      text=f'Already connected to "{args.ssid}".')

    password = args.password
    if args.password_stdin:  # from another program (chat, first boot): never on the command line
        password = sys.stdin.readline().rstrip("\r\n") or None
    needs = target["security"] in ("psk", "wep") and (not target["known"] or args.ask)
    if needs and password is None:
        if args.json or not sys.stdin.isatty():
            return fail("WIFI_NEEDS_PASSWORD",
                        f"Run in a terminal: osyr net wifi connect '{args.ssid}' (it asks for the password)",
                        {"ssid": args.ssid}, text=f'"{args.ssid}" needs a password.')
        password = getpass.getpass(f'Password for "{args.ssid}": ')
    if target["security"] == "8021x":
        return fail("WIFI_UNSUPPORTED", "Enterprise (802.1X) networks are not supported yet.",
                    {"ssid": args.ssid})

    # If a password is given, it is always handed over: if the saved one no longer
    # works (the router's changed), iwd asks the agent, uses this one and saves it.
    d, reason = attempt(dev, args.ssid, password)
    if d is None:
        if needs or auth_problem(reason):
            code, hint = "WIFI_AUTH_FAILED", "Check the password and try again."
            if target["known"] and not needs:
                hint = f"Run in a terminal: osyr net wifi connect '{args.ssid}' --ask (it asks for the new password)"
        else:
            code, hint = "WIFI_CONNECT_FAILED", "It may be a fault in OSYR. " + REPORT
        return fail(code, hint, {"ssid": args.ssid, "reason": reason},
                    text=f'Could not connect to "{args.ssid}": {reason}')
    ip = wait_ipv4(dev["name"], 15)
    data = {"ssid": args.ssid, "device": dev["name"], "ipv4": ip}
    if not ip:
        return Result(False, "NET_NO_IP", data, "It may be a fault in OSYR. " + REPORT,
                      text=f'Connected to "{args.ssid}" but got no IP address.')
    return Result(True, "OK", data, text=f'Connected to "{args.ssid}" ({ip}).')


def wifi_disconnect(args):
    dev = pick_device(iwd_objects() or {}, args.device)
    if not dev:
        return no_wifi()
    if dev["state"] != "connected":
        return Result(True, "OK", {"device": dev["name"]}, text="Not connected.")
    busctl("call", IWD, dev["path"], IWD + ".Station", "Disconnect")
    wait_state(dev["name"], ("disconnected",), 5)
    return Result(True, "OK", {"device": dev["name"], "ssid": dev["ssid"]},
                  text=f'Disconnected from "{dev["ssid"]}".')


# --- firewall (nftables) -----------------------------------------------------------

NFT = "/usr/sbin/nft"
NFT_CONF = os.environ.get("OSYR_NFT_CONF", "/etc/nftables.conf")
NFT_DIR = os.environ.get("OSYR_NFT_DIR", "/etc/nftables.d")
FIREWALL_SERVICE = "osyr-firewall.service"


def nft_ruleset():
    """The active rules as 'nft list ruleset' prints them, or None if they cannot be read. Only
    root reads them: /etc/sudoers.d/zz-osyr-firewall lets this one command run without a password."""
    rc, out, _ = run([security.SUDO, "-n", NFT, "list", "ruleset"])
    return out if rc == 0 else None


def nft_configured():
    """The rules osyr-firewall loads (the main file, then the local ones), for when the active
    ones cannot be read."""
    parts = []
    for path in [NFT_CONF] + sorted(glob.glob(os.path.join(NFT_DIR, "*.nft"))):
        try:
            with open(path) as f:
                parts.append(f.read())
        except OSError:
            pass
    return "\n".join(parts) if parts else None


def parse_ruleset(text):
    """[{"table", "chain", "hook", "policy", "rules"}] from nft's own syntax: what 'nft list ruleset'
    prints and the files it loads ('add rule <family> <table> <chain> <rule>' lines included)."""
    chains, stack, cur = {}, [], None

    def chain(key):
        return chains.setdefault(key, {"table": key[0], "chain": key[1], "hook": None, "policy": None, "rules": []})

    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        m = re.match(r"add rule (\S+) (\S+) (\S+) (.+)$", line)
        if m and not stack:
            chain((f"{m[1]} {m[2]}", m[3]))["rules"].append(m[4].strip())
            continue
        if line.endswith("{"):
            head = line[:-1].split()
            if head[:1] == ["table"] and len(head) >= 2:
                stack.append(("table", " ".join(head[1:3]) if len(head) >= 3 else "ip " + head[1]))
            elif head[:1] == ["chain"] and len(head) >= 2 and stack and stack[-1][0] == "table":
                cur = (stack[-1][1], head[1])
                chain(cur)
                stack.append(("chain", cur))
            else:  # a set, a map, a flowtable: not rules
                stack.append(("other", None))
            continue
        if line.startswith("}"):
            if stack and stack.pop()[0] == "chain":
                cur = None
            continue
        if not stack or stack[-1][0] != "chain" or cur is None:
            continue
        m = re.match(r"type (\S+) hook (\S+)", line)
        if m:
            p = re.search(r"policy (\w+)", line)
            # (only filter chains decide what passes: nat and route chains rewrite)
            chains[cur].update(hook=m[2] if m[1] == "filter" else None, policy=p[1] if p else "accept")
            continue
        chains[cur]["rules"].append(re.sub(r"\s*counter packets \d+ bytes \d+", "", line))
    return list(chains.values())


def shared_ports(text):
    """The ports 'osyr share' has open now: the elements of the set share4 of inet osyr, as nft lists
    them ('elements = { 192.168.1.0/24 . 40123 timeout 11m expires 9m58s }'), as open ports."""
    m = re.search(r"\bset share4\s*\{(.*?)\n\s*\}", text or "", re.S)
    if not m:
        return []
    e = re.search(r"elements\s*=\s*\{([^}]*)\}", m[1])
    out = []
    for net, port in re.findall(r"(\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?)\s*\.\s*(\d{1,5})", e[1] if e else ""):
        item = {"proto": "tcp", "port": port, "from": net, "by": "osyr share"}
        if item not in out:
            out.append(item)
    return out


def bare_rule(rule):
    """A rule without what does not decide: its comment and its counters."""
    rule = re.sub(r'\s*\bcomment\s+("(?:[^"\\]|\\.)*"|\S+)', "", rule)
    return re.sub(r"\s*\bcounter(\s+packets\s+\d+\s+bytes\s+\d+)?", "", rule).strip()


def describe_rule(rule):
    """What one rule of an incoming chain does: ("port", {"proto", "port", "from"}), ("allow", plain
    words), ("block", the rule), ("jump", the chain it goes on in), ("other", the rule) or ("skip", None).
    The verdict is read with the comment and the counters taken off: 'tcp dport 22 accept comment "ssh"'
    accepts."""
    bare = bare_rule(rule)
    m = re.search(r"\b(jump|goto)\s+(\S+)\s*$", bare)
    if m:
        return "jump", m[2]
    verdicts = re.findall(r"\b(accept|drop|reject)\b", bare)
    verdict = verdicts[-1] if verdicts else None
    if verdict in ("drop", "reject"):
        return ("skip", None) if "ct state invalid" in bare else ("block", rule)
    if verdict != "accept":
        return "other", rule
    if re.search(r"\biif(name)? \"?lo\"?(\s|$)", bare):
        return "allow", "this computer's own connections to itself (loopback)"
    if "ct state" in bare and re.search(r"established|related", bare):
        return "allow", "replies to connections opened from this computer"
    if re.search(r"udp sport 67 udp dport 68|udp sport 547 udp dport 546", bare):
        return "allow", "DHCP replies (the router giving this computer its address)"
    if re.search(r"\bip6? daddr (224\.0\.0\.251|ff02::fb) udp dport 5353\b", bare):
        # only what is sent to the mDNS group: printers and scanners answering Avahi (osyr print, osyr scan)
        return "allow", "mDNS answers on the local network (finding printers and scanners)"
    if "dport" not in bare and re.search(r"ipv6-icmp|icmpv6", bare):
        return "allow", "IPv6 control messages (ICMPv6)"
    if "dport" not in bare and re.search(r"\bicmp\b", bare):
        return "allow", "ping and network control messages (ICMP)"
    if "@share4" in bare:
        return "allow", ("one port, for a few minutes, from the home network only, while 'osyr share' sends or "
                         "receives files (listed with the open ports while it runs)")
    m = re.search(r"\b(tcp|udp|th) dport (\{[^}]*\}|\S+)", bare)
    if m:
        src = re.search(r"\bip6? saddr (\{[^}]*\}|\S+)", bare)
        return "port", {"proto": "tcp/udp" if m[1] == "th" else m[1], "port": m[2].strip("{} ").replace(" ", ""),
                        "from": src[1].strip("{} ") if src else "anywhere"}
    return "allow", rule


def chain_rules(chains, c, seen=None):
    """The rules a packet meets in chain c: those of the chains it jumps to (in its own table) in
    their place, once each."""
    seen = (seen or set()) | {(c["table"], c["chain"])}
    out = []
    for r in c["rules"]:
        kind, what = describe_rule(r)
        target = next((x for x in chains if x["table"] == c["table"] and x["chain"] == what), None) \
            if kind == "jump" else None
        if target is not None and (target["table"], target["chain"]) not in seen:
            out.extend(chain_rules(chains, target, seen))
        else:
            out.append(r)
    return out


def firewall_summary(chains):
    def hooked(hook):
        return [c for c in chains if c["hook"] == hook]

    def blocks(cs):
        return any(c["policy"] in ("drop", "reject") for c in cs)

    # Every table's input chain sees each packet: a port another table accepts is open only when the
    # chains that drop by default (osyr's own) accept it too
    inputs = hooked("input")
    described = {id(c): [describe_rule(r) for r in chain_rules(chains, c)] for c in inputs}
    allowed, ports, other = [], [], []
    for c in inputs:
        for kind, what in described[id(c)]:
            if kind == "port":
                stoppers = [x["table"] for x in inputs if x is not c and x["policy"] in ("drop", "reject")
                            and ("port", what) not in described[id(x)]]
                if not stoppers:
                    if what not in ports:
                        ports.append(what)
                else:
                    other.append(f"{what['port']}/{what['proto']} accepted by table {c['table']} but not open: "
                                 f"table {', '.join(stoppers)} drops it")
            elif kind == "allow" and what not in allowed:
                allowed.append(what)
            elif kind in ("block", "other", "jump"):
                other.append(what if kind != "jump" else f"jump {what}")
    outs = hooked("output")
    return {"tables": sorted({c["table"] for c in chains}),
            "incoming": {"default": "blocked" if blocks(inputs) else "allowed", "allowed": allowed,
                         "open_ports": ports, "other_rules": other},
            "outgoing": {"default": "blocked" if blocks(outs) else "allowed",
                         "rules": [r for c in outs for r in c["rules"]]},
            "forwarding": "blocked" if blocks(hooked("forward")) else "allowed"}


def firewall_text(s, live):
    if not s["tables"]:
        return f"No firewall rules are {'active' if live else 'configured'}: anything can come in."
    inc, outg = s["incoming"], s["outgoing"]
    lines = [f"{'Active' if live else 'Configured'} firewall (nftables, table {', '.join(s['tables'])}):"]
    lines.append("Incoming: blocked, except " + ("; ".join(inc["allowed"]) or "nothing") + "."
                 if inc["default"] == "blocked" else "Incoming: allowed (nothing filters what comes in).")
    lines.append("Open ports: " + (", ".join(f"{p['port']}/{p['proto']}" + ("" if p["from"] == "anywhere"
                                                                             else f" from {p['from']}")
                                             + (f" ({p['by']}, for a few minutes)" if p.get("by") else "")
                                             for p in inc["open_ports"]) or "none") + ".")
    if inc["other_rules"]:
        lines.append("Other incoming rules: " + "; ".join(inc["other_rules"][:8]))
    lines.append("Outgoing: " + ("everything allowed." if outg["default"] == "allowed" and not outg["rules"]
                                 else f"{outg['default']} by default; rules: " + "; ".join(outg["rules"][:8])))
    lines.append(f"Forwarding between networks: {s['forwarding']}.")
    return "\n".join(lines)


def firewall(args):
    _, out, _ = run(["systemctl", "is-active", FIREWALL_SERVICE])
    service = out.strip() or "unknown"
    text = nft_ruleset()
    live = text is not None
    if not live:
        text = nft_configured()
        if text is None:
            return fail("FIREWALL_UNREADABLE", "Run: systemctl status osyr-firewall", {"service": service},
                        text="The firewall rules could not be read.")
    s = firewall_summary(parse_ruleset(text))
    s["incoming"]["open_ports"] += shared_ports(text) if live else []
    words = firewall_text(s, live)
    if not live:
        words = (f"The active rules could not be read; these are the rules the firewall loads "
                 f"(osyr-firewall is {service}).\n" + words)
    return Result(data={"service": service, "source": "active" if live else "configured", **s}, text=words,
                  hint=None if s["incoming"]["open_ports"] else
                  "To open a port, the user adds a rule in /etc/nftables.d/ (example in /etc/nftables.conf) "
                  "and runs: sudo systemctl reload osyr-firewall")


class Words(argparse.Action):
    """A name given as several words without quotes ('connect Sony WH-1000XM4') is one name."""

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, " ".join(values))


def register(sub):
    p = sub.add_parser("net", help="network: status, wifi and firewall")
    s = p.add_subparsers(dest="action", required=True)
    s.add_parser("status", help="interfaces, addresses and Internet access").set_defaults(
        func=lambda a: status())
    s.add_parser("firewall", help="the active firewall rules: what may come in and go out (changes nothing)"
                 ).set_defaults(func=firewall)
    w = s.add_parser("wifi", help="wifi networks").add_subparsers(dest="wifi_action", required=True)
    sc = w.add_parser("scan", help="list nearby networks")
    sc.add_argument("--device")
    sc.set_defaults(func=wifi_scan)
    c = w.add_parser("connect", help="connect to a network")
    c.add_argument("ssid", nargs="+", action=Words)
    c.add_argument("--password", help="visible to other programs while it connects: better let it ask")
    c.add_argument("--password-stdin", action="store_true", help="read the password from the first line of stdin")
    c.add_argument("--ask", action="store_true", help="ask for the password even if the network is saved")
    c.add_argument("--device")
    c.set_defaults(func=wifi_connect)
    d = w.add_parser("disconnect", help="disconnect from the current network")
    d.add_argument("--device")
    d.set_defaults(func=wifi_disconnect)
