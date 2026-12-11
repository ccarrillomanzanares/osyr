/* See sandbox.h. Kept identical in package/osyr-call-capture/src and package/osyr-call-view/src. */
#include <errno.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <sched.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <unistd.h>

#include "sandbox.h"

#if !defined(__x86_64__)
#error "the seccomp filter is written for x86_64"
#endif

#ifndef __NR_io_uring_setup
#define __NR_io_uring_setup 425
#endif

int sandbox_netns(void)
{
	return unshare(CLONE_NEWNET) == 0;
}

int sandbox_seccomp(void)
{
	struct sock_filter f[] = {
		/* 0 */ BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
		/* 1 */ BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_X86_64, 1, 0),
		/* 2 */ BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
		/* 3 */ BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
		/* 4 */ BPF_JUMP(BPF_JMP | BPF_JGE | BPF_K, 0x40000000u, 0, 1), /* the x32 ABI */
		/* 5 */ BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | ENOSYS),
		/* 6 */ BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, __NR_io_uring_setup, 0, 1),
		/* 7 */ BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | ENOSYS),
		/* 8 */ BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, __NR_socket, 1, 0),
		/* 9 */ BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
		/* 10: the family, the low 32 bits of the first argument (an int for the kernel) */
		/* 10 */ BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, args[0])),
		/* 11 */ BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AF_UNIX, 0, 1),
		/* 12 */ BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
		/* 13 */ BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EACCES),
	};
	struct sock_fprog prog = {.len = (unsigned short)(sizeof f / sizeof f[0]), .filter = f};
	if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0)
		return -1;
	if (syscall(__NR_seccomp, SECCOMP_SET_MODE_FILTER, SECCOMP_FILTER_FLAG_TSYNC, &prog) != 0)
		return -1;
	return 0;
}

static const char *try_socket(int family, int type)
{
	int s = socket(family, type | SOCK_CLOEXEC, 0);
	if (s >= 0) {
		close(s);
		return "ok";
	}
	switch (errno) {
	case EACCES: return "EACCES";
	case EPERM: return "EPERM";
	case EAFNOSUPPORT: return "EAFNOSUPPORT";
	default: return "error";
	}
}

int sandbox_selftest(void)
{
	int ns = sandbox_netns();
	int sc = sandbox_seccomp() == 0;
	const char *inet = try_socket(AF_INET, SOCK_DGRAM), *inet6 = try_socket(AF_INET6, SOCK_STREAM),
		   *packet = try_socket(AF_PACKET, SOCK_RAW), *netlink = try_socket(AF_NETLINK, SOCK_RAW),
		   *unixs = try_socket(AF_UNIX, SOCK_STREAM);
	long ur = syscall(__NR_io_uring_setup, 1, NULL);
	int ur_errno = errno;
	printf("{\"netns\":%s,\"seccomp\":%s,\"AF_INET\":\"%s\",\"AF_INET6\":\"%s\",\"AF_PACKET\":\"%s\","
	       "\"AF_NETLINK\":\"%s\",\"AF_UNIX\":\"%s\",\"io_uring\":\"%s\"}\n",
	       ns ? "true" : "false", sc ? "true" : "false", inet, inet6, packet, netlink, unixs,
	       ur < 0 && ur_errno == ENOSYS ? "ENOSYS" : "other");
	fflush(stdout);
	int held = sc && !strcmp(inet, "EACCES") && !strcmp(inet6, "EACCES") && !strcmp(packet, "EACCES") &&
		   !strcmp(netlink, "EACCES") && !strcmp(unixs, "ok");
	return held ? 0 : 1;
}
