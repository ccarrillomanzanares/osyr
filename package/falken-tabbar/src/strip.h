/* falken-tabbar — the bar's order of tabs: the strip's slots (pinned first, then the others, loaded or not) and the
 * loaded tabs the strip does not name yet; and how wide each is drawn. Plain C, no library (tests: test_strip.c). */
#ifndef FALKEN_TABBAR_STRIP_H
#define FALKEN_TABBAR_STRIP_H

#include "sway.h"
#include "text.h"

#define TB_ENTRIES_MAX (TB_TABS_MAX + TB_SLOTS_MAX)

struct tb_entry {
	int tab;   /* index of the loaded tab in the model, or -1: not loaded (a placeholder: selecting it loads it) */
	int slot;  /* index of its slot in the strip, or -1 (a loaded tab the strip does not name yet) */
	int pin;
};

/* The bar's order: the pinned slots, the other slots, then the loaded tabs no slot names (by t<N>). A slot that names
 * a loaded tab (t<N> verified in the model) is that tab; a pinned slot whose tab is not there is a placeholder; any
 * other slot whose tab is not there is left out (the tab closed: falken-tabs forgets it). A tab is drawn once.
 * Returns the number of entries (at most TB_ENTRIES_MAX). */
int tb_entries(const struct tb_model *m, const struct tb_strip *s, struct tb_entry *out);
/* The entry of the loaded tab index `tab`, or -1 */
int tb_entry_of_tab(const struct tb_entry *e, int n, int tab);

struct tb_widths {
	int pin_w;      /* a pinned tab not on show: its tile alone */
	int tab_max_w;
	int tab_min_w;
	int more_w;     /* room kept for "+N" when not every entry is drawn */
};

/* Where each entry is drawn in `width` pixels: x[i], w[i] (w 0: not drawn). The entry on show is always drawn.
 * Returns how many are not drawn (the bar says "+N", with `more`, the tabs past the model's room). */
int tb_layout(int width, const struct tb_entry *e, int n, int on_show, int more, const struct tb_widths *wd,
	      int *x, int *w);

#endif
