################################################################################
#
# osyr-openblas — static OpenBLAS with run-time CPU detection (DYNAMIC_ARCH)
#
################################################################################

OSYR_OPENBLAS_VERSION = 0.3.34
OSYR_OPENBLAS_SOURCE = openblas-$(OSYR_OPENBLAS_VERSION).tar.gz
OSYR_OPENBLAS_SITE = https://github.com/OpenMathLib/OpenBLAS/releases/download/v$(OSYR_OPENBLAS_VERSION)
OSYR_OPENBLAS_LICENSE = BSD-3-Clause
OSYR_OPENBLAS_LICENSE_FILES = LICENSE
OSYR_OPENBLAS_INSTALL_STAGING = YES
OSYR_OPENBLAS_INSTALL_TARGET = NO

# TARGET=PRESCOTT: the common code for any x86_64; DYNAMIC_ARCH adds every kernel and
# chooses at run time. One thread (the translator runs on one); static only.
OSYR_OPENBLAS_MAKE_OPTS = $(TARGET_CONFIGURE_OPTS) CROSS=1 BINARY=64 \
	TARGET=PRESCOTT DYNAMIC_ARCH=1 ONLY_CBLAS=1 NOFORTRAN=1 \
	USE_THREAD=0 USE_OPENMP=0 NO_SHARED=1 NO_LAPACK=1 NO_LAPACKE=1

define OSYR_OPENBLAS_BUILD_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) $(OSYR_OPENBLAS_MAKE_OPTS) -C $(@D) libs
endef

define OSYR_OPENBLAS_INSTALL_STAGING_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) $(OSYR_OPENBLAS_MAKE_OPTS) -C $(@D) install \
		PREFIX=$(STAGING_DIR)/usr
endef

$(eval $(generic-package))
