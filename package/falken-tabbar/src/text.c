/* falken-tabbar — what the bar draws, from what it reads (text.h). Plain C, no library. */
#include <stdio.h>
#include <string.h>

#include "lookalike.h"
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
		if (spacing(c) || osyr_lookalike(c))
			c = ' '; /* (a letter drawn like a bracket, a bar or the bar's dot: a title builds no site with it) */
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

/* Copies n bytes of a host (plain ASCII) into out (size TB_SITE_MAX); a longer one keeps its END after "…": the
 * part that names the site is never cut away */
static void host_copy(char *out, const char *s, size_t n)
{
	size_t room = TB_SITE_MAX - 1;
	if (n <= room) {
		memcpy(out, s, n);
		out[n] = 0;
		return;
	}
	size_t keep = room - 3;
	memcpy(out, "\xe2\x80\xa6", 3);
	memcpy(out + 3, s + n - keep, keep);
	out[room] = 0;
}

static void say(char *out, size_t n, const char *words)
{
	snprintf(out, n, "%s", words);
}

void tb_parse_address_file(const char *buf, size_t len, struct tb_address *out)
{
	static const char head[] = "falken-browser-bar 1\npid ";
	memset(out, 0, sizeof *out);
	if (!buf || len > TB_FILE_MAX || len < sizeof head || memcmp(buf, head, sizeof head - 1) ||
	    buf[len - 1] != '\n')
		return;
	const char *p = buf + sizeof head - 1, *end = buf + len - 1; /* (end: the last line's end) */
	long pid = 0;
	int digits = 0;
	while (p < end && *p >= '0' && *p <= '9' && digits < 8) {
		if (digits == 0 && *p == '0')
			return;
		pid = pid * 10 + (*p++ - '0');
		digits++;
	}
	if (!digits || p >= end || *p++ != '\n')
		return;
	if ((size_t)(end - p) < 5 || memcmp(p, "view ", 5))
		return;
	p += 5;
	if ((size_t)(end - p) >= 5 && !memcmp(p, "page\n", 5)) {
		p += 5;
	} else if ((size_t)(end - p) >= 6 && !memcmp(p, "popup\n", 6)) {
		out->popup = 1;
		p += 6;
	} else {
		return;
	}
	if ((size_t)(end - p) >= 5 && !memcmp(p, "keep ", 5)) {
		/* what keeps the tab awake (falken-tabs reads it): fixed words, in their order, each once */
		static const char *const words[] = {"audio", "typed", "popup", "cert"};
		const char *eol = memchr(p, '\n', (size_t)(end - p));
		if (!eol)
			return;
		p += 4;
		int next = 0, any = 0;
		while (p < eol) {
			if (*p++ != ' ')
				return;
			int k = next;
			while (k < 4 && !((size_t)(eol - p) >= strlen(words[k]) && !memcmp(p, words[k], strlen(words[k])) &&
					  (p + strlen(words[k]) == eol || p[strlen(words[k])] == ' ')))
				k++;
			if (k == 4)
				return;
			p += strlen(words[k]);
			next = k + 1, any = 1;
		}
		if (!any)
			return;
		p = eol + 1;
	}
	if ((size_t)(end - p) < 8 || memcmp(p, "address ", 8))
		return;
	p += 8;
	size_t n = (size_t)(end - p);
	for (size_t i = 0; i < n; i++)
		if (p[i] < 0x21 || p[i] > 0x7e)
			return;
	out->valid = 1;
	out->pid = pid;
	out->check = tb_address_check(p, n);
	tb_parse_url(p, n, out);
}

void tb_parse_url(const char *p, size_t n, struct tb_address *out)
{
	out->web = out->insecure = 0;
	out->host[0] = out->hostport[0] = out->path[0] = out->line[0] = 0;
	if (n > TB_FILE_MAX)
		return;
	for (size_t i = 0; i < n; i++)
		if (p[i] < 0x21 || p[i] > 0x7e)
			return;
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
		say(out->line, sizeof out->line, "not a web address");
		return;
	}
	const char *a = p + skip, *e = p + n;
	const char *auth_end = a;
	while (auth_end < e && *auth_end != '/' && *auth_end != '?' && *auth_end != '#')
		auth_end++;
	const char *host = a;
	for (const char *c = a; c < auth_end; c++)
		if (*c == '@')
			host = c + 1; /* (no user name, no password) */
	size_t hn = (size_t)(auth_end - host);
	if (hn == 0 || !plain_site(host, hn)) {
		say(out->line, sizeof out->line, "not a web address");
		return;
	}
	out->web = 1;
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
	host_copy(out->host, host, hostonly);
	host_copy(out->hostport, host, hn);
	char path[TB_FILE_MAX + 8];
	size_t o = 0;
	const char *q = auth_end;
	while (q < e && *q != '?' && *q != '#')
		path[o++] = *q++;
	if (q < e && *q == '?') {
		path[o++] = '?';
		memcpy(path + o, "\xe2\x80\xa6", 3); /* "?…": the query is not drawn (Ctrl+L shows it whole) */
		o += 3;
	}
	tb_clean(path, o, out->path, sizeof out->path, TB_LINE_CHARS);
	snprintf(out->line, sizeof out->line, "%s%s", out->hostport, out->path);
}

uint64_t tb_address_check(const char *p, size_t n)
{
	uint64_t h = 0xcbf29ce484222325ull; /* FNV-1a: the same in falken-tabs (browser_strip.py) */
	for (size_t i = 0; i < n; i++) {
		h ^= (unsigned char)p[i];
		h *= 0x100000001b3ull;
	}
	return h;
}

/* A number of the strip's lines: 0, or 1 to 999999999 without a leading zero; the bytes used, or 0 */
static size_t strip_number(const char *p, const char *end, int *out)
{
	size_t k = 0;
	long v = 0;
	while (p + k < end && p[k] >= '0' && p[k] <= '9' && k < 10) {
		v = v * 10 + (p[k] - '0');
		k++;
	}
	if (!k || k > 9 || (k > 1 && p[0] == '0'))
		return 0;
	*out = (int)v;
	return k;
}

void tb_parse_strip(const char *buf, size_t len, struct tb_strip *out)
{
	static const char head[] = "falken-browser-strip 3\n";
	out->valid = 0;
	out->nslots = 0;
	if (!buf || len > TB_STRIP_MAX || len < sizeof head - 1 || memcmp(buf, head, sizeof head - 1) ||
	    buf[len - 1] != '\n')
		return;
	const char *p = buf + sizeof head - 1, *end = buf + len;
	while (p < end) {
		const char *eol = memchr(p, '\n', (size_t)(end - p));
		if (!eol || out->nslots >= TB_SLOTS_MAX || (size_t)(eol - p) < 11 + TB_SLOT_ID + 1 || memcmp(p, "slot ", 5))
			goto bad;
		struct tb_slot *s = &out->slots[out->nslots];
		memset(s, 0, sizeof *s);
		p += 5;
		for (int i = 0; i < TB_SLOT_ID; i++)
			if (!((p[i] >= '0' && p[i] <= '9') || (p[i] >= 'a' && p[i] <= 'f')))
				goto bad;
		if (p[TB_SLOT_ID] != ' ')
			goto bad;
		memcpy(s->id, p, TB_SLOT_ID);
		p += TB_SLOT_ID + 1;
		if (*p < '0' || *p > '3' || p[1] != ' ')
			goto bad;
		s->pin = (*p - '0') & 1;
		s->asleep = ((*p - '0') & 2) != 0;
		p += 2;
		size_t k = strip_number(p, eol, &s->n);
		if (!k || p + k >= eol || p[k] != ' ' || (s->asleep && s->n))
			goto bad; /* (asleep: a tab not loaded only) */
		p += k + 1;
		if (p + 2 <= eol && p[0] == '-' && p[1] == ' ') {
			p += 2;
		} else {
			if (eol - p < TB_ICON_NAME + 1 || (p[0] != 'c' && p[0] != 'p') || p[TB_ICON_NAME] != ' ')
				goto bad;
			for (int i = 1; i < TB_ICON_NAME; i++)
				if (!((p[i] >= '0' && p[i] <= '9') || (p[i] >= 'a' && p[i] <= 'f')))
					goto bad;
			memcpy(s->icon, p, TB_ICON_NAME);
			p += TB_ICON_NAME + 1;
		}
		const char *a = p;
		while (p < eol && *p != ' ')
			p++;
		size_t an = (size_t)(p - a);
		if (p >= eol || an == 0 || an > TB_ADDR_MAX)
			goto bad;
		p++; /* (the space before the title) */
		if (an == 1 && a[0] == '-') {
			if (s->pin || !s->n)
				goto bad; /* (only a loaded tab may have no address yet) */
		} else {
			for (size_t i = 0; i < an; i++)
				if (a[i] < 0x21 || a[i] > 0x7e)
					goto bad;
			tb_parse_url(a, an, &s->addr);
			if (!s->addr.web)
				goto bad; /* (the strip keeps web addresses only) */
			s->addr.valid = 1;
			s->check = tb_address_check(a, an);
		}
		if ((size_t)(eol - p) > TB_TEXT_MAX)
			goto bad;
		tb_clean(p, (size_t)(eol - p), s->title, sizeof s->title, TB_PAGE_CHARS);
		out->nslots++;
		p = eol + 1;
	}
	out->valid = 1;
	return;
bad:
	out->valid = 0;
	out->nslots = 0;
}

static int all_numbers(const char *s)
{
	if (s[0] == '[')
		return 1; /* (an IPv6 address) */
	for (; *s; s++)
		if (!((*s >= '0' && *s <= '9') || *s == '.'))
			return 0;
	return 1;
}

void tb_short_site(const char *site, char *out, size_t n)
{
	const char *s = site ? site : "";
	if ((unsigned char)s[0] == 0xe2 && (unsigned char)s[1] == 0x80 && (unsigned char)s[2] == 0xa6)
		s += 3;
	size_t len = strlen(s);
	if (!len || all_numbers(s)) {
		snprintf(out, n, "%s", site ? site : "");
		return;
	}
	/* the last two labels; three when the last is two letters and the one before it is short (co.uk, com.au) */
	const char *dots[3] = {NULL, NULL, NULL};
	int k = 0;
	for (const char *c = s + len; c > s && k < 3; c--)
		if (c[-1] == '.')
			dots[k++] = c - 1;
	if (k < 2) {
		snprintf(out, n, "%s", site);
		return;
	}
	size_t last = (size_t)(s + len - dots[0] - 1), second = (size_t)(dots[0] - dots[1] - 1);
	const char *from = dots[1] + 1;
	if (last == 2 && second <= 3) {
		if (k < 3) {
			snprintf(out, n, "%s", site);
			return;
		}
		from = dots[2] + 1;
	}
	snprintf(out, n, "%s", from);
}

void tb_tab_pieces(const struct tb_title *t, const struct tb_address *a, int on_show, struct tb_pieces *out)
{
	memset(out, 0, sizeof *out);
	snprintf(out->page, sizeof out->page, "%s", t->page);
	out->popup = on_show && a->valid && a->popup;
	switch (t->kind) {
	case TB_SITE_UNKNOWN:
		out->unknown = 1;
		return;
	case TB_SITE_NONE:
		out->no_site = 1;
		return;
	case TB_SITE_BLANK_POPUP:
		out->popup = 1, out->blank = 1;
		break;
	case TB_SITE_INSECURE:
		out->insecure = 1;
		break;
	}
	if (!t->site[0]) {
		out->no_site = 1;
		return;
	}
	if (on_show)
		snprintf(out->site, sizeof out->site, "%s", t->site);
	else
		tb_short_site(t->site, out->site, sizeof out->site);
}

void tb_line_pieces(const struct tb_title *t, const struct tb_address *a, struct tb_line_pieces *out)
{
	memset(out, 0, sizeof *out);
	if (!a->valid) { /* (no file of cog's: the site of the title only) */
		out->insecure = t->kind == TB_SITE_INSECURE;
		out->web = t->site[0] != 0;
		say(out->host, sizeof out->host, t->site[0] ? t->site : "the address is not known");
		return;
	}
	out->popup = a->popup;
	out->insecure = a->insecure;
	out->web = a->web;
	if (a->web) {
		snprintf(out->host, sizeof out->host, "%s", a->hostport);
		snprintf(out->path, sizeof out->path, "%s", a->path);
	} else {
		say(out->host, sizeof out->host, a->line[0] ? "not a web address" : "no address yet");
	}
}

int tb_fit(int avail, int site_w, int site_min, int gap, int min_page, int *site_out, int *page_out)
{
	*site_out = *page_out = 0;
	if (site_min > site_w)
		site_min = site_w;
	if (avail >= site_w + gap + min_page) {
		*site_out = site_w;
		*page_out = avail - site_w - gap;
		return 2;
	}
	if (avail >= site_min && avail > 0) {
		*site_out = avail < site_w ? avail : site_w;
		return 1;
	}
	return 0;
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
		     {"address", TB_W_ADDRESS}, {"pin", TB_W_PIN}};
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
