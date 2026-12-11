################################################################################
#
# jetbrains-mono-font — JetBrains Mono, the terminals' font of OSYR's look (docs/LOOK-PLAN.md)
#
################################################################################

JETBRAINS_MONO_FONT_VERSION = 2.304
JETBRAINS_MONO_FONT_SITE = https://github.com/JetBrains/JetBrainsMono/releases/download/v$(JETBRAINS_MONO_FONT_VERSION)
# The release zip (5.4 MB) holds every format; only the upright variable font (every weight in one 300 KB file) and the
# licence are kept. Its name has brackets, so it is renamed on the way out of the zip
JETBRAINS_MONO_FONT_SOURCE = JetBrainsMono-$(JETBRAINS_MONO_FONT_VERSION).zip
JETBRAINS_MONO_FONT_LICENSE = OFL-1.1
JETBRAINS_MONO_FONT_LICENSE_FILES = OFL.txt
JETBRAINS_MONO_FONT_DEPENDENCIES = fontconfig

define JETBRAINS_MONO_FONT_EXTRACT_CMDS
	$(UNZIP) -o -d $(@D) $(JETBRAINS_MONO_FONT_DL_DIR)/$(JETBRAINS_MONO_FONT_SOURCE) \
		'fonts/variable/JetBrainsMono?wght?.ttf' OFL.txt
	mv $(@D)/fonts/variable/JetBrainsMono*.ttf $(@D)/JetBrainsMono-Variable.ttf
endef

define JETBRAINS_MONO_FONT_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/JetBrainsMono-Variable.ttf \
		$(TARGET_DIR)/usr/share/fonts/jetbrains-mono/JetBrainsMono-Variable.ttf
endef

$(eval $(generic-package))
