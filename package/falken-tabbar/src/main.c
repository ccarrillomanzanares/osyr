/* falken-tabbar — the Falken browser's own tab bar in OSYR (docs/BROWSER-PLAN.md section 14).
 *
 *   falken-tabbar [LOOK]            the bar, kept running: started again when it ends by a fault (a few times)
 *   falken-tabbar --bar [LOOK]      the bar itself (what the first form runs)
 *   falken-tabbar --send WORD       one key: left, right, next, prev, 1..9, address, pin (nothing else is accepted)
 *
 * LOOK, as wmenu's: -f FONT -N normal-background -n normal-text -S selected-background -s selected-text (RRGGBB).
 *
 * The browser's tabs are cog windows (application id falken-browser.t<N>); workspace 2 shows one of them, the
 * others wait in sway's scratchpad. --send does its work alone, with sway, whether the bar runs or not: the keys
 * never depend on the bar. Its order is the bar's: the pinned tabs, then the others, loaded or not (the strip that
 * falken-tabs writes); a key that comes to a tab not loaded has falken-tabs load it (the person's key: the only way
 * a tab not loaded is loaded, with a click on it). Errors go to Falken's state folder, browser-bar.err (the problem report reads it). */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "bar.h"
#include "common.h"
#include "strip.h"
#include "sway.h"
#include "text.h"

#define SEND_LOCK_WAIT_MS 2000
#define RESTARTS_MAX      10     /* in RESTARTS_WINDOW seconds: then it is not started again */
#define RESTARTS_WINDOW   300

static void usage(void)
{
	fprintf(stderr, "usage: falken-tabbar [-f FONT -N RRGGBB -n RRGGBB -S RRGGBB -s RRGGBB]\n"
			"       falken-tabbar --send left|right|next|prev|1..9|address|pin\n");
}

/* One --send at a time (two keys pressed quickly would each move from the same tab) */
static int send_lock(void)
{
	char dir[4096], path[4200];
	if (tb_runtime_dir(dir, sizeof dir) < 0)
		return -1;
	snprintf(path, sizeof path, "%s/send.lock", dir);
	int fd = open(path, O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (fd < 0)
		return -1;
	for (int waited = 0; waited < SEND_LOCK_WAIT_MS; waited += 20) {
		if (flock(fd, LOCK_EX | LOCK_NB) == 0)
			return fd;
		struct timespec ts = {0, 20 * 1000000};
		nanosleep(&ts, NULL);
	}
	close(fd);
	return -1;
}

static int run_command(int fd, const char *cmd)
{
	uint32_t len;
	if (!cmd[0])
		return 0;
	char *reply = sway_ask(fd, SWAY_RUN_COMMAND, cmd, &len);
	if (!reply)
		return -1;
	int ok = !strstr(reply, "\"success\": false") && !strstr(reply, "\"success\":false");
	free(reply);
	return ok ? 0 : -1;
}

static int verify_tab(int n, long pid, void *ctx)
{
	return tb_verify_engine(*(int *)ctx, n, pid, NULL);
}

/* Exit 0 when the word was handled (a step sway refused is logged: the key does nothing more), 1 when sway cannot be
 * reached or read (sway's binding then moves the focus as before), 2 for a word that is not one of --send's */
static int send_main(const char *word)
{
	int digit, kind = tb_send_word(word, &digit);
	if (!kind) {
		usage();
		return 2;
	}
	tb_open_log();
	if (kind == TB_W_ADDRESS) {
		int on = !tb_address_on();
		if (tb_set_address_on(on) < 0) {
			tb_log("--send address: the setting could not be written");
			return 1;
		}
		int fd = sway_connect();
		if (fd >= 0) { /* (the bar reads the setting again on this tick) */
			uint32_t len;
			free(sway_ask(fd, SWAY_SEND_TICK, "falken-tabbar address", &len));
			close(fd);
		}
		return 0;
	}
	int fd = sway_connect();
	if (fd < 0)
		return 1;
	int lock = send_lock();
	char dir[4096];
	int run_fd = tb_runtime_dir(dir, sizeof dir) == 0 ? open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC) : -1;
	static struct tb_model m;
	int got = tb_model_fetch(fd, &m, verify_tab, &run_fd);
	if (got < 0) {
		if (run_fd >= 0)
			close(run_fd);
		tb_log("--send: sway's tree could not be read");
		if (lock >= 0)
			close(lock);
		close(fd);
		return 1;
	}
	static struct tb_strip strip;
	static struct tb_entry e[TB_ENTRIES_MAX];
	tb_read_strip(run_fd, &strip);
	int ne = tb_entries(&m, &strip, e);
	int tab = m.focused_is_tab ? tb_model_find_con(&m, m.focused_con) : -1;
	struct tb_address addr = {0}; /* (the focused tab's page address, as cog's file says now) */
	if (tab >= 0)
		tb_verify_engine(run_fd, m.tabs[tab].n, m.tabs[tab].pid, &addr);
	if (run_fd >= 0)
		close(run_fd);
	int at = tb_entry_of_tab(e, ne, tab);
	int target = -1;
	const char *plain = NULL;
	if (at >= 0 && m.tabs[tab].shown) {
		switch (kind) {
		case TB_W_LEFT:
			target = at - 1;
			if (target < 0)
				plain = "focus left"; /* (the first tab: the key moves to the window beside, as anywhere) */
			break;
		case TB_W_RIGHT:
			target = at + 1;
			if (target >= ne)
				target = -1, plain = "focus right";
			break;
		case TB_W_NEXT:
			target = (at + 1) % ne;
			break;
		case TB_W_PREV:
			target = (at + ne - 1) % ne;
			break;
		case TB_W_DIGIT:
			target = digit == 9 ? ne - 1 : (digit <= ne ? digit - 1 : -1);
			break;
		case TB_W_PIN: {
			/* (the address the tab's page has now: falken-tabs pins it only if it is still that one) */
			char num[16], check[24];
			snprintf(num, sizeof num, "%d", m.tabs[tab].n);
			snprintf(check, sizeof check, "%016llx", (unsigned long long)addr.check);
			const char *words[] = {e[at].pin ? "unpin" : "pin", "--tab", num, "--check", check, NULL};
			if (!e[at].pin && !(addr.valid && addr.web && !addr.popup))
				tb_log("--send pin: this tab has no page address of its own to pin");
			else
				tb_spawn_tabs(words);
			break;
		}
		}
	} else if (!strcmp(m.focused_ws, TB_WORKSPACE) && m.nshown == 0 && ne > 0) {
		/* (workspace 2 with every tab hidden, or none loaded: the first loaded one comes back; a number selects
		 * its tab, loaded or not) */
		if (kind == TB_W_DIGIT)
			target = digit == 9 ? ne - 1 : (digit <= ne ? digit - 1 : -1);
		for (int i = 0; i < ne && target < 0 && kind != TB_W_DIGIT; i++)
			if (e[i].tab >= 0)
				target = i;
	} else if (kind == TB_W_LEFT || kind == TB_W_RIGHT) {
		plain = kind == TB_W_LEFT ? "focus left" : "focus right";
	}
	int rc = 0;
	if (target >= 0 && target != at && e[target].tab < 0) {
		/* a tab not loaded: falken-tabs loads it (the slot by its id and its address's check) */
		char check[24];
		snprintf(check, sizeof check, "%016llx", (unsigned long long)strip.slots[e[target].slot].check);
		const char *words[] = {"load", "--id", strip.slots[e[target].slot].id, "--check", check, NULL};
		if (tb_spawn_tabs(words) < 0)
			tb_log("--send %s: the tab not loaded could not be loaded", word);
	} else if (target >= 0 && target != at) {
		char cmd[16384];
		if (tb_show_command(&m, e[target].tab, 1, cmd, sizeof cmd) < 0 || run_command(fd, cmd) < 0)
			tb_log("--send %s: sway did not change the tab", word);
	} else if (plain && run_command(fd, plain) < 0) {
		tb_log("--send %s: sway did not move the focus", word);
	}
	if (lock >= 0)
		close(lock);
	close(fd);
	return rc;
}

/* The bar, started again when it ends by a fault (not when the session ends: exit 0) */
static int supervise(int argc, char **argv)
{
	char dir[4096], path[4200];
	tb_open_log();
	if (tb_runtime_dir(dir, sizeof dir) < 0) {
		tb_log("no private runtime folder: the bar does not start (the keys still change tab)");
		return 1;
	}
	snprintf(path, sizeof path, "%s/bar.lock", dir);
	int lock = open(path, O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB) < 0)
		return 0; /* (one bar per session: another one runs) */
	char **args = calloc((size_t)argc + 2, sizeof *args);
	if (!args)
		return 1;
	args[0] = (char *)"falken-tabbar";
	args[1] = (char *)"--bar";
	for (int i = 1; i < argc; i++)
		args[i + 1] = argv[i];
	time_t starts[RESTARTS_MAX + 1] = {0};
	int k = 0;
	for (;;) {
		pid_t pid = fork();
		if (pid < 0) {
			tb_log("the bar could not be started: %s", strerror(errno));
			return 1;
		}
		if (pid == 0) {
			execv("/proc/self/exe", args);
			_exit(127);
		}
		int status;
		while (waitpid(pid, &status, 0) < 0 && errno == EINTR)
			;
		if (WIFEXITED(status) && WEXITSTATUS(status) == 0)
			return 0; /* (the session is over) */
		if (WIFEXITED(status))
			tb_log("the bar ended (exit %d): started again", WEXITSTATUS(status));
		else
			tb_log("the bar ended (signal %d): started again", WIFSIGNALED(status) ? WTERMSIG(status) : 0);
		time_t now = time(NULL);
		memmove(starts + 1, starts, sizeof starts - sizeof starts[0]);
		starts[0] = now;
		if (starts[RESTARTS_MAX] && now - starts[RESTARTS_MAX] < RESTARTS_WINDOW) {
			tb_log("the bar ended %d times in %d s: not started again (the keys and osyr browser tabs still change "
			       "tab)", RESTARTS_MAX + 1, RESTARTS_WINDOW);
			return 1;
		}
		sleep((unsigned)(k < 5 ? 1u << k : 30u));
		k++;
	}
}

int main(int argc, char **argv)
{
	signal(SIGPIPE, SIG_IGN);
	if (argc >= 2 && !strcmp(argv[1], "--send")) {
		if (argc != 3) {
			usage();
			return 2;
		}
		return send_main(argv[2]);
	}
	if (argc >= 2 && (!strcmp(argv[1], "--help") || !strcmp(argv[1], "-h"))) {
		usage();
		return 0;
	}
	struct bar_look look;
	int bar = argc >= 2 && !strcmp(argv[1], "--bar");
	if (bar_look_parse(&look, argc - 1 - bar, argv + 1 + bar) < 0) {
		usage();
		return 2;
	}
	if (bar)
		return bar_run(&look);
	return supervise(argc, argv);
}
