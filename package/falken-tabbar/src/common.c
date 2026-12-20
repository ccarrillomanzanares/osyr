/* falken-tabbar — the folders and files it uses, its log, its setting (common.h). */
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "common.h"

static int private_dir_at(int parent, const char *name)
{
	if (mkdirat(parent, name, 0700) < 0 && errno != EEXIST)
		return -1;
	int fd = openat(parent, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
	struct stat st;
	if (fd < 0)
		return -1;
	if (fstat(fd, &st) < 0 || !S_ISDIR(st.st_mode) || st.st_uid != geteuid() || (st.st_mode & 077)) {
		close(fd);
		errno = EPERM;
		return -1;
	}
	return fd;
}

int tb_runtime_dir(char *out, size_t outsz)
{
	const char *base = getenv("XDG_RUNTIME_DIR");
	if (!base || base[0] != '/')
		return -1;
	int rd = open(base, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
	if (rd < 0)
		return -1;
	int f = private_dir_at(rd, "falken");
	close(rd);
	if (f < 0)
		return -1;
	int b = private_dir_at(f, "browser-bar");
	close(f);
	if (b < 0)
		return -1;
	close(b);
	int n = snprintf(out, outsz, "%s/falken/browser-bar", base);
	return n > 0 && (size_t)n < outsz ? 0 : -1;
}

/* $<var>, or $HOME/<fallback>; NULL when neither is there */
static int xdg_path(char *out, size_t outsz, const char *var, const char *fallback, const char *rest)
{
	const char *v = getenv(var), *home = getenv("HOME");
	int n;
	if (v && v[0] == '/')
		n = snprintf(out, outsz, "%s/%s", v, rest);
	else if (home && home[0] == '/')
		n = snprintf(out, outsz, "%s/%s/%s", home, fallback, rest);
	else
		return -1;
	return n > 0 && (size_t)n < outsz ? 0 : -1;
}

/* mkdir -p, 0700, for the folders of a file's path */
static void make_parents(char *path)
{
	for (char *p = path + 1; *p; p++) {
		if (*p != '/')
			continue;
		*p = 0;
		mkdir(path, 0700);
		*p = '/';
	}
}

int tb_open_log(void)
{
	char path[4096];
	const char *state = getenv("FALKEN_STATE");
	int n;
	if (state && state[0] == '/')
		n = snprintf(path, sizeof path, "%s/browser-bar.err", state) < (int)sizeof path ? 0 : -1;
	else
		n = xdg_path(path, sizeof path, "XDG_STATE_HOME", ".local/state", "falken/browser-bar.err");
	if (n < 0)
		return -1;
	make_parents(path);
	struct stat st;
	if (lstat(path, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > TB_LOG_MAX) {
		char old[4200];
		snprintf(old, sizeof old, "%s.old", path);
		rename(path, old);
	}
	int fd = open(path, O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0600);
	if (fd < 0)
		return -1;
	if (fstat(fd, &st) < 0 || !S_ISREG(st.st_mode)) { /* (a FIFO or a device in its place: not ours to write) */
		close(fd);
		return -1;
	}
	if (fd != 2) {
		dup2(fd, 2);
		close(fd);
	}
	return 0;
}

void tb_log(const char *fmt, ...)
{
	char when[32], line[512];
	time_t now = time(NULL);
	struct tm tm;
	localtime_r(&now, &tm);
	strftime(when, sizeof when, "%Y-%m-%dT%H:%M:%S", &tm);
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(line, sizeof line, fmt, ap);
	va_end(ap);
	dprintf(2, "falken-tabbar: %s %s\n", when, line);
}

long tb_read_small(int dirfd, const char *name, char *buf, size_t bufsz)
{
	int fd = openat(dirfd, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
	struct stat st;
	if (fd < 0)
		return -1;
	if (fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || st.st_uid != geteuid() || (size_t)st.st_size >= bufsz) {
		close(fd);
		return -1;
	}
	size_t got = 0;
	while (got < bufsz - 1) {
		ssize_t r = read(fd, buf + got, bufsz - 1 - got);
		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0)
			break;
		got += (size_t)r;
	}
	close(fd);
	buf[got] = 0;
	return (long)got;
}

static int config_path(char *out, size_t outsz)
{
	return xdg_path(out, outsz, "XDG_CONFIG_HOME", ".config", "falken/browser-bar.conf");
}

int tb_address_on(void)
{
	char path[4096], buf[64];
	if (config_path(path, sizeof path) < 0)
		return 0;
	char *slash = strrchr(path, '/');
	*slash = 0;
	int d = open(path, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
	if (d < 0)
		return 0;
	long n = tb_read_small(d, slash + 1, buf, sizeof buf);
	close(d);
	return n > 0 && !strcmp(buf, "address on\n");
}

int tb_set_address_on(int on)
{
	char path[4096], tmp[4200];
	if (config_path(path, sizeof path) < 0)
		return -1;
	make_parents(path);
	snprintf(tmp, sizeof tmp, "%s.%ld.tmp", path, (long)getpid());
	int fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (fd < 0)
		return -1;
	const char *text = on ? "address on\n" : "address off\n";
	int ok = write(fd, text, strlen(text)) == (ssize_t)strlen(text);
	ok = close(fd) == 0 && ok;
	if (!ok || rename(tmp, path) < 0) {
		unlink(tmp);
		return -1;
	}
	return 0;
}
