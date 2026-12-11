# osyr-call-capture (docs/VIDEO-CALLS-PLAN.md 8.2). Buildroot passes CC, CFLAGS, LDFLAGS, PKG_CONFIG,
# WAYLAND_SCANNER and WL_PROTOCOLS (the wayland-protocols data dir); scripts/call-view-hostbuild.sh does the same
# by hand. MJPEG=1 decodes MJPEG cameras with libjpeg (YUYV only without it).
CC ?= cc
PKG_CONFIG ?= pkg-config
WAYLAND_SCANNER ?= wayland-scanner
WL_PROTOCOLS ?= $(shell $(PKG_CONFIG) --variable=pkgdatadir wayland-protocols)
WL_CFLAGS ?= $(shell $(PKG_CONFIG) --cflags wayland-client)
WL_LIBS ?= $(shell $(PKG_CONFIG) --libs wayland-client)
MJPEG ?= 0
O ?= .

CFLAGS ?= -O2
override CFLAGS += -std=gnu11 -Wall -Wextra -D_GNU_SOURCE -I$(O) -I. $(WL_CFLAGS)
LIBS = $(WL_LIBS)
ifeq ($(MJPEG),1)
override CFLAGS += -DOSYR_MJPEG
LIBS += -ljpeg
endif

PROTOS = ext-foreign-toplevel-list-v1 ext-image-capture-source-v1 ext-image-copy-capture-v1 wlr-screencopy-unstable-v1
xml_ext-foreign-toplevel-list-v1 = $(WL_PROTOCOLS)/staging/ext-foreign-toplevel-list/ext-foreign-toplevel-list-v1.xml
xml_ext-image-capture-source-v1 = $(WL_PROTOCOLS)/staging/ext-image-capture-source/ext-image-capture-source-v1.xml
xml_ext-image-copy-capture-v1 = $(WL_PROTOCOLS)/staging/ext-image-copy-capture/ext-image-copy-capture-v1.xml
xml_wlr-screencopy-unstable-v1 = protocol/wlr-screencopy-unstable-v1.xml

GEN_H = $(foreach p,$(PROTOS),$(O)/$(p)-client-protocol.h)
GEN_C = $(foreach p,$(PROTOS),$(O)/$(p)-protocol.c)
SRCS = main.c names.c gate.c sandbox.c yuv.c pattern.c camera.c screen.c

all: $(O)/osyr-call-capture

$(O)/%-client-protocol.h:
	$(WAYLAND_SCANNER) client-header $(xml_$*) $@

$(O)/%-protocol.c:
	$(WAYLAND_SCANNER) private-code $(xml_$*) $@

$(O)/osyr-call-capture: $(SRCS) $(GEN_H) $(GEN_C) capture.h yuv.h sandbox.h
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $(SRCS) $(GEN_C) $(LIBS)

install: $(O)/osyr-call-capture
	install -D -m 0755 $(O)/osyr-call-capture $(DESTDIR)/usr/bin/osyr-call-capture

clean:
	rm -f $(O)/osyr-call-capture $(GEN_H) $(GEN_C)

.PHONY: all install clean
