/* Tests of mem.c (sleeping tabs: whether memory is short), with made-up /proc figures. make test. */
#include "mem.h"

#include <stdio.h>
#include <string.h>

static int failed;

static void expect(const char *name, int ok)
{
	if (!ok) {
		printf("FAIL %s\n", name);
		failed = 1;
	}
}

/* figures in MB; psi < 0: no PSI */
static struct tb_mem mem(long total, long avail, long swap_total, long swap_free, double psi)
{
	char buf[512], p[512];
	struct tb_mem m;
	snprintf(buf, sizeof buf,
		 "MemTotal:       %ld kB\nMemFree:          1000 kB\nMemAvailable:   %ld kB\nBuffers: 1 kB\n"
		 "SwapCached:        0 kB\nSwapTotal:      %ld kB\nSwapFree:       %ld kB\n",
		 total * 1024, avail * 1024, swap_total * 1024, swap_free * 1024);
	memset(&m, 0, sizeof m);
	tb_parse_meminfo(buf, strlen(buf), &m);
	if (psi >= 0) {
		snprintf(p, sizeof p, "some avg10=%.2f avg60=0.00 avg300=0.00 total=1\nfull avg10=0.00 avg60=0.00\n", psi);
		tb_parse_psi(p, strlen(p), &m);
	}
	return m;
}

int main(void)
{
	struct tb_mem m;
	/* the readers */
	m = mem(7000, 700, 3450, 150, 1.5);
	expect("meminfo read", m.ok && m.total_kb == 7000 * 1024 && m.avail_kb == 700 * 1024 &&
				       m.swap_total_kb == 3450 * 1024 && m.swap_free_kb == 150 * 1024);
	expect("psi read", m.psi_ok && m.psi_some10 > 1.49 && m.psi_some10 < 1.51);
	const char *bad_mem[] = {"", "MemTotal: kB\n", "MemTotal: 100 kB\n", "MemAvailable: 5 kB\nMemTotal: 4 kB\n",
				 "XMemTotal: 100 kB\nMemAvailable: 50 kB\n"};
	for (size_t i = 0; i < sizeof bad_mem / sizeof *bad_mem; i++) {
		memset(&m, 0, sizeof m);
		expect("meminfo of another shape: not read", tb_parse_meminfo(bad_mem[i], strlen(bad_mem[i]), &m) < 0 && !m.ok);
	}
	const char *bad_psi[] = {"", "full avg10=50.00 avg60=0\n", "some avg10=abc avg60=0\n", "some avg10=500.0 x\n",
				 "some avg10=12.5"};
	for (size_t i = 0; i < sizeof bad_psi / sizeof *bad_psi; i++) {
		memset(&m, 0, sizeof m);
		expect("psi of another shape: not read", tb_parse_psi(bad_psi[i], strlen(bad_psi[i]), &m) < 0 && !m.psi_ok);
	}

	/* short or not: the owner's laptop of 21 Dec 2026 (7 GB, zram 3.45 GB with 3.3 used) is short */
	expect("zram nearly full, little memory: short", tb_mem_short(&(struct tb_mem){0}) == 0 &&
							   tb_mem_short((m = mem(7000, 900, 3450, 150, 0.5), &m)));
	expect("plenty: not short", !tb_mem_short((m = mem(7000, 3000, 3450, 3400, 0.0), &m)));
	expect("pressure alone: short", tb_mem_short((m = mem(7000, 3000, 3450, 3400, 12.0), &m)));
	expect("little memory, no swap: short", tb_mem_short((m = mem(4000, 300, 0, 0, -1), &m)));
	expect("little memory but most of the swap free: not short", !tb_mem_short((m = mem(4000, 300, 2000, 1500, -1), &m)));
	expect("swap nearly full but memory free: not short", !tb_mem_short((m = mem(7000, 2500, 3450, 100, 0), &m)));
	expect("a model's swap (full) with memory between: not short", !tb_mem_short((m = mem(7000, 1500, 2000, 100, 1), &m)));

	/* the state: hysteresis, gaps, the off switch, a busy moment, vain sleeps, none to sleep */
	struct tb_sleeper s = {0};
	int64_t t = 1000000;
	struct tb_mem tight = mem(7000, 600, 3450, 150, 15.0), middle = mem(7000, 900, 3450, 400, 6.0),
		      fine = mem(7000, 2500, 3450, 1500, 1.0);
	expect("not short: nothing asked", tb_sleep_look(&s, &fine, t, 0, 0) == TB_SLEEP_WAIT && !s.is_short);
	expect("between the thresholds from fine: still not short", tb_sleep_look(&s, &middle, t, 0, 0) == TB_SLEEP_WAIT);
	expect("off: nothing asked, even when short", tb_sleep_look(&s, &tight, t, 0, 1) == TB_SLEEP_WAIT);
	expect("busy (a tab switch): nothing asked now", tb_sleep_look(&s, &tight, t, 1, 0) == TB_SLEEP_WAIT);
	expect("short: one tab asked", tb_sleep_look(&s, &tight, t, 0, 0) == TB_SLEEP_ASK);
	tb_sleep_asked(&s, &tight, t);
	expect("then none within the gap", tb_sleep_look(&s, &tight, t + TB_SLEEP_GAP_MS - 2000, 0, 0) == TB_SLEEP_WAIT);
	expect("between the thresholds from short: still short (another tab after the gap, the last one freed enough)",
	       tb_sleep_look(&s, &middle, t + TB_SLEEP_GAP_MS, 0, 0) == TB_SLEEP_ASK);
	tb_sleep_asked(&s, &middle, t + TB_SLEEP_GAP_MS);
	t += 2 * TB_SLEEP_GAP_MS;
	expect("a sleep that freed too little: said, and nothing for a long while",
	       tb_sleep_look(&s, &middle, t, 0, 0) == TB_SLEEP_VAIN &&
		       tb_sleep_look(&s, &tight, t + TB_SLEEP_VAIN_MS - 1000, 0, 0) == TB_SLEEP_WAIT &&
		       tb_sleep_look(&s, &tight, t + TB_SLEEP_VAIN_MS, 0, 0) == TB_SLEEP_ASK);
	t += TB_SLEEP_VAIN_MS;
	tb_sleep_asked(&s, &tight, t);
	tb_sleep_none(&s, t + 10);
	expect("falken-tabs found none: asked again only later (no vain sleep judged)",
	       tb_sleep_look(&s, &tight, t + TB_SLEEP_GAP_MS, 0, 0) == TB_SLEEP_WAIT &&
		       tb_sleep_look(&s, &tight, t + 10 + TB_SLEEP_NONE_MS, 0, 0) == TB_SLEEP_ASK);
	t += 10 + TB_SLEEP_NONE_MS;
	expect("enough again: the state ends", tb_sleep_look(&s, &fine, t + TB_SLEEP_VAIN_MS, 0, 0) == TB_SLEEP_WAIT &&
						       !s.is_short);
	if (!failed)
		printf("ok mem\n");
	return failed;
}
