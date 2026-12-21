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

# The other browser's Falken extension (docs/OTHER-BROWSER-PHASE-B.md): its sources in firefox/src and this
# package's reader.js, packed reproducibly into one XPI. The image's Firefox policy force-installs it from this file
# (unsigned: ESR only); the browser link accepts its host only while the person's setting browser.engine.firefox is on.
define FALKEN_BROWSER_EXT_BUILD_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) -C $(@D) $(TARGET_CONFIGURE_OPTS) \
		PKG_CONFIG="$(PKG_CONFIG_HOST_BINARY)"
	python3 -I -B $(FALKEN_BROWSER_EXT_PKGDIR)/firefox/pack.py $(FALKEN_BROWSER_EXT_PKGDIR)/firefox/src \
		$(@D)/reader.js $(@D)/falken-browser.xpi
endef

# cog loads every library in the folder it is given (--web-extensions-dir): this one only
define FALKEN_BROWSER_EXT_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/libfalken-browser.so \
		$(TARGET_DIR)/usr/lib/falken-browser/extensions/libfalken-browser.so
	$(INSTALL) -D -m 0644 $(@D)/falken-browser.xpi $(TARGET_DIR)/usr/share/osyr/firefox/falken-browser.xpi
endef

$(eval $(generic-package))
