#ifndef TB_MEM_H
#define TB_MEM_H
/* Sleeping tabs (docs/BROWSER-PLAN.md 14.12): whether memory is short, from the kernel's own figures, read without
 * any privilege: /proc/meminfo (MemTotal, MemAvailable, SwapTotal, SwapFree) and /proc/pressure/memory (PSI, "some"
 * avg10: the share of the last 10 s in which a task waited for memory). The bar reads them every TB_MEM_CHECK_MS and
 * keeps the state below; when it says so, it asks `falken-tabs sleep --auto`, which picks the tab (or none) under
 * the application's lock. Pure functions: test_mem.c drives them with made-up figures. */
#include <stddef.h>
#include <stdint.h>

#define TB_MEM_CHECK_MS   5000           /* how often the figures are read */
#define TB_SLEEP_GAP_MS   30000          /* at most one tab put to sleep in this time */
#define TB_SLEEP_IDLE_MS  3000           /* none while the person switched tab this recently */
#define TB_SLEEP_NONE_MS  120000         /* falken-tabs found no tab to put to sleep: asked again after this */
#define TB_SLEEP_VAIN_MS  600000         /* a sleep that freed less than TB_SLEEP_GAIN_KB: none for this long */
#define TB_SLEEP_GAIN_KB  (64 * 1024)

struct tb_mem {
	int ok;             /* MemTotal and MemAvailable were read */
	long total_kb, avail_kb, swap_total_kb, swap_free_kb;
	int psi_ok;         /* the kernel has PSI */
	double psi_some10;  /* percent */
};

/* Fills what the text says (the rest 0); 0 when MemTotal and MemAvailable are there, -1 otherwise */
int tb_parse_meminfo(const char *buf, size_t n, struct tb_mem *m);
/* "some avg10=<x>": m->psi_ok and m->psi_some10; -1 when not there */
int tb_parse_psi(const char *buf, size_t n, struct tb_mem *m);

/* Memory is short when any of these holds (and stays short until all of the "enough" ones hold: no loop of
 * sleeping and waking at one edge):
 *   short:  PSI some avg10 >= 10 %;
 *           MemAvailable < 10 % of MemTotal, with no swap or less than 25 % of it free;
 *           swap (>= 256 MB) less than 10 % free, with MemAvailable < 20 %.
 *   enough: PSI some avg10 < 5 % (or no PSI), MemAvailable >= 15 %, and no swap, 20 % of it free, or
 *           MemAvailable >= 25 %. */
int tb_mem_short(const struct tb_mem *m);
int tb_mem_enough(const struct tb_mem *m);

struct tb_sleeper {
	int is_short;           /* the state, with its hysteresis */
	int64_t next_at;        /* no sleep asked before this (gap, none found, a vain sleep) */
	long before_kb;         /* MemAvailable + SwapFree when the last sleep was asked (0: none to judge) */
	int64_t judge_at;       /* when that sleep's gain is judged */
};

enum tb_sleep_say { TB_SLEEP_WAIT, TB_SLEEP_ASK, TB_SLEEP_VAIN };

/* One look: TB_SLEEP_ASK to ask falken-tabs for one tab now (the caller then calls tb_sleep_asked); TB_SLEEP_VAIN
 * when the last sleep freed too little (said once; nothing is asked for TB_SLEEP_VAIN_MS); else TB_SLEEP_WAIT.
 * busy: the person switched tab within TB_SLEEP_IDLE_MS, or a step of the bar's is held back; off: the person turned
 * sleeping off. */
enum tb_sleep_say tb_sleep_look(struct tb_sleeper *s, const struct tb_mem *m, int64_t now, int busy, int off);
void tb_sleep_asked(struct tb_sleeper *s, const struct tb_mem *m, int64_t now);
/* falken-tabs answered that no tab may sleep now: asked again after TB_SLEEP_NONE_MS */
void tb_sleep_none(struct tb_sleeper *s, int64_t now);

#endif
