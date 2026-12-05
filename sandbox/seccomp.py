#!/usr/bin/env python3
"""Writes the sandbox sessions' system-call filter (seccomp, classic BPF, x86_64)
to standard output, for bwrap's --seccomp.

The container already has no privileges, no network and its own namespaces;
this closes kernel doors that nothing in a session needs: new namespaces,
mounting, tracing other processes, kernel keys, BPF, performance counters,
io_uring, modules, and sockets other than Unix ones and TCP and UDP ones (the
session has no network, but the chat talks to its relay on the container's
loopback). Calls newer than the list below do not exist here (ENOSYS).
Everything else is allowed.
"""
import struct
import sys

ARCH_X86_64 = 0xC000003E
ALLOW, KILL = 0x7FFF0000, 0x80000000
EPERM, ENOSYS, EAFNOSUPPORT, EPROTONOSUPPORT = 1, 38, 97, 93

DENIED = {
    "ptrace": 101, "process_vm_readv": 310, "process_vm_writev": 311, "kcmp": 312, "pidfd_getfd": 438,
    "process_madvise": 440,
    "mount": 165, "umount2": 166, "pivot_root": 155, "chroot": 161, "open_tree": 428, "move_mount": 429,
    "fsopen": 430, "fsconfig": 431, "fsmount": 432, "fspick": 433, "mount_setattr": 442,
    "name_to_handle_at": 303, "open_by_handle_at": 304,
    "unshare": 272, "setns": 308,
    "swapon": 167, "swapoff": 168, "reboot": 169, "sethostname": 170, "setdomainname": 171,
    "init_module": 175, "delete_module": 176, "finit_module": 313, "kexec_load": 246, "kexec_file_load": 320,
    "acct": 163, "quotactl": 179, "quotactl_fd": 443, "nfsservctl": 180, "syslog": 103,
    "add_key": 248, "request_key": 249, "keyctl": 250,
    "bpf": 321, "perf_event_open": 298, "userfaultfd": 323, "lookup_dcookie": 212,
    "io_uring_setup": 425, "io_uring_enter": 426, "io_uring_register": 427,
    "personality": 135, "iopl": 172, "ioperm": 173, "modify_ldt": 154, "vhangup": 153,
}
CLONE, CLONE3, SOCKET, SOCKETPAIR, IOCTL = 56, 435, 41, 53, 16
FCHMODAT2 = 452
FIRST_UNKNOWN = 444             # the list was written for the calls up to quotactl_fd (443)
CLONE_NEW = 0x7E020080          # every CLONE_NEW* flag
TIOCSTI, TIOCLINUX, TIOCSETD = 0x5412, 0x541C, 0x5423
AF_UNIX, AF_INET, AF_INET6 = 1, 2, 10
SOCK_STREAM, SOCK_DGRAM, SOCK_TYPE_MASK = 1, 2, 0xF
IPPROTO_TCP, IPPROTO_UDP = 6, 17

LD, AND, JEQ, JGE, JSET, RET = 0x20, 0x54, 0x15, 0x35, 0x45, 0x06
NR, ARCH = 0, 4


def arg(n):
    return 16 + 8 * n   # its low 32 bits


def program():
    p, fixups, labels = [], [], {}

    def add(code, k, jt=0, jf=0):   # a jump goes to a number of instructions to skip or to a label
        for which, target in ((1, jt), (2, jf)):
            if isinstance(target, str):
                fixups.append((len(p), which, target))
        p.append([code, 0 if isinstance(jt, str) else jt, 0 if isinstance(jf, str) else jf, k])

    def label(name):
        labels[name] = len(p)
    errno = lambda e: 0x00050000 | e  # noqa: E731
    add(LD, ARCH)
    add(JEQ, ARCH_X86_64, 1, 0)
    add(RET, KILL)
    add(LD, NR)
    add(JGE, 0x40000000, 0, 1)      # the x32 numbers: the same calls under other names
    add(RET, errno(EPERM))
    add(JGE, FIRST_UNKNOWN, 0, 2)   # calls newer than this list: they do not exist here
    add(JEQ, FCHMODAT2, "ok", 0)    # (but the C library's chmod and cp use this one)
    add(RET, errno(ENOSYS))
    for nr in sorted(DENIED.values()):
        add(JEQ, nr, 0, 1)
        add(RET, errno(EPERM))
    add(JEQ, CLONE3, 0, 1)          # its flags are behind a pointer: the C library falls back to clone
    add(RET, errno(ENOSYS))
    add(JEQ, CLONE, 0, 4)
    add(LD, arg(0))
    add(JSET, CLONE_NEW, 0, 1)
    add(RET, errno(EPERM))
    add(RET, ALLOW)
    add(JEQ, SOCKET, 0, "pair")
    add(LD, arg(0))
    add(JEQ, AF_UNIX, "ok", 0)
    add(JEQ, AF_INET, "inet", 0)
    add(JEQ, AF_INET6, "inet", "nofamily")
    label("inet")                   # Internet sockets: TCP and UDP only
    add(LD, arg(1))
    add(AND, SOCK_TYPE_MASK)        # without SOCK_NONBLOCK and SOCK_CLOEXEC
    add(JEQ, SOCK_STREAM, "stream", 0)
    add(JEQ, SOCK_DGRAM, 0, "noproto")
    add(LD, arg(2))
    add(JEQ, 0, "ok", 0)
    add(JEQ, IPPROTO_UDP, "ok", "noproto")
    label("stream")
    add(LD, arg(2))
    add(JEQ, 0, "ok", 0)
    add(JEQ, IPPROTO_TCP, "ok", "noproto")
    label("pair")                   # socketpair: the same families as socket
    add(JEQ, SOCKETPAIR, 0, "ioctl")
    add(LD, arg(0))
    add(JEQ, AF_UNIX, "ok", 0)
    add(JEQ, AF_INET, "ok", 0)
    add(JEQ, AF_INET6, "ok", "nofamily")
    label("ioctl")
    add(JEQ, IOCTL, 0, "ok")
    add(LD, arg(1))
    add(JEQ, TIOCSTI, "deny", 0)    # typing into the terminal on someone's behalf
    add(JEQ, TIOCLINUX, "deny", 0)
    add(JEQ, TIOCSETD, "deny", "ok")  # changing a terminal's line discipline
    label("deny")
    add(RET, errno(EPERM))
    label("ok")
    add(RET, ALLOW)
    label("noproto")
    add(RET, errno(EPROTONOSUPPORT))
    label("nofamily")
    add(RET, errno(EAFNOSUPPORT))
    for at, which, name in fixups:
        p[at][which] = labels[name] - at - 1
    return b"".join(struct.pack("<HBBI", code, jt, jf, k) for code, jt, jf, k in p)


if __name__ == "__main__":
    sys.stdout.buffer.write(program())
