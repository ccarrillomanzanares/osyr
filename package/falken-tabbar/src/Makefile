# falken-tabbar (docs/BROWSER-PLAN.md section 14). Buildroot passes CC, CFLAGS, LDFLAGS, PKG_CONFIG and
# WAYLAND_SCANNER. Links wayland-client, wayland-cursor, cairo, pangocairo and json-c (all already in the image:
# no new library). `make test` builds and runs the text, strip and memory tests (test_text.c, test_strip.c,
# test_mem.c: no library) with the host's cc.
CC ?= cc
PKG_CONFIG ?= pkg-config
WAYLAND_SCANNER ?= wayland-scanner
WL_PROTOCOLS ?= $(shell $(PKG_CONFIG) --variable=pkgdatadir wayland-protocols)
O ?= .
LIBS_PC = wayland-client wayland-cursor cairo pangocairo json-c

CFLAGS ?= -O2
override CFLAGS += -std=gnu11 -Wall -Wextra -Wno-unused-parameter -I$(O) -I. $(shell $(PKG_CONFIG) --cflags $(LIBS_PC))
LIBS = $(shell $(PKG_CONFIG) --libs $(LIBS_PC))

LAYER = protocols/wlr-layer-shell-unstable-v1.xml
# (the layer shell names xdg_popup: its interface comes from xdg-shell)
XDG_SHELL = $(WL_PROTOCOLS)/stable/xdg-shell/xdg-shell.xml
SRCS = main.c bar.c sway.c strip.c text.c common.c mem.c pool-buffer.c

all: $(O)/falken-tabbar

$(O)/wlr-layer-shell-unstable-v1-client-protocol.h: $(LAYER)
	$(WAYLAND_SCANNER) client-header $(LAYER) $@

$(O)/wlr-layer-shell-unstable-v1-protocol.c: $(LAYER)
	$(WAYLAND_SCANNER) private-code $(LAYER) $@

$(O)/xdg-shell-protocol.c:
	$(WAYLAND_SCANNER) private-code $(XDG_SHELL) $@

$(O)/falken-tabbar: $(SRCS) bar.h common.h mem.h pool-buffer.h strip.h sway.h text.h lookalike.h \
		$(O)/wlr-layer-shell-unstable-v1-client-protocol.h $(O)/wlr-layer-shell-unstable-v1-protocol.c \
		$(O)/xdg-shell-protocol.c
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $(SRCS) $(O)/wlr-layer-shell-unstable-v1-protocol.c $(O)/xdg-shell-protocol.c \
		$(LIBS) -lrt

test: text.c text.h strip.c strip.h mem.c mem.h test_text.c test_strip.c test_mem.c
	$(CC) -std=gnu11 -Wall -Wextra -Werror -O2 -o $(O)/test_text test_text.c text.c && $(O)/test_text
	$(CC) -std=gnu11 -Wall -Wextra -Werror -Wno-unused-parameter -O2 -o $(O)/test_strip test_strip.c strip.c text.c && \
		$(O)/test_strip
	$(CC) -std=gnu11 -Wall -Wextra -Werror -O2 -o $(O)/test_mem test_mem.c mem.c && $(O)/test_mem

install: $(O)/falken-tabbar
	install -D -m 0755 $(O)/falken-tabbar $(DESTDIR)/usr/bin/falken-tabbar

clean:
	rm -f $(O)/falken-tabbar $(O)/test_text $(O)/test_strip $(O)/test_mem $(O)/wlr-layer-shell-unstable-v1-client-protocol.h \
		$(O)/wlr-layer-shell-unstable-v1-protocol.c $(O)/xdg-shell-protocol.c

.PHONY: all test install clean
