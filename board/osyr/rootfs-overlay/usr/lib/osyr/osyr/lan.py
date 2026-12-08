"""The home network this computer is on: its address and its subnet (osyr share).

Used by `osyr share` (to choose the address it listens on) and by its firewall helper
(/usr/lib/osyr/osyr-share-port, run as root: it works out the subnet itself and never takes it
from its caller). Only the Python library and `ip`, called by its full path.

The rule: a physical interface (wifi or cable, never a VPN, a container bridge or the loopback)
with a private IPv4 address (10/8, 172.16/12, 192.168/16) on a subnet no larger than a /16. The
default route's interface wins when it is one of those; otherwise there must be exactly one.
A public address is refused: OSYR never serves files on one.
"""
import ipaddress
import json
import os
import subprocess

PRIVATE = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
MIN_PREFIX = 16  # a larger network (a /8 of a company) is not a home: refused
# The tests only: "127.0.0.1/8" or a private "addr/prefix" instead of reading the interfaces. A public
# address given here is refused like any other.
OVERRIDE = "OSYR_SHARE_LAN"


class LanError(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code, self.text = code, text


def tool(name):
    """A program by its full path (the firewall helper runs this as root)."""
    for d in ("/usr/sbin", "/sbin", "/usr/bin", "/bin"):
        if os.access(os.path.join(d, name), os.X_OK):
            return os.path.join(d, name)
    return "/usr/sbin/" + name


def ip_json(*args):
    try:
        p = subprocess.run([tool("ip"), "-j", *args], capture_output=True, text=True, timeout=10)
        return json.loads(p.stdout or "[]") if p.returncode == 0 else []
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def physical(name):
    return name != "lo" and os.path.exists(f"/sys/class/net/{name}/device")


def private(addr):
    a = ipaddress.ip_address(addr)
    return a.version == 4 and any(a in n for n in PRIVATE)


def pick(routes, addrs, is_physical=physical):
    """{iface, addr, prefix, network} of the home network, from `ip -j -4 route show default` and
    `ip -j -4 addr show`; LanError when there is none that may be used."""
    found, public = [], False
    for a in addrs:
        name = a.get("ifname", "")
        if not is_physical(name) or "UP" not in (a.get("flags") or []):
            continue
        for i in a.get("addr_info", []):
            if i.get("family") != "inet" or not i.get("local"):
                continue
            if not private(i["local"]):
                public = public or not ipaddress.ip_address(i["local"]).is_link_local
                continue
            found.append((name, i["local"], int(i.get("prefixlen", 32))))
    if not found:
        if public:
            raise LanError("SHARE_PUBLIC_IP", "This computer is on a network with a public address: files are "
                                              "never shared on one. Use your home wifi.")
        raise LanError("SHARE_NO_LAN", "This computer is not on a home network (wifi or cable).")
    default = next((r.get("dev") for r in routes if r.get("dev")), None)
    chosen = [f for f in found if f[0] == default] or (found if len({f[0] for f in found}) == 1 else [])
    if not chosen:
        raise LanError("SHARE_MANY_LANS", "This computer is on more than one network at once: "
                                          "unplug the cable or turn the wifi off, and try again.")
    name, addr, prefix = chosen[0]
    if prefix < MIN_PREFIX:
        raise LanError("SHARE_BIG_NET", f"This network is too large to be a home one (/{prefix}): "
                                        "files are not shared on it.")
    net = ipaddress.ip_network(f"{addr}/{prefix}", strict=False)
    return {"iface": name, "addr": addr, "prefix": prefix, "network": str(net)}


def current():
    fake = os.environ.get(OVERRIDE)
    if fake:
        addr, _, prefix = fake.partition("/")
        prefix = int(prefix or 32)
        if ipaddress.ip_address(addr).is_loopback:
            return {"iface": "lo", "addr": addr, "prefix": prefix,
                    "network": str(ipaddress.ip_network(f"{addr}/{prefix}", strict=False))}
        return pick([{"dev": "fake0"}], [{"ifname": "fake0", "flags": ["UP"], "addr_info": [
            {"family": "inet", "local": addr, "prefixlen": prefix}]}], lambda n: True)
    return pick(ip_json("-4", "route", "show", "default"), ip_json("-4", "addr", "show"))
