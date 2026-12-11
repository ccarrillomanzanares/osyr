################################################################################
#
# osyr-call-capture — camera and screen of OSYR's private calls (docs/VIDEO-CALLS-PLAN.md 8.2)
#
################################################################################

# The source lives here (src/); the host build and its tests: scripts/call-view-hostbuild.sh,
# tests/call_capture_cases.py.
OSYR_CALL_CAPTURE_VERSION = 0.1.0
OSYR_CALL_CAPTURE_SITE = $(BR2_EXTERNAL_OSYR_PATH)/package/osyr-call-capture/src
OSYR_CALL_CAPTURE_SITE_METHOD = local
OSYR_CALL_CAPTURE_LICENSE = MIT
OSYR_CALL_CAPTURE_DEPENDENCIES = host-pkgconf host-wayland wayland wayland-protocols
OSYR_CALL_CAPTURE_MAKE_OPTS = \
	WAYLAND_SCANNER=$(HOST_DIR)/bin/wayland-scanner \
	WL_PROTOCOLS=$(STAGING_DIR)/usr/share/wayland-protocols

# MJPEG cameras through libjpeg(-turbo) when the image has it; YUYV only otherwise
ifeq ($(BR2_PACKAGE_JPEG),y)
OSYR_CALL_CAPTURE_DEPENDENCIES += jpeg
OSYR_CALL_CAPTURE_MAKE_OPTS += MJPEG=1
endif

define OSYR_CALL_CAPTURE_BUILD_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) $(TARGET_CONFIGURE_OPTS) -C $(@D) $(OSYR_CALL_CAPTURE_MAKE_OPTS)
endef

define OSYR_CALL_CAPTURE_INSTALL_TARGET_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) $(TARGET_CONFIGURE_OPTS) -C $(@D) $(OSYR_CALL_CAPTURE_MAKE_OPTS) \
		DESTDIR=$(TARGET_DIR) install
endef

$(eval $(generic-package))
