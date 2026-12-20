/* The tab bar's file writer of cog's patch 0005 (0005-tab-bar-address-file-and-tab-keys.patch), compiled apart:
 * tests/browser_cases.py puts the patch's code between its markers in bar_file_code.inc, and the bar's own reader
 * (package/falken-tabbar/src/text.c) beside it, so what cog writes is checked with what the bar reads.
 * Run in an empty private folder given as argv[1] (it plays $XDG_RUNTIME_DIR). Exit code 1 on a failure. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <dirent.h>

#include "bar_file_code.inc"
#include "text.h"

static int failed;

static void expect(const char *name, int ok, const char *detail)
{
	if (!ok) {
		printf("FAIL %s: %s\n", name, detail ? detail : "");
		failed = 1;
	}
}

static long slurp(const char *path, char *buf, size_t n)
{
	int fd = open(path, O_RDONLY | O_NOFOLLOW);
	if (fd < 0)
		return -1;
	long got = read(fd, buf, n - 1);
	close(fd);
	if (got >= 0)
		buf[got] = 0;
	return got;
}

static int entries(const char *dir)
{
	DIR *d = opendir(dir);
	int n = 0;
	struct dirent *e;
	if (!d)
		return -1;
	while ((e = readdir(d)))
		n += e->d_name[0] != '.';
	closedir(d);
	return n;
}

int main(int argc, char **argv)
{
	if (argc != 2)
		return 2;
	const char *run = argv[1], *why = NULL;
	char path[8192], dir[4096], buf[8192];
	struct stat st;
	snprintf(dir, sizeof dir, "%s/falken/browser-bar", run);
	snprintf(path, sizeof path, "%s/t7", dir);
	char want[256], head[64];
	snprintf(head, sizeof head, "falken-browser-bar 1\npid %ld\n", (long)getpid());

	int r = osyr_bar_file_write(run, "falken-browser.t7", false, 0, "https://a.example/x?q=1", &why);
	long n = slurp(path, buf, sizeof buf);
	snprintf(want, sizeof want, "%sview page\naddress https://a.example/x?q=1\n", head);
	expect("the file is written, its shape exact, with the engine's pid", r == 0 && n > 0 && !strcmp(buf, want), buf);
	expect("its folders are made 0700 and the file is 0600, nothing else left there",
	       stat(dir, &st) == 0 && (st.st_mode & 0777) == 0700 && stat(path, &st) == 0 && (st.st_mode & 0777) == 0600 &&
		       entries(dir) == 1, why);
	struct tb_address a;
	tb_parse_address_file(buf, (size_t)n, &a);
	expect("the bar reads what cog writes", a.valid && !a.popup && a.pid == (long)getpid() &&
	       !strcmp(a.line, "a.example/x?\xe2\x80\xa6"), a.line);

	r = osyr_bar_file_write(run, "falken-browser.t7", true, 0, "http://b.example/\xe2\x80\xae\n\x1b[2Jevil", &why);
	n = slurp(path, buf, sizeof buf);
	snprintf(want, sizeof want, "%sview popup\naddress http://b.example/?????[2Jevil\n", head);
	expect("written again in place: a popup; any byte that is not printable ASCII is '?'", r == 0 &&
	       !strcmp(buf, want) && entries(dir) == 1, buf);
	tb_parse_address_file(buf, (size_t)n, &a);
	expect("and the bar reads it as a popup on plain http", a.valid && a.popup && a.insecure, a.line);

	char longuri[10000];
	memcpy(longuri, "https://c.example/", 18);
	memset(longuri + 18, 'p', sizeof longuri - 19);
	longuri[sizeof longuri - 1] = 0;
	r = osyr_bar_file_write(run, "falken-browser.t7", false, 0, longuri, &why);
	n = slurp(path, buf, sizeof buf);
	expect("a long address is cut to 4096 bytes", r == 0 && n == (long)(strlen(head) + strlen("view page\naddress \n")) + 4096,
	       "");
	tb_parse_address_file(buf, (size_t)n, &a);
	expect("and the bar still reads it", a.valid && !strcmp(a.host, "c.example"), a.line);

	r = osyr_bar_file_write(run, "falken-browser.t7", false, 0, NULL, &why);
	n = slurp(path, buf, sizeof buf);
	snprintf(want, sizeof want, "%sview page\naddress \n", head);
	expect("no address", r == 0 && !strcmp(buf, want), buf);

	/* what keeps the tab awake (BROWSER-PLAN 14.12): a "keep" line of fixed words, in their order, before the address */
	r = osyr_bar_file_write(run, "falken-browser.t7", false, OSYR_KEEP_CERT | OSYR_KEEP_AUDIO | OSYR_KEEP_TYPED |
				OSYR_KEEP_POPUP, "https://a.example/", &why);
	n = slurp(path, buf, sizeof buf);
	snprintf(want, sizeof want, "%sview page\nkeep audio typed popup cert\naddress https://a.example/\n", head);
	expect("every keep word, in its order", r == 0 && !strcmp(buf, want), buf);
	tb_parse_address_file(buf, (size_t)n, &a);
	expect("and the bar still reads the file (the keep line skipped)", a.valid && !strcmp(a.host, "a.example"), a.line);
	r = osyr_bar_file_write(run, "falken-browser.t7", true, OSYR_KEEP_TYPED | 0x100u, "https://a.example/", &why);
	n = slurp(path, buf, sizeof buf);
	snprintf(want, sizeof want, "%sview popup\nkeep typed\naddress https://a.example/\n", head);
	expect("one word; an unknown bit writes nothing of its own", r == 0 && !strcmp(buf, want), buf);
	r = osyr_bar_file_write(run, "falken-browser.t7", false, 0x100u, "https://a.example/", &why);
	n = slurp(path, buf, sizeof buf);
	snprintf(want, sizeof want, "%sview page\naddress https://a.example/\n", head);
	expect("no keep word: no keep line", r == 0 && !strcmp(buf, want), buf);

	const char *ids[] = {"falken-browser.t0", "falken-browser.t01", "falken-browser.t1/../../x", "falken-browser.t1x",
			     "falken-browser.t1234567890", "cog", "", "falken-browser.", "falken-diagrams-editor.t1"};
	for (size_t i = 0; i < sizeof ids / sizeof *ids; i++) {
		r = osyr_bar_file_write(run, ids[i], false, 0, "https://a.example/", &why);
		expect("another application id writes nothing", r < 0 && entries(dir) == 1, ids[i]);
	}
	expect("a relative or missing runtime folder writes nothing",
	       osyr_bar_file_write("relative", "falken-browser.t8", false, 0, "x", &why) < 0 &&
		       osyr_bar_file_write(NULL, "falken-browser.t8", false, 0, "x", &why) < 0, why);

	/* The folder must be private and this user's: one others can enter, or a link, is refused */
	chmod(dir, 0755);
	r = osyr_bar_file_write(run, "falken-browser.t8", false, 0, "https://a.example/", &why);
	snprintf(path, sizeof path, "%s/t8", dir);
	expect("a folder others can enter is refused", r < 0 && access(path, F_OK) != 0, why);
	chmod(dir, 0700);
	char other[8192], moved[8192];
	snprintf(other, sizeof other, "%s/elsewhere", run);
	snprintf(moved, sizeof moved, "%s/falken/browser-bar.real", run);
	mkdir(other, 0700);
	rename(dir, moved);
	expect("(a link made)", symlink(other, dir) == 0, "");
	r = osyr_bar_file_write(run, "falken-browser.t9", false, 0, "https://a.example/", &why);
	expect("a link in place of the folder is not followed", r < 0 && entries(other) == 0, why);
	unlink(dir);
	rename(moved, dir);

	/* A link in place of the file is replaced, never written through */
	snprintf(path, sizeof path, "%s/t5", dir);
	snprintf(other, sizeof other, "%s/target", run);
	int fd = open(other, O_WRONLY | O_CREAT, 0600);
	close(fd);
	expect("(a link made)", symlink(other, path) == 0, "");
	r = osyr_bar_file_write(run, "falken-browser.t5", false, 0, "https://a.example/", &why);
	expect("a link in place of the file is replaced, its target untouched",
	       r == 0 && lstat(path, &st) == 0 && S_ISREG(st.st_mode) && stat(other, &st) == 0 && st.st_size == 0, why);

	osyr_bar_file_remove(run, "falken-browser.t5");
	osyr_bar_file_remove(run, "falken-browser.t1/../t7");
	snprintf(path, sizeof path, "%s/t7", dir);
	expect("remove takes away the tab's own file only", access(path, F_OK) == 0 && entries(dir) == 1, "");
	if (!failed)
		printf("ok bar file\n");
	return failed;
}
