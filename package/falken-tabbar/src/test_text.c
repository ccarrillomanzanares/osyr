/* falken-tabbar — tests of text.c on hostile bytes (make test; tests/browser_cases.py runs it, also under ASan and
 * UBSan). Exit code 1 on a failure. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "text.h"

static int failed;

static void expect(const char *name, int ok, const char *got)
{
	if (!ok) {
		printf("FAIL %s: [%s]\n", name, got ? got : "(null)");
		failed = 1;
	}
}

static const char *clean(const char *s, size_t n, size_t max)
{
	static char out[TB_TEXT_MAX];
	tb_clean(s, n, out, sizeof out, max);
	return out;
}

/* Every byte valid UTF-8, no control, direction or invisible character left */
static int safe(const char *s)
{
	const unsigned char *u = (const unsigned char *)s;
	for (size_t i = 0; u[i]; i++) {
		if (u[i] < 0x20 || u[i] == 0x7f)
			return 0;
		if (u[i] == 0xc2 && u[i + 1] >= 0x80 && u[i + 1] <= 0x9f) /* C1 */
			return 0;
		if (u[i] == 0xe2 && u[i + 1] == 0x80 && ((u[i + 2] >= 0x8b && u[i + 2] <= 0x8f) ||
							 (u[i + 2] >= 0xaa && u[i + 2] <= 0xae)))
			return 0;
		if (u[i] == 0xe2 && u[i + 1] == 0x81 && u[i + 2] >= 0xa0 && u[i + 2] <= 0xaf)
			return 0;
		if (u[i] == 0xef && u[i + 1] == 0xbb && u[i + 2] == 0xbf)
			return 0;
	}
	/* valid UTF-8: decode it again */
	for (size_t i = 0; u[i];) {
		size_t len = u[i] < 0x80 ? 1 : (u[i] & 0xe0) == 0xc0 ? 2 : (u[i] & 0xf0) == 0xe0 ? 3 : (u[i] & 0xf8) == 0xf0 ? 4 : 0;
		if (!len)
			return 0;
		for (size_t k = 1; k < len; k++)
			if ((u[i + k] & 0xc0) != 0x80)
				return 0;
		i += len;
	}
	return 1;
}

static void titles(void)
{
	struct tb_title t;
	tb_split_title("[claude.ai] Sign in", 19, &t);
	expect("plain title", t.kind == TB_SITE_WEB && !strcmp(t.site, "claude.ai") && !strcmp(t.page, "Sign in"), t.site);
	const char *ins = "[example.org (not secure)] Hi";
	tb_split_title(ins, strlen(ins), &t);
	expect("http title", t.kind == TB_SITE_INSECURE && !strcmp(t.site, "example.org") && !strcmp(t.page, "Hi"), t.site);
	tb_split_title("[no site]", 9, &t);
	expect("no site", t.kind == TB_SITE_NONE && !t.site[0] && !t.page[0], t.page);
	const char *blank = "[bank.example, blank page]";
	tb_split_title(blank, strlen(blank), &t);
	expect("blank popup", t.kind == TB_SITE_BLANK_POPUP && !strcmp(t.site, "bank.example"), t.site);
	const char *v6 = "[[::1] (not secure)] Local";
	tb_split_title(v6, strlen(v6), &t);
	expect("an IPv6 site keeps its brackets (the last ']' ends the site)",
	       t.kind == TB_SITE_INSECURE && !strcmp(t.site, "[::1]") && !strcmp(t.page, "Local"), t.site);
	const char *cut = "[\xe2\x80\xa6" "aaaaaaaa.example.com] t";
	tb_split_title(cut, strlen(cut), &t);
	expect("a site cut from the left", t.kind == TB_SITE_WEB && !strcmp(t.site, "\xe2\x80\xa6" "aaaaaaaa.example.com"),
	       t.site);
	/* Not cog's shape: no site is taken from it */
	const char *bad[] = {"Cog", "bank.com] Sign in", "[bank.com Sign in", "[b\xc3\xa1nk.com] x", "[bank.com\x1b[31m] x",
			     "[] x", "[a b] x", "[\xe2\x80\xae" "moc.knab] x", "[bank.com\n] x"};
	for (size_t i = 0; i < sizeof bad / sizeof *bad; i++) {
		tb_split_title(bad[i], strlen(bad[i]), &t);
		expect("a title not of cog's shape names no site", t.kind == TB_SITE_UNKNOWN && !t.site[0] && safe(t.page),
		       bad[i]);
	}
	/* The page's part, whatever it holds, is plain and safe */
	const char *hostile = "[a.example] \xe2\x80\xae" "gnp.exe\x07\x1b[2J<b>x</b> &amp; \xef\xbb\xbf\xe2\x81\xa6x\xc2\x85y";
	tb_split_title(hostile, strlen(hostile), &t);
	expect("hostile page title cleaned (no direction mark, control, BOM; markup kept as text)",
	       t.kind == TB_SITE_WEB && safe(t.page) && strstr(t.page, "<b>x</b> &amp;") && strstr(t.page, "gnp.exe"),
	       t.page);
	char longt[3000];
	memcpy(longt, "[a.example] ", 12);
	memset(longt + 12, 'x', sizeof longt - 13);
	longt[sizeof longt - 1] = 0;
	tb_split_title(longt, strlen(longt), &t);
	expect("a long title is cut", strlen(t.page) <= TB_PAGE_CHARS + 3 && strstr(t.page, "\xe2\x80\xa6"), t.page);
	tb_split_title(NULL, 5, &t);
	expect("no title", t.kind == TB_SITE_UNKNOWN && !t.page[0], t.page);
}

static void cleaning(void)
{
	expect("invalid UTF-8 is U+FFFD", !strcmp(clean("a\xff" "b\xc0\xaf" "c", 7, 50), "a\xef\xbf\xbd" "b\xef\xbf\xbd\xef\xbf\xbd" "c"),
	       clean("a\xff" "b\xc0\xaf" "c", 7, 50));
	expect("a surrogate is U+FFFD", safe(clean("\xed\xa0\x80x", 4, 50)) && strstr(clean("\xed\xa0\x80x", 4, 50), "x"), "");
	expect("a cut sequence at the end", safe(clean("ab\xe2\x80", 4, 50)), clean("ab\xe2\x80", 4, 50));
	expect("spaces are one, none at the ends", !strcmp(clean("  a \t\n b  ", 10, 50), "a b"), clean("  a \t\n b  ", 10, 50));
	expect("bidi overrides go", !strcmp(clean("a\xe2\x80\xae" "b\xe2\x81\xa7" "c", 9, 50), "abc"), "");
	expect("C1 controls are spaces", !strcmp(clean("a\xc2\x9b" "b", 4, 50), "a b"), clean("a\xc2\x9b" "b", 4, 50));
	expect("tag characters go", !strcmp(clean("a\xf3\xa0\x80\x81" "b", 6, 50), "ab"), "");
	expect("a length past the text's end is not read", !strcmp(clean("abc", 2, 50), "ab"), "");
	expect("cut to the characters asked", !strcmp(clean("abcdef", 6, 3), "abc\xe2\x80\xa6"), clean("abcdef", 6, 3));
	char small[8];
	tb_clean("\xe4\xb8\xad\xe4\xb8\xad\xe4\xb8\xad", 9, small, sizeof small, 100);
	expect("a small buffer is never overrun", strlen(small) < sizeof small && safe(small), small);
	/* every byte value, every pair: always safe */
	char in[3];
	for (int a = 1; a < 256; a++)
		for (int b = 0; b < 256; b++) {
			in[0] = (char)a, in[1] = (char)b, in[2] = 0;
			if (!safe(clean(in, 2, 10))) {
				expect("every pair of bytes is drawn safely", 0, in);
				return;
			}
		}
}

static void addresses(void)
{
	struct tb_address a;
	const char *f = "falken-browser-bar 1\nview page\naddress https://user:pw@mail.example.com:8443/inbox/3?q=secret#x\n";
	tb_parse_address_file(f, strlen(f), &a);
	expect("an address: host, port, path; no user name, no query, no fragment",
	       a.valid && !a.popup && a.web && !a.insecure && !strcmp(a.host, "mail.example.com") &&
		       !strcmp(a.line, "mail.example.com:8443/inbox/3?\xe2\x80\xa6") && !strstr(a.line, "pw"),
	       a.line);
	f = "falken-browser-bar 1\nview popup\naddress http://bank.example/login\n";
	tb_parse_address_file(f, strlen(f), &a);
	expect("a popup on plain http", a.valid && a.popup && a.insecure && !strcmp(a.line, "bank.example/login"), a.line);
	f = "falken-browser-bar 1\nview page\naddress \n";
	tb_parse_address_file(f, strlen(f), &a);
	expect("no address yet", a.valid && !a.web && !a.line[0], a.line);
	f = "falken-browser-bar 1\nview page\naddress data:text/html,www.bank.com%20Sign%20in\n";
	tb_parse_address_file(f, strlen(f), &a);
	expect("a data: address is never drawn", a.valid && !a.web && !strstr(a.line, "bank"), a.line);
	f = "falken-browser-bar 1\nview page\naddress https://[::1]:8080/x\n";
	tb_parse_address_file(f, strlen(f), &a);
	expect("an IPv6 host", a.valid && a.web && !strcmp(a.host, "[::1]") && !strcmp(a.line, "[::1]:8080/x"), a.line);
	const char *bad[] = {"", "falken-browser-bar 1\nview page\naddress https://a.example/\xe2\x80\xae\n",
			     "falken-browser-bar 1\nview page\naddress https://a.example/ x\n",
			     "falken-browser-bar 1\nview other\naddress https://a.example/\n",
			     "falken-browser-bar 2\nview page\naddress https://a.example/\n",
			     "falken-browser-bar 1\nview page\naddress https://a.example/",
			     "falken-browser-bar 1\nview page\naddress https://a.example/\nextra https://b.example/\n",
			     "falken-browser-bar 1\nview page\n", "falken-browser-bar 1\nview popup\nadress https://a/\n"};
	for (size_t i = 0; i < sizeof bad / sizeof *bad; i++) {
		tb_parse_address_file(bad[i], strlen(bad[i]), &a);
		expect("a file not of cog's shape is not used", !a.valid && !a.line[0], bad[i]);
	}
	char big[TB_FILE_MAX + 100];
	int n = snprintf(big, sizeof big, "falken-browser-bar 1\nview page\naddress https://a.example/");
	memset(big + n, 'p', sizeof big - (size_t)n - 2);
	big[sizeof big - 2] = '\n';
	big[sizeof big - 1] = 0;
	tb_parse_address_file(big, strlen(big), &a);
	expect("a file too long is not used", !a.valid, "");
	n = snprintf(big, 4000, "falken-browser-bar 1\nview page\naddress https://a.example/");
	memset(big + n, 'p', 3000);
	memcpy(big + n + 3000, "\n", 2);
	tb_parse_address_file(big, strlen(big), &a);
	expect("a long path is cut on the line", a.valid && strlen(a.line) <= TB_LINE_CHARS + 3 && !strncmp(a.line, "a.example/", 10),
	       a.line);
}

static void numbers_and_words(void)
{
	expect("t1", tb_tab_number("falken-browser.t1") == 1, "");
	expect("t999999999", tb_tab_number("falken-browser.t999999999") == 999999999, "");
	const char *bad[] = {"falken-browser.t0", "falken-browser.t01", "falken-browser.t1000000000", "falken-browser.t",
			     "falken-browser.t1x", "falken-browser.t1 ", "falken-browser.x1", "cog", "", "falken-browser.t-1",
			     "falken-browser.t1\n"};
	for (size_t i = 0; i < sizeof bad / sizeof *bad; i++)
		expect("not a tab's application id", tb_tab_number(bad[i]) == 0, bad[i]);
	expect("no id", tb_tab_number(NULL) == 0, "");
	int d;
	expect("left", tb_send_word("left", &d) == TB_W_LEFT, "");
	expect("address", tb_send_word("address", &d) == TB_W_ADDRESS, "");
	expect("9", tb_send_word("9", &d) == TB_W_DIGIT && d == 9, "");
	const char *words[] = {"0", "10", "Left", "left ", "next;kill", "", "--bar", "1\n", "show", "t1"};
	for (size_t i = 0; i < sizeof words / sizeof *words; i++)
		expect("--send takes only its words", tb_send_word(words[i], &d) == 0, words[i]);
	expect("tile letter", tb_tile_letter("www.github.com") == 'G' && tb_tile_letter("\xe2\x80\xa6" "x.com") == 'X' &&
				      tb_tile_letter("[::1]") == '?' && tb_tile_letter("") == '?' &&
				      tb_tile_letter("9gag.com") == '9',
	       "");
	expect("tile colour", tb_tile_colour("a.example") < TB_TILE_COLOURS &&
				      tb_tile_colour("a.example") == tb_tile_colour("a.example"), "");
}

static void labels(void)
{
	struct tb_title t;
	struct tb_address a, none;
	char out[2048];
	memset(&none, 0, sizeof none);
	const char *ti = "[bank.example (not secure)] Sign in";
	tb_split_title(ti, strlen(ti), &t);
	tb_tab_label(&t, &none, 1, out, sizeof out);
	expect("the tab on show names its site and (not secure)", !strcmp(out, "bank.example (not secure) \xc2\xb7 Sign in"), out);
	tb_tab_label(&t, &none, 0, out, sizeof out);
	expect("another tab its title", !strcmp(out, "Sign in"), out);
	const char *f = "falken-browser-bar 1\nview popup\naddress https://accounts.example/o/auth?client=x\n";
	tb_parse_address_file(f, strlen(f), &a);
	ti = "[accounts.example] Choose an account";
	tb_split_title(ti, strlen(ti), &t);
	tb_tab_label(&t, &a, 1, out, sizeof out);
	expect("a popup is named as such in its tab", !strncmp(out, "Popup \xc2\xb7 accounts.example", 24), out);
	tb_address_text(&t, &a, out, sizeof out);
	expect("and on the address line", !strcmp(out, "Popup window \xc2\xb7 accounts.example/o/auth?\xe2\x80\xa6"), out);
	ti = "[bank.example, blank page]";
	tb_split_title(ti, strlen(ti), &t);
	tb_tab_label(&t, &none, 0, out, sizeof out);
	expect("a blank popup says whose it is", !strcmp(out, "Popup \xc2\xb7 blank page of bank.example"), out);
	tb_address_text(&t, &none, out, sizeof out);
	expect("no file: the title's site only", !strcmp(out, "bank.example"), out);
	ti = "[bank.com] Sign in";
	char spoof[64];
	snprintf(spoof, sizeof spoof, "%s", "\xe2\x80\xae" "[bank.com] x");
	tb_split_title(spoof, strlen(spoof), &t);
	tb_tab_label(&t, &none, 1, out, sizeof out);
	expect("a title not of cog's shape draws no site", t.kind == TB_SITE_UNKNOWN && safe(out) && !t.site[0], out);
	f = "falken-browser-bar 1\nview page\naddress http://a.example/\n";
	tb_parse_address_file(f, strlen(f), &a);
	tb_address_text(&t, &a, out, sizeof out);
	expect("plain http on the address line", !strcmp(out, "Not secure \xc2\xb7 a.example/"), out);
}

int main(void)
{
	labels();
	titles();
	cleaning();
	addresses();
	numbers_and_words();
	if (!failed)
		printf("ok text\n");
	return failed;
}
