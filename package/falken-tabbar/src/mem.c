/* Whether memory is short (mem.h, docs/BROWSER-PLAN.md 14.12) */
#include "mem.h"

#include <stdlib.h>
#include <string.h>

/* The number after "<key>:" at a line's start, in kB; -1 when not there */
static long field_kb(const char *buf, size_t n, const char *key)
{
	size_t k = strlen(key);
	const char *p = buf, *end = buf + n;
	while (p < end) {
		const char *eol = memchr(p, '\n', (size_t)(end - p));
		if (!eol)
			eol = end;
		if ((size_t)(eol - p) > k + 1 && !memcmp(p, key, k) && p[k] == ':') {
			const char *q = p + k + 1;
			while (q < eol && *q == ' ')
				q++;
			long v = 0;
			int digits = 0;
			while (q < eol && *q >= '0' && *q <= '9' && digits < 15)
				v = v * 10 + (*q++ - '0'), digits++;
			return digits ? v : -1;
		}
		p = eol + 1;
	}
	return -1;
}

int tb_parse_meminfo(const char *buf, size_t n, struct tb_mem *m)
{
	long total = field_kb(buf, n, "MemTotal"), avail = field_kb(buf, n, "MemAvailable");
	long st = field_kb(buf, n, "SwapTotal"), sf = field_kb(buf, n, "SwapFree");
	m->ok = total > 0 && avail >= 0 && avail <= total;
	m->total_kb = m->ok ? total : 0;
	m->avail_kb = m->ok ? avail : 0;
	m->swap_total_kb = st > 0 ? st : 0;
	m->swap_free_kb = sf >= 0 && sf <= m->swap_total_kb ? sf : 0;
	return m->ok ? 0 : -1;
}

int tb_parse_psi(const char *buf, size_t n, struct tb_mem *m)
{
	m->psi_ok = 0;
	m->psi_some10 = 0;
	if (n < 12 || memcmp(buf, "some avg10=", 11))
		return -1;
	const char *p = buf + 11, *end = buf + n;
	double v = 0, scale = 0;
	int digits = 0;
	for (; p < end && digits < 8; p++) {
		if (*p >= '0' && *p <= '9') {
			if (scale)
				v += (*p - '0') * scale, scale /= 10;
			else
				v = v * 10 + (*p - '0');
			digits++;
		} else if (*p == '.' && !scale) {
			scale = 0.1;
		} else {
			break;
		}
	}
	if (!digits || p >= end || *p != ' ' || v > 100)
		return -1;
	m->psi_ok = 1;
	m->psi_some10 = v;
	return 0;
}

/* a part of b, in percent (b > 0) */
static double pct(long a, long b)
{
	return b > 0 ? 100.0 * (double)a / (double)b : 0;
}

int tb_mem_short(const struct tb_mem *m)
{
	if (!m->ok)
		return 0;
	double avail = pct(m->avail_kb, m->total_kb), swap = pct(m->swap_free_kb, m->swap_total_kb);
	int has_swap = m->swap_total_kb > 0;
	if (m->psi_ok && m->psi_some10 >= 10.0)
		return 1;
	if (avail < 10.0 && (!has_swap || swap < 25.0))
		return 1;
	return m->swap_total_kb >= 256 * 1024 && swap < 10.0 && avail < 20.0;
}

int tb_mem_enough(const struct tb_mem *m)
{
	if (!m->ok)
		return 1; /* (nothing is decided on figures that could not be read) */
	double avail = pct(m->avail_kb, m->total_kb), swap = pct(m->swap_free_kb, m->swap_total_kb);
	if (m->psi_ok && m->psi_some10 >= 5.0)
		return 0;
	return avail >= 15.0 && (m->swap_total_kb == 0 || swap >= 20.0 || avail >= 25.0);
}

enum tb_sleep_say tb_sleep_look(struct tb_sleeper *s, const struct tb_mem *m, int64_t now, int busy, int off)
{
	if (s->before_kb && now >= s->judge_at && m->ok) {
		long gained = m->avail_kb + m->swap_free_kb - s->before_kb;
		s->before_kb = 0;
		if (gained < TB_SLEEP_GAIN_KB) {
			s->next_at = now + TB_SLEEP_VAIN_MS;
			return TB_SLEEP_VAIN;
		}
	}
	if (s->is_short ? tb_mem_enough(m) : tb_mem_short(m))
		s->is_short = !s->is_short;
	if (off || !s->is_short || busy || now < s->next_at)
		return TB_SLEEP_WAIT;
	return TB_SLEEP_ASK;
}

void tb_sleep_asked(struct tb_sleeper *s, const struct tb_mem *m, int64_t now)
{
	s->next_at = now + TB_SLEEP_GAP_MS;
	s->before_kb = m->avail_kb + m->swap_free_kb;
	s->judge_at = now + TB_SLEEP_GAP_MS - 1;
}

void tb_sleep_none(struct tb_sleeper *s, int64_t now)
{
	s->before_kb = 0;
	s->next_at = now + TB_SLEEP_NONE_MS;
}
