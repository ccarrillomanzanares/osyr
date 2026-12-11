/* osyr-call-view — the video window of OSYR's private calls (docs/VIDEO-CALLS-PLAN.md 8.2).
 *
 *   osyr-call-view --title "Call" [--layout side|big]      frames on stdin, from osyr-call-rtc
 *   osyr-call-view --selftest-sandbox                        installs the filter, tries the sockets
 *
 * Stdin, per frame: u8 track (1 camera, 2 screen), u32le width, u32le height, I420 (reader.h); 0 x 0 removes that
 * track's tile. A Wayland window (xdg-shell, app id osyr-call-video: never captured, and the assistant's look
 * refuses while it exists) with the camera tile and the screen tile side by side, or the screen big and the
 * camera small (--layout big; a click switches), scaled to the window and letterboxed, wl_shm ARGB8888.
 *
 * It holds no key, has no network (seccomp: socket() only for AF_UNIX, the Wayland socket; an empty network
 * namespace when allowed) and opens no camera. Input it does not like ends it: a bad track, a size above
 * 1920x1080, an odd size or a short read exit 2. It never waits for the compositor: when both buffers are busy
 * the frame is not drawn (the next one is). Exit 0 on stdin EOF or when the window is closed. */
#include <errno.h>
#include <linux/input-event-codes.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-client.h>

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

static int usage(void)
{
	fprintf(stderr, "usage: osyr-call-view --title TITLE [--layout side|big] | --selftest-sandbox\n");
	return EXIT_USAGE;
}

int main(int argc, char **argv)
{
	const char *title = NULL;
	for (int i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--selftest-sandbox"))
			return sandbox_selftest();
		if (!strcmp(argv[i], "--title") && i + 1 < argc)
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
	if (!title)
		return usage();
	signal(SIGPIPE, SIG_IGN);

	/* the sandbox before anything is read */
	sandbox_netns();
	if (sandbox_seccomp() != 0) {
		ev("{\"ev\":\"error\",\"why\":\"sandbox\"}\n");
		return EXIT_SANDBOX;
	}

	uint8_t *rbuf = malloc((size_t)VIEW_MAX_W * VIEW_MAX_H * 3 / 2), *chunk = malloc(CHUNK);
	for (int t = 1; t <= 2; t++)
		V.tile[t].buf = malloc((size_t)VIEW_MAX_W * VIEW_MAX_H * 3 / 2);
	if (!rbuf || !chunk || !V.tile[1].buf || !V.tile[2].buf)
		return EXIT_WAYLAND;
	struct reader rd;
	reader_init(&rd, rbuf);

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
				if (r == READER_FRAME) {
					struct tile *t = &V.tile[rd.track];
					t->on = rd.w != 0;
					t->w = (int)rd.w;
					t->h = (int)rd.h;
					if (t->on)
						memcpy(t->buf, rd.buf, (size_t)rd.w * rd.h * 3 / 2);
					V.dirty = 1;
				}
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
