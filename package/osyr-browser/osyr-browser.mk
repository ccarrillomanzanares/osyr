################################################################################
#
# osyr-browser — OSYR's build of Mozilla's Firefox ESR, from the recipe's tarball (browser-build/)
#
################################################################################

# A new release: these two name the files (osyr-browser-<version>-<number>.tar.xz and its .json, from the recipe), and
# the .hash takes the sha256 of both. Everything release.json says comes from the .json.
OSYR_BROWSER_MOZILLA_VERSION = 153.9.0esr
OSYR_BROWSER_RELEASE = 3

OSYR_BROWSER_VERSION = $(OSYR_BROWSER_MOZILLA_VERSION)-$(OSYR_BROWSER_RELEASE)
OSYR_BROWSER_SOURCE = osyr-browser-$(OSYR_BROWSER_VERSION).tar.xz
OSYR_BROWSER_SITE = https://ccmai.org/osyr/releases/browser
OSYR_BROWSER_JSON = osyr-browser-$(OSYR_BROWSER_VERSION).json
OSYR_BROWSER_EXTRA_DOWNLOADS = $(OSYR_BROWSER_JSON)
# The tarball's one folder, osyr-browser/, is kept, apart from Buildroot's own files in the build folder
OSYR_BROWSER_STRIP_COMPONENTS = 0
OSYR_BROWSER_LICENSE = MPL-2.0 (parts by other authors: about:license in the browser)
OSYR_BROWSER_LICENSE_FILES = MPL-2.0.txt SOURCE.txt

define OSYR_BROWSER_COPY_NOTICES
	cp $(OSYR_BROWSER_PKGDIR)/MPL-2.0.txt $(OSYR_BROWSER_PKGDIR)/SOURCE.txt $(@D)/
endef
OSYR_BROWSER_POST_EXTRACT_HOOKS += OSYR_BROWSER_COPY_NOTICES

# release.json: what the browser is, for the "your browser is old" notice (which compares mozilla_signature_date
# with today) and for the source notice. Stops the build if the .json is not about what the tarball holds.
define OSYR_BROWSER_BUILD_CMDS
	python3 -I -B $(OSYR_BROWSER_PKGDIR)/release-json.py $(OSYR_BROWSER_DL_DIR)/$(OSYR_BROWSER_JSON) \
		$(@D)/osyr-browser $(OSYR_BROWSER_MOZILLA_VERSION) $(OSYR_BROWSER_RELEASE) $(@D)/release.json
endef

# The link is relative: post-build.sh runs chmod on usr/bin/osyr-*, which follows links, and an absolute one would
# lead out of the target. Owner root comes from Buildroot's image step. BR2_STRIP_EXCLUDE_DIRS in the defconfig
# leaves the folder alone, and post-build.sh makes it the unpacked package again (Buildroot's RPATH step runs on it)
# and checks that.
define OSYR_BROWSER_INSTALL_TARGET_CMDS
	mkdir -p $(TARGET_DIR)/usr/lib/osyr-browser $(TARGET_DIR)/usr/bin
	cp -a $(@D)/osyr-browser/. $(TARGET_DIR)/usr/lib/osyr-browser/
	chmod -R u=rwX,go=rX $(TARGET_DIR)/usr/lib/osyr-browser
	ln -sfn ../lib/osyr-browser/osyr-browser $(TARGET_DIR)/usr/bin/osyr-browser
	$(INSTALL) -D -m 0644 $(@D)/release.json $(TARGET_DIR)/usr/share/osyr/browser/release.json
	$(INSTALL) -D -m 0644 $(@D)/MPL-2.0.txt $(TARGET_DIR)/usr/share/osyr/browser/LICENSE
	$(INSTALL) -D -m 0644 $(@D)/SOURCE.txt $(TARGET_DIR)/usr/share/osyr/browser/SOURCE.txt
endef

$(eval $(generic-package))
