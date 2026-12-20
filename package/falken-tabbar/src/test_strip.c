/* falken-tabbar — tests of the strip's copy for the bar (text.c: tb_parse_strip) on hostile bytes, of the bar's order
 * (strip.c: tb_entries) and of the widths (tb_layout). make test; tests/browser_cases.py runs it, also under ASan
 * and UBSan. Exit code 1 on a failure. */
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "strip.h"

static int failed;

static void expect(const char *name, int ok, const char *got)
{
	if (!ok) {
		printf("FAIL %s: [%s]\n", name, got ? got : "(null)");
		failed = 1;
	}
}

static struct tb_strip S;

static void parse(const char *text)
{
	tb_parse_strip(text, strlen(text), &S);
}

static void model(struct tb_model *m, const int *ns, int k)
{
	memset(m, 0, sizeof *m);
	m->on_show = -1;
	for (int i = 0; i < k; i++) {
		m->tabs[i].n = ns[i];
		m->tabs[i].con = 100 + ns[i];
	}
	m->ntabs = k;
}

static void strip_file(void)
{
	parse("falken-browser-strip 3\n"
	      "slot 0123456789ab 1 0 - https://mail.example.org/inbox?token=secret Inbox (3)\n"
	      "slot 0123456789ab 0 4 - https://news.example.com/a Today's news\n"
	      "slot 0123456789ab 0 0 - http://plain.example.net/ \n"
	      "slot 0123456789ab 0 7 - - \n");
	expect("valid", S.valid && S.nslots == 4, "");
	expect("pinned", S.slots[0].pin && S.slots[0].n == 0 && !strcmp(S.slots[0].addr.host, "mail.example.org"),
	       S.slots[0].addr.host);
	expect("query not drawn", !strstr(S.slots[0].addr.line, "secret"), S.slots[0].addr.line);
	expect("title", !strcmp(S.slots[0].title, "Inbox (3)"), S.slots[0].title);
	expect("check", S.slots[0].check == tb_address_check("https://mail.example.org/inbox?token=secret", 43), "");
	expect("insecure", S.slots[2].addr.insecure && S.slots[2].title[0] == 0, S.slots[2].title);
	expect("no address yet", S.slots[3].n == 7 && !S.slots[3].addr.valid, "");
	expect("id", !strcmp(S.slots[0].id, "0123456789ab"), S.slots[0].id);
	expect("no icon", S.slots[0].icon[0] == 0, S.slots[0].icon);
	parse("falken-browser-strip 3\nslot 0123456789ab 1 0 p0123456789abcdef https://a.example/ A\n"
	      "slot 0123456789ac 0 3 c0123456789abcdef https://b.example/ B\n");
	expect("icons", S.valid && !strcmp(S.slots[0].icon, "p0123456789abcdef") &&
	       !strcmp(S.slots[1].icon, "c0123456789abcdef") && !strcmp(S.slots[1].title, "B"), S.slots[1].title);

	parse("falken-browser-strip 3\nslot 0123456789ab 3 0 - https://a.example/ A\n"
	      "slot 0123456789ac 2 0 - https://b.example/ B\nslot 0123456789ad 0 0 - https://c.example/ C\n");
	expect("asleep (pinned or not) and never loaded told apart", S.valid && S.slots[0].pin && S.slots[0].asleep &&
	       !S.slots[1].pin && S.slots[1].asleep && !S.slots[2].asleep, "");

	/* hostile files: any line of another shape makes the whole file not valid */
	static const char *bad[] = {
		"falken-browser-strip 1\nslot 0 0 https://a.example/ x\n",          /* the old shape */
		"falken-browser-strip 3\nslot 0123456789aB 0 0 - https://a.example/ x\n", /* an id not lower-case hex */
		"falken-browser-strip 3\nslot 0123456789a 0 0 - https://a.example/ x\n",  /* an id too short */
		"falken-browser-strip 3\nslot 0123456789ab 1 0 - https://a.example/ x",            /* no end of line */
		"falken-browser-strip 3\nslot 0123456789ab 4 0 - https://a.example/ x\n",          /* flags past 3 */
		"falken-browser-strip 3\nslot 0123456789ab 2 5 - https://a.example/ x\n",          /* asleep and loaded */
		"falken-browser-strip 3\nslot 0123456789ab a 0 - https://a.example/ x\n",         /* flags not a digit */
		"falken-browser-strip 3\nslot 0123456789ab 0 01 - https://a.example/ x\n",         /* leading zero */
		"falken-browser-strip 3\nslot 0123456789ab 0 1234567890 - https://a.example/ x\n", /* too many digits */
		"falken-browser-strip 3\nslot 0123456789ab 0 0 - javascript:alert(1) x\n",          /* not a web address */
		"falken-browser-strip 3\nslot 0123456789ab 0 0 - data:text/html,hi x\n",
		"falken-browser-strip 3\nslot 0123456789ab 0 0 - about:blank x\n",
		"falken-browser-strip 3\nslot 0123456789ab 0 0 - file:///etc/passwd x\n",
		"falken-browser-strip 3\nslot 0123456789ab 0 0 - https://exa\x01mple/ x\n",         /* a control byte */
		"falken-browser-strip 3\nslot 0123456789ab 0 0 - https://ex\xc3\xa9.example/ x\n",  /* not ASCII */
		"falken-browser-strip 3\nslot 0123456789ab 1 0 - - x\n",                            /* pinned with no address */
		"falken-browser-strip 3\nslot 0123456789ab 0 0 - - x\n",                            /* a placeholder with no address */
		"falken-browser-strip 3\nslot 0123456789ab 0 0 - https:// x\n",
		"falken-browser-strip 3\nslot 0123456789ab 0 0 -  x\n",                             /* empty address */
		"falken-browser-strip 3\nslotx\n",
		"falken-browser-strip 2\nslot 0123456789ab 0 0 https://a.example/ x\n",          /* the shape before icons */
		"falken-browser-strip 3\nslot 0123456789ab 0 0 x0123456789abcdef https://a.example/ x\n", /* icon kind */
		"falken-browser-strip 3\nslot 0123456789ab 0 0 c0123456789abcdeF https://a.example/ x\n", /* not hex */
		"falken-browser-strip 3\nslot 0123456789ab 0 0 c0123 https://a.example/ x\n",             /* too short */
		"falken-browser-strip 3\nslot 0123456789ab 0 0 c../../etc/passwd0 https://a.example/ x\n",
		"falken-browser-strip 1\n\n",
	};
	for (size_t i = 0; i < sizeof bad / sizeof *bad; i++) {
		parse(bad[i]);
		char name[32];
		snprintf(name, sizeof name, "bad %zu", i);
		expect(name, !S.valid && S.nslots == 0, bad[i]);
	}
	/* a title with direction marks, controls and a fake mark: cleaned, its length capped */
	parse("falken-browser-strip 3\nslot 0123456789ab 0 0 - https://a.example/ \xe2\x80\xae" "evil\x7f\x1b[31m title\xe2\x80\x8b\n");
	expect("title cleaned", S.valid && !strstr(S.slots[0].title, "\xe2\x80\xae") && !strchr(S.slots[0].title, 0x1b),
	       S.slots[0].title);
	/* too long a title or address; too many slots */
	char *big = malloc(TB_STRIP_MAX + 4096);
	int o = sprintf(big, "falken-browser-strip 3\nslot 0123456789ab 0 0 - https://a.example/ ");
	memset(big + o, 'x', TB_TEXT_MAX + 1);
	o += TB_TEXT_MAX + 1;
	big[o++] = '\n';
	tb_parse_strip(big, (size_t)o, &S);
	expect("title too long", !S.valid, "");
	o = sprintf(big, "falken-browser-strip 3\nslot 0123456789ab 0 0 - https://a.example/");
	memset(big + o, 'a', TB_ADDR_MAX);
	o += TB_ADDR_MAX;
	o += sprintf(big + o, " x\n");
	tb_parse_strip(big, (size_t)o, &S);
	expect("address too long", !S.valid, "");
	o = sprintf(big, "falken-browser-strip 3\n");
	for (int i = 0; i <= TB_SLOTS_MAX; i++)
		o += sprintf(big + o, "slot 0123456789ab 0 0 - https://s%d.example/ t\n", i);
	tb_parse_strip(big, (size_t)o, &S);
	expect("too many slots", !S.valid, "");
	o = sprintf(big, "falken-browser-strip 3\n");
	for (int i = 0; i < TB_SLOTS_MAX; i++)
		o += sprintf(big + o, "slot 0123456789ab 0 0 - https://s%d.example/ t\n", i);
	tb_parse_strip(big, (size_t)o, &S);
	expect("as many slots as allowed", S.valid && S.nslots == TB_SLOTS_MAX, "");
	tb_parse_strip(big, TB_STRIP_MAX + 1, &S);
	expect("file too long", !S.valid, "");
	free(big);
}

static void order(void)
{
	struct tb_model m;
	struct tb_entry e[TB_ENTRIES_MAX];
	char got[256];
	/* pinned slots first (whatever the file's order), then the other slots, then the tabs no slot names */
	parse("falken-browser-strip 3\n"
	      "slot 0123456789ab 0 2 - https://b.example/ b\n"
	      "slot 0123456789ab 1 0 - https://pin1.example/ p1\n"
	      "slot 0123456789ab 0 0 - https://restored.example/ r\n"
	      "slot 0123456789ab 1 5 - https://pin2.example/ p2\n"
	      "slot 0123456789ab 0 9 - https://closed.example/ c\n"
	      "slot 0123456789ab 1 8 - https://pin3.example/ p3\n");
	int ns[] = {2, 3, 5};
	model(&m, ns, 3);
	int n = tb_entries(&m, &S, e);
	int o = 0;
	for (int i = 0; i < n; i++)
		o += snprintf(got + o, sizeof got - (size_t)o, "%d/%d/%d ", e[i].tab, e[i].slot, e[i].pin);
	/* pin1 (placeholder), pin2 = t5 (tab 2), pin3 (t8 is gone: placeholder again), b = t2, restored, t3;
	 * the slot of the closed t9 is left out */
	expect("order", !strcmp(got, "-1/1/1 2/3/1 -1/5/1 0/0/0 -1/2/0 1/-1/0 "), got);
	expect("entry of tab", tb_entry_of_tab(e, n, 1) == 5 && tb_entry_of_tab(e, n, 7) == -1, "");
	/* two slots naming one tab: the first has it */
	parse("falken-browser-strip 3\nslot 0123456789ab 0 2 - https://a.example/ a\nslot 0123456789ab 0 2 - https://b.example/ b\n");
	n = tb_entries(&m, &S, e);
	expect("tab once", n == 3 && e[0].tab == 0 && e[0].slot == 0 && e[1].slot == -1, "");
	/* no strip, or a damaged one: the loaded tabs alone, by t<N> */
	parse("falken-browser-strip 3\nslot 0123456789ab 9 2 - https://a.example/ a\n");
	n = tb_entries(&m, &S, e);
	expect("damaged strip", n == 3 && e[0].tab == 0 && e[2].tab == 2 && e[0].slot == -1, "");
	n = tb_entries(&m, NULL, e);
	expect("no strip", n == 3, "");
}

static void layout(void)
{
	struct tb_entry e[TB_ENTRIES_MAX];
	int x[TB_ENTRIES_MAX], w[TB_ENTRIES_MAX];
	const struct tb_widths wd = {28, 220, 30, 40, 28};
	int nx;
	/* two pinned (one on show), three others: the pinned one not on show is its tile alone */
	for (int i = 0; i < 5; i++)
		e[i] = (struct tb_entry){i, -1, i < 2};
	int hidden = tb_layout(1000, e, 5, 1, 0, &wd, x, w, &nx);
	expect("pinned tile", hidden == 0 && w[0] == 28 && x[1] == 28 && w[1] == 220 && w[4] == 220, "");
	expect("new tab button after the last tab", nx == x[4] + w[4], "");
	/* crowded: the entry on show is always drawn, "+N" counts the rest */
	for (int i = 0; i < 100; i++)
		e[i] = (struct tb_entry){i, -1, 0};
	hidden = tb_layout(800, e, 100, 90, 0, &wd, x, w, &nx);
	int drawn = 0;
	for (int i = 0; i < 100; i++)
		drawn += w[i] > 0;
	expect("crowded", w[90] > 0 && hidden == 100 - drawn && drawn == (800 - 28 - 40) / 30, "");
	int right = 0;
	for (int i = 0; i < 100; i++)
		if (w[i] && x[i] + w[i] > right)
			right = x[i] + w[i];
	expect("room for +N and the new tab button", right <= 800 - 28 - 40 && nx == 800 - 28, "");
	/* more tabs than the model holds: "+N" even when the drawn ones fit */
	hidden = tb_layout(1000, e, 3, 0, 5, &wd, x, w, &nx);
	expect("more", hidden == 5, "");
	/* nothing */
	expect("none", tb_layout(1000, e, 0, -1, 0, &wd, x, w, &nx) == 0, "");
	/* many pinned tiles only */
	for (int i = 0; i < 60; i++)
		e[i] = (struct tb_entry){-1, i, 1};
	hidden = tb_layout(600, e, 60, -1, 0, &wd, x, w, &nx);
	drawn = 0;
	for (int i = 0; i < 60; i++)
		drawn += w[i] > 0;
	expect("pinned crowded", drawn == (600 - 28 - 40) / 28 && hidden == 60 - drawn && nx == 600 - 28, "");
	/* a page's tabs never take the button's room, however many and however wide */
	for (int i = 0; i < 6; i++)
		e[i] = (struct tb_entry){i, -1, 0};
	hidden = tb_layout(6 * 220, e, 6, 0, 0, &wd, x, w, &nx);
	right = 0;
	for (int i = 0; i < 6; i++)
		if (w[i] && x[i] + w[i] > right)
			right = x[i] + w[i];
	expect("button room kept", hidden == 0 && right <= 6 * 220 - 28 && nx == right, "");
	expect("too narrow: no button (the bar does not draw one past its width)", tb_layout(10, e, 1, 0, 0, &wd, x, w, &nx) == 1 && nx == 0, "");
}

/* test_strip FILE: the strip's copy that falken-tabs wrote, as the bar reads it (tests/browser_strip_cases.py) */
static int read_file(const char *path)
{
	static char buf[TB_STRIP_MAX + 2];
	FILE *f = fopen(path, "rb");
	if (!f)
		return 1;
	size_t n = fread(buf, 1, sizeof buf, f);
	fclose(f);
	tb_parse_strip(buf, n, &S);
	printf("valid %d slots %d\n", S.valid, S.nslots);
	for (int i = 0; i < S.nslots; i++)
		printf("%d %d %016llx %s %s|%s\n", S.slots[i].pin, S.slots[i].n, (unsigned long long)S.slots[i].check,
		       S.slots[i].asleep ? "asleep" : "-", S.slots[i].addr.host, S.slots[i].title);
	return 0;
}

/* The bar's rule for an icon file: exactly 4096 bytes of a regular file of this user's, never through a link */
static void icons(void)
{
	char dir[] = "/tmp/test-strip-icons-XXXXXX";
	if (!mkdtemp(dir)) {
		expect("a folder for the icons", 0, "");
		return;
	}
	int d = open(dir, O_RDONLY | O_DIRECTORY);
	static uint32_t px[TB_ICON_BYTES / 4];
	static unsigned char buf[TB_ICON_BYTES + 1];
	for (int i = 0; i < TB_ICON_BYTES + 1; i++)
		buf[i] = (unsigned char)i;
	const struct {
		const char *name;
		int size;
	} files[] = {{"good", TB_ICON_BYTES}, {"short", TB_ICON_BYTES - 1}, {"long", TB_ICON_BYTES + 1}, {"empty", 0}};
	for (size_t i = 0; i < sizeof files / sizeof *files; i++) {
		int fd = openat(d, files[i].name, O_WRONLY | O_CREAT | O_TRUNC, 0600);
		if (fd < 0 || write(fd, buf, (size_t)files[i].size) != files[i].size)
			expect("an icon file written", 0, files[i].name);
		close(fd);
	}
	memset(px, 0, sizeof px);
	expect("4096 bytes: read", tb_read_icon(d, "good", px) == 0 && px[1] == 0x07060504u, "");
	expect("4095 bytes: refused", tb_read_icon(d, "short", px) < 0, "");
	expect("4097 bytes: refused", tb_read_icon(d, "long", px) < 0, "");
	expect("empty: refused", tb_read_icon(d, "empty", px) < 0, "");
	expect("missing: refused", tb_read_icon(d, "none", px) < 0, "");
	expect("a path: refused", tb_read_icon(d, "../good", px) < 0, "");
	if (symlinkat("good", d, "link") == 0)
		expect("a link: refused", tb_read_icon(d, "link", px) < 0, "");
	if (mkfifoat(d, "fifo", 0600) == 0)
		expect("a FIFO: refused, not waited on", tb_read_icon(d, "fifo", px) < 0, "");
	if (mkdirat(d, "folder", 0700) == 0)
		expect("a folder: refused", tb_read_icon(d, "folder", px) < 0, "");
	const char *names[] = {"good", "short", "long", "empty", "link", "fifo"};
	for (size_t i = 0; i < sizeof names / sizeof *names; i++)
		unlinkat(d, names[i], 0);
	unlinkat(d, "folder", AT_REMOVEDIR);
	close(d);
	rmdir(dir);
}

int main(int argc, char **argv)
{
	if (argc == 2)
		return read_file(argv[1]);
	strip_file();
	icons();
	order();
	layout();
	if (!failed)
		printf("ok strip\n");
	return failed;
}
