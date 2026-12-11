/* What the two video processes of OSYR's calls may not do (docs/VIDEO-CALLS-PLAN.md 8.2, SECURITY.md 10c).
 * The same file is in package/osyr-call-capture/src and package/osyr-call-view/src (the tests check they match). */
#ifndef OSYR_SANDBOX_H
#define OSYR_SANDBOX_H

/* An empty network namespace (no interface but a loopback that is down), when the kernel lets this process make
 * one (CAP_SYS_ADMIN; an ordinary process usually cannot): 1 if made, 0 if not. The seccomp filter below is what
 * holds in any case. */
int sandbox_netns(void);

/* no_new_privs and a seccomp filter: socket() only for AF_UNIX (the Wayland socket), any other family (AF_INET,
 * AF_INET6, AF_PACKET, AF_NETLINK, ...) refused with EACCES; io_uring refused (it can open sockets past the
 * filter); x32 and 32-bit system calls refused or fatal. 0 when installed, -1 (errno set) if not. */
int sandbox_seccomp(void);

/* Test mode (--selftest-sandbox): installs both, then tries socket() for each family and prints one JSON line
 * {"netns":bool,"seccomp":bool,"AF_INET":"EACCES",...,"AF_UNIX":"ok"}. Exit code 0 when the filter held. */
int sandbox_selftest(void);

#endif
