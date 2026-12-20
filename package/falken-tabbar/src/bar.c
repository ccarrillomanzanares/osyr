/* falken-tabbar — the bar (bar.h). Its Wayland part (outputs, the layer surface, the pointer, the buffers) is derived
 * from wmenu 0.2.0 (MIT, LICENSE).
 *
 * A layer surface on the BOTTOM layer of the output that shows workspace 2, only while it shows it and the browser
 * has tabs: under every window that floats (the password vault's), under a page in fullscreen and the lock screen.
 * It never takes the keyboard. Row 1: the person's pinned tabs first (their tile alone, unless on show), then the
 * others in the order they were opened (t<N>), each a letter tile and its title; the tab on show names its site.
 * Tabs not loaded (pinned, or restored at the session's start: the strip that falken-tabs keeps) are drawn dimmed,
 * "not loaded" (or "asleep": ended to free memory), their site from their stored address. Row 2 (Super+Shift+O, remembered): the address of the view on
 * show, from cog's file (patch 0005). Titles and addresses are a stranger's bytes: cleaned (text.c) and drawn as
 * plain text (never markup); nothing in them is run or opened. A click shows a tab (a tab not loaded is loaded: only
 * the person's click or key does that), a middle click closes it (forgets one not loaded), a right click pins or
 * unpins it (held 600 ms on a loaded tab: puts it to sleep); the bar keeps workspace 2 to one tab on show (a new tab,
 * one shown from the scratchpad by another command, the tab after one that closed), has falken-tabs note the open
 * tabs' addresses when they change, and, when memory runs short (mem.c), asks falken-tabs to put one tab to sleep
 * (BROWSER-PLAN 14.12). */
#define _GNU_SOURCE
#include <cairo.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/input-event-codes.h>
#include <pango/pangocairo.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/inotify.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <wayland-cursor.h>

#include "bar.h"
#include "common.h"
#include "mem.h"
#include "pool-buffer.h"
#include "strip.h"
#include "sway.h"
#include "text.h"
#include "wlr-layer-shell-unstable-v1-client-protocol.h"

#define ROW_MIN_H   22
#define ADDR_MIN_H  18
#define TAB_MAX_W   220
#define TAB_MIN_W   30
#define TILE        16
#define CMDS_MAX    6      /* commands the bar sends by itself within CMDS_WINDOW_MS: never a fight with another */
#define CMDS_WINDOW_MS 3000
#define WAIT_MS     1000   /* the longest poll: the bar looks again at least this often when it holds back */
#define REFRESH_MS  100    /* sway's tree is read at most this often (a page that changes its title in a loop) */
#define PRUNE_MS    5000   /* files of engines that ended are looked for at most this often */
#define MORE_W      40     /* room for "+N" when not every tab is drawn */
#define NEW_W       28     /* the new tab button ("+"), always drawn after the tabs */
#define SITE_TAIL   24     /* characters of a site's end that are always drawn, when it is drawn */
#define GAP         10     /* between a site and its page (a dot drawn there, not a letter) */
#define MIN_PAGE    24     /* a page's title gets at least this much room, or none */
#define PIN_W       (TILE + 12) /* a pinned tab not on show: its tile alone */
#define DIM         0.45   /* how a tab not loaded is drawn */
#define NOTE_SOON_MS 400   /* an address or a tab that changed is noted this soon (falken-tabs sync) */
#define NOTE_TITLE_MS 10000 /* a title that changed, at most this often (a page that changes it in a loop) */
#define REVEAL_MS   4000   /* a tab just pinned shows its site this long (or until the pointer leaves the bar) */
#define LONG_PRESS_MS 600  /* a right button held this long on a loaded tab puts it to sleep (a shorter one pins) */
#define SHOWN_MAX   64     /* tabs whose last moment on show is kept (BROWSER-PLAN 14.12) */

static const uint32_t tile_colours[TB_TILE_COLOURS] = {0x3d6fd1ff, 0x2f8f5bff, 0xb8661aff, 0x9446a8ff,
						       0xb83a55ff, 0x23807fff, 0x7a6b22ff, 0x5560c0ff};

struct bar;

struct output {
	struct bar *bar;
	struct wl_output *wl;
	uint32_t global;
	char name[64];
	int scale;
	struct output *next;
};

struct tab_view {
	int64_t con;            /* its window (a click acts on this one, never on a place in a list that moved) */
	int x, w;               /* where it is drawn in row 1 (w 0: not drawn) */
	struct tb_title title;
	struct tb_address addr; /* addr.valid 0: no file, or not one of cog's */
};

struct bar {
	struct bar_look look;
	struct wl_display *display;
	struct wl_registry *registry;
	struct wl_compositor *compositor;
	struct wl_shm *shm;
	struct wl_seat *seat;
	struct wl_pointer *pointer;
	struct zwlr_layer_shell_v1 *layer_shell;
	struct output *outputs;

	struct wl_surface *surface;
	struct zwlr_layer_surface_v1 *layer_surface;
	struct output *on;
	int configured;
	uint32_t width, height, want_height;
	struct pool_buffer buffers[2];

	struct wl_cursor_theme *cursor_theme;
	struct wl_surface *cursor_surface;
	double px, py;

	int ev_fd, cmd_fd, ino_fd, run_fd;
	int row_h, addr_h;

	struct tb_model model;
	int64_t last_con;
	int last_n;
	struct tab_view views[TB_TABS_MAX];
	int address_on;

	int need_refresh, need_draw, quit, code;
	int64_t cmd_times[CMDS_MAX];
	int64_t last_refresh, last_prune;
	struct tb_strip strip;          /* falken-tabs' copy for the bar */
	struct tb_entry entries[TB_ENTRIES_MAX];
	int nentries, on_show_entry;
	struct {
		int64_t con;            /* a loaded tab's window, or 0 */
		int n;                  /* its t<N> */
		int slot;               /* a slot's place in the strip (-1: none) */
		char id[TB_SLOT_ID + 1]; /* that slot's id: falken-tabs is told the slot by it */
		uint64_t check;         /* that slot's address check */
		int vcheck_ok;          /* a loaded tab whose page's address is drawn: */
		uint64_t vcheck;        /* its check (falken-tabs pins only that address) */
		int pin;
		int x, w;
	} drawn[TB_ENTRIES_MAX];        /* what the person sees: a click finds its tab here, by place */
	int ndrawn;
	int new_x;                      /* the new tab button: its place in the tab row (NEW_W wide), -1 not drawn */
	uint64_t addr_sig, title_sig;   /* the open tabs, their addresses and titles, as last noted */
	int64_t note_due;               /* when falken-tabs sync runs next (0: not due) */
	long note_pid;                  /* a falken-tabs sync running */
	int64_t held_con;               /* the window last said to be held back (said once) */
	int64_t retry_at;               /* a step held back is looked at again then (0: none) */
	char unpinned_ids[TB_SLOTS_MAX][TB_SLOT_ID + 1]; /* the slots not pinned at the last read (one of them pinned
							   * since: pinned now, by the person) */
	int nunpinned;
	char reveal_id[TB_SLOT_ID + 1]; /* a slot just pinned: its site drawn whole until reveal_until */
	int64_t reveal_until;
	const char *held_why;
	/* sleeping tabs (BROWSER-PLAN 14.12): when each tab was last on show (the "shown" file falken-tabs reads), the
	 * memory watch, and a right button held on a loaded tab */
	int shown_n[SHOWN_MAX];
	long long shown_at[SHOWN_MAX];  /* seconds since 1970 */
	int nshown_at;
	int64_t last_switch, last_mem;
	struct tb_sleeper sleeper;
	long sleep_pid;
	int64_t rpress_ms, rpress_con;
};

static int64_t now_ms(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

/* --- The look ------------------------------------------------------------------------------------------------- */

static int parse_colour(const char *s, uint32_t *out)
{
	if (!s || strlen(s) != 6 || strspn(s, "0123456789abcdefABCDEF") != 6)
		return -1;
	*out = ((uint32_t)strtoul(s, NULL, 16) << 8) | 0xff;
	return 0;
}

int bar_look_parse(struct bar_look *look, int argc, char **argv)
{
	snprintf(look->font, sizeof look->font, "Inter 9");
	look->normal_bg = 0x151922ff;
	look->normal_fg = 0xe4e8efff;
	look->selected_bg = 0x5b8defff;
	look->selected_fg = 0x0c0f14ff;
	for (int i = 0; i < argc; i += 2) {
		const char *o = argv[i], *v = i + 1 < argc ? argv[i + 1] : NULL;
		if (!v || strlen(o) != 2 || o[0] != '-')
			return -1;
		switch (o[1]) {
		case 'f':
			if (strlen(v) >= sizeof look->font)
				return -1;
			snprintf(look->font, sizeof look->font, "%s", v);
			break;
		case 'N':
			if (parse_colour(v, &look->normal_bg) < 0)
				return -1;
			break;
		case 'n':
			if (parse_colour(v, &look->normal_fg) < 0)
				return -1;
			break;
		case 'S':
			if (parse_colour(v, &look->selected_bg) < 0)
				return -1;
			break;
		case 's':
			if (parse_colour(v, &look->selected_fg) < 0)
				return -1;
			break;
		default:
			return -1;
		}
	}
	return 0;
}

static void set_colour(cairo_t *cr, uint32_t c, double alpha)
{
	cairo_set_source_rgba(cr, (c >> 24 & 0xff) / 255.0, (c >> 16 & 0xff) / 255.0, (c >> 8 & 0xff) / 255.0,
			      (c & 0xff) / 255.0 * alpha);
}

static int font_height(const char *font)
{
	PangoFontMap *map = pango_cairo_font_map_get_default();
	PangoContext *ctx = pango_font_map_create_context(map);
	PangoFontDescription *desc = pango_font_description_from_string(font);
	PangoFont *f = pango_font_map_load_font(map, ctx, desc);
	int h = -1;
	if (f) {
		PangoFontMetrics *metrics = pango_font_get_metrics(f, NULL);
		h = pango_font_metrics_get_height(metrics) / PANGO_SCALE;
		pango_font_metrics_unref(metrics);
		g_object_unref(f);
	}
	pango_font_description_free(desc);
	g_object_unref(ctx);
	return h;
}

/* The styles of the pieces: a site is upright and bold, a page's own words (title, path) italic and lighter, the
 * bar's marks small bold words on a coloured pill. A page cannot draw in the site's style nor draw a mark. */
enum style { ST_SITE, ST_PAGE, ST_MARK, ST_TILE };

static PangoLayout *text_layout(cairo_t *cr, const char *font, enum style st, const char *text, int w,
				PangoEllipsizeMode cut)
{
	PangoLayout *layout = pango_cairo_create_layout(cr);
	PangoFontDescription *desc = pango_font_description_from_string(font);
	if (st == ST_SITE || st == ST_MARK || st == ST_TILE)
		pango_font_description_set_weight(desc, PANGO_WEIGHT_BOLD);
	if (st == ST_PAGE)
		pango_font_description_set_style(desc, PANGO_STYLE_ITALIC);
	if (st == ST_MARK) {
		int size = pango_font_description_get_size(desc);
		if (size > 0)
			pango_font_description_set_size(desc, size * 85 / 100);
	}
	pango_layout_set_font_description(layout, desc);
	pango_font_description_free(desc);
	pango_layout_set_auto_dir(layout, FALSE);
	pango_layout_set_single_paragraph_mode(layout, TRUE);
	if (w > 0) {
		pango_layout_set_ellipsize(layout, cut);
		pango_layout_set_width(layout, w * PANGO_SCALE);
	}
	pango_layout_set_text(layout, text, -1); /* (plain text: never markup) */
	return layout;
}

static int text_width(cairo_t *cr, const char *font, enum style st, const char *text)
{
	PangoLayout *layout = text_layout(cr, font, st, text, 0, PANGO_ELLIPSIZE_NONE);
	int tw, th;
	pango_layout_get_pixel_size(layout, &tw, &th);
	g_object_unref(layout);
	return tw;
}

/* Plain text on one line, cut with "…" at its end (cut END) or at its start (cut START: a site, whose end names it),
 * left to right whatever its letters */
static void draw_text(cairo_t *cr, const char *font, enum style st, const char *text, int x, int y, int w, int h,
		      uint32_t colour, double alpha, PangoEllipsizeMode cut, int centre)
{
	if (w <= 0 || !text[0])
		return;
	PangoLayout *layout = text_layout(cr, font, st, text, w, cut);
	if (centre)
		pango_layout_set_alignment(layout, PANGO_ALIGN_CENTER);
	int tw, th;
	pango_layout_get_pixel_size(layout, &tw, &th);
	set_colour(cr, colour, alpha);
	cairo_move_to(cr, x, y + (h - th) / 2.0);
	pango_cairo_show_layout(cr, layout);
	g_object_unref(layout);
}

static void rounded(cairo_t *cr, double x, double y, double w, double h, double r)
{
	cairo_new_sub_path(cr);
	cairo_arc(cr, x + w - r, y + r, r, -G_PI / 2, 0);
	cairo_arc(cr, x + w - r, y + h - r, r, 0, G_PI / 2);
	cairo_arc(cr, x + r, y + h - r, r, G_PI / 2, G_PI);
	cairo_arc(cr, x + r, y + r, r, G_PI, 3 * G_PI / 2);
	cairo_close_path(cr);
}

#define MARK_POPUP    0x9446a8ff
#define MARK_INSECURE 0xb8661aff
#define MARK_BLANK    0x666a72ff

/* A mark of the bar's own (a word on a pill): its width, or 0 when it does not fit in `room` */
static int draw_mark(cairo_t *cr, const char *font, const char *word, uint32_t bg, int x, int row_h, int room)
{
	int w = text_width(cr, font, ST_MARK, word) + 10, h = row_h - 8;
	if (w > room)
		return 0;
	set_colour(cr, bg, 1);
	rounded(cr, x, 4, w, h, h / 2.0 > 6 ? 6 : h / 2.0);
	cairo_fill(cr);
	draw_text(cr, font, ST_MARK, word, x, 4, w, h, 0xffffffff, 1, PANGO_ELLIPSIZE_NONE, 1);
	return w + 4;
}

/* The end of a site that is always drawn with it: "…" and its last SITE_TAIL characters (it is ASCII), or itself */
static void site_tail(const char *site, char *out, size_t n)
{
	size_t len = strlen(site);
	if (len <= SITE_TAIL)
		snprintf(out, n, "%s", site);
	else
		snprintf(out, n, "\xe2\x80\xa6%s", site + len - SITE_TAIL);
}

/* A site and a page's words in [x, x+avail): the site upright and bold, never cut at its end; the page italic after
 * a drawn dot, cut first. Returns 0 when not even the site's end fits (the tile alone says the tab). */
static int draw_site_page(cairo_t *cr, const char *font, const char *site, const char *page, int x, int avail, int h,
			  uint32_t colour, double site_alpha)
{
	char tail[TB_SITE_MAX + 8];
	int sw = 0, pw = 0, mode;
	if (!site[0]) {
		draw_text(cr, font, ST_PAGE, page, x, 0, avail, h, colour, 0.85, PANGO_ELLIPSIZE_END, 0);
		return 1;
	}
	site_tail(site, tail, sizeof tail);
	mode = tb_fit(avail, text_width(cr, font, ST_SITE, site), text_width(cr, font, ST_SITE, tail), GAP,
		      page[0] ? MIN_PAGE : 0, &sw, &pw);
	if (mode == 0)
		return 0;
	draw_text(cr, font, ST_SITE, site, x, 0, sw, h, colour, site_alpha, PANGO_ELLIPSIZE_START, 0);
	if (mode == 2 && page[0]) {
		set_colour(cr, colour, 0.5);
		cairo_arc(cr, x + sw + GAP / 2.0, h / 2.0, 1.5, 0, 2 * G_PI);
		cairo_fill(cr);
		draw_text(cr, font, ST_PAGE, page, x + sw + GAP, 0, pw, h, colour, 0.85, PANGO_ELLIPSIZE_END, 0);
	}
	return 1;
}

/* --- What each tab shows ---------------------------------------------------------------------------------------- */

static void read_views(struct bar *b)
{
	for (int i = 0; i < b->model.ntabs; i++) {
		struct tab_view *v = &b->views[i];
		const struct tb_tab *t = &b->model.tabs[i];
		v->con = t->con;
		v->w = 0;
		tb_split_title(t->title, strlen(t->title), &v->title);
		tb_verify_engine(b->run_fd, t->n, t->pid, &v->addr); /* (the file of this tab's own engine, or none) */
	}
}

/* The sites' icons (browser_icon.py's files, named by the strip's copy): read here, never decoded. One a slot, read
 * again when its name changes and every PRUNE_MS (a fetch brings one later) */
static uint32_t icon_px[TB_SLOTS_MAX][TB_ICON_BYTES / 4];
static char icon_of[TB_SLOTS_MAX][TB_ICON_NAME + 1];
static int icon_ok[TB_SLOTS_MAX];

static int icon_dir(int pinned)
{
	char path[4200];
	const char *data = getenv("XDG_DATA_HOME"), *home = getenv("HOME");
	if (data && data[0] == '/')
		snprintf(path, sizeof path, "%s/falken/browser/%s", data, pinned ? "pinned-icons" : "icons/cache");
	else if (home && home[0] == '/')
		snprintf(path, sizeof path, "%s/.local/share/falken/browser/%s", home,
			 pinned ? "pinned-icons" : "icons/cache");
	else
		return -1;
	return open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
}

/* 1 when an icon drawn changed */
static int read_icons(struct bar *b, int all)
{
	int dirs[2] = {-1, -1}, changed = 0;
	for (int j = 0; j < TB_SLOTS_MAX; j++) {
		const char *name = j < b->strip.nslots ? b->strip.slots[j].icon : "";
		if (!all && !strcmp(icon_of[j], name))
			continue;
		snprintf(icon_of[j], sizeof icon_of[j], "%s", name);
		int was = icon_ok[j], pinned = name[0] == 'p';
		icon_ok[j] = 0;
		if (name[0]) {
			if (dirs[pinned] < 0)
				dirs[pinned] = icon_dir(pinned);
			icon_ok[j] = tb_read_icon(dirs[pinned], name + 1, icon_px[j]) == 0;
		}
		changed |= was || icon_ok[j];
	}
	for (int i = 0; i < 2; i++)
		if (dirs[i] >= 0)
			close(dirs[i]);
	return changed;
}

/* FNV-1a, for the signatures of what is open */
static uint64_t mix(uint64_t h, const void *p, size_t n)
{
	for (size_t i = 0; i < n; i++) {
		h ^= ((const unsigned char *)p)[i];
		h *= 0x100000001b3ull;
	}
	return h;
}

/* The order drawn and the signatures of what is open. When the tabs or their addresses changed, falken-tabs sync
 * notes them in the strip soon (a page's title, at most every NOTE_TITLE_MS): what a crash or a power cut restores. */
static void read_entries(struct bar *b)
{
	tb_read_strip(b->run_fd, &b->strip);
	int nu = 0;
	for (int j = 0; j < b->strip.nslots; j++) {
		const struct tb_slot *sl = &b->strip.slots[j];
		if (!sl->pin)
			continue;
		for (int k = 0; k < b->nunpinned; k++)
			if (!strcmp(b->unpinned_ids[k], sl->id)) { /* (pinned now: the person sees the site pinned) */
				snprintf(b->reveal_id, sizeof b->reveal_id, "%s", sl->id);
				b->reveal_until = now_ms() + REVEAL_MS;
				break;
			}
	}
	for (int j = 0; j < b->strip.nslots; j++)
		if (!b->strip.slots[j].pin)
			snprintf(b->unpinned_ids[nu++], sizeof b->unpinned_ids[0], "%s", b->strip.slots[j].id);
	b->nunpinned = nu;
	read_icons(b, 0);
	b->nentries = tb_entries(&b->model, &b->strip, b->entries);
	b->on_show_entry = tb_entry_of_tab(b->entries, b->nentries, b->model.on_show);
	uint64_t a = 0xcbf29ce484222325ull, t = a;
	for (int i = 0; i < b->model.ntabs; i++) {
		const struct tab_view *v = &b->views[i];
		const struct tb_tab *tab = &b->model.tabs[i];
		struct {
			int n;
			long pid;
			int valid, popup;
			uint64_t check;
		} k = {tab->n, tab->pid, v->addr.valid, v->addr.popup, v->addr.check};
		a = mix(a, &k, sizeof k);
		t = mix(t, v->title.page, strlen(v->title.page) + 1);
	}
	/* (the tab on show too: falken-tabs sync then puts the tabs not on show first in line when memory runs out,
	 * browser_strip.order_for_memory) */
	int shown = b->model.on_show >= 0 && b->model.on_show < b->model.ntabs ? b->model.tabs[b->model.on_show].n : 0;
	a = mix(a, &shown, sizeof shown);
	int64_t now = now_ms();
	if (a != b->addr_sig) {
		b->addr_sig = a;
		b->title_sig = t;
		b->note_due = now + NOTE_SOON_MS;
	} else if (t != b->title_sig) {
		b->title_sig = t;
		if (!b->note_due)
			b->note_due = now + NOTE_TITLE_MS;
	}
}

/* Reaps the bar's falken-tabs children; starts a sync when one is due and none runs */
static void tabs_children(struct bar *b)
{
	int status;
	pid_t pid;
	while ((pid = waitpid(-1, &status, WNOHANG)) > 0) {
		if (pid == b->note_pid)
			b->note_pid = 0;
		if (pid == b->sleep_pid) {
			/* falken-tabs sleep --auto: 0 a tab was put to sleep, 4 none may sleep now (it says why in its log) */
			b->sleep_pid = 0;
			if (!WIFEXITED(status) || WEXITSTATUS(status) != 0)
				tb_sleep_none(&b->sleeper, now_ms());
			if (WIFEXITED(status) && (WEXITSTATUS(status) == 0 || WEXITSTATUS(status) == 4))
				continue;
		}
		if (!WIFEXITED(status) || WEXITSTATUS(status) != 0)
			tb_log("falken-tabs ended with %d", WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status));
	}
	if (b->note_due && !b->note_pid && now_ms() >= b->note_due) {
		const char *words[] = {"sync", NULL};
		b->note_due = 0;
		b->note_pid = tb_spawn_tabs(words);
		if (b->note_pid < 0)
			b->note_pid = 0;
	}
}

/* A window is tab t<n> only when cog's file for t<n> names its pid (patch 0005): a window of another program with
 * the same application id is not drawn, not shown, not focused as a tab */
static int verify_tab(int n, long pid, void *ctx)
{
	return tb_verify_engine(*(int *)ctx, n, pid, NULL);
}

/* --- Drawing ---------------------------------------------------------------------------------------------------- */

static void render(struct bar *b)
{
	b->need_draw = 0;
	if (!b->surface || !b->configured || !b->width || !b->height)
		return;
	int scale = b->on && b->on->scale > 0 ? b->on->scale : 1;
	struct pool_buffer *buf = get_next_buffer(b->shm, b->buffers, (int32_t)b->width, (int32_t)b->height, scale);
	if (!buf) {
		b->need_draw = 1; /* (both buffers are with the compositor: drawn when one comes back) */
		return;
	}
	cairo_t *cr = buf->cairo;
	cairo_save(cr);
	cairo_set_operator(cr, CAIRO_OPERATOR_SOURCE);
	set_colour(cr, b->look.normal_bg, 1);
	cairo_paint(cr);
	cairo_restore(cr);
	cairo_set_antialias(cr, CAIRO_ANTIALIAS_BEST);

	const struct tb_model *m = &b->model;
	const char *font = b->look.font;
	int w = (int)b->width, n = b->nentries;
	static int ex[TB_ENTRIES_MAX], ew[TB_ENTRIES_MAX];
	const struct tb_widths wd = {PIN_W, TAB_MAX_W, TAB_MIN_W, MORE_W, NEW_W};
	/* (a tab just pinned is drawn wide, its site whole, for a moment) */
	static struct tb_entry le[TB_ENTRIES_MAX];
	int reveal = b->reveal_until && now_ms() < b->reveal_until;
	for (int i = 0; i < n; i++) {
		le[i] = b->entries[i];
		if (reveal && le[i].slot >= 0 && !strcmp(b->strip.slots[le[i].slot].id, b->reveal_id))
			le[i].pin = 0;
	}
	int new_x = 0;
	int hidden = tb_layout(w, le, n, b->on_show_entry, m->more, &wd, ex, ew, &new_x);
	char letter[2] = {0, 0};
	struct tb_pieces pc;
	int drawn = 0;
	for (int i = 0; i < m->ntabs; i++)
		b->views[i].w = 0;
	for (int i = 0; i < n; i++) {
		if (!ew[i])
			continue;
		const struct tb_entry *e = &b->entries[i];
		const struct tb_slot *sl = e->slot >= 0 ? &b->strip.slots[e->slot] : NULL;
		int x = ex[i], tw = ew[i], on_show = i == b->on_show_entry, loaded = e->tab >= 0;
		int alone = le[i].pin && !on_show; /* (a pinned tab not on show: its tile alone) */
		double alpha = loaded ? 1 : DIM;
		uint32_t fg = on_show ? b->look.selected_fg : b->look.normal_fg;
		b->drawn[drawn].con = loaded ? m->tabs[e->tab].con : 0;
		b->drawn[drawn].n = loaded ? m->tabs[e->tab].n : 0;
		b->drawn[drawn].slot = e->slot;
		b->drawn[drawn].check = sl ? sl->check : 0;
		snprintf(b->drawn[drawn].id, sizeof b->drawn[drawn].id, "%s", sl ? sl->id : "");
		b->drawn[drawn].vcheck_ok = loaded && b->views[e->tab].addr.valid && b->views[e->tab].addr.web &&
					    !b->views[e->tab].addr.popup;
		b->drawn[drawn].vcheck = loaded ? b->views[e->tab].addr.check : 0;
		b->drawn[drawn].pin = e->pin;
		b->drawn[drawn].x = x, b->drawn[drawn].w = tw;
		drawn++;
		set_colour(cr, on_show ? b->look.selected_bg : b->look.normal_bg, 1);
		cairo_rectangle(cr, x, 0, tw, b->row_h);
		cairo_fill(cr);
		if (loaded) {
			struct tab_view *v = &b->views[e->tab];
			v->x = x, v->w = tw;
			tb_tab_pieces(&v->title, &v->addr, on_show, &pc);
		} else {
			/* a tab not loaded: its site from its stored address (the address line's code), its stored title */
			memset(&pc, 0, sizeof pc);
			pc.insecure = sl->addr.insecure; /* (a page it would load over plain http) */
			tb_short_site(sl->addr.host, pc.site, sizeof pc.site);
			snprintf(pc.page, sizeof pc.page, "%s", sl->title);
		}
		/* the site's icon (its slot's, when the site drawn is that slot's origin, scheme, host and port: a tab that
		 * went elsewhere since, to plain http too, or a popup on show, gets its letter), else the letter tile: the
		 * site's first letter on a colour of its own */
		int ty = (b->row_h - TILE) / 2, tx = alone ? x + (tw - TILE) / 2 : x + 4;
		int icon = sl && icon_ok[e->slot] && !pc.unknown && !pc.no_site &&
			   (!loaded || (b->views[e->tab].addr.valid && b->views[e->tab].addr.web &&
					!b->views[e->tab].addr.popup &&
					b->views[e->tab].addr.insecure == sl->addr.insecure &&
					!strcasecmp(b->views[e->tab].addr.hostport, sl->addr.hostport)));
		cairo_surface_t *is = icon ? cairo_image_surface_create_for_data((unsigned char *)icon_px[e->slot],
										   CAIRO_FORMAT_ARGB32, TB_ICON_SIZE,
										   TB_ICON_SIZE, TB_ICON_SIZE * 4)
					   : NULL;
		if (is && cairo_surface_status(is) == CAIRO_STATUS_SUCCESS) {
			cairo_save(cr);
			cairo_translate(cr, tx, ty);
			cairo_scale(cr, (double)TILE / TB_ICON_SIZE, (double)TILE / TB_ICON_SIZE);
			cairo_set_source_surface(cr, is, 0, 0);
			cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_GOOD);
			cairo_paint_with_alpha(cr, alpha);
			cairo_restore(cr);
		} else {
			set_colour(cr, pc.unknown || pc.no_site ? 0x666a72ff : tile_colours[tb_tile_colour(pc.site)], alpha);
			rounded(cr, tx, ty, TILE, TILE, 3);
			cairo_fill(cr);
			letter[0] = pc.unknown || pc.no_site ? '?' : tb_tile_letter(pc.site);
			draw_text(cr, font, ST_TILE, letter, tx, ty, TILE, TILE, 0xffffffff, alpha, PANGO_ELLIPSIZE_NONE, 1);
		}
		if (is)
			cairo_surface_destroy(is);
		int cx = x + 8 + TILE, end = x + tw - 6, used;
		/* the bar's marks, each its own pill; when one does not fit (or the tile is alone), a dot of its colour on
		 * the tile */
		const struct {
			int on;
			const char *word;
			uint32_t colour;
		} marks[4] = {{pc.popup, "Popup", MARK_POPUP}, {pc.blank, "blank page", MARK_BLANK},
			      {pc.insecure, "not secure", MARK_INSECURE},
			      {!loaded && !alone, sl && sl->asleep ? "asleep" : "not loaded", MARK_BLANK}};
		for (int j = 0; j < 4; j++) {
			if (!marks[j].on)
				continue;
			used = alone ? 0 : draw_mark(cr, font, marks[j].word, marks[j].colour, cx, b->row_h, (end - cx) / 2);
			if (used) {
				cx += used;
			} else if (j < 3) {
				/* (a ring of the bar's own colour first: the dot reads on any picture of the site's) */
				set_colour(cr, on_show ? b->look.selected_bg : b->look.normal_bg, 1);
				cairo_arc(cr, tx + TILE - 1 - j * 5, ty + TILE - 1, 4, 0, 2 * G_PI);
				cairo_fill(cr);
				set_colour(cr, marks[j].colour, 1);
				cairo_arc(cr, tx + TILE - 1 - j * 5, ty + TILE - 1, 2.5, 0, 2 * G_PI);
				cairo_fill(cr);
			}
		}
		if (!alone)
			draw_site_page(cr, font, pc.no_site ? "no site" : pc.site, pc.page, cx, end - cx, b->row_h, fg,
				       !loaded ? DIM : on_show ? 1 : 0.65);
		set_colour(cr, b->look.normal_fg, 0.18);
		cairo_rectangle(cr, x + tw - 1, 4, 1, b->row_h - 8);
		cairo_fill(cr);
	}
	b->ndrawn = drawn;
	if (hidden > 0) {
		char more[24];
		snprintf(more, sizeof more, "+%d", hidden);
		draw_text(cr, font, ST_MARK, more, new_x - MORE_W, 0, MORE_W, b->row_h, b->look.normal_fg, 1,
			  PANGO_ELLIPSIZE_NONE, 1);
	}
	/* the new tab button: a frame with a cross drawn as two lines (not a letter of any font), in room no tab
	 * takes; a click opens the address prompt, empty, for a new tab */
#ifdef TB_TEST_HOOKS
	int was_x = b->new_x;
#endif
	b->new_x = new_x + NEW_W <= w ? new_x : -1;
#ifdef TB_TEST_HOOKS
	if (getenv("FALKEN_TABBAR_TRACE") && b->new_x != was_x) /* (tests: where the button is) */
		tb_log("the new tab button at x %d of %d", b->new_x, w);
#endif
	if (b->new_x >= 0) {
		int bx = new_x + (NEW_W - 20) / 2, by = (b->row_h - 18) / 2;
		set_colour(cr, b->look.normal_fg, 0.12);
		rounded(cr, bx, by, 20, 18, 4);
		cairo_fill(cr);
		set_colour(cr, b->look.normal_fg, 0.9);
		cairo_set_line_width(cr, 1.6);
		cairo_move_to(cr, bx + 10, by + 4.5);
		cairo_line_to(cr, bx + 10, by + 13.5);
		cairo_move_to(cr, bx + 5.5, by + 9);
		cairo_line_to(cr, bx + 14.5, by + 9);
		cairo_stroke(cr);
	}
	if (b->address_on && b->height > (uint32_t)b->row_h) {
		int ah = (int)b->height - b->row_h;
		set_colour(cr, b->look.normal_fg, 0.08);
		cairo_rectangle(cr, 0, b->row_h, w, ah);
		cairo_fill(cr);
		cairo_save(cr);
		cairo_translate(cr, 0, b->row_h);
		int cx = 8;
		if (m->on_show >= 0) {
			struct tb_line_pieces lp;
			tb_line_pieces(&b->views[m->on_show].title, &b->views[m->on_show].addr, &lp);
			if (lp.popup)
				cx += draw_mark(cr, font, "Popup window", MARK_POPUP, cx, ah + 4, w / 3);
			if (lp.insecure)
				cx += draw_mark(cr, font, "Not secure", MARK_INSECURE, cx, ah + 4, w / 3);
			if (lp.web)
				draw_site_page(cr, font, lp.host, lp.path, cx, w - 8 - cx, ah, b->look.normal_fg, 1);
			else
				draw_text(cr, font, ST_MARK, lp.host, cx, 0, w - 8 - cx, ah, b->look.normal_fg, 0.8,
					  PANGO_ELLIPSIZE_END, 0);
		} else if (m->ntabs) {
			draw_text(cr, font, ST_MARK, "no tab on show: click one", cx, 0, w - 16, ah, b->look.normal_fg, 0.8,
				  PANGO_ELLIPSIZE_END, 0);
		}
		cairo_restore(cr);
	}
	wl_surface_set_buffer_scale(b->surface, scale);
	wl_surface_attach(b->surface, buf->buffer, 0, 0);
	wl_surface_damage_buffer(b->surface, 0, 0, INT32_MAX, INT32_MAX);
	wl_surface_commit(b->surface);
}

/* --- The surface ------------------------------------------------------------------------------------------------ */

static void noop(void)
{
}

static void layer_configure(void *data, struct zwlr_layer_surface_v1 *s, uint32_t serial, uint32_t w, uint32_t h)
{
	struct bar *b = data;
	b->width = w;
	b->height = h;
	b->configured = 1;
	zwlr_layer_surface_v1_ack_configure(s, serial);
	b->need_draw = 1;
}

static void destroy_surface(struct bar *b);

static void layer_closed(void *data, struct zwlr_layer_surface_v1 *s)
{
	struct bar *b = data;
	destroy_surface(b); /* (the output went away: made again where workspace 2 is) */
	b->need_refresh = 1;
}

static const struct zwlr_layer_surface_v1_listener layer_listener = {
	.configure = layer_configure,
	.closed = layer_closed,
};

static void destroy_surface(struct bar *b)
{
	if (b->layer_surface)
		zwlr_layer_surface_v1_destroy(b->layer_surface);
	if (b->surface)
		wl_surface_destroy(b->surface);
	destroy_buffer(&b->buffers[0]);
	destroy_buffer(&b->buffers[1]);
	b->layer_surface = NULL;
	b->surface = NULL;
	b->configured = 0;
	b->on = NULL;
}

static struct output *output_named(struct bar *b, const char *name)
{
	for (struct output *o = b->outputs; o; o = o->next)
		if (o->name[0] && !strcmp(o->name, name))
			return o;
	return NULL;
}

static void place_surface(struct bar *b, int show)
{
	struct output *want = show ? output_named(b, b->model.ws2_output) : NULL;
	uint32_t h = (uint32_t)(b->row_h + (b->address_on ? b->addr_h : 0));
	if (!show || (b->surface && want && b->on != want)) {
		destroy_surface(b);
		if (!show)
			return;
	}
	if (!b->surface) {
		b->surface = wl_compositor_create_surface(b->compositor);
		b->layer_surface = zwlr_layer_shell_v1_get_layer_surface(
			b->layer_shell, b->surface, want ? want->wl : NULL, ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM,
			"falken-tabbar");
		if (!b->surface || !b->layer_surface) {
			tb_log("the bar's surface could not be made");
			b->quit = 1, b->code = 1;
			return;
		}
		b->on = want;
		zwlr_layer_surface_v1_set_anchor(b->layer_surface, ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP |
								   ZWLR_LAYER_SURFACE_V1_ANCHOR_LEFT |
								   ZWLR_LAYER_SURFACE_V1_ANCHOR_RIGHT);
		zwlr_layer_surface_v1_set_keyboard_interactivity(b->layer_surface, 0);
		zwlr_layer_surface_v1_add_listener(b->layer_surface, &layer_listener, b);
		b->want_height = 0;
	}
	if (b->want_height != h) {
		b->want_height = h;
		zwlr_layer_surface_v1_set_size(b->layer_surface, 0, h);
		zwlr_layer_surface_v1_set_exclusive_zone(b->layer_surface, (int32_t)h);
		wl_surface_commit(b->surface);
	}
	b->need_draw = 1;
}

/* --- sway: keeping one tab on show ---------------------------------------------------------------------------- */

static int may_send(struct bar *b)
{
	int64_t now = now_ms();
	int recent = 0;
	for (int i = 0; i < CMDS_MAX; i++)
		recent += b->cmd_times[i] && now - b->cmd_times[i] < CMDS_WINDOW_MS;
	if (recent >= CMDS_MAX)
		return 0;
	memmove(b->cmd_times + 1, b->cmd_times, sizeof b->cmd_times - sizeof b->cmd_times[0]);
	b->cmd_times[0] = now;
	return 1;
}

static void send_command(struct bar *b, const char *cmd, const char *why)
{
	uint32_t len;
	if (!cmd[0])
		return;
	char *reply = sway_ask(b->cmd_fd, SWAY_RUN_COMMAND, cmd, &len);
	if (!reply) {
		tb_log("%s: sway did not answer", why);
		b->quit = 1, b->code = 1;
		return;
	}
	if (strstr(reply, "\"success\": false") || strstr(reply, "\"success\":false"))
		tb_log("%s: sway refused a step", why);
	free(reply);
}

static void show_tab(struct bar *b, int i, int focus, const char *why)
{
	char cmd[16384];
	if (tb_show_command(&b->model, i, focus, cmd, sizeof cmd) < 0) {
		tb_log("%s: the command does not fit", why);
		return;
	}
	send_command(b, cmd, why);
}

/* Workspace 2 keeps one tab on show: a new tab (it has the focus) hides the one before; a tab that came out of the
 * scratchpad floating (a command that is not ours) is put in place; when the tab on show closed and workspace 2 is
 * in front of the person, the tab after it (or the last) comes. Rate-limited, so it never fights another program. */
static void reconcile(struct bar *b, int64_t prev_con, int prev_n)
{
	const struct tb_model *m = &b->model;
	int target = -1, focus = 0;
	const char *why = NULL;
	if (m->nshown > 1) {
		target = m->on_show, why = "one tab on show";
	} else if (m->nshown == 1 && m->tabs[m->on_show].floating && m->tabs[m->on_show].scratch) {
		target = m->on_show, why = "a tab from the scratchpad";
	} else if (m->nshown == 0 && m->ntabs > 0 && m->ws2_exists && m->ws2_focused && m->ws2_visible) {
		/* workspace 2 in front of the person and empty: the tab after the one that closed, or (when the bar had not
		 * seen that one yet, its reads being held to 10 a second) the one it last saw on show */
		int prev = prev_con ? tb_model_find_con(m, prev_con) : -1;
		target = prev >= 0 ? prev : m->ntabs - 1;
		for (int i = 0; prev < 0 && i < m->ntabs; i++)
			if (m->tabs[i].n > prev_n) {
				target = i;
				break;
			}
		focus = 1, why = "the tab after the one closed";
	}
	if (target < 0)
		return;
	if (!may_send(b)) {
		if (b->held_con != m->tabs[target].con || b->held_why != why) /* (said once a window, not each refresh) */
			tb_log("%s: held back (too many changes at once)", why);
		b->held_con = m->tabs[target].con, b->held_why = why;
		/* (looked at again as soon as the oldest of those commands is out of the window: nothing else may come
		 * to wake the bar, and workspace 2 would stay empty) */
		b->retry_at = b->cmd_times[CMDS_MAX - 1] + CMDS_WINDOW_MS + 10;
		return;
	}
	b->held_con = 0, b->held_why = NULL;
#ifdef TB_TEST_HOOKS
	if (getenv("FALKEN_TABBAR_TRACE")) /* (tests: which tab the bar chose, by number) */
		tb_log("%s: t%d (last seen on show: t%d)", why, m->tabs[target].n, prev_n);
#endif
	show_tab(b, target, focus, why);
}

/* --- Sleeping tabs (BROWSER-PLAN 14.12) ------------------------------------------------------------------------- */

/* The tab on show changed (from t<prev> to t<now>): both noted as on show at this moment, the tabs that are gone
 * forgotten, and the "shown" file written whole for falken-tabs (which puts to sleep the tabs that have gone longest
 * without being on show, never one on show in the last minutes) */
static void note_shown(struct bar *b, int prev, int now_n)
{
	const struct tb_model *m = &b->model;
	long long t = (long long)time(NULL);
	int keep = 0;
	for (int i = 0; i < b->nshown_at; i++) {
		int open = 0;
		for (int j = 0; j < m->ntabs && !open; j++)
			open = m->tabs[j].n == b->shown_n[i];
		if (open && b->shown_n[i] != prev && b->shown_n[i] != now_n)
			b->shown_n[keep] = b->shown_n[i], b->shown_at[keep++] = b->shown_at[i];
	}
	b->nshown_at = keep;
	int seen[2] = {prev, now_n};
	for (int k = 0; k < 2; k++)
		if (seen[k] > 0 && (k == 0 || seen[0] != seen[1]) && b->nshown_at < SHOWN_MAX)
			b->shown_n[b->nshown_at] = seen[k], b->shown_at[b->nshown_at++] = t;
	if (b->run_fd < 0)
		return;
	char body[SHOWN_MAX * 40 + 32], tmp[64];
	int n = snprintf(body, sizeof body, "falken-browser-shown 1\n");
	for (int i = 0; i < b->nshown_at && n < (int)sizeof body - 40; i++)
		n += snprintf(body + n, sizeof body - (size_t)n, "t%d %lld\n", b->shown_n[i], b->shown_at[i]);
	snprintf(tmp, sizeof tmp, "shown.%ld.tmp", (long)getpid());
	int fd = openat(b->run_fd, tmp, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (fd < 0)
		return;
	int ok = write(fd, body, (size_t)n) == n;
	ok = close(fd) == 0 && ok;
	if (!ok || renameat(b->run_fd, tmp, b->run_fd, "shown") < 0)
		unlinkat(b->run_fd, tmp, 0);
}

/* At the bar's start: the moments of the file a bar before this one wrote (a bar started again keeps them) */
static void load_shown(struct bar *b)
{
	char buf[SHOWN_MAX * 40 + 32];
	if (b->run_fd < 0 || tb_read_small(b->run_fd, "shown", buf, sizeof buf) <= 0 ||
	    strncmp(buf, "falken-browser-shown 1\n", 23))
		return;
	for (char *p = buf + 23; *p && b->nshown_at < SHOWN_MAX;) {
		char *eol = strchr(p, '\n');
		if (!eol)
			break;
		*eol = 0;
		int n = 0;
		long long at = 0;
		char extra;
		if (sscanf(p, "t%d %lld%c", &n, &at, &extra) == 2 && n > 0 && at > 0)
			b->shown_n[b->nshown_at] = n, b->shown_at[b->nshown_at++] = at;
		p = eol + 1;
	}
}

static long read_proc(const char *path, char *buf, size_t n)
{
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return -1;
	ssize_t got = read(fd, buf, n - 1);
	close(fd);
	if (got < 0)
		return -1;
	buf[got] = 0;
	return (long)got;
}

/* Every TB_MEM_CHECK_MS: the kernel's figures; when memory is short, falken-tabs is asked to put one tab to sleep */
static void watch_memory(struct bar *b)
{
	int64_t now = now_ms();
	if (now - b->last_mem < TB_MEM_CHECK_MS)
		return;
	b->last_mem = now;
	char buf[8192];
	struct tb_mem m = {0};
	const char *meminfo = "/proc/meminfo", *pressure = "/proc/pressure/memory";
#ifdef TB_TEST_HOOKS
	if (getenv("FALKEN_TABBAR_MEMINFO")) /* (tests: made-up figures) */
		meminfo = getenv("FALKEN_TABBAR_MEMINFO");
	if (getenv("FALKEN_TABBAR_PSI"))
		pressure = getenv("FALKEN_TABBAR_PSI");
#endif
	long n = read_proc(meminfo, buf, sizeof buf);
	if (n <= 0 || tb_parse_meminfo(buf, (size_t)n, &m) < 0)
		return;
	n = read_proc(pressure, buf, sizeof buf);
	if (n > 0)
		tb_parse_psi(buf, (size_t)n, &m);
	/* (one loaded tab or none: nothing could sleep, falken-tabs is not asked) */
	int busy = now - b->last_switch < TB_SLEEP_IDLE_MS || b->retry_at || b->sleep_pid || b->model.ntabs < 2;
	enum tb_sleep_say say = tb_sleep_look(&b->sleeper, &m, now, busy, tb_sleep_off());
	if (say == TB_SLEEP_VAIN)
		tb_log("sleeping tabs: the last one freed less than %d MB: none for %d minutes", TB_SLEEP_GAIN_KB / 1024,
		       TB_SLEEP_VAIN_MS / 60000);
	if (say != TB_SLEEP_ASK)
		return;
	char avail[24], swap[24], psi[24];
	snprintf(avail, sizeof avail, "%ld", m.avail_kb / 1024);
	snprintf(swap, sizeof swap, "%ld", m.swap_free_kb / 1024);
	snprintf(psi, sizeof psi, "%d", m.psi_ok ? (int)(m.psi_some10 * 10) : -1);
	const char *words[] = {"sleep", "--auto", "--avail", avail, "--swap", swap, "--psi", psi, NULL};
	tb_sleep_asked(&b->sleeper, &m, now);
	b->sleep_pid = tb_spawn_tabs(words);
	if (b->sleep_pid < 0) {
		b->sleep_pid = 0;
		tb_sleep_none(&b->sleeper, now);
	}
}

static void refresh(struct bar *b)
{
	b->need_refresh = 0;
	b->last_refresh = now_ms();
	struct tb_model *m = &b->model;
	if (tb_model_fetch(b->cmd_fd, m, verify_tab, &b->run_fd) < 0) {
		tb_log("sway's tree could not be read");
		b->quit = 1, b->code = 1;
		return;
	}
	int64_t prev_con = b->last_con;
	int prev_n = b->last_n;
	if (m->on_show >= 0) {
		b->last_con = m->tabs[m->on_show].con;
		b->last_n = m->tabs[m->on_show].n;
		if (b->last_n != prev_n || !b->nshown_at) {
			b->last_switch = now_ms();
			note_shown(b, prev_n, b->last_n);
		}
	}
	reconcile(b, prev_con, prev_n);
	read_views(b);
	read_entries(b);
	b->address_on = tb_address_on();
	/* (on workspace 2 whenever there is a tab, loaded or not: the pinned and the restored ones are there to select
	 * even with nothing loaded) */
	place_surface(b, m->ws2_visible && (m->ntabs > 0 || b->nentries > 0));
}

/* --- The pointer ------------------------------------------------------------------------------------------------ */

static void pointer_enter(void *data, struct wl_pointer *p, uint32_t serial, struct wl_surface *s, wl_fixed_t x,
			  wl_fixed_t y)
{
	struct bar *b = data;
	b->px = wl_fixed_to_double(x), b->py = wl_fixed_to_double(y);
	if (b->cursor_theme && b->cursor_surface) {
		struct wl_cursor *c = wl_cursor_theme_get_cursor(b->cursor_theme, "left_ptr");
		if (c && c->image_count) {
			struct wl_cursor_image *img = c->images[0];
			wl_surface_attach(b->cursor_surface, wl_cursor_image_get_buffer(img), 0, 0);
			wl_surface_damage(b->cursor_surface, 0, 0, (int32_t)img->width, (int32_t)img->height);
			wl_surface_commit(b->cursor_surface);
			wl_pointer_set_cursor(p, serial, b->cursor_surface, (int32_t)img->hotspot_x,
					      (int32_t)img->hotspot_y);
		}
	}
}

static void pointer_leave(void *data, struct wl_pointer *p, uint32_t serial, struct wl_surface *s)
{
	struct bar *b = data;
	if (b->reveal_until) /* (the tab just pinned goes back to its tile) */
		b->reveal_until = 0, b->need_draw = 1;
}

static void pointer_motion(void *data, struct wl_pointer *p, uint32_t time, wl_fixed_t x, wl_fixed_t y)
{
	struct bar *b = data;
	b->px = wl_fixed_to_double(x), b->py = wl_fixed_to_double(y);
}

/* A right button on a loaded tab, at its release: held LONG_PRESS_MS or more, the tab is put to sleep (falken-tabs
 * sleep --tab: it refuses the tab on show); shorter, it is pinned or unpinned */
static void right_release(struct bar *b)
{
	int64_t con = b->rpress_con, held = now_ms() - b->rpress_ms;
	b->rpress_con = 0;
	for (int k = 0; k < b->ndrawn; k++) {
		if (b->drawn[k].con != con || b->px < b->drawn[k].x || b->px >= b->drawn[k].x + b->drawn[k].w ||
		    b->py < 0 || b->py >= b->row_h)
			continue; /* (released elsewhere: nothing) */
		char num[16], check[24];
		snprintf(num, sizeof num, "%d", b->drawn[k].n);
		if (held >= LONG_PRESS_MS) {
			const char *words[] = {"sleep", "--tab", num, NULL};
			tb_spawn_tabs(words);
			return;
		}
		/* (falken-tabs pins the address the tab's engine committed, read from cog's file of its own, and only when
		 * it is still the one drawn here: a page that went elsewhere meanwhile is not pinned) */
		snprintf(check, sizeof check, "%016llx", (unsigned long long)b->drawn[k].vcheck);
		const char *words[] = {b->drawn[k].pin ? "unpin" : "pin", "--tab", num, "--check", check, NULL};
		if (!b->drawn[k].pin && !b->drawn[k].vcheck_ok)
			tb_log("a right click: this tab has no page address of its own to pin");
		else
			tb_spawn_tabs(words);
		return;
	}
}

static void pointer_button(void *data, struct wl_pointer *p, uint32_t serial, uint32_t time, uint32_t button,
			   uint32_t state)
{
	struct bar *b = data;
	if (state == WL_POINTER_BUTTON_STATE_RELEASED && button == BTN_RIGHT && b->rpress_con) {
		right_release(b);
		return;
	}
	if (state != WL_POINTER_BUTTON_STATE_PRESSED || b->py < 0 || b->py >= b->row_h)
		return;
	if (b->new_x >= 0 && b->px >= b->new_x && b->px < b->new_x + NEW_W) {
		/* the new tab button: the person's own prompt, empty (what they type opens in a new tab) */
		if (button == BTN_LEFT) {
#ifdef TB_TEST_HOOKS
			if (getenv("FALKEN_TABBAR_TRACE"))
				tb_log("the new tab button");
#endif
			tb_spawn_new_tab_prompt();
		}
		return;
	}
	for (int k = 0; k < b->ndrawn; k++) {
		if (b->px < b->drawn[k].x || b->px >= b->drawn[k].x + b->drawn[k].w)
			continue;
		int64_t con = b->drawn[k].con;
		char check[24];
		snprintf(check, sizeof check, "%016llx", (unsigned long long)b->drawn[k].check);
		if (!con) {
			/* a tab not loaded: falken-tabs loads it, pins or unpins it, or forgets it (one not pinned), the slot
			 * named by its place and its address's check (a strip that changed meanwhile is refused there) */
			const char *verb = button == BTN_LEFT ? "load" : button == BTN_RIGHT ? (b->drawn[k].pin ? "unpin" : "pin")
							: button == BTN_MIDDLE && !b->drawn[k].pin ? "drop" : NULL;
			const char *words[] = {verb, "--id", b->drawn[k].id, "--check", check, NULL};
			if (verb && b->drawn[k].slot >= 0 && b->drawn[k].id[0])
				tb_spawn_tabs(words);
			return;
		}
		if (button == BTN_RIGHT) {
			/* (what it does is decided at the release: how long it was held) */
			b->rpress_ms = now_ms(), b->rpress_con = con;
			return;
		}
		/* the window drawn where the person clicked, by its id: never the one at that place in a newer list; when
		 * it is gone, nothing is done */
		/* (sway's tree read now: the bar's own may be a moment old, its reads held to 10 a second) */
		if (tb_model_fetch(b->cmd_fd, &b->model, verify_tab, &b->run_fd) < 0)
			return;
		read_views(b); /* (what is drawn next matches this model) */
		read_entries(b);
		b->need_refresh = 1;
		int at = tb_model_find_con(&b->model, con);
		if (at < 0)
			return;
		if (button == BTN_LEFT) {
			show_tab(b, at, 1, "a click");
		} else if (button == BTN_MIDDLE) {
			/* (closing the window: cog closes a popup on top first, as Ctrl+W does) */
			char cmd[64];
			snprintf(cmd, sizeof cmd, "[con_id=%lld] kill", (long long)con);
			send_command(b, cmd, "a middle click");
		}
		return;
	}
}

static void pointer_axis(void *data, struct wl_pointer *p, uint32_t time, uint32_t axis, wl_fixed_t value)
{
}

static const struct wl_pointer_listener pointer_listener = {
	.enter = pointer_enter,
	.leave = pointer_leave,
	.motion = pointer_motion,
	.button = pointer_button,
	.axis = pointer_axis,
	.frame = (void *)noop,
	.axis_source = (void *)noop,
	.axis_stop = (void *)noop,
	.axis_discrete = (void *)noop,
};

static void seat_capabilities(void *data, struct wl_seat *seat, uint32_t caps)
{
	struct bar *b = data;
	if ((caps & WL_SEAT_CAPABILITY_POINTER) && !b->pointer) {
		b->pointer = wl_seat_get_pointer(seat);
		wl_pointer_add_listener(b->pointer, &pointer_listener, b);
	} else if (!(caps & WL_SEAT_CAPABILITY_POINTER) && b->pointer) {
		wl_pointer_release(b->pointer);
		b->pointer = NULL;
	}
}

static void seat_name(void *data, struct wl_seat *seat, const char *name)
{
}

static const struct wl_seat_listener seat_listener = {
	.capabilities = seat_capabilities,
	.name = seat_name,
};

/* --- Outputs and globals ---------------------------------------------------------------------------------------- */

static void output_scale(void *data, struct wl_output *wl, int32_t factor)
{
	struct output *o = data;
	o->scale = factor > 0 && factor <= 8 ? factor : 1;
	o->bar->need_draw = 1;
}

static void output_name(void *data, struct wl_output *wl, const char *name)
{
	struct output *o = data;
	snprintf(o->name, sizeof o->name, "%s", name ? name : "");
	o->bar->need_refresh = 1;
}

static const struct wl_output_listener output_listener = {
	.geometry = (void *)noop,
	.mode = (void *)noop,
	.done = (void *)noop,
	.scale = output_scale,
	.name = output_name,
	.description = (void *)noop,
};

static void global_add(void *data, struct wl_registry *reg, uint32_t name, const char *iface, uint32_t version)
{
	struct bar *b = data;
	if (!strcmp(iface, wl_compositor_interface.name) && version >= 4) {
		b->compositor = wl_registry_bind(reg, name, &wl_compositor_interface, 4);
	} else if (!strcmp(iface, wl_shm_interface.name)) {
		b->shm = wl_registry_bind(reg, name, &wl_shm_interface, 1);
	} else if (!strcmp(iface, wl_seat_interface.name) && !b->seat && version >= 3) {
		b->seat = wl_registry_bind(reg, name, &wl_seat_interface, 3);
		wl_seat_add_listener(b->seat, &seat_listener, b);
	} else if (!strcmp(iface, zwlr_layer_shell_v1_interface.name)) {
		b->layer_shell = wl_registry_bind(reg, name, &zwlr_layer_shell_v1_interface, 1);
	} else if (!strcmp(iface, wl_output_interface.name) && version >= 2) {
		struct output *o = calloc(1, sizeof *o);
		if (!o)
			return;
		o->bar = b;
		o->global = name;
		o->scale = 1;
		o->wl = wl_registry_bind(reg, name, &wl_output_interface, version >= 4 ? 4 : 2);
		wl_output_add_listener(o->wl, &output_listener, o);
		o->next = b->outputs;
		b->outputs = o;
	}
}

static void global_remove(void *data, struct wl_registry *reg, uint32_t name)
{
	struct bar *b = data;
	for (struct output **p = &b->outputs; *p; p = &(*p)->next) {
		struct output *o = *p;
		if (o->global != name)
			continue;
		if (b->on == o)
			destroy_surface(b);
		*p = o->next;
		wl_output_destroy(o->wl);
		free(o);
		b->need_refresh = 1;
		return;
	}
}

static const struct wl_registry_listener registry_listener = {
	.global = global_add,
	.global_remove = global_remove,
};

/* --- The loop --------------------------------------------------------------------------------------------------- */

/* sway is gone (the session ended): 0; another fault: 1 */
static int fault_code(void)
{
	int fd = sway_connect();
	if (fd < 0)
		return 0;
	close(fd);
	return 1;
}

static void read_events(struct bar *b)
{
	for (;;) {
		struct pollfd p = {b->ev_fd, POLLIN, 0};
		if (poll(&p, 1, 0) <= 0)
			return;
		uint32_t type, len;
		char *payload;
		if (sway_read(b->ev_fd, &type, &payload, &len, SWAY_WAIT_MS) < 0) {
			b->quit = 1, b->code = fault_code();
			if (b->code)
				tb_log("sway's events stopped");
			return;
		}
		free(payload);
		if (type == (SWAY_EVENT | 6)) { /* shutdown */
			b->quit = 1, b->code = 0;
			return;
		}
		b->need_refresh = 1;
	}
}

static void drain_inotify(struct bar *b)
{
	char buf[4096] __attribute__((aligned(__alignof__(struct inotify_event))));
	while (read(b->ino_fd, buf, sizeof buf) > 0)
		;
	b->need_refresh = 1;
}

int bar_run(const struct bar_look *look)
{
	struct bar *b = calloc(1, sizeof *b);
	if (!b)
		return 1;
	b->look = *look;
	b->ev_fd = b->cmd_fd = b->ino_fd = b->run_fd = -1;
	b->new_x = -1;
	char dir[4096];
	if (tb_runtime_dir(dir, sizeof dir) == 0) {
		b->run_fd = open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
		b->ino_fd = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
		if (b->ino_fd >= 0 &&
		    inotify_add_watch(b->ino_fd, dir, IN_CLOSE_WRITE | IN_MOVED_TO | IN_DELETE | IN_CREATE) < 0) {
			close(b->ino_fd);
			b->ino_fd = -1;
		}
	} else {
		tb_log("no private runtime folder: the address line shows the site of the title only");
	}
	b->cmd_fd = sway_connect();
	b->ev_fd = sway_connect();
	if (b->cmd_fd < 0 || b->ev_fd < 0) {
		tb_log("sway is not there");
		return fault_code();
	}
	uint32_t len;
	char *ok = sway_ask(b->ev_fd, SWAY_SUBSCRIBE, "[\"window\",\"workspace\",\"output\",\"tick\",\"shutdown\"]", &len);
	if (!ok || !strstr(ok, "true")) {
		free(ok);
		tb_log("sway's events could not be followed");
		return 1;
	}
	free(ok);
	b->display = wl_display_connect(NULL);
	if (!b->display) {
		tb_log("no Wayland display");
		return fault_code();
	}
	b->registry = wl_display_get_registry(b->display);
	wl_registry_add_listener(b->registry, &registry_listener, b);
	wl_display_roundtrip(b->display);
	wl_display_roundtrip(b->display);
	if (!b->compositor || !b->shm || !b->layer_shell) {
		tb_log("the compositor lacks what the bar needs (wl_compositor 4, wl_shm, layer shell)");
		return 1;
	}
	b->cursor_theme = wl_cursor_theme_load(NULL, 24, b->shm);
	b->cursor_surface = wl_compositor_create_surface(b->compositor);
	int fh = font_height(b->look.font);
	b->row_h = fh + 6 > ROW_MIN_H ? fh + 6 : ROW_MIN_H;
	b->addr_h = fh + 4 > ADDR_MIN_H ? fh + 4 : ADDR_MIN_H;
	tb_log("the bar started");
	b->need_refresh = 1;
	b->addr_sig = b->title_sig = 0xcbf29ce484222325ull;
	b->note_due = now_ms(); /* (the session's first sync: a new session restores the pinned and other tabs) */
	load_shown(b);
	while (!b->quit) {
		if (b->run_fd >= 0 && now_ms() - b->last_prune >= PRUNE_MS) { /* (the poll wakes at least each WAIT_MS) */
			b->last_prune = now_ms();
			tb_prune_files(b->run_fd);
			if (read_icons(b, 1))
				b->need_draw = 1;
		}
		tabs_children(b);
		watch_memory(b);
		if (b->retry_at && now_ms() >= b->retry_at)
			b->retry_at = 0, b->need_refresh = 1;
		if (b->reveal_until && now_ms() >= b->reveal_until)
			b->reveal_until = 0, b->need_draw = 1;
		int64_t since = now_ms() - b->last_refresh;
		if (b->need_refresh && since >= REFRESH_MS)
			refresh(b);
		if (b->quit)
			break;
		if (b->need_draw)
			render(b);
		while (wl_display_prepare_read(b->display) != 0)
			wl_display_dispatch_pending(b->display);
		if (wl_display_flush(b->display) < 0 && errno != EAGAIN) {
			wl_display_cancel_read(b->display);
			b->code = fault_code();
			break;
		}
		struct pollfd fds[3] = {{wl_display_get_fd(b->display), POLLIN, 0}, {b->ev_fd, POLLIN, 0},
					{b->ino_fd, POLLIN, 0}};
		int wait = b->need_draw ? 50 : WAIT_MS;
		if (b->need_refresh) /* (a refresh held back by REFRESH_MS: when its time comes) */
			wait = since >= REFRESH_MS ? 0 : (int)(REFRESH_MS - since);
		if (b->reveal_until) {
			int64_t left = b->reveal_until - now_ms();
			if (left < wait)
				wait = left < 0 ? 0 : (int)left;
		}
		if (b->retry_at) {
			int64_t left = b->retry_at - now_ms();
			if (left < wait)
				wait = left < 0 ? 0 : (int)left;
		}
		if (b->note_due && !b->note_pid) {
			int64_t left = b->note_due - now_ms();
			if (left < wait)
				wait = left < 0 ? 0 : (int)left;
		}
		int r = poll(fds, b->ino_fd >= 0 ? 3 : 2, wait);
		if (r < 0 && errno != EINTR) {
			wl_display_cancel_read(b->display);
			tb_log("poll: %s", strerror(errno));
			b->code = 1;
			break;
		}
		if (r > 0 && (fds[0].revents & POLLIN)) {
			if (wl_display_read_events(b->display) < 0) {
				b->code = fault_code();
				if (b->code)
					tb_log("the Wayland display failed");
				break;
			}
		} else {
			wl_display_cancel_read(b->display);
		}
		if (wl_display_dispatch_pending(b->display) < 0) {
			b->code = fault_code();
			break;
		}
		if (r > 0 && (fds[0].revents & (POLLHUP | POLLERR))) {
			b->code = fault_code();
			break;
		}
		if (r > 0 && (fds[1].revents & (POLLIN | POLLHUP | POLLERR)))
			read_events(b);
		if (r > 0 && b->ino_fd >= 0 && (fds[2].revents & POLLIN))
			drain_inotify(b);
	}
	return b->code;
}
