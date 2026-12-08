################################################################################
#
# libre — SIP/RTP library for baresip (osyr call)
#
################################################################################

LIBRE_VERSION = 4.13.0
LIBRE_SOURCE = v$(LIBRE_VERSION).tar.gz
LIBRE_SITE = https://github.com/baresip/re/archive/refs/tags
LIBRE_LICENSE = BSD-3-Clause
LIBRE_LICENSE_FILES = LICENSE
LIBRE_INSTALL_STAGING = YES
LIBRE_DEPENDENCIES = openssl zlib

LIBRE_CONF_OPTS = \
	-DUSE_OPENSSL=ON \
	-DUSE_UNIXSOCK=ON \
	-DLIBRE_BUILD_STATIC=OFF \
	-DLIBRE_BUILD_SHARED=ON

$(eval $(cmake-package))
