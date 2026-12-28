################################################################################
#
# osyr-browser-ext — Falken's extension of OSYR Browser (falken-browser@osyr.org)
#
################################################################################

# The sources stay in package/falken-browser-ext while cog is in the image: reader.js is read by both browsers
# (scripts/weekly-build.py rebuilds this package when they change). Packed reproducibly into one XPI, installed in
# the browser's own folder. No dependency on osyr-browser here: it only adds one file to that folder, and with
# per-package folders a dependency would bring an old copy of the whole browser along.
OSYR_BROWSER_EXT_VERSION = 0.1.0
OSYR_BROWSER_EXT_SITE = $(BR2_EXTERNAL_OSYR_PATH)/package/falken-browser-ext
OSYR_BROWSER_EXT_SITE_METHOD = local
OSYR_BROWSER_EXT_LICENSE = MIT

define OSYR_BROWSER_EXT_BUILD_CMDS
	python3 -I -B $(@D)/firefox/pack.py $(@D)/firefox/src $(@D)/src/reader.js $(@D)/falken-browser.xpi
endef

# The second copy is what etc/firefox/policies installs into Mozilla's own Firefox ("Other browser"): it goes when
# that policy and its updater are retired (docs/FIREFOX-MAIN-PLAN.md 1.7)
define OSYR_BROWSER_EXT_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/falken-browser.xpi \
		$(TARGET_DIR)/usr/lib/osyr-browser/browser/extensions/falken-browser@osyr.org.xpi
	$(INSTALL) -D -m 0644 $(@D)/falken-browser.xpi $(TARGET_DIR)/usr/share/osyr/firefox/falken-browser.xpi
endef

$(eval $(generic-package))
