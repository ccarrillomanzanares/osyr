################################################################################
#
# osyr-call-view — the video window of OSYR's private calls (docs/VIDEO-CALLS-PLAN.md 8.2)
#
################################################################################

# The source lives here (src/); the host build and its tests: scripts/call-view-hostbuild.sh,
# tests/call_capture_cases.py.
OSYR_CALL_VIEW_VERSION = 0.2.0
OSYR_CALL_VIEW_SITE = $(BR2_EXTERNAL_OSYR_PATH)/package/osyr-call-view/src
OSYR_CALL_VIEW_SITE_METHOD = local
OSYR_CALL_VIEW_LICENSE = MIT
OSYR_CALL_VIEW_DEPENDENCIES = host-pkgconf host-wayland wayland wayland-protocols libvpx
OSYR_CALL_VIEW_MAKE_OPTS = \
	WAYLAND_SCANNER=$(HOST_DIR)/bin/wayland-scanner \
	WL_PROTOCOLS=$(STAGING_DIR)/usr/share/wayland-protocols

define OSYR_CALL_VIEW_BUILD_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) $(TARGET_CONFIGURE_OPTS) -C $(@D) $(OSYR_CALL_VIEW_MAKE_OPTS)
endef

define OSYR_CALL_VIEW_INSTALL_TARGET_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) $(TARGET_CONFIGURE_OPTS) -C $(@D) $(OSYR_CALL_VIEW_MAKE_OPTS) \
		DESTDIR=$(TARGET_DIR) install
endef

$(eval $(generic-package))
