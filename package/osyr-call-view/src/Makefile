# osyr-call-view (docs/VIDEO-CALLS-PLAN.md 8.2). Buildroot passes CC, CFLAGS, LDFLAGS, PKG_CONFIG, WAYLAND_SCANNER
# and WL_PROTOCOLS (the wayland-protocols data dir); scripts/call-view-hostbuild.sh does the same by hand. Links
# wayland-client and libvpx (only its VP8 decoder is used).
CC ?= cc
PKG_CONFIG ?= pkg-config
WAYLAND_SCANNER ?= wayland-scanner
WL_PROTOCOLS ?= $(shell $(PKG_CONFIG) --variable=pkgdatadir wayland-protocols)
WL_CFLAGS ?= $(shell $(PKG_CONFIG) --cflags wayland-client)
WL_LIBS ?= $(shell $(PKG_CONFIG) --libs wayland-client)
VPX_LIBS ?= $(shell $(PKG_CONFIG) --libs vpx)
O ?= .

CFLAGS ?= -O2
override CFLAGS += -std=gnu11 -Wall -Wextra -D_GNU_SOURCE -I$(O) -I. $(WL_CFLAGS)

XDG_SHELL = $(WL_PROTOCOLS)/stable/xdg-shell/xdg-shell.xml
SRCS = main.c reader.c sandbox.c confine.c

all: $(O)/osyr-call-view

$(O)/xdg-shell-client-protocol.h:
	$(WAYLAND_SCANNER) client-header $(XDG_SHELL) $@

$(O)/xdg-shell-protocol.c:
	$(WAYLAND_SCANNER) private-code $(XDG_SHELL) $@

$(O)/osyr-call-view: $(SRCS) reader.h sandbox.h confine.h $(O)/xdg-shell-client-protocol.h $(O)/xdg-shell-protocol.c
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $(SRCS) $(O)/xdg-shell-protocol.c $(WL_LIBS) $(VPX_LIBS)

install: $(O)/osyr-call-view
	install -D -m 0755 $(O)/osyr-call-view $(DESTDIR)/usr/bin/osyr-call-view

clean:
	rm -f $(O)/osyr-call-view $(O)/xdg-shell-client-protocol.h $(O)/xdg-shell-protocol.c

.PHONY: all install clean
