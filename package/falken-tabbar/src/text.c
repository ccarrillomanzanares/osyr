/* falken-tabbar — what the bar draws, from what it reads (text.h). Plain C, no library. */
#include <stdio.h>
#include <string.h>

#include "text.h"

/* One code point of UTF-8 at s (n bytes left): its value, and *used the bytes it took. Overlong forms, surrogates,
 * values past U+10FFFF and cut sequences are U+FFFD for one byte. */
static uint32_t utf8_next(const unsigned char *s, size_t n, size_t *used)
{
	uint32_t c = s[0];
	size_t len;
	uint32_t min;
	*used = 1;
	if (c < 0x80)
		return c;
	if ((c & 0xe0) == 0xc0) {
		len = 2, min = 0x80, c &= 0x1f;
	} else if ((c & 0xf0) == 0xe0) {
		len = 3, min = 0x800, c &= 0x0f;
	} else if ((c & 0xf8) == 0xf0) {
		len = 4, min = 0x10000, c &= 0x07;
	} else {
		return 0xfffd;
	}
	if (n < len)
		return 0xfffd;
	for (size_t i = 1; i < len; i++) {
		if ((s[i] & 0xc0) != 0x80)
			return 0xfffd;
		c = (c << 6) | (s[i] & 0x3f);
	}
	if (c < min || c > 0x10ffff || (c >= 0xd800 && c <= 0xdfff))
		return 0xfffd;
	*used = len;
	return c;
}

static size_t utf8_put(uint32_t c, char *out)
{
	if (c < 0x80) {
		out[0] = (char)c;
		return 1;
	}
	if (c < 0x800) {
		out[0] = (char)(0xc0 | (c >> 6));
		out[1] = (char)(0x80 | (c & 0x3f));
		return 2;
	}
	if (c < 0x10000) {
		out[0] = (char)(0xe0 | (c >> 12));
		out[1] = (char)(0x80 | ((c >> 6) & 0x3f));
		out[2] = (char)(0x80 | (c & 0x3f));
		return 3;
	}
	out[0] = (char)(0xf0 | (c >> 18));
	out[1] = (char)(0x80 | ((c >> 12) & 0x3f));
	out[2] = (char)(0x80 | ((c >> 6) & 0x3f));
	out[3] = (char)(0x80 | (c & 0x3f));
	return 4;
}

/* Characters that take no room or change the direction of the text around them: taken out */
static int invisible(uint32_t c)
{
	return c == 0x00ad || c == 0x034f || c == 0x061c || c == 0x115f || c == 0x1160 || c == 0x17b4 ||
	       c == 0x17b5 || c == 0x180e || (c >= 0x180b && c <= 0x180f) || (c >= 0x200b && c <= 0x200f) ||
	       (c >= 0x202a && c <= 0x202e) || (c >= 0x2060 && c <= 0x206f) || c == 0x3164 || c == 0xfeff ||
	       c == 0xffa0 || (c >= 0xfff0 && c <= 0xfffb) || (c >= 0xe0000 && c <= 0xe0fff) ||
	       (c >= 0x1d173 && c <= 0x1d17a);
}

/* Characters drawn as a space: control characters, line and paragraph separators, other spaces */
static int spacing(uint32_t c)
{
	return c < 0x20 || c == 0x7f || (c >= 0x80 && c <= 0x9f) || c == 0x2028 || c == 0x2029 || c == 0x00a0 ||
	       c == 0x1680 || (c >= 0x2000 && c <= 0x200a) || c == 0x202f || c == 0x205f || c == 0x3000;
}

size_t tb_clean(const char *in, size_t inlen, char *out, size_t outsz, size_t max_chars)
{
	const unsigned char *s = (const unsigned char *)(in ? in : "");
	size_t o = 0, chars = 0, i = 0;
	int space = 1, cut = 0;
	if (outsz < 8) {
		if (outsz)
			out[0] = 0;
		return 0;
	}
	if (!in)
		inlen = 0;
	while (i < inlen && s[i]) {
		size_t used;
		uint32_t c = utf8_next(s + i, inlen - i, &used);
		i += used;
		if (invisible(c))
			continue;
		if (spacing(c))
			c = ' ';
		if (c == ' ') {
			if (space)
				continue;
			space = 1;
		} else {
			space = 0;
		}
		if (chars >= max_chars || o + 4 + 4 >= outsz) { /* (room for this one and the "…") */
			cut = 1;
			break;
		}
		o += utf8_put(c, out + o);
		chars++;
	}
	while (o > 0 && out[o - 1] == ' ')
		o--;
	if (cut)
		o += utf8_put(0x2026, out + o);
	out[o] = 0;
	return o;
}

static int host_char(char c)
{
	return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '.' || c == '-' ||
	       c == '_' || c == ':' || c == '[' || c == ']';
}

/* A site as cog writes it: a plain host, maybe cut from the left after "…" (E2 80 A6) */
static int plain_site(const char *s, size_t n)
{
	if (n >= 3 && (unsigned char)s[0] == 0xe2 && (unsigned char)s[1] == 0x80 && (unsigned char)s[2] == 0xa6)
		s += 3, n -= 3;
	if (n == 0)
		return 0;
	for (size_t i = 0; i < n; i++)
		if (!host_char(s[i]))
			return 0;
	return 1;
}

static int ends_with(const char *s, size_t n, const char *tail, size_t *rest)
{
	size_t t = strlen(tail);
	if (n < t || memcmp(s + n - t, tail, t))
		return 0;
	*rest = n - t;
	return 1;
}

void tb_split_title(const char *title, size_t len, struct tb_title *out)
{
	memset(out, 0, sizeof *out);
	if (!title)
		return;
	len = strnlen(title, len < TB_TITLE_READ ? len : TB_TITLE_READ);
	const char *close = NULL;
	for (size_t i = 0; i < len; i++)
		if (title[i] == ']')
			close = title + i;
	if (len < 2 || title[0] != '[' || !close) {
		tb_clean(title, len, out->page, sizeof out->page, TB_PAGE_CHARS);
		out->kind = TB_SITE_UNKNOWN;
		return;
	}
	const char *site = title + 1;
	size_t n = (size_t)(close - site), rest;
	const char *page = close + 1;
	size_t pn = len - (size_t)(page - title);
	int kind = TB_SITE_WEB;
	if (n == 7 && !memcmp(site, "no site", 7)) {
		kind = TB_SITE_NONE;
		n = 0;
	} else if (ends_with(site, n, " (not secure)", &rest)) {
		kind = TB_SITE_INSECURE;
		n = rest;
	} else if (ends_with(site, n, ", blank page", &rest)) {
		kind = TB_SITE_BLANK_POPUP;
		n = rest;
		if (n == 7 && !memcmp(site, "no site", 7))
			n = 0;
	}
	if (n && (!plain_site(site, n) || n >= TB_SITE_MAX)) {
		tb_clean(title, len, out->page, sizeof out->page, TB_PAGE_CHARS);
		out->kind = TB_SITE_UNKNOWN;
		return;
	}
	if (kind != TB_SITE_NONE && kind != TB_SITE_BLANK_POPUP && n == 0) {
		tb_clean(title, len, out->page, sizeof out->page, TB_PAGE_CHARS);
		out->kind = TB_SITE_UNKNOWN;
		return;
	}
	tb_clean(site, n, out->site, sizeof out->site, TB_SITE_CHARS + 1);
	tb_clean(page, pn, out->page, sizeof out->page, TB_PAGE_CHARS);
	out->kind = kind;
}

char tb_tile_letter(const char *site)
{
	const char *s = site ? site : "";
	if ((unsigned char)s[0] == 0xe2 && (unsigned char)s[1] == 0x80 && (unsigned char)s[2] == 0xa6)
		s += 3;
	if (!strncmp(s, "www.", 4) && s[4])
		s += 4;
	for (; *s; s++) {
		char c = *s;
		if (c >= 'a' && c <= 'z')
			return (char)(c - 'a' + 'A');
		if ((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'))
			return c;
		if (c != '[')
			break;
	}
	return '?';
}

unsigned tb_tile_colour(const char *site)
{
	uint32_t h = 2166136261u;
	for (const unsigned char *s = (const unsigned char *)(site ? site : ""); *s; s++)
		h = (h ^ *s) * 16777619u;
	return h % TB_TILE_COLOURS;
}

static int prefix_ci(const char *s, size_t n, const char *p)
{
	size_t k = strlen(p);
	if (n < k)
		return 0;
	for (size_t i = 0; i < k; i++) {
		char c = s[i];
		if (c >= 'A' && c <= 'Z')
			c = (char)(c - 'A' + 'a');
		if (c != p[i])
			return 0;
	}
	return 1;
}

void tb_parse_address_file(const char *buf, size_t len, struct tb_address *out)
{
	static const char head[] = "falken-browser-bar 1\nview ";
	memset(out, 0, sizeof *out);
	if (!buf || len > TB_FILE_MAX || len < sizeof head || memcmp(buf, head, sizeof head - 1) ||
	    buf[len - 1] != '\n')
		return;
	const char *p = buf + sizeof head - 1, *end = buf + len - 1; /* (end: the last line's end) */
	if ((size_t)(end - p) >= 5 && !memcmp(p, "page\n", 5)) {
		p += 5;
	} else if ((size_t)(end - p) >= 6 && !memcmp(p, "popup\n", 6)) {
		out->popup = 1;
		p += 6;
	} else {
		return;
	}
	if ((size_t)(end - p) < 8 || memcmp(p, "address ", 8))
		return;
	p += 8;
	size_t n = (size_t)(end - p);
	for (size_t i = 0; i < n; i++)
		if (p[i] < 0x21 || p[i] > 0x7e)
			return;
	out->valid = 1;
	if (n == 0)
		return; /* (no address yet) */
	size_t skip;
	if (prefix_ci(p, n, "https://")) {
		skip = 8;
	} else if (prefix_ci(p, n, "http://")) {
		skip = 7;
		out->insecure = 1;
	} else {
		/* about:, data:, blob:...: never drawn (a data: address could write any words) */
		tb_clean("not a web address", 17, out->line, sizeof out->line, TB_LINE_CHARS);
		return;
	}
	out->web = 1;
	const char *a = p + skip, *e = p + n;
	const char *auth_end = a;
	while (auth_end < e && *auth_end != '/' && *auth_end != '?' && *auth_end != '#')
		auth_end++;
	const char *host = a;
	for (const char *c = a; c < auth_end; c++)
		if (*c == '@')
			host = c + 1; /* (no user name, no password) */
	size_t hn = (size_t)(auth_end - host);
	if (hn == 0 || hn >= TB_SITE_MAX || !plain_site(host, hn)) {
		out->web = 0;
		tb_clean("not a web address", 17, out->line, sizeof out->line, TB_LINE_CHARS);
		return;
	}
	/* the host without its port, for the site */
	size_t hostonly = hn;
	if (host[0] == '[') {
		const char *rb = memchr(host, ']', hn);
		hostonly = rb ? (size_t)(rb - host) + 1 : hn;
	} else {
		const char *colon = memchr(host, ':', hn);
		if (colon)
			hostonly = (size_t)(colon - host);
	}
	memcpy(out->host, host, hostonly);
	out->host[hostonly] = 0;
	char line[TB_FILE_MAX + 8];
	size_t o = 0;
	memcpy(line, host, hn);
	o = hn;
	const char *path = auth_end;
	while (path < e && *path != '?' && *path != '#')
		line[o++] = *path++;
	if (path < e && *path == '?') {
		line[o++] = '?';
		memcpy(line + o, "\xe2\x80\xa6", 3); /* "?…": the query is not drawn (Ctrl+L shows it whole) */
		o += 3;
	}
	tb_clean(line, o, out->line, sizeof out->line, TB_LINE_CHARS);
}

/* --- What the bar draws for a tab ----------------------------------------------------------------------------- */

void tb_tab_label(const struct tb_title *t, const struct tb_address *a, int on_show, char *out, size_t n)
{
	const char *popup = a->valid && a->popup ? "Popup \xc2\xb7 " : "";
	const char *dot = t->page[0] ? " \xc2\xb7 " : "";
	switch (t->kind) {
	case TB_SITE_UNKNOWN:
		snprintf(out, n, "%s%s", popup, t->page[0] ? t->page : "(no title)");
		break;
	case TB_SITE_NONE:
		snprintf(out, n, "%s%s%s%s", popup, on_show || !t->page[0] ? "no site" : "", on_show ? dot : "",
			 t->page);
		break;
	case TB_SITE_BLANK_POPUP:
		snprintf(out, n, "Popup \xc2\xb7 blank page of %s", t->site[0] ? t->site : "no site");
		break;
	default:
		if (on_show || !t->page[0])
			snprintf(out, n, "%s%s%s%s%s", popup, t->site, t->kind == TB_SITE_INSECURE ? " (not secure)" : "",
				 dot, t->page);
		else
			snprintf(out, n, "%s%s", popup, t->page);
	}
}

void tb_address_text(const struct tb_title *t, const struct tb_address *a, char *out, size_t n)
{
	if (!a->valid) { /* (no file of cog's: the site of the title only) */
		snprintf(out, n, "%s%s", t->site[0] ? t->site : "the address is not known",
			 t->kind == TB_SITE_INSECURE ? " (not secure)" : "");
		return;
	}
	snprintf(out, n, "%s%s%s", a->popup ? "Popup window \xc2\xb7 " : "", a->insecure ? "Not secure \xc2\xb7 " : "",
		 a->line[0] ? a->line : "no address yet");
}

int tb_tab_number(const char *app_id)
{
	static const char prefix[] = "falken-browser.t";
	if (!app_id || strncmp(app_id, prefix, sizeof prefix - 1))
		return 0;
	const char *n = app_id + sizeof prefix - 1;
	size_t len = strspn(n, "0123456789");
	if (len < 1 || len > 9 || n[len] || n[0] == '0')
		return 0;
	int v = 0;
	for (size_t i = 0; i < len; i++)
		v = v * 10 + (n[i] - '0');
	return v;
}

int tb_send_word(const char *word, int *digit)
{
	static const struct {
		const char *w;
		int kind;
	} words[] = {{"left", TB_W_LEFT}, {"right", TB_W_RIGHT}, {"next", TB_W_NEXT}, {"prev", TB_W_PREV},
		     {"address", TB_W_ADDRESS}};
	*digit = 0;
	if (!word)
		return 0;
	for (size_t i = 0; i < sizeof words / sizeof *words; i++)
		if (!strcmp(word, words[i].w))
			return words[i].kind;
	if (word[0] >= '1' && word[0] <= '9' && !word[1]) {
		*digit = word[0] - '0';
		return TB_W_DIGIT;
	}
	return 0;
}
