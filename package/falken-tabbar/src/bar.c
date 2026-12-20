/* falken-tabbar — the bar (bar.h). Its Wayland part (outputs, the layer surface, the pointer, the buffers) is derived
 * from wmenu 0.2.0 (MIT, LICENSE).
 *
 * A layer surface on the BOTTOM layer of the output that shows workspace 2, only while it shows it and the browser
 * has tabs: under every window that floats (the password vault's), under a page in fullscreen and the lock screen.
 * It never takes the keyboard. Row 1: the tabs, in the order they were opened (t<N>), each a letter tile and its
 * title; the tab on show names its site. Row 2 (Super+Shift+O, remembered): the address of the view on show, from
 * cog's file (patch 0005). Titles and addresses are a stranger's bytes: cleaned (text.c) and drawn as plain text
 * (never markup); nothing in them is run or opened. A click shows a tab, a middle click closes it; the bar keeps
 * workspace 2 to one tab on show (a new tab, one shown from the scratchpad by another command, the tab after one
 * that closed). */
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
#include <sys/inotify.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <wayland-cursor.h>

#include "bar.h"
#include "common.h"
#include "pool-buffer.h"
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

/* Plain text (never markup), on one line, cut with "…" to the width, left to right whatever its letters */
static void draw_text(cairo_t *cr, const char *font, int bold, const char *text, int x, int y, int w, int h,
		      uint32_t colour, int centre)
{
	if (w <= 0)
		return;
	PangoLayout *layout = pango_cairo_create_layout(cr);
	PangoFontDescription *desc = pango_font_description_from_string(font);
	if (bold)
		pango_font_description_set_weight(desc, PANGO_WEIGHT_BOLD);
	pango_layout_set_font_description(layout, desc);
	pango_font_description_free(desc);
	pango_layout_set_auto_dir(layout, FALSE);
	pango_layout_set_single_paragraph_mode(layout, TRUE);
	pango_layout_set_ellipsize(layout, PANGO_ELLIPSIZE_END);
	pango_layout_set_width(layout, w * PANGO_SCALE);
	if (centre)
		pango_layout_set_alignment(layout, PANGO_ALIGN_CENTER);
	pango_layout_set_text(layout, text, -1);
	int tw, th;
	pango_layout_get_pixel_size(layout, &tw, &th);
	set_colour(cr, colour, 1);
	cairo_move_to(cr, x, y + (h - th) / 2.0);
	pango_cairo_show_layout(cr, layout);
	g_object_unref(layout);
}

/* --- What each tab shows ---------------------------------------------------------------------------------------- */

static void tab_label(const struct tab_view *v, int on_show, char *out, size_t n)
{
	const struct tb_title *t = &v->title;
	const char *popup = v->addr.valid && v->addr.popup ? "Popup \xc2\xb7 " : "";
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

static void address_text(const struct tab_view *v, char *out, size_t n)
{
	const struct tb_address *a = &v->addr;
	if (!a->valid) { /* (no file of cog's: the site of the title only) */
		snprintf(out, n, "%s%s", v->title.site[0] ? v->title.site : "the address is not known",
			 v->title.kind == TB_SITE_INSECURE ? " (not secure)" : "");
		return;
	}
	snprintf(out, n, "%s%s%s", a->popup ? "Popup window \xc2\xb7 " : "", a->insecure ? "Not secure \xc2\xb7 " : "",
		 a->line[0] ? a->line : "no address yet");
}

static void read_views(struct bar *b)
{
	char name[16], buf[TB_FILE_MAX + 2];
	for (int i = 0; i < b->model.ntabs; i++) {
		struct tab_view *v = &b->views[i];
		const struct tb_tab *t = &b->model.tabs[i];
		tb_split_title(t->title, strlen(t->title), &v->title);
		memset(&v->addr, 0, sizeof v->addr);
		snprintf(name, sizeof name, "t%d", t->n);
		long got = b->run_fd >= 0 ? tb_read_small(b->run_fd, name, buf, sizeof buf) : -1;
		if (got > 0)
			tb_parse_address_file(buf, (size_t)got, &v->addr);
	}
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
	int w = (int)b->width, n = m->ntabs;
	int tw = n ? w / n : w;
	if (tw > TAB_MAX_W)
		tw = TAB_MAX_W;
	int fit = n, first = 0;
	if (tw < TAB_MIN_W) {
		tw = TAB_MIN_W;
		fit = w / TAB_MIN_W;
		if (m->on_show >= fit)
			first = m->on_show - fit + 1;
	}
	char label[TB_TEXT_MAX + TB_SITE_MAX + 64], letter[2] = {0, 0};
	for (int i = 0; i < n; i++)
		b->views[i].w = 0;
	for (int k = 0; k < fit && first + k < n; k++) {
		int i = first + k, x = k * tw;
		struct tab_view *v = &b->views[i];
		int on_show = i == m->on_show;
		v->x = x, v->w = tw;
		set_colour(cr, on_show ? b->look.selected_bg : b->look.normal_bg, 1);
		cairo_rectangle(cr, x, 0, tw, b->row_h);
		cairo_fill(cr);
		/* the letter tile: the site's first letter on a colour of its own */
		const char *site = v->title.site[0] ? v->title.site : "";
		int ty = (b->row_h - TILE) / 2;
		set_colour(cr, v->title.kind == TB_SITE_UNKNOWN ? 0x666a72ff : tile_colours[tb_tile_colour(site)], 1);
		cairo_new_sub_path(cr);
		cairo_arc(cr, x + 4 + TILE - 3, ty + 3, 3, -G_PI / 2, 0);
		cairo_arc(cr, x + 4 + TILE - 3, ty + TILE - 3, 3, 0, G_PI / 2);
		cairo_arc(cr, x + 4 + 3, ty + TILE - 3, 3, G_PI / 2, G_PI);
		cairo_arc(cr, x + 4 + 3, ty + 3, 3, G_PI, 3 * G_PI / 2);
		cairo_close_path(cr);
		cairo_fill(cr);
		letter[0] = v->title.kind == TB_SITE_UNKNOWN || v->title.kind == TB_SITE_NONE ? '?' : tb_tile_letter(site);
		draw_text(cr, b->look.font, 1, letter, x + 4, ty, TILE, TILE, 0xffffffff, 1);
		tab_label(v, on_show, label, sizeof label);
		draw_text(cr, b->look.font, 0, label, x + 8 + TILE, 0, tw - TILE - 14, b->row_h,
			  on_show ? b->look.selected_fg : b->look.normal_fg, 0);
		set_colour(cr, b->look.normal_fg, 0.18);
		cairo_rectangle(cr, x + tw - 1, 4, 1, b->row_h - 8);
		cairo_fill(cr);
	}
	if (b->address_on && b->height > (uint32_t)b->row_h) {
		set_colour(cr, b->look.normal_fg, 0.08);
		cairo_rectangle(cr, 0, b->row_h, w, b->height - (uint32_t)b->row_h);
		cairo_fill(cr);
		char line[TB_TEXT_MAX + 64];
		if (m->on_show >= 0)
			address_text(&b->views[m->on_show], line, sizeof line);
		else
			snprintf(line, sizeof line, "%s", n ? "no tab on show: click one" : "");
		draw_text(cr, b->look.font, 0, line, 8, b->row_h, w - 16, (int)b->height - b->row_h, b->look.normal_fg, 0);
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
	} else if (m->nshown == 0 && m->ntabs > 0 && m->ws2_exists && m->ws2_focused && m->ws2_visible &&
		   (!prev_con || tb_model_find_con(m, prev_con) < 0)) {
		target = m->ntabs - 1;
		for (int i = 0; i < m->ntabs; i++)
			if (m->tabs[i].n > prev_n) {
				target = i;
				break;
			}
		focus = 1, why = "the tab after the one closed";
	}
	if (target < 0)
		return;
	if (!may_send(b)) {
		tb_log("%s: held back (too many changes at once)", why);
		return;
	}
	show_tab(b, target, focus, why);
}

static void refresh(struct bar *b)
{
	b->need_refresh = 0;
	struct tb_model *m = &b->model;
	if (tb_model_fetch(b->cmd_fd, m) < 0) {
		tb_log("sway's tree could not be read");
		b->quit = 1, b->code = 1;
		return;
	}
	int64_t prev_con = b->last_con;
	int prev_n = b->last_n;
	if (m->on_show >= 0) {
		b->last_con = m->tabs[m->on_show].con;
		b->last_n = m->tabs[m->on_show].n;
	}
	reconcile(b, prev_con, prev_n);
	read_views(b);
	b->address_on = tb_address_on();
	place_surface(b, m->ws2_visible && m->ntabs > 0);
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
}

static void pointer_motion(void *data, struct wl_pointer *p, uint32_t time, wl_fixed_t x, wl_fixed_t y)
{
	struct bar *b = data;
	b->px = wl_fixed_to_double(x), b->py = wl_fixed_to_double(y);
}

static void pointer_button(void *data, struct wl_pointer *p, uint32_t serial, uint32_t time, uint32_t button,
			   uint32_t state)
{
	struct bar *b = data;
	if (state != WL_POINTER_BUTTON_STATE_PRESSED || b->py < 0 || b->py >= b->row_h)
		return;
	for (int i = 0; i < b->model.ntabs; i++) {
		const struct tab_view *v = &b->views[i];
		if (!v->w || b->px < v->x || b->px >= v->x + v->w)
			continue;
		if (button == BTN_LEFT) {
			show_tab(b, i, 1, "a click");
		} else if (button == BTN_MIDDLE) {
			/* (closing the window: cog closes a popup on top first, as Ctrl+W does) */
			char cmd[64];
			snprintf(cmd, sizeof cmd, "[con_id=%lld] kill", (long long)b->model.tabs[i].con);
			send_command(b, cmd, "a middle click");
		}
		/* (a right click does nothing yet) */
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
	while (!b->quit) {
		if (b->need_refresh)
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
		int r = poll(fds, b->ino_fd >= 0 ? 3 : 2, b->need_draw ? 50 : WAIT_MS);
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
