################################################################################
#
# libdatachannel — WebRTC for the private calls helper osyr-call-rtc
# (docs/CALLS-PLAN.md 4.3.1)
#
################################################################################

# A git download with its submodules (libjuice, usrsctp, libsrtp, plog, json):
# the release tarballs do not carry them. The hash is that of the tarball
# Buildroot makes from the tag.
LIBDATACHANNEL_VERSION = v0.23.2
LIBDATACHANNEL_SITE = https://github.com/paullouisageneau/libdatachannel.git
LIBDATACHANNEL_SITE_METHOD = git
LIBDATACHANNEL_GIT_SUBMODULES = YES
LIBDATACHANNEL_LICENSE = MPL-2.0 (libdatachannel, libjuice), BSD-3-Clause (usrsctp, libsrtp), MIT (plog)
LIBDATACHANNEL_LICENSE_FILES = LICENSE deps/libjuice/LICENSE deps/usrsctp/LICENSE.md \
	deps/libsrtp/LICENSE deps/plog/LICENSE
LIBDATACHANNEL_INSTALL_STAGING = YES
LIBDATACHANNEL_DEPENDENCIES = openssl
# the bundled libsrtp refuses a build in its source tree
LIBDATACHANNEL_SUPPORTS_IN_SOURCE_BUILD = NO

# Measured in the P4 spike (10 Dec 2026): ~1 min, 3.0 MB stripped, needs only
# libssl/libcrypto and libstdc++ at run time.
LIBDATACHANNEL_CONF_OPTS = \
	-DUSE_GNUTLS=OFF \
	-DUSE_MBEDTLS=OFF \
	-DUSE_NICE=OFF \
	-DPREFER_SYSTEM_LIB=OFF \
	-DNO_WEBSOCKET=ON \
	-DNO_MEDIA=OFF \
	-DNO_EXAMPLES=ON \
	-DNO_TESTS=ON \
	-DWARNINGS_AS_ERRORS=OFF

$(eval $(cmake-package))
