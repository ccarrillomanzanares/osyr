/* --screen and --list-windows: sway's own capture protocols, no portal and no PipeWire (VIDEO-CALLS-PLAN 8.2, V-D6).
 *
 * ext-image-copy-capture-v1 with an output source (ext-output-image-capture-source-manager-v1) or a window source
 * (ext-foreign-toplevel-image-capture-source-manager-v1, windows from ext-foreign-toplevel-list-v1), wl_shm
 * buffers; for the whole screen, wlr-screencopy-unstable-v1 when the ext protocols are missing. At most
 * 1920x1080 (shrunk by an integer factor), a fixed 5 fps: the last frame is sent again when nothing changed.
 *
 * Private windows (app ids osyr-secret, falken-passwords, osyr-call-video, osyr-call; V-D8): a window share of one is
 * refused (exit 3, also when a shared window takes such an app id later). A whole-screen share sends black frames
 * while a secret one (osyr-secret, falken-passwords; not the call's own windows, names.c) is mapped, captures nothing
 * meanwhile, and says so on stderr: {"ev":"private_window","on":true|false}; so does either share while a password is
 * shown in a terminal (--private-markers, names.c markers_on).
 * Without the toplevel list it cannot know, so it refuses (fail closed). */
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/timerfd.h>
#include <unistd.h>
#include <wayland-client.h>

#include "capture.h"
#include "ext-foreign-toplevel-list-v1-client-protocol.h"
#include "ext-image-capture-source-v1-client-protocol.h"
#include "ext-image-copy-capture-v1-client-protocol.h"
#include "wlr-screencopy-unstable-v1-client-protocol.h"

struct toplevel {
	struct wl_list link;
	struct ext_foreign_toplevel_handle_v1 *h;
	char *id, *title, *app_id;
	int closed;
};

struct shmbuf {
	struct wl_buffer *b;
	uint8_t *p;
	size_t size;
	int w, h, stride;
	uint32_t fmt;
};

static struct {
	struct wl_display *d;
	struct wl_registry *reg;
	struct wl_shm *shm;
	struct wl_output *output;
	struct ext_image_copy_capture_manager_v1 *icm;
	struct ext_output_image_capture_source_manager_v1 *osm;
	struct ext_foreign_toplevel_image_capture_source_manager_v1 *tsm;
	struct ext_foreign_toplevel_list_v1 *tl;
	struct zwlr_screencopy_manager_v1 *sc;
	uint32_t sc_ver;
	struct wl_list tops;
} W;

static struct {
	int use_ext;
	struct toplevel *win;
	/* ext-image-copy-capture */
	struct ext_image_capture_source_v1 *src;
	struct ext_image_copy_capture_session_v1 *sess;
	uint32_t pw, ph, pfmt;
	int pfmt_ok, sess_ready, full_damage;
	struct ext_image_copy_capture_frame_v1 *frame;
	/* wlr-screencopy */
	struct zwlr_screencopy_frame_v1 *wframe;
	uint32_t wfmt, ww, wh, wstride;
	int wfmt_ok, wcopied, y_invert, failures;
	/* both */
	struct shmbuf buf;
	int pending;
	unsigned pending_epoch, epoch;
	struct i420 latest, black;
	int have_latest, private_on, stopped, rc;
	unsigned frames, captured;
} C;

/* --- shm buffers ------------------------------------------------------------------------------------------------ */

static int fmt_ok(uint32_t f)
{
	return f == WL_SHM_FORMAT_XRGB8888 || f == WL_SHM_FORMAT_ARGB8888 || f == WL_SHM_FORMAT_XBGR8888 ||
	       f == WL_SHM_FORMAT_ABGR8888;
}

static int fmt_rgb_order(uint32_t f) { return f == WL_SHM_FORMAT_XBGR8888 || f == WL_SHM_FORMAT_ABGR8888; }

static void buf_free(struct shmbuf *b)
{
	if (b->b)
		wl_buffer_destroy(b->b);
	if (b->p)
		munmap(b->p, b->size);
	memset(b, 0, sizeof *b);
}

static int buf_make(struct shmbuf *b, int w, int h, int stride, uint32_t fmt)
{
	buf_free(b);
	if (w < 2 || h < 2 || w > 16384 || h > 16384 || stride < w * 4)
		return -1;
	size_t size = (size_t)stride * h;
	int fd = memfd_create("osyr-call-capture", MFD_CLOEXEC);
	if (fd < 0)
		return -1;
	if (ftruncate(fd, (off_t)size) < 0) {
		close(fd);
		return -1;
	}
	void *p = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	if (p == MAP_FAILED) {
		close(fd);
		return -1;
	}
	struct wl_shm_pool *pool = wl_shm_create_pool(W.shm, fd, (int32_t)size);
	b->b = wl_shm_pool_create_buffer(pool, 0, w, h, stride, fmt);
	wl_shm_pool_destroy(pool);
	close(fd);
	b->p = p;
	b->size = size;
	b->w = w;
	b->h = h;
	b->stride = stride;
	b->fmt = fmt;
	return 0;
}

/* the captured buffer to C.latest (shrunk to fit 1920x1080, even sizes) */
static void convert_latest(int y_invert)
{
	struct shmbuf *b = &C.buf;
	int f = shrink_factor(b->w, b->h);
	int dw = (b->w / f) & ~1, dh = (b->h / f) & ~1;
	if (dw < 2 || dh < 2)
		return;
	C.latest.w = dw;
	C.latest.h = dh;
	xrgb_to_i420(b->p, (size_t)b->stride, b->w, b->h, fmt_rgb_order(b->fmt), f, y_invert, &C.latest);
	C.have_latest = 1;
	C.captured++;
}

/* --- the toplevel list ------------------------------------------------------------------------------------------ */

static void set_str(char **dst, const char *s)
{
	free(*dst);
	*dst = strdup(s ? s : "");
}

static void tl_closed(void *data, struct ext_foreign_toplevel_handle_v1 *h)
{
	(void)h;
	((struct toplevel *)data)->closed = 1;
}
static void tl_done(void *data, struct ext_foreign_toplevel_handle_v1 *h) { (void)data; (void)h; }
static void tl_title(void *data, struct ext_foreign_toplevel_handle_v1 *h, const char *s)
{
	(void)h;
	set_str(&((struct toplevel *)data)->title, s);
}
static void tl_app_id(void *data, struct ext_foreign_toplevel_handle_v1 *h, const char *s)
{
	(void)h;
	set_str(&((struct toplevel *)data)->app_id, s);
}
static void tl_identifier(void *data, struct ext_foreign_toplevel_handle_v1 *h, const char *s)
{
	(void)h;
	set_str(&((struct toplevel *)data)->id, s);
}

static const struct ext_foreign_toplevel_handle_v1_listener tl_handle_l = {
	.closed = tl_closed, .done = tl_done, .title = tl_title, .app_id = tl_app_id, .identifier = tl_identifier,
};

static void tl_toplevel(void *data, struct ext_foreign_toplevel_list_v1 *l, struct ext_foreign_toplevel_handle_v1 *h)
{
	(void)data;
	(void)l;
	struct toplevel *t = calloc(1, sizeof *t);
	if (!t) {
		ext_foreign_toplevel_handle_v1_destroy(h);
		return;
	}
	t->h = h;
	wl_list_insert(W.tops.prev, &t->link);
	ext_foreign_toplevel_handle_v1_add_listener(h, &tl_handle_l, t);
}
static void tl_finished(void *data, struct ext_foreign_toplevel_list_v1 *l) { (void)data; (void)l; }
static const struct ext_foreign_toplevel_list_v1_listener tl_l = {.toplevel = tl_toplevel, .finished = tl_finished};

static int any_private(void)
{
	struct toplevel *t;
	wl_list_for_each(t, &W.tops, link)
		if (!t->closed && app_id_blacks_screen(t->app_id))
			return 1;
	return 0;
}

/* --- registry --------------------------------------------------------------------------------------------------- */

static void reg_global(void *data, struct wl_registry *r, uint32_t name, const char *iface, uint32_t ver)
{
	(void)data;
	if (!strcmp(iface, wl_shm_interface.name))
		W.shm = wl_registry_bind(r, name, &wl_shm_interface, 1);
	else if (!strcmp(iface, wl_output_interface.name) && !W.output)
		W.output = wl_registry_bind(r, name, &wl_output_interface, 1);
	else if (!strcmp(iface, ext_image_copy_capture_manager_v1_interface.name))
		W.icm = wl_registry_bind(r, name, &ext_image_copy_capture_manager_v1_interface, 1);
	else if (!strcmp(iface, ext_output_image_capture_source_manager_v1_interface.name))
		W.osm = wl_registry_bind(r, name, &ext_output_image_capture_source_manager_v1_interface, 1);
	else if (!strcmp(iface, ext_foreign_toplevel_image_capture_source_manager_v1_interface.name))
		W.tsm = wl_registry_bind(r, name, &ext_foreign_toplevel_image_capture_source_manager_v1_interface, 1);
	else if (!strcmp(iface, ext_foreign_toplevel_list_v1_interface.name)) {
		W.tl = wl_registry_bind(r, name, &ext_foreign_toplevel_list_v1_interface, 1);
		ext_foreign_toplevel_list_v1_add_listener(W.tl, &tl_l, NULL);
	} else if (!strcmp(iface, zwlr_screencopy_manager_v1_interface.name)) {
		W.sc_ver = ver < 3 ? ver : 3;
		W.sc = wl_registry_bind(r, name, &zwlr_screencopy_manager_v1_interface, W.sc_ver);
	}
}
static void reg_remove(void *data, struct wl_registry *r, uint32_t name) { (void)data; (void)r; (void)name; }
static const struct wl_registry_listener reg_l = {.global = reg_global, .global_remove = reg_remove};

static int connect_wayland(void)
{
	wl_list_init(&W.tops);
	W.d = wl_display_connect(NULL);
	if (!W.d) {
		ev("{\"ev\":\"error\",\"why\":\"no compositor\"}");
		return -1;
	}
	W.reg = wl_display_get_registry(W.d);
	wl_registry_add_listener(W.reg, &reg_l, NULL);
	/* the globals, then the toplevels and their first state (identifier, title, app id) */
	if (wl_display_roundtrip(W.d) < 0 || (W.tl && (wl_display_roundtrip(W.d) < 0 || wl_display_roundtrip(W.d) < 0))) {
		ev("{\"ev\":\"error\",\"why\":\"compositor\"}");
		return -1;
	}
	return 0;
}

/* --- --list-windows --------------------------------------------------------------------------------------------- */

/* a JSON string: quotes, backslashes and control characters escaped; invalid UTF-8 replaced with U+FFFD */
static void json_str(FILE *f, const char *s)
{
	const unsigned char *p = (const unsigned char *)(s ? s : "");
	fputc('"', f);
	while (*p) {
		unsigned c = *p;
		if (c == '"' || c == '\\') {
			fputc('\\', f);
			fputc((int)c, f);
			p++;
		} else if (c < 0x20 || c == 0x7f) {
			fprintf(f, "\\u%04x", c);
			p++;
		} else if (c < 0x80) {
			fputc((int)c, f);
			p++;
		} else {
			int n = c >= 0xf0 && c <= 0xf4 ? 4 : c >= 0xe0 ? 3 : c >= 0xc2 && c <= 0xdf ? 2 : 0;
			int good = n > 0;
			for (int i = 1; good && i < n; i++)
				good = (p[i] & 0xc0) == 0x80;
			if (good && n == 3 && ((c == 0xe0 && p[1] < 0xa0) || (c == 0xed && p[1] >= 0xa0)))
				good = 0;
			if (good && n == 4 && ((c == 0xf0 && p[1] < 0x90) || (c == 0xf4 && p[1] >= 0x90)))
				good = 0;
			if (good) {
				fwrite(p, 1, (size_t)n, f);
				p += n;
			} else {
				fputs("\\ufffd", f);
				p++;
			}
		}
	}
	fputc('"', f);
}

int screen_list(void)
{
	if (connect_wayland() < 0)
		return EXIT_WAYLAND;
	if (!W.tl) {
		ev("{\"ev\":\"error\",\"why\":\"no toplevel list\"}");
		return EXIT_WAYLAND;
	}
	struct toplevel *t;
	wl_list_for_each(t, &W.tops, link) {
		/* private windows are never offered: the picker cannot show what is not listed */
		if (t->closed || !t->id || app_id_private(t->app_id))
			continue;
		fputs("{\"id\":", stdout);
		json_str(stdout, t->id);
		fputs(",\"title\":", stdout);
		json_str(stdout, t->title);
		fputs(",\"app_id\":", stdout);
		json_str(stdout, t->app_id);
		fputs("}\n", stdout);
	}
	fflush(stdout);
	return EXIT_OK;
}

/* --- ext-image-copy-capture ------------------------------------------------------------------------------------- */

static void fr_transform(void *d, struct ext_image_copy_capture_frame_v1 *f, uint32_t t) { (void)d; (void)f; (void)t; }
static void fr_damage(void *d, struct ext_image_copy_capture_frame_v1 *f, int32_t x, int32_t y, int32_t w, int32_t h)
{
	(void)d; (void)f; (void)x; (void)y; (void)w; (void)h;
}
static void fr_ptime(void *d, struct ext_image_copy_capture_frame_v1 *f, uint32_t a, uint32_t b, uint32_t c)
{
	(void)d; (void)f; (void)a; (void)b; (void)c;
}
static void fr_ready(void *d, struct ext_image_copy_capture_frame_v1 *f)
{
	(void)d;
	ext_image_copy_capture_frame_v1_destroy(f);
	C.frame = NULL;
	C.pending = 0;
	/* captured while a private window was (or became) mapped: dropped, never sent */
	if (!C.private_on && C.pending_epoch == C.epoch)
		convert_latest(0);
}
static void fr_failed(void *d, struct ext_image_copy_capture_frame_v1 *f, uint32_t reason)
{
	(void)d;
	ext_image_copy_capture_frame_v1_destroy(f);
	C.frame = NULL;
	C.pending = 0;
	if (reason == EXT_IMAGE_COPY_CAPTURE_FRAME_V1_FAILURE_REASON_STOPPED) {
		C.stopped = 1;
		ev("{\"ev\":\"source_stopped\"}");
	} else if (reason == EXT_IMAGE_COPY_CAPTURE_FRAME_V1_FAILURE_REASON_BUFFER_CONSTRAINTS) {
		C.full_damage = 1; /* new constraints follow, then done */
	} else if (++C.failures > 25) {
		C.stopped = 1;
		C.rc = EXIT_WAYLAND;
		ev("{\"ev\":\"error\",\"why\":\"capture failed\"}");
	}
}
static const struct ext_image_copy_capture_frame_v1_listener fr_l = {
	.transform = fr_transform, .damage = fr_damage, .presentation_time = fr_ptime, .ready = fr_ready,
	.failed = fr_failed,
};

static void se_size(void *d, struct ext_image_copy_capture_session_v1 *s, uint32_t w, uint32_t h)
{
	(void)d; (void)s;
	C.pw = w;
	C.ph = h;
}
static void se_shm(void *d, struct ext_image_copy_capture_session_v1 *s, uint32_t fmt)
{
	(void)d; (void)s;
	if (fmt_ok(fmt) && (!C.pfmt_ok || fmt == WL_SHM_FORMAT_XRGB8888)) {
		C.pfmt = fmt;
		C.pfmt_ok = 1;
	}
}
static void se_dev(void *d, struct ext_image_copy_capture_session_v1 *s, struct wl_array *a) { (void)d; (void)s; (void)a; }
static void se_dfmt(void *d, struct ext_image_copy_capture_session_v1 *s, uint32_t f, struct wl_array *m)
{
	(void)d; (void)s; (void)f; (void)m;
}
static void se_done(void *d, struct ext_image_copy_capture_session_v1 *s)
{
	(void)d; (void)s;
	if (!C.pfmt_ok) {
		C.stopped = 1;
		C.rc = EXIT_WAYLAND;
		ev("{\"ev\":\"error\",\"why\":\"no shm format\"}");
		return;
	}
	if (!C.buf.b || C.buf.w != (int)C.pw || C.buf.h != (int)C.ph || C.buf.fmt != C.pfmt) {
		if (C.frame) {
			ext_image_copy_capture_frame_v1_destroy(C.frame);
			C.frame = NULL;
			C.pending = 0;
		}
		if (buf_make(&C.buf, (int)C.pw, (int)C.ph, (int)C.pw * 4, C.pfmt) < 0) {
			C.stopped = 1;
			C.rc = EXIT_WAYLAND;
			ev("{\"ev\":\"error\",\"why\":\"buffer\"}");
			return;
		}
		C.full_damage = 1;
	}
	C.pfmt_ok = 0;
	C.sess_ready = 1;
}
static void se_stopped(void *d, struct ext_image_copy_capture_session_v1 *s)
{
	(void)d; (void)s;
	C.stopped = 1;
	ev("{\"ev\":\"source_stopped\"}");
}
static const struct ext_image_copy_capture_session_v1_listener se_l = {
	.buffer_size = se_size, .shm_format = se_shm, .dmabuf_device = se_dev, .dmabuf_format = se_dfmt,
	.done = se_done, .stopped = se_stopped,
};

static void ext_request(void)
{
	C.frame = ext_image_copy_capture_session_v1_create_frame(C.sess);
	ext_image_copy_capture_frame_v1_add_listener(C.frame, &fr_l, NULL);
	ext_image_copy_capture_frame_v1_attach_buffer(C.frame, C.buf.b);
	/* the buffer is never written here: after the first copy only what changed needs copying */
	if (C.full_damage)
		ext_image_copy_capture_frame_v1_damage_buffer(C.frame, 0, 0, C.buf.w, C.buf.h);
	C.full_damage = 0;
	ext_image_copy_capture_frame_v1_capture(C.frame);
	C.pending = 1;
	C.pending_epoch = C.epoch;
}

/* A fresh session: its first frame is the whole source at once. After a pause for privacy nothing on screen may
 * change (a password shown in a terminal elsewhere, then closed), and a session copies only on new damage: without
 * this the share would stay black. */
static void ext_restart(void)
{
	if (C.frame) {
		ext_image_copy_capture_frame_v1_destroy(C.frame);
		C.frame = NULL;
	}
	if (C.sess)
		ext_image_copy_capture_session_v1_destroy(C.sess);
	C.pending = 0;
	C.sess_ready = 0;
	C.pfmt_ok = 0;
	C.full_damage = 1;
	C.sess = ext_image_copy_capture_manager_v1_create_session(W.icm, C.src,
								   EXT_IMAGE_COPY_CAPTURE_MANAGER_V1_OPTIONS_PAINT_CURSORS);
	ext_image_copy_capture_session_v1_add_listener(C.sess, &se_l, NULL);
}

/* --- wlr-screencopy (the whole screen only) --------------------------------------------------------------------- */

static void wl_do_copy(struct zwlr_screencopy_frame_v1 *f)
{
	if (C.wcopied || !C.wfmt_ok)
		return;
	if (!C.buf.b || C.buf.w != (int)C.ww || C.buf.h != (int)C.wh || C.buf.stride != (int)C.wstride ||
	    C.buf.fmt != C.wfmt) {
		if (buf_make(&C.buf, (int)C.ww, (int)C.wh, (int)C.wstride, C.wfmt) < 0) {
			C.stopped = 1;
			C.rc = EXIT_WAYLAND;
			ev("{\"ev\":\"error\",\"why\":\"buffer\"}");
			return;
		}
	}
	zwlr_screencopy_frame_v1_copy(f, C.buf.b);
	C.wcopied = 1;
}
static void sc_buffer(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t fmt, uint32_t w, uint32_t h, uint32_t stride)
{
	(void)d;
	if (fmt_ok(fmt) && !C.wfmt_ok) {
		C.wfmt = fmt;
		C.ww = w;
		C.wh = h;
		C.wstride = stride;
		C.wfmt_ok = 1;
	}
	if (W.sc_ver < 3)
		wl_do_copy(f);
}
static void sc_flags(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t flags)
{
	(void)d; (void)f;
	C.y_invert = !!(flags & ZWLR_SCREENCOPY_FRAME_V1_FLAGS_Y_INVERT);
}
static void sc_ready(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t a, uint32_t b, uint32_t c)
{
	(void)d; (void)a; (void)b; (void)c;
	zwlr_screencopy_frame_v1_destroy(f);
	C.wframe = NULL;
	C.pending = 0;
	C.failures = 0;
	if (!C.private_on && C.pending_epoch == C.epoch)
		convert_latest(C.y_invert);
}
static void sc_failed(void *d, struct zwlr_screencopy_frame_v1 *f)
{
	(void)d;
	zwlr_screencopy_frame_v1_destroy(f);
	C.wframe = NULL;
	C.pending = 0;
	if (++C.failures > 25) {
		C.stopped = 1;
		C.rc = EXIT_WAYLAND;
		ev("{\"ev\":\"error\",\"why\":\"capture failed\"}");
	}
}
static void sc_damage(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t x, uint32_t y, uint32_t w, uint32_t h)
{
	(void)d; (void)f; (void)x; (void)y; (void)w; (void)h;
}
static void sc_dmabuf(void *d, struct zwlr_screencopy_frame_v1 *f, uint32_t fmt, uint32_t w, uint32_t h)
{
	(void)d; (void)f; (void)fmt; (void)w; (void)h;
}
static void sc_done(void *d, struct zwlr_screencopy_frame_v1 *f)
{
	(void)d;
	if (!C.wfmt_ok) {
		zwlr_screencopy_frame_v1_destroy(f);
		C.wframe = NULL;
		C.pending = 0;
		C.stopped = 1;
		C.rc = EXIT_WAYLAND;
		ev("{\"ev\":\"error\",\"why\":\"no shm format\"}");
		return;
	}
	wl_do_copy(f);
}
static const struct zwlr_screencopy_frame_v1_listener sc_l = {
	.buffer = sc_buffer, .flags = sc_flags, .ready = sc_ready, .failed = sc_failed, .damage = sc_damage,
	.linux_dmabuf = sc_dmabuf, .buffer_done = sc_done,
};

static void wlr_request(void)
{
	C.wfmt_ok = 0;
	C.wcopied = 0;
	C.y_invert = 0;
	C.wframe = zwlr_screencopy_manager_v1_capture_output(W.sc, 1, W.output);
	zwlr_screencopy_frame_v1_add_listener(C.wframe, &sc_l, NULL);
	C.pending = 1;
	C.pending_epoch = C.epoch;
}

/* --- the 5 fps clock -------------------------------------------------------------------------------------------- */

static int send_black(void)
{
	int w = CAMERA_W, h = CAMERA_H;
	if (C.latest.w) {
		w = C.latest.w;
		h = C.latest.h;
	} else if (C.buf.w) {
		int f = shrink_factor(C.buf.w, C.buf.h);
		w = (C.buf.w / f) & ~1;
		h = (C.buf.h / f) & ~1;
	}
	C.black.w = w;
	C.black.h = h;
	i420_black(&C.black);
	return write_frame(&C.black);
}

static void tick(void)
{
	if (C.win) {
		if (C.win->closed) {
			ev("{\"ev\":\"window_closed\"}");
			C.stopped = 1;
			return;
		}
		if (app_id_private(C.win->app_id)) {
			ev("{\"ev\":\"error\",\"why\":\"private window\"}");
			send_black();
			C.stopped = 1;
			C.rc = EXIT_PRIVATE;
			return;
		}
	}
	{
		/* black while a secret window is mapped (whole screen) or a password is shown in a terminal (both:
		 * which terminal is not known) */
		int p = (!C.win && any_private()) || markers_on(g_markers_dir);
		if (p != C.private_on) {
			C.private_on = p;
			C.epoch++;
			C.have_latest = 0; /* after a private window: black until a fresh capture arrives */
			ev("{\"ev\":\"private_window\",\"on\":%s}", p ? "true" : "false");
			if (!p && C.use_ext && C.sess)
				ext_restart(); /* (that fresh capture, even when nothing on screen changes) */
		}
	}
	/* the fixed rate: the last capture again, or black (a private window, or one just gone and no fresh
	 * capture yet); nothing only before the first capture */
	int sent = 0, w = 0;
	if (C.private_on || (!C.have_latest && C.frames)) {
		w = send_black();
		sent = 1;
	} else if (C.have_latest) {
		w = write_frame(&C.latest);
		sent = 1;
	}
	if (w < 0) {
		C.stopped = 1; /* the reader is gone */
		return;
	}
	C.frames += (unsigned)sent;
	if (C.pending || C.private_on)
		return; /* nothing is captured while a private window is mapped */
	if (C.use_ext) {
		if (C.sess_ready)
			ext_request();
	} else
		wlr_request();
}

int screen_run(const char *spec)
{
	if (connect_wayland() < 0)
		return EXIT_WAYLAND;
	int window = !strncmp(spec, "window:", 7);
	if (!W.shm || !W.tl) {
		/* without the toplevel list no private window can be seen: refuse rather than risk one */
		ev("{\"ev\":\"error\",\"why\":\"%s\"}", !W.shm ? "no shm" : "no toplevel list");
		return EXIT_WAYLAND;
	}
	if (window) {
		const char *id = spec + 7;
		struct toplevel *t;
		wl_list_for_each(t, &W.tops, link)
			if (!t->closed && t->id && !strcmp(t->id, id))
				C.win = t;
		if (!C.win) {
			ev("{\"ev\":\"error\",\"why\":\"no such window\"}");
			return EXIT_SOURCE;
		}
		if (app_id_private(C.win->app_id)) {
			ev("{\"ev\":\"error\",\"why\":\"private window\"}");
			return EXIT_PRIVATE;
		}
		if (!W.icm || !W.tsm) {
			ev("{\"ev\":\"error\",\"why\":\"no window capture\"}");
			return EXIT_WAYLAND;
		}
		C.use_ext = 1;
		C.src = ext_foreign_toplevel_image_capture_source_manager_v1_create_source(W.tsm, C.win->h);
	} else {
		if (!W.output) {
			ev("{\"ev\":\"error\",\"why\":\"no output\"}");
			return EXIT_WAYLAND;
		}
		if (W.icm && W.osm && !g_force_screencopy) {
			C.use_ext = 1;
			C.src = ext_output_image_capture_source_manager_v1_create_source(W.osm, W.output);
		} else if (W.sc && W.sc_ver >= 2) {
			C.use_ext = 0;
		} else {
			ev("{\"ev\":\"error\",\"why\":\"no screen capture\"}");
			return EXIT_WAYLAND;
		}
	}
	if (C.use_ext) {
		C.sess = ext_image_copy_capture_manager_v1_create_session(
			W.icm, C.src, EXT_IMAGE_COPY_CAPTURE_MANAGER_V1_OPTIONS_PAINT_CURSORS);
		ext_image_copy_capture_session_v1_add_listener(C.sess, &se_l, NULL);
	}
	C.latest.buf = malloc(i420_size(FRAME_MAX_W, FRAME_MAX_H));
	C.black.buf = malloc(i420_size(FRAME_MAX_W, FRAME_MAX_H));
	int tfd = timerfd_create(CLOCK_MONOTONIC, TFD_CLOEXEC);
	if (!C.latest.buf || !C.black.buf || tfd < 0)
		return EXIT_SOURCE;
	struct itimerspec its = {.it_interval = {0, 1000000000L / SCREEN_FPS}, .it_value = {0, 1000000}};
	timerfd_settime(tfd, 0, &its, NULL);
	ev("{\"ev\":\"opened\",\"source\":\"%s\",\"protocol\":\"%s\"}", window ? "window" : "screen",
	   C.use_ext ? "ext-image-copy-capture" : "wlr-screencopy");

	int fd = wl_display_get_fd(W.d);
	while (!g_stop && !C.stopped) {
		while (wl_display_prepare_read(W.d) != 0) {
			if (wl_display_dispatch_pending(W.d) < 0) {
				C.rc = EXIT_WAYLAND;
				goto out;
			}
		}
		wl_display_flush(W.d);
		struct pollfd pf[3] = {{.fd = fd, .events = POLLIN}, {.fd = 0, .events = POLLIN}, {.fd = tfd, .events = POLLIN}};
		int pr = poll(pf, 3, 1000);
		if (pr > 0 && (pf[0].revents & POLLIN)) {
			if (wl_display_read_events(W.d) < 0) {
				C.rc = EXIT_WAYLAND;
				break;
			}
		} else
			wl_display_cancel_read(W.d);
		if (pr > 0 && (pf[0].revents & (POLLERR | POLLHUP))) {
			ev("{\"ev\":\"error\",\"why\":\"compositor gone\"}");
			C.rc = EXIT_WAYLAND;
			break;
		}
		if (wl_display_dispatch_pending(W.d) < 0) {
			ev("{\"ev\":\"error\",\"why\":\"protocol\"}");
			C.rc = EXIT_WAYLAND;
			break;
		}
		if (pr > 0 && (pf[1].revents & (POLLIN | POLLHUP | POLLERR)) && stdin_closed(0))
			break;
		if (pr > 0 && (pf[2].revents & POLLIN)) {
			uint64_t n;
			if (read(tfd, &n, sizeof n) == sizeof n)
				tick();
		}
	}
out:
	ev("{\"ev\":\"closed\",\"source\":\"%s\",\"frames\":%u,\"captured\":%u}", window ? "window" : "screen",
	   C.frames, C.captured);
	close(tfd);
	if (C.frame)
		ext_image_copy_capture_frame_v1_destroy(C.frame);
	if (C.wframe)
		zwlr_screencopy_frame_v1_destroy(C.wframe);
	if (C.sess)
		ext_image_copy_capture_session_v1_destroy(C.sess);
	if (C.src)
		ext_image_capture_source_v1_destroy(C.src);
	buf_free(&C.buf);
	wl_display_flush(W.d);
	wl_display_disconnect(W.d);
	return C.rc;
}
