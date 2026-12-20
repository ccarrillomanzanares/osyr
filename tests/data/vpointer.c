/* A pointer for a headless sway (tests/tabbar_headless.py): it makes a virtual pointer (wlr-virtual-pointer), so the
 * seat has a pointer and its clients get one, then stays until it is ended. The test moves and presses it with
 * `swaymsg seat seat0 cursor set|press|release`, as the vm check does on the real seat. */
#include <stdio.h>
#include <string.h>
#include <wayland-client.h>

#include "wlr-virtual-pointer-unstable-v1-client-protocol.h"

static struct zwlr_virtual_pointer_manager_v1 *manager;
static struct wl_seat *seat;

static void global(void *data, struct wl_registry *reg, uint32_t name, const char *iface, uint32_t version)
{
	if (!strcmp(iface, zwlr_virtual_pointer_manager_v1_interface.name))
		manager = wl_registry_bind(reg, name, &zwlr_virtual_pointer_manager_v1_interface, 1);
	else if (!strcmp(iface, wl_seat_interface.name) && !seat)
		seat = wl_registry_bind(reg, name, &wl_seat_interface, 1);
}

static void global_remove(void *data, struct wl_registry *reg, uint32_t name)
{
}

static const struct wl_registry_listener listener = {global, global_remove};

int main(void)
{
	struct wl_display *d = wl_display_connect(NULL);
	if (!d)
		return 1;
	wl_registry_add_listener(wl_display_get_registry(d), &listener, NULL);
	wl_display_roundtrip(d);
	if (!manager || !seat)
		return 1;
	struct zwlr_virtual_pointer_v1 *p = zwlr_virtual_pointer_manager_v1_create_virtual_pointer(manager, seat);
	zwlr_virtual_pointer_v1_motion(p, 0, wl_fixed_from_int(1), wl_fixed_from_int(1));
	zwlr_virtual_pointer_v1_frame(p);
	wl_display_roundtrip(d);
	printf("ready\n");
	fflush(stdout);
	while (wl_display_dispatch(d) >= 0)
		;
	return 0;
}
