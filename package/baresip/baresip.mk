################################################################################
#
# baresip — SIP user agent (osyr call)
#
################################################################################

BARESIP_VERSION = 4.13.0
BARESIP_SOURCE = v$(BARESIP_VERSION).tar.gz
BARESIP_SITE = https://github.com/baresip/baresip/archive/refs/tags
BARESIP_LICENSE = BSD-3-Clause
BARESIP_LICENSE_FILES = LICENSE
BARESIP_DEPENDENCIES = host-pkgconf libre opus pipewire

# Only what osyr call uses. menu: the commands (dial, accept, hangup, mute, hold,
# sndcode) that ctrl_tcp runs; ctrl_tcp: JSON control on a Unix socket in the
# user's runtime folder (the patch), never a TCP port; srtp: SDES-SRTP over TLS;
# uuid: the instance id SIP outbound needs; auconv/auresamp: PipeWire's format and rate to the codec's.
BARESIP_MODULES = account menu ctrl_tcp uuid g711 opus srtp stun ice turn pipewire auconv auresamp

BARESIP_CONF_OPTS = \
	-DMODULES="$(subst $(space),;,$(BARESIP_MODULES))" \
	-DSTATIC=OFF

# No headers, cmake files or pkg-config on the image
define BARESIP_TRIM_INSTALL
	rm -rf $(TARGET_DIR)/usr/include/baresip.h $(TARGET_DIR)/usr/lib/cmake/baresip \
		$(TARGET_DIR)/usr/lib/pkgconfig/libbaresip.pc $(TARGET_DIR)/usr/share/baresip
endef
BARESIP_POST_INSTALL_TARGET_HOOKS += BARESIP_TRIM_INSTALL

$(eval $(cmake-package))
