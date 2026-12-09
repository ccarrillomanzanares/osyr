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

# TARGET=PRESCOTT: the common code for any x86_64; DYNAMIC_ARCH adds the kernels of the
# AVX2 processors and up (the translator needs AVX2 anyway; every kernel would make it 35 MB)
# and chooses at run time. One thread (the translator runs on one); static only. BLAS and LAPACK
# both (FAISS in marian calls sgemm_, ssyrk_, sgeqrf_, dsyev_...), LAPACK from its C version
# (C_LAPACK: no Fortran compiler in the toolchain).
OSYR_OPENBLAS_MAKE_OPTS = $(TARGET_CONFIGURE_OPTS) CROSS=1 BINARY=64 \
	TARGET=PRESCOTT DYNAMIC_ARCH=1 DYNAMIC_LIST="HASWELL ZEN SKYLAKEX COOPERLAKE SAPPHIRERAPIDS" NOFORTRAN=1 C_LAPACK=1 \
	USE_THREAD=0 USE_OPENMP=0 NO_SHARED=1 NO_LAPACKE=1

# (libs, then netlib: both add to the one libopenblas.a, and together they corrupt it)
define OSYR_OPENBLAS_BUILD_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) $(OSYR_OPENBLAS_MAKE_OPTS) -C $(@D) libs
	$(TARGET_MAKE_ENV) $(MAKE) $(OSYR_OPENBLAS_MAKE_OPTS) -C $(@D) netlib
endef

define OSYR_OPENBLAS_INSTALL_STAGING_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) $(OSYR_OPENBLAS_MAKE_OPTS) -C $(@D) install \
		PREFIX=$(STAGING_DIR)/usr
endef

$(eval $(generic-package))
