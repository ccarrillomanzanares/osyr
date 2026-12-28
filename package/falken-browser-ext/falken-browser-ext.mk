################################################################################
#
# falken-browser-ext — the Falken browser's WebKit web extension
#
################################################################################

FALKEN_BROWSER_EXT_VERSION = 0.1.0
FALKEN_BROWSER_EXT_SITE = $(BR2_EXTERNAL_OSYR_PATH)/package/falken-browser-ext/src
FALKEN_BROWSER_EXT_SITE_METHOD = local
FALKEN_BROWSER_EXT_LICENSE = MIT
FALKEN_BROWSER_EXT_DEPENDENCIES = host-pkgconf wpewebkit libglib2

# The XPI for Firefox is made from firefox/ and src/reader.js by package/osyr-browser-ext, which needs no WebKit.
define FALKEN_BROWSER_EXT_BUILD_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) -C $(@D) $(TARGET_CONFIGURE_OPTS) \
		PKG_CONFIG="$(PKG_CONFIG_HOST_BINARY)"
endef

# cog loads every library in the folder it is given (--web-extensions-dir): this one only
define FALKEN_BROWSER_EXT_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/libfalken-browser.so \
		$(TARGET_DIR)/usr/lib/falken-browser/extensions/libfalken-browser.so
endef

$(eval $(generic-package))
