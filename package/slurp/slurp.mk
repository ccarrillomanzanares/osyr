################################################################################
#
# slurp — select a region of the screen (osyr screen record --area)
#
################################################################################

SLURP_VERSION = 1.5.0
SLURP_SOURCE = v$(SLURP_VERSION).tar.gz
SLURP_SITE = https://github.com/emersion/slurp/archive/refs/tags
SLURP_LICENSE = MIT
SLURP_LICENSE_FILES = LICENSE
SLURP_DEPENDENCIES = host-pkgconf host-wayland wayland wayland-protocols cairo libxkbcommon
SLURP_CONF_OPTS = -Dman-pages=disabled

$(eval $(meson-package))
