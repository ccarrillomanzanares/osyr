/* falken-tabbar — the bar's order of tabs: the strip's slots (pinned first, then the others, loaded or not) and the
 * loaded tabs the strip does not name yet; and how wide each is drawn. Plain C, no library (tests: test_strip.c). */
#ifndef FALKEN_TABBAR_STRIP_H
#define FALKEN_TABBAR_STRIP_H

#include "sway.h"
#include "text.h"

#define TB_ENTRIES_MAX (TB_TABS_MAX + TB_SLOTS_MAX)

/* A site's icon as browser_icon.py writes it: 32x32 premultiplied ARGB in this computer's byte order (cairo's
 * ARGB32), exactly TB_ICON_BYTES. The bar never decodes a picture: it reads these bytes or draws the letter tile. */
#define TB_ICON_SIZE  32
#define TB_ICON_BYTES (TB_ICON_SIZE * TB_ICON_SIZE * 4)
/* Reads icon file `name` in dirfd: a regular file of this user's (never through a link, never a FIFO waited on) of
 * exactly TB_ICON_BYTES. 0 with the pixels in out, -1 for anything else (nothing in out to be used). */
int tb_read_icon(int dirfd, const char *name, uint32_t *out);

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
	int new_w;      /* the new tab button's, always kept at the end */
};

/* Where each entry is drawn in `width` pixels: x[i], w[i] (w 0: not drawn). The entry on show is always drawn.
 * Returns how many are not drawn (the bar says "+N", with `more`, the tabs past the model's room). */
int tb_layout(int width, const struct tb_entry *e, int n, int on_show, int more, const struct tb_widths *wd,
	      int *x, int *w, int *new_x);

#endif
