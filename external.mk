################################################################################
#
# OSYR — tweaks to Buildroot packages
#
# Buildroot includes this file AFTER package/*/*.mk, and the cmake options
# (<PKG>_CONF_OPTS) are expanded when the recipe runs, so what is added here
# does reach the build without copying the package.
#
################################################################################

include $(sort $(wildcard $(BR2_EXTERNAL_OSYR_PATH)/package/*/*.mk))

# llama.cpp with ALL x86 CPU variants in a single image.
# The system is built for baseline x86-64 (runs on any 64-bit PC) and ggml
# picks at runtime the fastest variant the CPU supports: AVX1 on an old
# AMD A8, AVX-512 on an i5-1035G1. Without this we would have to choose
# between slow everywhere or SIGILL on old CPUs.
# The backend libraries (libggml-cpu-*.so) are installed next to the
# binaries; GGML_BACKEND_DIR sets where llama-server looks for them.
LLAMA_CPP_CONF_OPTS += \
	-DGGML_NATIVE=OFF \
	-DGGML_BACKEND_DL=ON \
	-DGGML_CPU_ALL_VARIANTS=ON \
	-DGGML_BACKEND_DIR=/usr/lib/ggml

# The Vulkan backend (libggml-vulkan.so, next to the CPU ones) compiles its
# shaders with glslc at build time: OSYR's host-shaderc provides it.
ifeq ($(BR2_PACKAGE_LLAMA_CPP_VULKAN),y)
LLAMA_CPP_DEPENDENCIES += host-shaderc
# The package's rules were already generated when this file is read: the line
# above only reaches what is expanded later (the per-package copy), so the
# order has to be given by hand or a build from scratch never builds glslc.
$(LLAMA_CPP_TARGET_CONFIGURE): | host-shaderc
llama-cpp-depends: host-shaderc
LLAMA_CPP_CONF_OPTS += -DVulkan_GLSLC_EXECUTABLE=$(HOST_DIR)/bin/glslc
endif

# llama-server: a slot's context checkpoints are dropped with its prompt (a restore from a saved file, a failed
# restore, an erase), so a checkpoint of the sequence the slot held before is never loaded for a new one; the chat
# restores saved prompts into its slot (board/osyr/patches/llama-cpp, 22 Dec 2026). (An image built before this needs
# 'make llama-cpp-dirclean'.)
define LLAMA_CPP_OSYR_CHECKPOINTS
	$(APPLY_PATCHES) $(@D) $(BR2_EXTERNAL_OSYR_PATH)/board/osyr/patches/llama-cpp \*.patch
endef
LLAMA_CPP_POST_PATCH_HOOKS += LLAMA_CPP_OSYR_CHECKPOINTS

# cog for the Falken browser (docs/BROWSER-PLAN.md): --sandbox-ro-path shows the web process, always in
# bubblewrap with the WPE 2.0 API, the folder of the browser's link, read-only ($XDG_RUNTIME_DIR/falken/
# browser-link, one socket that the web extension connects to). 0002 and 0003 (19 Dec 2026): the window's title and
# address; a window a page's script opens (a sign-in popup) is a view of its own, related to its opener, on top in
# the same window, instead of loading in place (docs/BROWSER-PLAN.md). 0004: --client-certificate-helper asks OSYR's
# vault when a site asks for a TLS client certificate (docs/PASSWORDS-PLAN.md, section 6). 0005: the tab bar's file and
# the tab keys, and what keeps a tab awake; 0006: Ctrl+T, the address prompt for a new tab; 0007: the launcher says when a
# tab holds a certificate yes (docs/BROWSER-PLAN.md section 14). 0008 to 0010 (20 Dec 2026, docs/BROWSER-PLAN.md section
# 15): text selected with the mouse (the held buttons in pointer events), the desktop's clipboard (paste, copy, a
# picture), a page's file chooser (osyr-file-pick). The patches live with the extension's package, applied in order. (A cog built before a patch was added needs 'make cog-dirclean'.)
define COG_FALKEN_SANDBOX_PATH
	$(APPLY_PATCHES) $(@D) $(BR2_EXTERNAL_OSYR_PATH)/package/falken-browser-ext/cog \*.patch
endef
ifeq ($(BR2_PACKAGE_FALKEN_BROWSER_EXT),y)
COG_POST_PATCH_HOOKS += COG_FALKEN_SANDBOX_PATH
endif

# wmenu (osyr-menu: Super+D, Super+O, the browser's Ctrl+L): ignore keys until a keymap comes instead of crashing
# when the keyboard that started it is gone (board/osyr/patches/wmenu, 19 Dec 2026); and the editing keys of every window
# (0002, 25 Dec 2026: an image built before it needs 'make wmenu-dirclean').
define WMENU_OSYR_KEYMAP
	$(APPLY_PATCHES) $(@D) $(BR2_EXTERNAL_OSYR_PATH)/board/osyr/patches/wmenu \*.patch
endef
WMENU_POST_PATCH_HOOKS += WMENU_OSYR_KEYMAP

# bash: read /etc/bash.bashrc in every interactive shell (the prompt's editing keys: board/osyr/patches/bash, 25 Dec
# 2026). (An image built before this needs 'make bash-dirclean', and 'make readline-dirclean' for the defconfig's
# BR2_PACKAGE_READLINE_BRACKETED_PASTE.)
define BASH_OSYR_SYSTEM_BASHRC
	$(APPLY_PATCHES) $(@D) $(BR2_EXTERNAL_OSYR_PATH)/board/osyr/patches/bash \*.patch
endef
BASH_POST_PATCH_HOOKS += BASH_OSYR_SYSTEM_BASHRC

# foot (the terminal): the jump labels of URL mode (Ctrl+Shift+O opens a link, Ctrl+Shift+Y copies it) always show the
# address the link really goes to, as an OSC 8 link's text can say another (board/osyr/patches/foot, 23 Dec 2026).
# And the keys and the mouse of every window: Ctrl+C copies only with text selected, a drag selects also when the
# program takes the mouse (0003, 0004; 25 Dec 2026). (An image built before this needs 'make foot-dirclean'.)
define FOOT_OSYR_URL_LABELS
	$(APPLY_PATCHES) $(@D) $(BR2_EXTERNAL_OSYR_PATH)/board/osyr/patches/foot \*.patch
endef
FOOT_POST_PATCH_HOOKS += FOOT_OSYR_URL_LABELS

# WPEBackend-fdo (the browser engine's display, inside cog): create the object Mesa asks for with
# get_surface_feedback; without it a web process used again after a cross-site navigation was cut from the display
# and the tab showed no new page (board/osyr/patches/wpebackend-fdo, docs/BROWSER-PLAN.md section 12, 20 Dec 2026).
# (An image built before this needs 'make wpebackend-fdo-dirclean'.)
define WPEBACKEND_FDO_OSYR_SURFACE_FEEDBACK
	$(APPLY_PATCHES) $(@D) $(BR2_EXTERNAL_OSYR_PATH)/board/osyr/patches/wpebackend-fdo \*.patch
endef
WPEBACKEND_FDO_POST_PATCH_HOOKS += WPEBACKEND_FDO_OSYR_SURFACE_FEEDBACK

# SQLite with full-text search (FTS5) for osyr files search (docs/DOCSEARCH-PLAN.md): Buildroot only
# offers FTS3. About 200 KB more in libsqlite3. (An image built before this needs 'make sqlite-dirclean'.)
SQLITE_CFLAGS += -DSQLITE_ENABLE_FTS5

# Printing (osyr print, docs/SECURITY.md "Printing"). ipp-usb publishes a USB printer on the
# loopback only; Avahi 0.8 already takes the loopback in (the patch in ipp-usb's avahi/ folder is
# for older versions), so nothing is patched.

# CUPS keeps only what driverless printing uses: its web pages, the backends that look for
# printers by other means (snmp asks the whole network, usb would fight ipp-usb for the
# printer, lpd, socket and serial need drivers) and cups-filters' daemon for other
# computers' shared printers go. What is left: ipp/ipps and dnssd (IPP Everywhere and AirPrint).
define CUPS_OSYR_DRIVERLESS_ONLY
	rm -rf $(TARGET_DIR)/usr/share/cups/doc-root $(TARGET_DIR)/usr/share/cups/templates \
		$(TARGET_DIR)/usr/share/cups/examples $(TARGET_DIR)/usr/share/doc/cups \
		$(TARGET_DIR)/usr/share/cups/ipptool
	# (CUPS's own translations, 0.4 MB a language: OSYR runs its programs in English and says it itself)
	rm -f $(TARGET_DIR)/usr/share/locale/*/cups_*.po
	rm -f $(addprefix $(TARGET_DIR)/usr/lib/cups/backend/,usb snmp lpd socket serial parallel)
endef
CUPS_POST_INSTALL_TARGET_HOOKS += CUPS_OSYR_DRIVERLESS_ONLY
define CUPS_FILTERS_OSYR_DRIVERLESS_ONLY
	rm -f $(TARGET_DIR)/usr/sbin/cups-browsed $(TARGET_DIR)/usr/lib/systemd/system/cups-browsed.service \
		$(TARGET_DIR)/etc/cups/cups-browsed.conf
	rm -f $(addprefix $(TARGET_DIR)/usr/lib/cups/backend/,beh implicitclass parallel serial)
	rm -rf $(TARGET_DIR)/usr/share/doc/cups-filters
endef
CUPS_FILTERS_POST_INSTALL_TARGET_HOOKS += CUPS_FILTERS_OSYR_DRIVERLESS_ONLY

# Scanning (osyr scan): SANE gives libsane, its loader and scanimage; the scanners themselves
# are sane-airscan's (eSCL and WSD). Of SANE's own backends only the tiny "test" one is built
# (an empty list would build all ~90): /etc/sane.d/dll.conf of the overlay loads none of them.
# saned, which would share this computer's scanners on the network, goes with its units.
SANE_BACKENDS_CONF_ENV += BACKENDS="test"
define SANE_BACKENDS_OSYR_NO_SANED
	rm -f $(TARGET_DIR)/usr/sbin/saned $(TARGET_DIR)/usr/lib/systemd/system/saned.socket \
		$(TARGET_DIR)/usr/lib/systemd/system/saned@.service $(TARGET_DIR)/etc/sane.d/saned.conf
	rm -f $(TARGET_DIR)/usr/lib/sane/libsane-test.so*
	rm -rf $(TARGET_DIR)/usr/share/doc/sane-backends
endef
SANE_BACKENDS_POST_INSTALL_TARGET_HOOKS += SANE_BACKENDS_OSYR_NO_SANED
SANE_BACKENDS_TARGET_FINALIZE_HOOKS += SANE_BACKENDS_OSYR_NO_SANED

# Wifi of the RTL8723BE (rtl8723be): the driver asks first for rtlwifi/rtl8723befw_36.bin, the newer firmware,
# and only falls back to rtl8723befw.bin; Buildroot's list (RTL_87XX) installs only the old one, although the
# linux-firmware tarball has both (seen on the owner's laptop, 10 Dec 2026). Same licence (LICENCE.rtlwifi_firmware).
# The list is read when the recipe runs; an image built before this needs 'make linux-firmware-rebuild'.
ifeq ($(BR2_PACKAGE_LINUX_FIRMWARE_RTL_87XX),y)
LINUX_FIRMWARE_FILES += rtlwifi/rtl8723befw_36.bin
endif
