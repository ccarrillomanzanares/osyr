/* A pointer driven line by line for a headless sway (tests/cog_basics_engine.py): it makes a virtual pointer
 * (wlr-virtual-pointer) and reads its standard input: "move X Y" (absolute, on a 1280x800 output), "down" and "up"
 * (the left button); it answers "ok" after each, once the compositor has it. Unlike `swaymsg seat cursor`, a motion
 * with the button held reaches the client as a drag. Ends with its input. */
#include <stdio.h>
#include <string.h>
#include <linux/input-event-codes.h>
#include <poll.h>
#include <unistd.h>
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
	/* stdin: "move X Y" (absolute, 1280x800), "down" / "up" (the left button) */
	char line[128];
	unsigned t = 1000;
	while (fgets(line, sizeof line, stdin)) {
		int x, y;
		t += 16;
		if (sscanf(line, "move %d %d", &x, &y) == 2)
			zwlr_virtual_pointer_v1_motion_absolute(p, t, x, y, 1280, 800);
		else if (!strncmp(line, "down", 4))
			zwlr_virtual_pointer_v1_button(p, t, BTN_LEFT, 1);
		else if (!strncmp(line, "up", 2))
			zwlr_virtual_pointer_v1_button(p, t, BTN_LEFT, 0);
		zwlr_virtual_pointer_v1_frame(p);
		wl_display_roundtrip(d);
		printf("ok\n");
		fflush(stdout);
	}
	return 0;
}
