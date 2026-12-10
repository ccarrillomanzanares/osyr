################################################################################
#
# inter-font — Inter, the interface font of OSYR's look (docs/LOOK-PLAN.md)
#
################################################################################

INTER_FONT_VERSION = v4.1
INTER_FONT_SITE = https://raw.githubusercontent.com/rsms/inter/$(INTER_FONT_VERSION)/docs/font-files
# Single files, not the release zip (about 8 MB for the one 860 KB file used): the variable font, every weight in
# one file. Their names do not carry the version, so on a version bump delete dl/inter-font/ (the hash check would
# refuse the old file)
INTER_FONT_SOURCE = InterVariable.ttf
INTER_FONT_EXTRA_DOWNLOADS = \
	https://raw.githubusercontent.com/rsms/inter/$(INTER_FONT_VERSION)/LICENSE.txt
INTER_FONT_LICENSE = OFL-1.1
INTER_FONT_LICENSE_FILES = LICENSE.txt
INTER_FONT_DEPENDENCIES = fontconfig

define INTER_FONT_EXTRACT_CMDS
	cp $(INTER_FONT_DL_DIR)/InterVariable.ttf $(INTER_FONT_DL_DIR)/LICENSE.txt $(@D)/
endef

define INTER_FONT_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/InterVariable.ttf \
		$(TARGET_DIR)/usr/share/fonts/inter/InterVariable.ttf
endef

$(eval $(generic-package))
