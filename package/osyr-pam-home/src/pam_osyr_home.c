/*
 * pam_osyr_home.so — opens a person's encrypted home at login (docs/MULTIUSER-PLAN.md 2.3.2, section 6).
 *
 * It holds no crypto: the keys and their files are /usr/lib/osyr/osyr-homekey's. It keeps the typed password from
 * auth to open_session (the pattern of pam_fscrypt) and runs the helper. greetd and util-linux login keep one PAM
 * handle from pam_authenticate to pam_close_session (greetd 0.10.3 session/worker.rs: authenticate, acct_mgmt,
 * setcred, open_session, then close_session in the same worker process), so the stash reaches open_session.
 *
 * Lines (M2 places them in etc/pam.d/greetd and etc/pam.d/login, NEVER in sudo):
 *
 *   auth     optional  pam_osyr_home.so stash   after pam_faillock.so authsucc. Copies PAM_AUTHTOK into a
 *            buffer kept with pam_set_data("osyr_home_authtok", buf, cleanup); cleanup zeroes it
 *            (explicit_bzero) and frees it, on every path: a failed login (pam_end), a refused account (dropped
 *            here), open_session (dropped right after use), pam_end. Returns PAM_IGNORE (it never decides a login).
 *   account  required  pam_osyr_home.so check   after pam_unix. Runs `osyr-homekey check`: PAM_SUCCESS when the
 *            helper answers ok. A key file that is missing, damaged (BAD_KEYFILE) or too weak to trust
 *            (PARAMS_TOO_WEAK), or a helper that cannot be run, also passes (logged): open_session then fails closed
 *            and the session starts locked (OSYR_HOME_LOCKED=1), so nobody (the USB stick's person included) is
 *            shut out of the computer by a broken key file or helper. Any other refusal: PAM_PERM_DENIED, the stash
 *            dropped. The helper answers ok
 *            with "encrypted": false when there is nothing to open: a user outside osyr-people, or a plain home
 *            with no key file (the USB stick, a machine updated from before v0.60).
 *   session  required  pam_osyr_home.so open    after pam_systemd. Runs `osyr-homekey open` with the stashed
 *            password on its stdin (one line; an empty line when nothing was stashed, e.g. an automatic login),
 *            then drops the stash. When it opened and the answer says "must_change": true (a password an
 *            administrator set), the PAM environment gets OSYR_MUST_CHANGE=1 (osyr-session asks for a new one).
 *            On a refusal the session still opens (PAM_SUCCESS) and the PAM environment gets OSYR_HOME_LOCKED=1, so greetd/getty start `osyr-session --locked-home` from /usr (M2), never the
 *            home's own shell. pam_sm_close_session runs `osyr-homekey close` (PAM_SUCCESS whatever it says; the
 *            sweep catches the rest).
 *   password                                     never: pam_sm_chauthtok ignores (osyr-homekey passwd changes it).
 *
 * Running the helper: fork + execve(OSYR_HOMEKEY, {OSYR_HOMEKEY, command, NULL}) with a clean environment
 * {PATH=/usr/bin:/bin, PAM_USER=<user>, PAM_TYPE=<account|open_session|close_session>}; stdin a socket (the
 * password is written with MSG_NOSIGNAL: a helper that died can never SIGPIPE the login program), stdout a pipe
 * read up to 4 KiB (one JSON line: "ok" and "code"), stderr /dev/null, every other descriptor closed; waitpid
 * with a timeout (60 s; argon2id takes ~2 s on the A8), then SIGKILL. The password is never logged, never in argv or
 * the environment. pam_syslog lines carry the user, the command and the code only.
 */
#define _GNU_SOURCE
#define PAM_SM_AUTH
#define PAM_SM_ACCOUNT
#define PAM_SM_SESSION
#define PAM_SM_PASSWORD

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <syslog.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include <security/pam_modules.h>
#include <security/pam_ext.h>

#ifndef OSYR_HOMEKEY
#define OSYR_HOMEKEY "/usr/lib/osyr/osyr-homekey"
#endif
#define OSYR_STASH_NAME "osyr_home_authtok"
#define OSYR_LOCKED_ENV "OSYR_HOME_LOCKED"
#define OSYR_MUST_CHANGE_ENV "OSYR_MUST_CHANGE"
#define OSYR_TIMEOUT_MS 60000
#define OSYR_MAX_AUTHTOK 1024
#define OSYR_OUT_MAX 4096

struct stash {
	size_t len;
	char *buf;
};

/* A test build (tests/pamhome_cases.py) names a file where the cleanup says what it did; never in the image. */
#ifdef OSYR_TEST_CLEANUP_LOG
static void test_note(const struct stash *s)
{
	size_t i, zero = 1;
	FILE *f = fopen(OSYR_TEST_CLEANUP_LOG, "a");
	for (i = 0; i <= s->len; i++)
		if (s->buf[i])
			zero = 0;
	if (f) {
		fprintf(f, "cleanup zeroed=%zu len=%zu\n", zero, s->len);
		fclose(f);
	}
}
#endif

static void stash_cleanup(pam_handle_t *pamh, void *data, int error_status)
{
	struct stash *s = data;
	(void)pamh;
	(void)error_status;
	if (!s)
		return;
	if (s->buf) {
		explicit_bzero(s->buf, s->len + 1);
#ifdef OSYR_TEST_CLEANUP_LOG
		test_note(s);
#endif
		free(s->buf);
	}
	explicit_bzero(s, sizeof(*s));
	free(s);
}

static void stash_drop(pam_handle_t *pamh)
{
	const void *old = NULL;
	if (pam_get_data(pamh, OSYR_STASH_NAME, &old) == PAM_SUCCESS && old)
		pam_set_data(pamh, OSYR_STASH_NAME, NULL, NULL);   /* Linux-PAM runs the old cleanup first */
}

static int has_arg(int argc, const char **argv, const char *word)
{
	int i;
	for (i = 0; i < argc; i++)
		if (strcmp(argv[i], word) == 0)
			return 1;
	return 0;
}

static void close_from(int lowfd)
{
	long max = sysconf(_SC_OPEN_MAX);
	int fd;
	if (max < 0 || max > 65536)
		max = 65536;
	for (fd = lowfd; fd < max; fd++)
		close(fd);
}

static long ms_left(const struct timespec *deadline)
{
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	return (deadline->tv_sec - now.tv_sec) * 1000L + (deadline->tv_nsec - now.tv_nsec) / 1000000L;
}

/*
 * Runs the helper. Returns 1 when it answered {"ok": true, "code": "OK"} and exited 0, 0 when it answered
 * something else, -1 when it could not be run or did not answer. code (at least 33 bytes) gets its result code;
 * must_change (may be NULL) is set to 1 when the answer says "must_change": true.
 */
/* A descriptor above 2 (close-on-exec): when the application runs with 0, 1 or 2 closed, a new pipe can get one of
 * them, and the child's dup2 onto that same number would leave it close-on-exec (gone at execve). -1 on error. */
static int above_std(int fd)
{
	int moved;
	if (fd < 0 || fd > 2)
		return fd;
	moved = fcntl(fd, F_DUPFD_CLOEXEC, 3);
	close(fd);
	return moved;
}

static int run_helper(pam_handle_t *pamh, const char *user, const char *command, const char *pam_type,
                      const char *secret, size_t secret_len, char *code, int *must_change)
{
	int in[2] = { -1, -1 }, out[2] = { -1, -1 };
	char env_user[300], env_type[64];
	char outbuf[OSYR_OUT_MAX + 1];
	size_t got = 0;
	pid_t pid;
	int status = 0, waited = 0, rc;
	struct timespec deadline;
	const char *p;

	code[0] = '\0';
	if (must_change)
		*must_change = 0;
	if (strlen(user) > 256)
		return -1;
	snprintf(env_user, sizeof(env_user), "PAM_USER=%s", user);
	snprintf(env_type, sizeof(env_type), "PAM_TYPE=%s", pam_type);
	if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, in) != 0)
		return -1;
	if (pipe2(out, O_CLOEXEC) != 0) {
		close(in[0]);
		close(in[1]);
		return -1;
	}
	in[0] = above_std(in[0]);
	in[1] = above_std(in[1]);
	out[0] = above_std(out[0]);
	out[1] = above_std(out[1]);
	if (in[0] < 0 || in[1] < 0 || out[0] < 0 || out[1] < 0) {
		int i;
		for (i = 0; i < 2; i++) {
			if (in[i] >= 0)
				close(in[i]);
			if (out[i] >= 0)
				close(out[i]);
		}
		return -1;
	}
	pid = fork();
	if (pid < 0) {
		close(in[0]);
		close(in[1]);
		close(out[0]);
		close(out[1]);
		return -1;
	}
	if (pid == 0) {
		char *const args[] = { (char *)OSYR_HOMEKEY, (char *)command, NULL };
		char *const envp[] = { (char *)"PATH=/usr/bin:/bin", env_user, env_type, NULL };
		sigset_t none;
		int devnull = open("/dev/null", O_WRONLY);
		sigemptyset(&none);
		sigprocmask(SIG_SETMASK, &none, NULL);
		signal(SIGPIPE, SIG_DFL);
		signal(SIGCHLD, SIG_DFL);   /* an application that ignores SIGCHLD must not make the helper's children vanish */
		if (devnull < 0 || dup2(in[1], 0) < 0 || dup2(out[1], 1) < 0 || dup2(devnull, 2) < 0)
			_exit(127);
		close_from(3);
		execve(OSYR_HOMEKEY, args, envp);
		_exit(127);
	}
	close(in[1]);
	close(out[1]);
	if (secret_len) {
		size_t off = 0;
		while (off < secret_len) {
			ssize_t n = send(in[0], secret + off, secret_len - off, MSG_NOSIGNAL);
			if (n < 0 && errno == EINTR)
				continue;
			if (n <= 0)
				break;
			off += (size_t)n;
		}
	}
	(void)send(in[0], "\n", 1, MSG_NOSIGNAL);
	shutdown(in[0], SHUT_WR);
	close(in[0]);

	clock_gettime(CLOCK_MONOTONIC, &deadline);
	deadline.tv_sec += OSYR_TIMEOUT_MS / 1000;
	for (;;) {
		struct pollfd pfd = { .fd = out[0], .events = POLLIN };
		long left = ms_left(&deadline);
		int r;
		ssize_t n;
		if (left <= 0)
			break;
		r = poll(&pfd, 1, (int)left);
		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0)
			break;
		if (got >= OSYR_OUT_MAX) {
			char sink[256];
			n = read(out[0], sink, sizeof(sink));
		} else {
			n = read(out[0], outbuf + got, OSYR_OUT_MAX - got);
			if (n > 0)
				got += (size_t)n;
		}
		if (n < 0 && errno == EINTR)
			continue;
		if (n <= 0)
			break;
	}
	close(out[0]);
	outbuf[got] = '\0';
	for (;;) {
		pid_t w = waitpid(pid, &status, WNOHANG);
		if (w == pid) {
			waited = 1;
			break;
		}
		if (w < 0 && errno == EINTR)
			continue;
		if (w < 0)
			break;   /* ECHILD: the application reaps its children itself; judge by the answer alone */
		if (ms_left(&deadline) <= 0) {
			kill(pid, SIGKILL);
			while (waitpid(pid, &status, 0) < 0 && errno == EINTR)
				;
			pam_syslog(pamh, LOG_ERR, "osyr-homekey %s for %s: no answer in time", command, user);
			return -1;
		}
		usleep(10000);
	}
	p = strstr(outbuf, "\"code\":");
	if (p) {
		size_t i = 0;
		p += strlen("\"code\":");
		while (*p == ' ')
			p++;
		if (*p == '"') {
			p++;
			while (i < 32 && ((p[i] >= 'A' && p[i] <= 'Z') || p[i] == '_')) {
				code[i] = p[i];
				i++;
			}
		}
		code[i] = '\0';
	}
	if (must_change && (strstr(outbuf, "\"must_change\": true") || strstr(outbuf, "\"must_change\":true")))
		*must_change = 1;
	if (!code[0])
		rc = -1;
	else if ((strstr(outbuf, "\"ok\": true") || strstr(outbuf, "\"ok\":true")) && strcmp(code, "OK") == 0
	         && (!waited || (WIFEXITED(status) && WEXITSTATUS(status) == 0)))
		rc = 1;
	else
		rc = 0;
	return rc;
}

static const char *get_user(pam_handle_t *pamh)
{
	const void *user = NULL;
	if (pam_get_item(pamh, PAM_USER, &user) != PAM_SUCCESS || !user || !*(const char *)user)
		return NULL;
	return user;
}

PAM_EXTERN int pam_sm_authenticate(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	const void *item = NULL;
	const char *tok;
	struct stash *s;
	size_t len;
	(void)flags;
	if (!has_arg(argc, argv, "stash"))
		return PAM_IGNORE;
	if (pam_get_item(pamh, PAM_AUTHTOK, &item) != PAM_SUCCESS || !item)
		return PAM_IGNORE;
	tok = item;
	len = strnlen(tok, OSYR_MAX_AUTHTOK + 1);
	if (len == 0 || len > OSYR_MAX_AUTHTOK || memchr(tok, '\n', len))
		return PAM_IGNORE;
	s = calloc(1, sizeof(*s));
	if (!s)
		return PAM_IGNORE;
	s->buf = malloc(len + 1);
	if (!s->buf) {
		free(s);
		return PAM_IGNORE;
	}
	memcpy(s->buf, tok, len);
	s->buf[len] = '\0';
	s->len = len;
	if (pam_set_data(pamh, OSYR_STASH_NAME, s, stash_cleanup) != PAM_SUCCESS)
		stash_cleanup(pamh, s, 0);
	return PAM_IGNORE;
}

PAM_EXTERN int pam_sm_setcred(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	(void)pamh; (void)flags; (void)argc; (void)argv;
	return PAM_IGNORE;
}

PAM_EXTERN int pam_sm_acct_mgmt(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	const char *user;
	char code[40];
	int r;
	(void)flags;
	if (!has_arg(argc, argv, "check"))
		return PAM_IGNORE;
	user = get_user(pamh);
	if (!user) {
		stash_drop(pamh);
		return PAM_USER_UNKNOWN;
	}
	r = run_helper(pamh, user, "check", "account", NULL, 0, code, NULL);
	if (r == 1)
		return PAM_SUCCESS;
	if (r < 0 || strcmp(code, "BAD_KEYFILE") == 0 || strcmp(code, "PARAMS_TOO_WEAK") == 0) {
		/* open_session fails closed: the session starts locked and says so */
		pam_syslog(pamh, LOG_NOTICE, "home of %s: check said %s: the session will open locked", user,
		           code[0] ? code : "no answer");
		return PAM_SUCCESS;
	}
	stash_drop(pamh);
	pam_syslog(pamh, LOG_NOTICE, "home of %s: check refused (%s)", user, code[0] ? code : "no answer");
	return r == 0 ? PAM_PERM_DENIED : PAM_SYSTEM_ERR;
}

PAM_EXTERN int pam_sm_open_session(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	const char *user;
	const void *data = NULL;
	const struct stash *s = NULL;
	char code[40];
	int r, must_change = 0;
	(void)flags;
	if (!has_arg(argc, argv, "open"))
		return PAM_IGNORE;
	user = get_user(pamh);
	if (pam_get_data(pamh, OSYR_STASH_NAME, &data) == PAM_SUCCESS)
		s = data;
	if (!user) {
		stash_drop(pamh);
		return PAM_SESSION_ERR;
	}
	r = run_helper(pamh, user, "open", "open_session", s ? s->buf : NULL, s ? s->len : 0, code, &must_change);
	stash_drop(pamh);
	if (r == 1) {
		/* a password an administrator set: osyr-session asks for a new one first (M2) */
		if (must_change && pam_putenv(pamh, OSYR_MUST_CHANGE_ENV "=1") != PAM_SUCCESS)
			return PAM_SESSION_ERR;
		return PAM_SUCCESS;
	}
	pam_syslog(pamh, LOG_NOTICE, "home of %s stays locked (%s)", user, code[0] ? code : "no answer");
	if (pam_putenv(pamh, OSYR_LOCKED_ENV "=1") != PAM_SUCCESS)
		return PAM_SESSION_ERR;   /* never a session into a locked home without the notice */
	return PAM_SUCCESS;
}

PAM_EXTERN int pam_sm_close_session(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	const char *user;
	char code[40];
	(void)flags;
	stash_drop(pamh);
	if (!has_arg(argc, argv, "open"))
		return PAM_IGNORE;
	user = get_user(pamh);
	if (!user)
		return PAM_SUCCESS;
	if (run_helper(pamh, user, "close", "close_session", NULL, 0, code, NULL) != 1)
		pam_syslog(pamh, LOG_NOTICE, "home of %s: close said %s (the sweep retries)", user,
		           code[0] ? code : "nothing");
	return PAM_SUCCESS;
}

PAM_EXTERN int pam_sm_chauthtok(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	(void)pamh; (void)flags; (void)argc; (void)argv;
	return PAM_IGNORE;   /* never changes a password: the helper does (osyr-homekey passwd) */
}
