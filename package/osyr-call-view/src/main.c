/* osyr-call-view — the video window of OSYR's private calls (docs/VIDEO-CALLS-PLAN.md 8.2).
 *
 *   osyr-call-view --title "Call" [--layout side|big]      VP8 frames on stdin, from osyr-call-rtc
 *   osyr-call-view --stats [N]                              no window: decodes stdin, one JSON line per track every N
 *                                                           pictures (tests)
 *   osyr-call-view --selftest-sandbox | --selftest-confine  installs the filter (and the rest), tries what it forbids
 *
 * Stdin, per record: u8 track (1 camera, 2 screen), u32le length (at most 4 MiB), one opened VP8 frame, still
 * encoded (reader.h); length 0 removes that track's tile. The key-holding helper never decodes the other side's
 * video: this process does, with libvpx (VP8 only, one thread), and it is the one confined for it. A key frame's
 * picture size is checked before libvpx sees it, and every decoded picture after (even, at most 1920x1080). A frame
 * libvpx refuses, a corrupt or out-of-bounds picture: dropped, and that track waits for its next key frame (asked
 * for with {"ev":"need_key","track":N} on stdout, at most once a second); garbage never ends the viewer. A framing
 * violation does (a bad track, a length above 4 MiB, a short read at the end): exit 2.
 *
 * A Wayland window (xdg-shell, app id osyr-call-video: never captured, and the assistant's look refuses while it
 * exists) with the camera tile and the screen tile side by side, or the screen big and the camera small (--layout
 * big; a click switches), scaled to the window and letterboxed, wl_shm ARGB8888.
 *
 * Confinement (sandbox.c, confine.c), all before the first byte of stdin is read: no network (seccomp: socket() only
 * for AF_UNIX, the Wayland socket; an empty network namespace when allowed), no_new_privs, no core dump, few
 * descriptors, a bounded address space, no new process; then, once the Wayland socket is connected, a Landlock
 * domain with no file system access at all (not $HOME, not /etc, not /dev). A kernel without Landlock: said on
 * stderr ({"ev":"sandbox","landlock":0}) and it goes on under the rest. It holds no key and opens no camera. It
 * never waits for the compositor: when both buffers are busy the picture is not drawn (the next one is). Exit 0 on
 * stdin EOF or when the window is closed. */
#include <errno.h>
#include <linux/input-event-codes.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <vpx/vp8dx.h>
#include <vpx/vpx_decoder.h>
#include <wayland-client.h>

#include "confine.h"
#include "reader.h"
#include "sandbox.h"
#include "xdg-shell-client-protocol.h"

enum { EXIT_OK = 0, EXIT_INPUT = 2, EXIT_USAGE = 3, EXIT_WAYLAND = 6, EXIT_SANDBOX = 7 };

#define WIN_MAX_W 3840
#define WIN_MAX_H 2160
#define CHUNK (256 * 1024)

struct tile {
	int on, w, h;
	uint8_t *buf;
};

struct slot {
	struct wl_buffer *b;
	uint32_t *p;
	size_t size;
	int w, h, busy;
};

static struct {
	struct wl_display *d;
	struct wl_compositor *comp;
	struct wl_shm *shm;
	struct xdg_wm_base *wm;
	struct wl_seat *seat;
	struct wl_pointer *pointer;
	struct wl_surface *surf;
	struct xdg_surface *xsurf;
	struct xdg_toplevel *top;
	int configured, width, height, pending_w, pending_h, closed, dirty, big;
	struct slot slot[2];
	struct tile tile[3]; /* [1] camera, [2] screen */
	unsigned drawn, skipped;
} V = {.width = 960, .height = 540};

static void ev(const char *s)
{
	ssize_t w = write(2, s, strlen(s));
	(void)w;
}

/* --- decoding --------------------------------------------------------------------------------------------------- */

static struct dec {
	vpx_codec_ctx_t c;
	int have, need_key, asked;
	unsigned in, decoded, dropped;
	time_t asked_at;
} D[3];
static int stats_mode;

static void dec_reset(struct dec *d)
{
	if (d->have)
		vpx_codec_destroy(&d->c);
	d->have = 0;
	d->need_key = 1;
}

/* the track waits for a key frame: asks for one (through OSYR's Python, which asks the other side), at most once a
 * second */
static void want_key(int t)
{
	struct dec *d = &D[t];
	d->need_key = 1;
	time_t now = time(NULL);
	if (stats_mode || (d->asked && now - d->asked_at < 1))
		return;
	d->asked = 1;
	d->asked_at = now;
	printf("{\"ev\":\"need_key\",\"track\":%d}\n", t);
	fflush(stdout);
}

/* RFC 6386 9.1: a key frame's start code and picture size, before libvpx allocates anything for it */
static int key_header_ok(const uint8_t *b, size_t n)
{
	if (n < 10 || b[3] != 0x9d || b[4] != 0x01 || b[5] != 0x2a)
		return 0;
	unsigned w = (b[6] | b[7] << 8) & 0x3fff, h = (b[8] | b[9] << 8) & 0x3fff;
	return w >= 2 && h >= 2 && w <= VIEW_MAX_W && h <= VIEW_MAX_H;
}

/* One frame of track t; a picture that comes out goes to tile (I420, packed). 1 when there is a new picture. */
static int decode(int t, const uint8_t *b, size_t n, struct tile *tile)
{
	struct dec *d = &D[t];
	d->in++;
	int key = n > 0 && !(b[0] & 1);
	if (d->need_key && !key) {
		d->dropped++;
		want_key(t);
		return 0;
	}
	if (key && !key_header_ok(b, n)) {
		d->dropped++;
		want_key(t);
		return 0;
	}
	if (!d->have) {
		vpx_codec_dec_cfg_t cfg = {.threads = 1, .w = 0, .h = 0};
		if (vpx_codec_dec_init(&d->c, vpx_codec_vp8_dx(), &cfg, 0) != VPX_CODEC_OK) {
			d->dropped++;
			return 0;
		}
		d->have = 1;
	}
	if (vpx_codec_decode(&d->c, b, (unsigned)n, NULL, 0) != VPX_CODEC_OK) {
		d->dropped++;
		dec_reset(d);
		want_key(t);
		return 0;
	}
	int corrupt = 0;
	if (vpx_codec_control(&d->c, VP8D_GET_FRAME_CORRUPTED, &corrupt) == VPX_CODEC_OK && corrupt) {
		d->dropped++;
		dec_reset(d);
		want_key(t);
		return 0;
	}
	if (key) {
		d->need_key = 0;
		d->asked = 0;
	}
	int got = 0;
	vpx_codec_iter_t it = NULL;
	vpx_image_t *img;
	while ((img = vpx_codec_get_frame(&d->c, &it))) {
		unsigned w = img->d_w, h = img->d_h;
		if (img->fmt != VPX_IMG_FMT_I420 || w < 2 || h < 2 || (w & 1) || (h & 1) || w > VIEW_MAX_W ||
		    h > VIEW_MAX_H) {
			d->dropped++;
			dec_reset(d);
			want_key(t);
			return 0;
		}
		uint8_t *o = tile->buf;
		for (int p = 0; p < 3; p++) {
			unsigned pw = p ? w / 2 : w, ph = p ? h / 2 : h;
			for (unsigned y = 0; y < ph; y++, o += pw)
				memcpy(o, img->planes[p] + (size_t)y * img->stride[p], pw);
		}
		tile->w = (int)w;
		tile->h = (int)h;
		tile->on = 1;
		got = 1;
	}
	if (got)
		d->decoded++;
	return got;
}

/* --stats: the means of a tile's planes */
static void print_stats(int t, const struct tile *tile, int end)
{
	double m[3] = {0, 0, 0};
	if (tile->on) {
		size_t ys = (size_t)tile->w * tile->h, cs = ys / 4;
		const uint8_t *b = tile->buf;
		uint64_t s[3] = {0, 0, 0};
		for (size_t i = 0; i < ys; i++)
			s[0] += b[i];
		for (size_t i = 0; i < cs; i++) {
			s[1] += b[ys + i];
			s[2] += b[ys + cs + i];
		}
		m[0] = (double)s[0] / ys;
		m[1] = (double)s[1] / cs;
		m[2] = (double)s[2] / cs;
	}
	printf("{\"track\":%d,\"frames\":%u,\"w\":%d,\"h\":%d,\"yuv\":[%.0f,%.0f,%.0f],\"dropped\":%u,\"in\":%u%s}\n", t,
	       D[t].decoded, tile->on ? tile->w : 0, tile->on ? tile->h : 0, m[0], m[1], m[2], D[t].dropped, D[t].in,
	       end ? ",\"end\":true" : "");
	fflush(stdout);
}

/* One record from the reader: decode it, or remove the tile (length 0). */
static void take(int t, const uint8_t *b, size_t n)
{
	struct tile *tile = &V.tile[t];
	if (!n) {
		dec_reset(&D[t]);
		D[t].asked = 0;
		tile->on = 0;
		V.dirty = 1;
		return;
	}
	if (decode(t, b, n, tile))
		V.dirty = 1;
}

/* --- drawing ---------------------------------------------------------------------------------------------------- */

static inline uint8_t clamp8(int x) { return x < 0 ? 0 : x > 255 ? 255 : (uint8_t)x; }

/* the tile letterboxed in (rx, ry, rw, rh) of the w x h picture px (stride in pixels) */
static void draw_tile(uint32_t *px, int stride, const struct tile *t, int rx, int ry, int rw, int rh)
{
	if (!t->on || rw < 2 || rh < 2)
		return;
	int dw = rw, dh = (int)((long long)rw * t->h / t->w);
	if (dh > rh) {
		dh = rh;
		dw = (int)((long long)rh * t->w / t->h);
	}
	if (dw < 1 || dh < 1)
		return;
	int ox = rx + (rw - dw) / 2, oy = ry + (rh - dh) / 2;
	static int sx[WIN_MAX_W];
	for (int x = 0; x < dw; x++)
		sx[x] = (int)((long long)x * t->w / dw);
	const uint8_t *Y = t->buf, *U = Y + (size_t)t->w * t->h, *Vp = U + (size_t)(t->w / 2) * (t->h / 2);
	for (int y = 0; y < dh; y++) {
		int sy = (int)((long long)y * t->h / dh);
		const uint8_t *yr = Y + (size_t)sy * t->w, *ur = U + (size_t)(sy / 2) * (t->w / 2),
			      *vr = Vp + (size_t)(sy / 2) * (t->w / 2);
		uint32_t *out = px + (size_t)(oy + y) * stride + ox;
		for (int x = 0; x < dw; x++) {
			int s = sx[x];
			int c = 298 * (yr[s] - 16), d = ur[s / 2] - 128, e = vr[s / 2] - 128;
			int r = (c + 409 * e + 128) >> 8, g = (c - 100 * d - 208 * e + 128) >> 8,
			    b = (c + 516 * d + 128) >> 8;
			out[x] = 0xff000000u | (uint32_t)clamp8(r) << 16 | (uint32_t)clamp8(g) << 8 | clamp8(b);
		}
	}
}

static void render(uint32_t *px, int w, int h)
{
	for (size_t i = 0, n = (size_t)w * h; i < n; i++)
		px[i] = 0xff101010u;
	struct tile *cam = &V.tile[1], *scr = &V.tile[2];
	if (cam->on && scr->on) {
		if (V.big) {
			draw_tile(px, w, scr, 0, 0, w, h);
			int cw = w / 4, ch = h / 4, m = w / 64;
			draw_tile(px, w, cam, w - cw - m, h - ch - m, cw, ch);
		} else {
			draw_tile(px, w, cam, 0, 0, w / 2, h);
			draw_tile(px, w, scr, w / 2, 0, w - w / 2, h);
		}
	} else if (cam->on)
		draw_tile(px, w, cam, 0, 0, w, h);
	else if (scr->on)
		draw_tile(px, w, scr, 0, 0, w, h);
}

static void buf_release(void *data, struct wl_buffer *b)
{
	(void)b;
	((struct slot *)data)->busy = 0;
}
static const struct wl_buffer_listener buf_l = {.release = buf_release};

static void slot_free(struct slot *s)
{
	if (s->b)
		wl_buffer_destroy(s->b);
	if (s->p)
		munmap(s->p, s->size);
	memset(s, 0, sizeof *s);
}

static int slot_make(struct slot *s, int w, int h)
{
	slot_free(s);
	size_t size = (size_t)w * h * 4;
	int fd = memfd_create("osyr-call-view", MFD_CLOEXEC);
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
	struct wl_shm_pool *pool = wl_shm_create_pool(V.shm, fd, (int32_t)size);
	s->b = wl_shm_pool_create_buffer(pool, 0, w, h, w * 4, WL_SHM_FORMAT_ARGB8888);
	wl_shm_pool_destroy(pool);
	close(fd);
	wl_buffer_add_listener(s->b, &buf_l, s);
	s->p = p;
	s->size = size;
	s->w = w;
	s->h = h;
	return 0;
}

/* draws into a free buffer; with both busy the picture waits (never blocks on the compositor) */
static int draw(void)
{
	if (!V.configured || !V.dirty)
		return 0;
	struct slot *s = NULL;
	for (int i = 0; i < 2 && !s; i++)
		if (!V.slot[i].busy)
			s = &V.slot[i];
	if (!s) {
		V.skipped++;
		return 0;
	}
	if (!s->b || s->w != V.width || s->h != V.height)
		if (slot_make(s, V.width, V.height) < 0)
			return -1;
	render(s->p, s->w, s->h);
	wl_surface_attach(V.surf, s->b, 0, 0);
	wl_surface_damage_buffer(V.surf, 0, 0, s->w, s->h);
	wl_surface_commit(V.surf);
	s->busy = 1;
	V.dirty = 0;
	V.drawn++;
	return 0;
}

/* --- Wayland ---------------------------------------------------------------------------------------------------- */

static void wm_ping(void *d, struct xdg_wm_base *wm, uint32_t serial)
{
	(void)d;
	xdg_wm_base_pong(wm, serial);
}
static const struct xdg_wm_base_listener wm_l = {.ping = wm_ping};

static void xs_configure(void *d, struct xdg_surface *xs, uint32_t serial)
{
	(void)d;
	xdg_surface_ack_configure(xs, serial);
	if (V.pending_w > 0 && V.pending_h > 0) {
		V.width = V.pending_w > WIN_MAX_W ? WIN_MAX_W : V.pending_w;
		V.height = V.pending_h > WIN_MAX_H ? WIN_MAX_H : V.pending_h;
	}
	V.configured = 1;
	V.dirty = 1;
}
static const struct xdg_surface_listener xs_l = {.configure = xs_configure};

static void top_configure(void *d, struct xdg_toplevel *t, int32_t w, int32_t h, struct wl_array *states)
{
	(void)d; (void)t; (void)states;
	V.pending_w = w;
	V.pending_h = h;
}
static void top_close(void *d, struct xdg_toplevel *t)
{
	(void)d; (void)t;
	V.closed = 1;
}
static void top_bounds(void *d, struct xdg_toplevel *t, int32_t w, int32_t h) { (void)d; (void)t; (void)w; (void)h; }
static void top_caps(void *d, struct xdg_toplevel *t, struct wl_array *c) { (void)d; (void)t; (void)c; }
static const struct xdg_toplevel_listener top_l = {
	.configure = top_configure, .close = top_close, .configure_bounds = top_bounds, .wm_capabilities = top_caps,
};

static void p_enter(void *d, struct wl_pointer *p, uint32_t s, struct wl_surface *sf, wl_fixed_t x, wl_fixed_t y)
{
	(void)d; (void)p; (void)s; (void)sf; (void)x; (void)y;
}
static void p_leave(void *d, struct wl_pointer *p, uint32_t s, struct wl_surface *sf) { (void)d; (void)p; (void)s; (void)sf; }
static void p_motion(void *d, struct wl_pointer *p, uint32_t t, wl_fixed_t x, wl_fixed_t y)
{
	(void)d; (void)p; (void)t; (void)x; (void)y;
}
static void p_button(void *d, struct wl_pointer *p, uint32_t s, uint32_t t, uint32_t button, uint32_t state)
{
	(void)d; (void)p; (void)s; (void)t;
	if (button == BTN_LEFT && state == WL_POINTER_BUTTON_STATE_PRESSED) {
		V.big = !V.big; /* the layout: side by side, or the screen big and the camera small */
		V.dirty = 1;
	}
}
static void p_axis(void *d, struct wl_pointer *p, uint32_t t, uint32_t a, wl_fixed_t v) { (void)d; (void)p; (void)t; (void)a; (void)v; }
static const struct wl_pointer_listener p_l = {
	.enter = p_enter, .leave = p_leave, .motion = p_motion, .button = p_button, .axis = p_axis,
};

static void seat_caps(void *d, struct wl_seat *s, uint32_t caps)
{
	(void)d;
	if ((caps & WL_SEAT_CAPABILITY_POINTER) && !V.pointer) {
		V.pointer = wl_seat_get_pointer(s);
		wl_pointer_add_listener(V.pointer, &p_l, NULL);
	}
}
static void seat_name(void *d, struct wl_seat *s, const char *n) { (void)d; (void)s; (void)n; }
static const struct wl_seat_listener seat_l = {.capabilities = seat_caps, .name = seat_name};

static void reg_global(void *d, struct wl_registry *r, uint32_t name, const char *iface, uint32_t ver)
{
	(void)d;
	if (!strcmp(iface, wl_compositor_interface.name) && ver >= 4)
		V.comp = wl_registry_bind(r, name, &wl_compositor_interface, 4);
	else if (!strcmp(iface, wl_shm_interface.name))
		V.shm = wl_registry_bind(r, name, &wl_shm_interface, 1);
	else if (!strcmp(iface, xdg_wm_base_interface.name)) {
		V.wm = wl_registry_bind(r, name, &xdg_wm_base_interface, 1);
		xdg_wm_base_add_listener(V.wm, &wm_l, NULL);
	} else if (!strcmp(iface, wl_seat_interface.name) && !V.seat) {
		V.seat = wl_registry_bind(r, name, &wl_seat_interface, 1);
		wl_seat_add_listener(V.seat, &seat_l, NULL);
	}
}
static void reg_remove(void *d, struct wl_registry *r, uint32_t n) { (void)d; (void)r; (void)n; }
static const struct wl_registry_listener reg_l = {.global = reg_global, .global_remove = reg_remove};

/* --- main ------------------------------------------------------------------------------------------------------- */

/* Landlock (confine.c); without it in the kernel the viewer goes on under the rest, and says so. 0 = failed. */
static int landlock_on(void)
{
	int ll = confine_landlock();
	char line[64];
	snprintf(line, sizeof line, "{\"ev\":\"sandbox\",\"landlock\":%d}\n", ll);
	ev(line);
	if (ll < 0) {
		ev("{\"ev\":\"error\",\"why\":\"landlock\"}\n");
		return 0;
	}
	return 1;
}

/* --stats: stdin decoded, no window; a line per track every `every` pictures, at a stop and at the end */
static int stats_loop(struct reader *rd, uint8_t *chunk, unsigned every)
{
	if (!landlock_on())
		return EXIT_SANDBOX;
	int seen[3] = {0, 0, 0};
	for (;;) {
		ssize_t n = read(0, chunk, CHUNK);
		if (n < 0 && errno == EINTR)
			continue;
		if (n <= 0) {
			for (int t = 1; t <= 2; t++)
				if (seen[t])
					print_stats(t, &V.tile[t], 1);
			if (reader_eof(rd) < 0) {
				ev("{\"ev\":\"error\",\"why\":\"short read\"}\n");
				return EXIT_INPUT;
			}
			return EXIT_OK;
		}
		size_t off = 0;
		while (off < (size_t)n) {
			size_t used;
			int r = reader_feed(rd, chunk + off, (size_t)n - off, &used);
			off += used;
			if (r == READER_ERROR) {
				fprintf(stderr, "{\"ev\":\"error\",\"why\":\"%s\"}\n", rd->error);
				return EXIT_INPUT;
			}
			if (r != READER_FRAME)
				continue;
			int t = rd->track;
			seen[t] = 1;
			unsigned before = D[t].decoded;
			take(t, rd->buf, rd->len);
			if (!rd->len)
				print_stats(t, &V.tile[t], 0);
			else if (D[t].decoded != before && (D[t].decoded == 1 || D[t].decoded % every == 0))
				print_stats(t, &V.tile[t], 0);
		}
	}
}

static int usage(void)
{
	fprintf(stderr, "usage: osyr-call-view --title TITLE [--layout side|big] | --stats [N] | --selftest-sandbox |"
			" --selftest-confine\n");
	return EXIT_USAGE;
}

int main(int argc, char **argv)
{
	const char *title = NULL;
	unsigned every = 15;
	for (int i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--selftest-sandbox"))
			return sandbox_selftest();
		if (!strcmp(argv[i], "--selftest-confine"))
			return confine_selftest();
		if (!strcmp(argv[i], "--stats")) {
			stats_mode = 1;
			if (i + 1 < argc && argv[i + 1][0] >= '1' && argv[i + 1][0] <= '9') {
				every = (unsigned)atoi(argv[++i]);
				if (every < 1 || every > 100000)
					return usage();
			}
		} else if (!strcmp(argv[i], "--title") && i + 1 < argc)
			title = argv[++i];
		else if (!strcmp(argv[i], "--layout") && i + 1 < argc) {
			const char *l = argv[++i];
			if (!strcmp(l, "big"))
				V.big = 1;
			else if (strcmp(l, "side"))
				return usage();
		} else
			return usage();
	}
	if (!title && !stats_mode)
		return usage();
	signal(SIGPIPE, SIG_IGN);
	for (int t = 1; t <= 2; t++)
		D[t].need_key = 1;

	/* the sandbox before anything is read */
	sandbox_netns();
	if (sandbox_seccomp() != 0) {
		ev("{\"ev\":\"error\",\"why\":\"sandbox\"}\n");
		return EXIT_SANDBOX;
	}
	confine_limits();

	uint8_t *rbuf = malloc(VIEW_MAX_FRAME), *chunk = malloc(CHUNK);
	for (int t = 1; t <= 2; t++)
		V.tile[t].buf = malloc((size_t)VIEW_MAX_W * VIEW_MAX_H * 3 / 2);
	if (!rbuf || !chunk || !V.tile[1].buf || !V.tile[2].buf)
		return EXIT_WAYLAND;
	struct reader rd;
	reader_init(&rd, rbuf);

	if (stats_mode)
		return stats_loop(&rd, chunk, every);

	V.d = wl_display_connect(NULL);
	if (!V.d) {
		ev("{\"ev\":\"error\",\"why\":\"no compositor\"}\n");
		return EXIT_WAYLAND;
	}
	struct wl_registry *reg = wl_display_get_registry(V.d);
	wl_registry_add_listener(reg, &reg_l, NULL);
	if (wl_display_roundtrip(V.d) < 0 || !V.comp || !V.shm || !V.wm) {
		ev("{\"ev\":\"error\",\"why\":\"compositor lacks xdg-shell or shm\"}\n");
		return EXIT_WAYLAND;
	}
	V.surf = wl_compositor_create_surface(V.comp);
	V.xsurf = xdg_wm_base_get_xdg_surface(V.wm, V.surf);
	xdg_surface_add_listener(V.xsurf, &xs_l, NULL);
	V.top = xdg_surface_get_toplevel(V.xsurf);
	xdg_toplevel_add_listener(V.top, &top_l, NULL);
	xdg_toplevel_set_app_id(V.top, "osyr-call-video");
	xdg_toplevel_set_title(V.top, title);
	wl_surface_commit(V.surf);
	/* connected: from here on nothing more is opened by path */
	if (!landlock_on())
		return EXIT_SANDBOX;

	int rc = EXIT_OK, stdin_open = 1, want_out = 0;
	int fd = wl_display_get_fd(V.d);
	while (!V.closed) {
		while (wl_display_prepare_read(V.d) != 0) {
			if (wl_display_dispatch_pending(V.d) < 0) {
				rc = EXIT_WAYLAND;
				goto out;
			}
		}
		want_out = wl_display_flush(V.d) < 0 && errno == EAGAIN;
		struct pollfd pf[2] = {{.fd = fd, .events = POLLIN | (want_out ? POLLOUT : 0)},
				       {.fd = stdin_open ? 0 : -1, .events = POLLIN}};
		int pr = poll(pf, 2, 1000);
		if (pr > 0 && (pf[0].revents & POLLIN)) {
			if (wl_display_read_events(V.d) < 0) {
				rc = EXIT_WAYLAND;
				break;
			}
		} else
			wl_display_cancel_read(V.d);
		if (pr > 0 && (pf[0].revents & (POLLERR | POLLHUP))) {
			rc = EXIT_WAYLAND;
			break;
		}
		if (wl_display_dispatch_pending(V.d) < 0) {
			rc = EXIT_WAYLAND;
			break;
		}
		if (pr > 0 && (pf[1].revents & (POLLIN | POLLHUP | POLLERR))) {
			ssize_t n = read(0, chunk, CHUNK);
			if (n < 0 && errno == EINTR)
				continue;
			if (n <= 0) {
				if (reader_eof(&rd) < 0) {
					ev("{\"ev\":\"error\",\"why\":\"short read\"}\n");
					rc = EXIT_INPUT;
				}
				break; /* stdin closed: the call's video is over */
			}
			size_t off = 0;
			while (off < (size_t)n) {
				size_t used;
				int r = reader_feed(&rd, chunk + off, (size_t)n - off, &used);
				off += used;
				if (r == READER_ERROR) {
					fprintf(stderr, "{\"ev\":\"error\",\"why\":\"%s\"}\n", rd.error);
					rc = EXIT_INPUT;
					goto out;
				}
				if (r == READER_FRAME)
					take(rd.track, rd.buf, rd.len);
			}
		}
		if (draw() < 0) {
			rc = EXIT_WAYLAND;
			break;
		}
	}
out:
	fprintf(stderr, "{\"ev\":\"closed\",\"drawn\":%u,\"skipped\":%u}\n", V.drawn, V.skipped);
	wl_display_disconnect(V.d);
	return rc;
}
