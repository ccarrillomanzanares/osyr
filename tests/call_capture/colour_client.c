/* A test window for tests/call_capture_cases.py under a headless sway: a flat colour, an app id, and SIGUSR1
 * changes the app id to the third argument (to turn a window private while it is shared). Not installed.
 * Usage: colour_client RRGGBB APP_ID [APP_ID_AFTER_SIGUSR1] */
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-client.h>

#include "xdg-shell-client-protocol.h"

static struct wl_compositor *comp;
static struct wl_shm *shm;
static struct xdg_wm_base *wm;
static struct xdg_toplevel *top;
static struct wl_surface *surf;
static int width = 400, height = 300, need_draw, running = 1;
static uint32_t colour;
static volatile sig_atomic_t usr1, term;

static void on_sig(int s) { if (s == SIGUSR1) usr1 = 1; else term = 1; }

static void draw(void)
{
	size_t size = (size_t)width * height * 4;
	int fd = memfd_create("colour", MFD_CLOEXEC);
	if (fd < 0 || ftruncate(fd, (off_t)size) < 0)
		exit(1);
	uint32_t *p = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	for (size_t i = 0; i < (size_t)width * height; i++)
		p[i] = 0xff000000u | colour;
	struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, (int32_t)size);
	struct wl_buffer *b = wl_shm_pool_create_buffer(pool, 0, width, height, width * 4, WL_SHM_FORMAT_XRGB8888);
	wl_shm_pool_destroy(pool);
	close(fd);
	munmap(p, size);
	wl_surface_attach(surf, b, 0, 0);
	wl_surface_damage_buffer(surf, 0, 0, width, height);
	wl_surface_commit(surf);
}

static void ping(void *d, struct xdg_wm_base *w, uint32_t s) { (void)d; xdg_wm_base_pong(w, s); }
static const struct xdg_wm_base_listener wm_l = {.ping = ping};
static void xs_conf(void *d, struct xdg_surface *x, uint32_t s) { (void)d; xdg_surface_ack_configure(x, s); need_draw = 1; }
static const struct xdg_surface_listener xs_l = {.configure = xs_conf};
static void t_conf(void *d, struct xdg_toplevel *t, int32_t w, int32_t h, struct wl_array *s)
{
	(void)d; (void)t; (void)s;
	if (w > 0 && h > 0) { width = w; height = h; }
}
static void t_close(void *d, struct xdg_toplevel *t) { (void)d; (void)t; running = 0; }
static void t_bounds(void *d, struct xdg_toplevel *t, int32_t w, int32_t h) { (void)d; (void)t; (void)w; (void)h; }
static void t_caps(void *d, struct xdg_toplevel *t, struct wl_array *c) { (void)d; (void)t; (void)c; }
static const struct xdg_toplevel_listener t_l = {.configure = t_conf, .close = t_close, .configure_bounds = t_bounds,
						 .wm_capabilities = t_caps};

static void global(void *d, struct wl_registry *r, uint32_t name, const char *iface, uint32_t v)
{
	(void)d; (void)v;
	if (!strcmp(iface, wl_compositor_interface.name)) comp = wl_registry_bind(r, name, &wl_compositor_interface, 4);
	else if (!strcmp(iface, wl_shm_interface.name)) shm = wl_registry_bind(r, name, &wl_shm_interface, 1);
	else if (!strcmp(iface, xdg_wm_base_interface.name)) {
		wm = wl_registry_bind(r, name, &xdg_wm_base_interface, 1);
		xdg_wm_base_add_listener(wm, &wm_l, NULL);
	}
}
static void gremove(void *d, struct wl_registry *r, uint32_t n) { (void)d; (void)r; (void)n; }
static const struct wl_registry_listener reg_l = {.global = global, .global_remove = gremove};

int main(int argc, char **argv)
{
	if (argc < 3)
		return 2;
	colour = (uint32_t)strtoul(argv[1], NULL, 16);
	struct sigaction sa = {0};
	sa.sa_handler = on_sig;
	sigaction(SIGUSR1, &sa, NULL);
	sigaction(SIGTERM, &sa, NULL);
	struct wl_display *d = wl_display_connect(NULL);
	if (!d)
		return 1;
	struct wl_registry *reg = wl_display_get_registry(d);
	wl_registry_add_listener(reg, &reg_l, NULL);
	wl_display_roundtrip(d);
	if (!comp || !shm || !wm)
		return 1;
	surf = wl_compositor_create_surface(comp);
	struct xdg_surface *xs = xdg_wm_base_get_xdg_surface(wm, surf);
	xdg_surface_add_listener(xs, &xs_l, NULL);
	top = xdg_surface_get_toplevel(xs);
	xdg_toplevel_add_listener(top, &t_l, NULL);
	xdg_toplevel_set_app_id(top, argv[2]);
	xdg_toplevel_set_title(top, argv[2]);
	wl_surface_commit(surf);
	while (running && !term) {
		if (usr1 && argc > 3) {
			usr1 = 0;
			xdg_toplevel_set_app_id(top, argv[3]);
			wl_surface_commit(surf);
		}
		if (need_draw) {
			need_draw = 0;
			draw();
		}
		wl_display_flush(d);
		struct pollfd p = {.fd = wl_display_get_fd(d), .events = POLLIN};
		if (poll(&p, 1, 100) > 0 && wl_display_dispatch(d) < 0)
			break;
		wl_display_dispatch_pending(d);
	}
	wl_display_disconnect(d);
	return 0;
}
