/* See confine.h. */
#include <errno.h>
#include <fcntl.h>
#include <linux/landlock.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

#include "confine.h"
#include "sandbox.h"

#ifndef __NR_landlock_create_ruleset
#define __NR_landlock_create_ruleset 444
#define __NR_landlock_add_rule 445
#define __NR_landlock_restrict_self 446
#endif

static void lower(int what, rlim_t v)
{
	struct rlimit r;
	if (getrlimit(what, &r) != 0)
		return;
	if (r.rlim_max == RLIM_INFINITY || r.rlim_max > v)
		r.rlim_max = v;
	if (r.rlim_cur == RLIM_INFINITY || r.rlim_cur > r.rlim_max)
		r.rlim_cur = r.rlim_max;
	setrlimit(what, &r);
}

int confine_limits(void)
{
	struct rlimit z = {0, 0};
	int rc = setrlimit(RLIMIT_CORE, &z);
	lower(RLIMIT_NOFILE, CONFINE_NOFILE);
	lower(RLIMIT_AS, CONFINE_AS_MAX);
	lower(RLIMIT_NPROC, 0);
	return rc;
}

int confine_landlock(void)
{
	long abi = syscall(__NR_landlock_create_ruleset, NULL, 0, LANDLOCK_CREATE_RULESET_VERSION);
	if (abi < 1)
		return 0;
	/* every file system right of ABI 1..5 (rights a newer kernel adds are not handled: allowed) */
	uint64_t fs = (LANDLOCK_ACCESS_FS_MAKE_SYM << 1) - 1;
	if (abi >= 2)
		fs |= LANDLOCK_ACCESS_FS_REFER;
	if (abi >= 3)
		fs |= LANDLOCK_ACCESS_FS_TRUNCATE;
	if (abi >= 5)
		fs |= LANDLOCK_ACCESS_FS_IOCTL_DEV;
	struct {
		uint64_t fs, net, scoped;
	} attr = {fs, 0, 0};
	size_t size = sizeof(uint64_t);
	if (abi >= 4) {
		attr.net = LANDLOCK_ACCESS_NET_BIND_TCP | LANDLOCK_ACCESS_NET_CONNECT_TCP;
		size = 2 * sizeof(uint64_t);
	}
	if (abi >= 6) {
		attr.scoped = LANDLOCK_SCOPE_ABSTRACT_UNIX_SOCKET | LANDLOCK_SCOPE_SIGNAL;
		size = 3 * sizeof(uint64_t);
	}
	int fd = (int)syscall(__NR_landlock_create_ruleset, &attr, size, 0);
	if (fd < 0)
		return -1;
	/* no rule at all: nothing may be opened by path */
	if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0 || syscall(__NR_landlock_restrict_self, fd, 0) != 0) {
		close(fd);
		return -1;
	}
	close(fd);
	return (int)abi;
}

static const char *err_name(int e)
{
	switch (e) {
	case 0: return "ok";
	case EACCES: return "EACCES";
	case EPERM: return "EPERM";
	case EAGAIN: return "EAGAIN";
	case ENOENT: return "ENOENT";
	default: return "error";
	}
}

static const char *try_open(const char *path, int flags)
{
	if (!path)
		return "none";
	int fd = open(path, flags | O_CLOEXEC, 0600);
	if (fd >= 0) {
		close(fd);
		if (flags & O_CREAT)
			unlink(path);
		return "ok";
	}
	return err_name(errno);
}

int confine_selftest(void)
{
	const char *home = getenv("HOME");
	char tmpf[64];
	snprintf(tmpf, sizeof tmpf, "/tmp/osyr-call-view-selftest-%d", (int)getpid());
	sandbox_netns();
	int sc = sandbox_seccomp() == 0;
	confine_limits();
	int ll = confine_landlock();
	const char *h = try_open(home, O_RDONLY | O_DIRECTORY), *pw = try_open("/etc/passwd", O_RDONLY),
		   *dn = try_open("/dev/null", O_RDWR), *mk = try_open(tmpf, O_WRONLY | O_CREAT | O_EXCL);
	pid_t p = fork();
	int fe = errno;
	if (p == 0)
		_exit(0);
	if (p > 0)
		waitpid(p, NULL, 0);
	struct rlimit core, nofile, as;
	getrlimit(RLIMIT_CORE, &core);
	getrlimit(RLIMIT_NOFILE, &nofile);
	getrlimit(RLIMIT_AS, &as);
	int nnp = prctl(PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0);
	printf("{\"seccomp\":%s,\"landlock\":%d,\"no_new_privs\":%d,\"home\":\"%s\",\"etc_passwd\":\"%s\",\"dev_null\":\"%s\","
	       "\"create_tmp\":\"%s\",\"fork\":\"%s\",\"core\":%lu,\"nofile\":%lu,\"as\":%lu}\n",
	       sc ? "true" : "false", ll, nnp, h, pw, dn, mk, p < 0 ? err_name(fe) : (getuid() == 0 ? "root" : "ok"),
	       (unsigned long)core.rlim_max, (unsigned long)nofile.rlim_max, (unsigned long)as.rlim_max);
	fflush(stdout);
	int files = ll < 1 || (strcmp(h, "ok") && strcmp(pw, "ok") && strcmp(dn, "ok") && strcmp(mk, "ok"));
	int held = sc && nnp == 1 && ll >= 0 && files && core.rlim_max == 0 && nofile.rlim_max <= CONFINE_NOFILE &&
		   as.rlim_max <= CONFINE_AS_MAX && (p < 0 || getuid() == 0);
	return held ? 0 : 1;
}
