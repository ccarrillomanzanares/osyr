################################################################################
#
# osyr-browser — OSYR's build of Mozilla's Firefox ESR, from the recipe's tarball (browser-build/)
#
################################################################################

# A new release: these six values come from the .json beside the recipe's tarball (version, the number at the end of
# "file", mozilla_source_sha512, mozilla_signature_date, recipe_commit, build_id), and the tarball's sha256 goes in
# the .hash. The build stops if the version or the build id do not match what the tarball holds.
OSYR_BROWSER_MOZILLA_VERSION = 153.9.0esr
OSYR_BROWSER_RELEASE = 3
OSYR_BROWSER_MOZILLA_SOURCE_SHA512 = fbb4216481440e9c3ba390c3ca1522d751dfafade5e7c3befcf61a569fe0c7b7563b65d7cb94d817f88b781bc08d7b891d1ffba6f562beee083897c9c5317a23
OSYR_BROWSER_MOZILLA_SIGNATURE_DATE = 2026-12-02T13:13:18Z
OSYR_BROWSER_RECIPE_COMMIT = 0a9c7a105ee647e19a40e7c353ce20e4418b0129
OSYR_BROWSER_BUILD_ID = 20261228005715

OSYR_BROWSER_VERSION = $(OSYR_BROWSER_MOZILLA_VERSION)-$(OSYR_BROWSER_RELEASE)
OSYR_BROWSER_SOURCE = osyr-browser-$(OSYR_BROWSER_VERSION).tar.xz
OSYR_BROWSER_SITE = https://ccmai.org/osyr/releases/browser
# The tarball's one folder, osyr-browser/, is kept, apart from Buildroot's own files in the build folder
OSYR_BROWSER_STRIP_COMPONENTS = 0
OSYR_BROWSER_LICENSE = MPL-2.0 (other authors' parts: about:license in the browser)
OSYR_BROWSER_LICENSE_FILES = MPL-2.0.txt SOURCE.txt

define OSYR_BROWSER_COPY_NOTICES
	cp $(OSYR_BROWSER_PKGDIR)/MPL-2.0.txt $(OSYR_BROWSER_PKGDIR)/SOURCE.txt $(@D)/
endef
OSYR_BROWSER_POST_EXTRACT_HOOKS += OSYR_BROWSER_COPY_NOTICES

# release.json: what the browser is, for the "your browser is old" notice (which compares mozilla_signature_date
# with today) and for the source notice
define OSYR_BROWSER_BUILD_CMDS
	grep -qx 'Version=$(patsubst %esr,%,$(OSYR_BROWSER_MOZILLA_VERSION))' $(@D)/osyr-browser/application.ini
	grep -qx 'BuildID=$(OSYR_BROWSER_BUILD_ID)' $(@D)/osyr-browser/application.ini
	grep -qx 'version=$(OSYR_BROWSER_VERSION)' $(@D)/osyr-browser/distribution/distribution.ini
	printf '{\n "name": "OSYR Browser",\n "version": "%s",\n "release": %s,\n "build_id": "%s",\n "mozilla_source_sha512": "%s",\n "mozilla_signature_date": "%s",\n "recipe_commit": "%s"\n}\n' \
		'$(OSYR_BROWSER_MOZILLA_VERSION)' '$(OSYR_BROWSER_RELEASE)' '$(OSYR_BROWSER_BUILD_ID)' \
		'$(OSYR_BROWSER_MOZILLA_SOURCE_SHA512)' '$(OSYR_BROWSER_MOZILLA_SIGNATURE_DATE)' \
		'$(OSYR_BROWSER_RECIPE_COMMIT)' > $(@D)/release.json
endef

# The link is relative: post-build.sh runs chmod on usr/bin/osyr-*, which follows links, and an absolute one would
# lead out of the target. Owner root comes from Buildroot's image step. BR2_STRIP_EXCLUDE_DIRS in the defconfig
# leaves the recipe's (already stripped) programs byte for byte.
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
