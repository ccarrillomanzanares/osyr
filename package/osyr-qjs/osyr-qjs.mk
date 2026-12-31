################################################################################
#
# osyr-qjs — the JavaScript shell of the tests (host only)
#
# The tests run the browser extension's own JavaScript with a stand-in browser.
# They need several files in one global context, readFile() and a synchronous
# drainMicrotasks(), which QuickJS's own qjs does not offer: osyr-qjs.c is that
# shell, linked with QuickJS's library. Buildroot's quickjs package has no host
# variant, so the same release is built here for the host.
#
################################################################################

OSYR_QJS_VERSION = 2026-06-04
OSYR_QJS_SOURCE = quickjs-$(OSYR_QJS_VERSION).tar.xz
OSYR_QJS_SITE = https://bellard.org/quickjs
OSYR_QJS_DL_SUBDIR = quickjs
OSYR_QJS_LICENSE = MIT
OSYR_QJS_LICENSE_FILES = LICENSE

define HOST_OSYR_QJS_BUILD_CMDS
	$(HOST_MAKE_ENV) $(MAKE) -C $(@D) CC="$(HOSTCC)" AR="$(HOSTAR)" libquickjs.a
	$(HOSTCC) $(HOST_CFLAGS) -Wall -I$(@D) -o $(@D)/osyr-qjs \
		$(HOST_OSYR_QJS_PKGDIR)/osyr-qjs.c $(@D)/libquickjs.a $(HOST_LDFLAGS) -lm -ldl -lpthread
endef

define HOST_OSYR_QJS_INSTALL_CMDS
	$(INSTALL) -D -m 0755 $(@D)/osyr-qjs $(HOST_DIR)/bin/osyr-qjs
endef

$(eval $(host-generic-package))
