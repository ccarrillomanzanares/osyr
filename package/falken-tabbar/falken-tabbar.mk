################################################################################
#
# falken-tabbar — the Falken browser's own tab bar (docs/BROWSER-PLAN.md section 14)
#
################################################################################

# The source lives here (src/); its text tests: tests/browser_cases.py (make test, the host's cc).
FALKEN_TABBAR_VERSION = 0.1.0
FALKEN_TABBAR_SITE = $(BR2_EXTERNAL_OSYR_PATH)/package/falken-tabbar/src
FALKEN_TABBAR_SITE_METHOD = local
FALKEN_TABBAR_LICENSE = MIT
FALKEN_TABBAR_LICENSE_FILES = LICENSE
FALKEN_TABBAR_DEPENDENCIES = host-pkgconf host-wayland wayland wayland-protocols cairo pango json-c
FALKEN_TABBAR_MAKE_OPTS = \
	WAYLAND_SCANNER=$(HOST_DIR)/bin/wayland-scanner \
	WL_PROTOCOLS=$(STAGING_DIR)/usr/share/wayland-protocols \
	PKG_CONFIG="$(PKG_CONFIG_HOST_BINARY)"

define FALKEN_TABBAR_BUILD_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) $(TARGET_CONFIGURE_OPTS) -C $(@D) $(FALKEN_TABBAR_MAKE_OPTS)
endef

define FALKEN_TABBAR_INSTALL_TARGET_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) $(TARGET_CONFIGURE_OPTS) -C $(@D) $(FALKEN_TABBAR_MAKE_OPTS) \
		DESTDIR=$(TARGET_DIR) install
endef

$(eval $(generic-package))
