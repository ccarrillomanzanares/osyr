/* falken-tabbar — the folders and files it uses, its log, its setting (common.h). */
#include <dirent.h>
#include <errno.h>
#include <signal.h>
#include <fcntl.h>
#include <spawn.h>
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

static char log_path[4096];

/* browser-bar.err past TB_LOG_MAX: stepped aside to .old, a new one opened on stderr */
static void log_rotate(void)
{
	struct stat st;
	if (!log_path[0] || fstat(2, &st) < 0 || !S_ISREG(st.st_mode) || st.st_size <= TB_LOG_MAX)
		return;
	char old[4200];
	snprintf(old, sizeof old, "%s.old", log_path);
	if (rename(log_path, old) < 0)
		return;
	int fd = open(log_path, O_WRONLY | O_APPEND | O_CREAT | O_EXCL | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0600);
	if (fd < 0)
		return;
	if (fd != 2) {
		dup2(fd, 2);
		close(fd);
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
	snprintf(log_path, sizeof log_path, "%s", path);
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
	log_rotate();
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

int tb_sleep_off(void)
{
	char path[4096], buf[64];
	if (xdg_path(path, sizeof path, "XDG_CONFIG_HOME", ".config", "falken/browser-sleep.conf") < 0)
		return 0;
	char *slash = strrchr(path, '/');
	*slash = 0;
	int d = open(path, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
	if (d < 0)
		return 0;
	long n = tb_read_small(d, slash + 1, buf, sizeof buf);
	close(d);
	return n > 0 && !strcmp(buf, "sleep off\n");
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

/* The base name of the browser's engine: cog, or the name in $FALKEN_BROWSER_COG (the tests' stand-in) */
static const char *engine_name(void)
{
	const char *e = getenv("FALKEN_BROWSER_COG");
	if (!e || !e[0])
		return "cog";
	const char *slash = strrchr(e, '/');
	return slash ? slash + 1 : e;
}

static int engine_alive(long pid)
{
	char path[64], exe[4096];
	struct stat st;
	if (pid <= 0 || pid > 4194304)
		return 0;
	snprintf(path, sizeof path, "/proc/%ld", pid);
	if (stat(path, &st) < 0 || st.st_uid != geteuid())
		return 0;
	snprintf(path, sizeof path, "/proc/%ld/exe", pid);
	ssize_t n = readlink(path, exe, sizeof exe - 1);
	if (n <= 0)
		return 0;
	exe[n] = 0;
	const char *base = strrchr(exe, '/');
	base = base ? base + 1 : exe;
	return !strcmp(base, engine_name());
}

int tb_verify_engine(int dirfd, int n, long pid, struct tb_address *addr)
{
	char name[16], buf[TB_FILE_MAX + 2];
	struct tb_address a;
	if (addr)
		memset(addr, 0, sizeof *addr);
	if (dirfd < 0 || n <= 0 || pid <= 0)
		return 0;
	snprintf(name, sizeof name, "t%d", n);
	long got = tb_read_small(dirfd, name, buf, sizeof buf);
	if (got <= 0)
		return 0;
	tb_parse_address_file(buf, (size_t)got, &a);
	if (!a.valid || a.pid != pid || !engine_alive(pid))
		return 0;
	if (addr)
		*addr = a;
	return 1;
}

int tb_prune_files(int dirfd)
{
	int fd = dirfd >= 0 ? openat(dirfd, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC) : -1;
	DIR *d = fd >= 0 ? fdopendir(fd) : NULL;
	if (!d) {
		if (fd >= 0)
			close(fd);
		return -1;
	}
	char buf[TB_FILE_MAX + 2];
	struct dirent *e;
	int seen = 0;
	while ((e = readdir(d)) && seen++ < 4096) {
		char app[64];
		struct stat st;
		if (e->d_name[0] == 'c') {
			/* a crashed engine's file that falken-tabs has not taken (it takes it when it keeps the tab not
			 * loaded): gone after an hour */
			snprintf(app, sizeof app, "falken-browser.t%.40s", e->d_name + 1);
			if (tb_tab_number(app) && fstatat(dirfd, e->d_name, &st, AT_SYMLINK_NOFOLLOW) == 0 &&
			    time(NULL) - st.st_mtime > 3600)
				unlinkat(dirfd, e->d_name, 0);
			continue;
		}
		snprintf(app, sizeof app, "falken-browser.%.40s", e->d_name);
		if (!tb_tab_number(app))
			continue;
		long got = tb_read_small(dirfd, e->d_name, buf, sizeof buf);
		struct tb_address a;
		if (got <= 0)
			continue;
		tb_parse_address_file(buf, (size_t)got, &a);
		if (a.valid && kill((pid_t)a.pid, 0) < 0 && errno == ESRCH) {
			/* cog takes its file away when it ends (atexit): one left is an engine that crashed or was
			 * killed. Kept aside as c<N>: falken-tabs keeps that tab, not loaded, with its last address */
			char crashed[64];
			snprintf(crashed, sizeof crashed, "c%s", e->d_name + 1);
			if (renameat(dirfd, e->d_name, dirfd, crashed) < 0)
				unlinkat(dirfd, e->d_name, 0);
		}
	}
	closedir(d);
	return 0;
}

void tb_read_strip(int dirfd, struct tb_strip *s)
{
	s->valid = 0;
	s->nslots = 0;
	if (dirfd < 0)
		return;
	char *buf = malloc(TB_STRIP_MAX + 2);
	if (!buf)
		return;
	long n = tb_read_small(dirfd, "strip", buf, TB_STRIP_MAX + 2);
	if (n > 0)
		tb_parse_strip(buf, (size_t)n, s);
	free(buf);
}

extern char **environ;

/* a program of the image's, by its full path, with fixed words (no shell); its output to /dev/null */
static long spawn_words(const char *prog, const char *name, const char *const words[])
{
	char *argv[12];
	int k = 0;
	argv[k++] = (char *)name;
	for (int i = 0; words[i] && k < 11; i++)
		argv[k++] = (char *)words[i];
	argv[k] = NULL;
	posix_spawn_file_actions_t fa;
	if (posix_spawn_file_actions_init(&fa))
		return -1;
	posix_spawn_file_actions_addopen(&fa, 0, "/dev/null", O_RDONLY, 0);
	posix_spawn_file_actions_addopen(&fa, 1, "/dev/null", O_WRONLY, 0);
	pid_t pid;
	int rc = posix_spawn(&pid, prog, &fa, NULL, argv, environ);
	posix_spawn_file_actions_destroy(&fa);
	if (rc) {
		tb_log("%s could not be started: %s", name, strerror(rc));
		return -1;
	}
	return (long)pid;
}

long tb_spawn_tabs(const char *const words[])
{
	const char *prog = "/usr/bin/falken-tabs";
#ifdef TB_TEST_HOOKS
	/* (the tests' own falken-tabs: never in the image's binary) */
	if (getenv("FALKEN_TABS") && getenv("FALKEN_TABS")[0] == '/')
		prog = getenv("FALKEN_TABS");
#endif
	return spawn_words(prog, "falken-tabs", words);
}

long tb_spawn_new_tab_prompt(void)
{
	const char *prog = "/usr/bin/osyr-web-prompt";
#ifdef TB_TEST_HOOKS
	/* (the tests' own prompt: never in the image's binary) */
	if (getenv("OSYR_WEB_PROMPT") && getenv("OSYR_WEB_PROMPT")[0] == '/')
		prog = getenv("OSYR_WEB_PROMPT");
#endif
	const char *const words[] = {"--new-tab", NULL};
	return spawn_words(prog, "osyr-web-prompt", words);
}
