#!/usr/bin/env python3
"""Cases for the sessions' system-call filter (sandbox/seccomp.py): a table of calls with
their arguments and the verdict expected, run through a small interpreter of the filter's
program, so that a changed verdict fails here. Needs nothing but Python."""
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "sandbox"))
import seccomp  # noqa: E402

ALLOW = seccomp.ALLOW
KILL = seccomp.KILL


def errno(e):
    return 0x00050000 | e


def run(program, nr, args=(), arch=seccomp.ARCH_X86_64):
    """The verdict of a classic BPF program for one call, as the kernel's seccomp would give it."""
    data = struct.pack("<IIQ6Q", nr, arch, 0, *(list(args) + [0] * 6)[:6])
    insns = [struct.unpack_from("<HBBI", program, i) for i in range(0, len(program), 8)]
    a, pc = 0, 0
    while True:
        code, jt, jf, k = insns[pc]
        pc += 1
        if code == seccomp.LD:
            a = struct.unpack_from("<I", data, k)[0]
        elif code == seccomp.AND:
            a &= k
        elif code in (seccomp.JEQ, seccomp.JGE, seccomp.JSET):
            hit = {seccomp.JEQ: a == k, seccomp.JGE: a >= k, seccomp.JSET: bool(a & k)}[code]
            pc += jt if hit else jf
        elif code == seccomp.RET:
            return k
        else:
            raise ValueError(f"unknown instruction {code:#x}")


EPERM, ENOSYS, EAFNOSUPPORT, EPROTONOSUPPORT = errno(1), errno(38), errno(97), errno(93)
SOCK_NONBLOCK_CLOEXEC = 0x80800
NR = dict(read=0, write=1, ioctl=16, socket=41, socketpair=53, clone=56, ptrace=101, mount=165, unshare=272,
          clone3=435, quotactl_fd=443, landlock_create_ruleset=444, fchmodat2=452, statmount=457,
          listmount=458, open_tree_attr=467, listns=470)
TIOCSTI, TIOCLINUX, TIOCSETD, TCGETS = 0x5412, 0x541C, 0x5423, 0x5401

CASES = [
    # (name, call number, arguments, verdict)
    ("read", NR["read"], (0, 0, 0), ALLOW),
    ("write", NR["write"], (1, 0, 0), ALLOW),
    ("ptrace", NR["ptrace"], (), EPERM),
    ("mount", NR["mount"], (), EPERM),
    ("unshare", NR["unshare"], (0x10000000,), EPERM),
    ("clone-thread", NR["clone"], (0x3D0F00,), ALLOW),
    ("clone-new-user", NR["clone"], (0x10000000 | 17,), EPERM),
    ("clone3", NR["clone3"], (), ENOSYS),
    ("x32-number", 0x40000000 | NR["read"], (), EPERM),
    # calls newer than the filter's list
    ("last-listed", NR["quotactl_fd"], (), EPERM),
    ("landlock", NR["landlock_create_ruleset"], (), ENOSYS),
    ("fchmodat2", NR["fchmodat2"], (), ALLOW),
    ("statmount", NR["statmount"], (), ENOSYS),
    ("listmount", NR["listmount"], (), ENOSYS),
    ("open_tree_attr", NR["open_tree_attr"], (), ENOSYS),
    ("listns", NR["listns"], (), ENOSYS),
    ("far-number", 5000, (), ENOSYS),
    # ioctl
    ("ioctl-ordinary", NR["ioctl"], (0, TCGETS), ALLOW),
    ("ioctl-tiocsti", NR["ioctl"], (0, TIOCSTI), EPERM),
    ("ioctl-tioclinux", NR["ioctl"], (0, TIOCLINUX), EPERM),
    ("ioctl-tiocsetd", NR["ioctl"], (0, TIOCSETD), EPERM),
    # socket: Unix, then Internet as TCP and UDP only, then every other family
    ("socket-unix-stream", NR["socket"], (1, 1, 0), ALLOW),
    ("socket-unix-dgram-cloexec", NR["socket"], (1, 2 | SOCK_NONBLOCK_CLOEXEC, 0), ALLOW),
    ("socket-unix-seqpacket", NR["socket"], (1, 5, 0), ALLOW),
    ("socket-tcp-default", NR["socket"], (2, 1, 0), ALLOW),
    ("socket-tcp-nonblock", NR["socket"], (2, 1 | SOCK_NONBLOCK_CLOEXEC, 6), ALLOW),
    ("socket-udp-default", NR["socket"], (2, 2, 0), ALLOW),
    ("socket-udp", NR["socket"], (2, 2, 17), ALLOW),
    ("socket6-tcp", NR["socket"], (10, 1, 0), ALLOW),
    ("socket6-udp", NR["socket"], (10, 2, 17), ALLOW),
    ("socket-stream-with-udp", NR["socket"], (2, 1, 17), EPROTONOSUPPORT),
    ("socket-dgram-with-tcp", NR["socket"], (2, 2, 6), EPROTONOSUPPORT),
    ("socket-sctp", NR["socket"], (2, 1, 132), EPROTONOSUPPORT),
    ("socket-sctp-seqpacket", NR["socket"], (2, 5, 132), EPROTONOSUPPORT),
    ("socket-l2tp", NR["socket"], (2, 2, 115), EPROTONOSUPPORT),
    ("socket-icmp", NR["socket"], (2, 2, 1), EPROTONOSUPPORT),
    ("socket-raw", NR["socket"], (2, 3, 1), EPROTONOSUPPORT),
    ("socket6-raw", NR["socket"], (10, 3, 58), EPROTONOSUPPORT),
    ("socket-netlink", NR["socket"], (16, 2, 0), EAFNOSUPPORT),
    ("socket-packet", NR["socket"], (17, 2, 0), EAFNOSUPPORT),
    ("socket-tipc", NR["socket"], (30, 2, 0), EAFNOSUPPORT),
    ("socket-alg", NR["socket"], (38, 5, 0), EAFNOSUPPORT),
    ("socket-kcm", NR["socket"], (41, 5, 0), EAFNOSUPPORT),
    # socketpair: the same families as socket
    ("socketpair-unix", NR["socketpair"], (1, 1, 0), ALLOW),
    ("socketpair-unix-cloexec", NR["socketpair"], (1, 1 | SOCK_NONBLOCK_CLOEXEC, 0), ALLOW),
    ("socketpair-tipc", NR["socketpair"], (30, 2, 0), EAFNOSUPPORT),
    ("socketpair-alg", NR["socketpair"], (38, 5, 0), EAFNOSUPPORT),
    ("socketpair-netlink", NR["socketpair"], (16, 2, 0), EAFNOSUPPORT),
    ("socketpair-kcm", NR["socketpair"], (41, 5, 0), EAFNOSUPPORT),
]


def main():
    program = seccomp.program()
    bad = []
    for name, nr, args, want in CASES:
        got = run(program, nr, args)
        if got != want:
            bad.append(f"{name}: {got:#x} instead of {want:#x}")
    got = run(program, NR["read"], (), arch=0x40000003)
    if got != KILL:
        bad.append(f"other-architecture: {got:#x} instead of {KILL:#x}")
    # the high half of an argument is not part of the family or the type
    got = run(program, NR["socket"], (30 | (1 << 32), 2, 0))
    if got != EAFNOSUPPORT:
        bad.append(f"high-bits-in-family: {got:#x}")
    for b in bad:
        print("FAIL", b)
    print(f"seccomp cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
