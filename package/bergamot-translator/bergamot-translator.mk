################################################################################
#
# bergamot-translator — offline translation (Firefox Translations' engine)
#
# The recipe measured on the VPS on 8 Dec 2026 (docs/TRANSLATE-PLAN.md); not yet
# built by Buildroot. mozilla/translations is a large repository whose git submodules
# are mostly for training: only the seven the engine needs are downloaded, as
# GitHub archives pinned by commit, and put in place after the extraction.
#
################################################################################

BERGAMOT_TRANSLATOR_VERSION = 69c16b73f5e907466799d79e14b8df2241479c41
BERGAMOT_TRANSLATOR_SITE = $(call github,mozilla,translations,$(BERGAMOT_TRANSLATOR_VERSION))
BERGAMOT_TRANSLATOR_LICENSE = MPL-2.0 (inference), MIT (marian, sentencepiece, intgemm), BSD-3-Clause (FBGEMM, cpuinfo), Zlib (asmjit)
BERGAMOT_TRANSLATOR_LICENSE_FILES = LICENSE
BERGAMOT_TRANSLATOR_SUBDIR = inference
BERGAMOT_TRANSLATOR_DEPENDENCIES = openblas pcre2

# path inside the tree | GitHub repository | commit
BERGAMOT_TRANSLATOR_PARTS = \
	inference/3rd_party/ssplit-cpp|browsermt/ssplit-cpp|a311f9865ade34db1e8e080e6cc146f55dafb067 \
	inference/marian-fork/src/3rd_party/sentencepiece|browsermt/sentencepiece|ae41b7740d7006596bb9257e83340b2620db9d00 \
	inference/marian-fork/src/3rd_party/intgemm|kpu/intgemm|f7401513da71758dacce52fed1c7855549abee59 \
	inference/marian-fork/src/3rd_party/fbgemm|marian-nmt/FBGEMM|0e33146d3e7f070c7de9494efef49147a9d20558 \
	inference/marian-fork/src/3rd_party/fbgemm/third_party/asmjit|asmjit/asmjit|4da474ac9aa2689e88d5e40a2f37628f302d7e3c \
	inference/marian-fork/src/3rd_party/fbgemm/third_party/cpuinfo|pytorch/cpuinfo|d5e37adf1406cf899d7d9ec1d317c47506ccb970 \
	inference/marian-fork/src/3rd_party/fbgemm/third_party/googletest|google/googletest|0fc5466dbb9e623029b1ada539717d10bd45e99e

BERGAMOT_TRANSLATOR_EXTRA_DOWNLOADS = $(foreach p,$(BERGAMOT_TRANSLATOR_PARTS),\
	https://github.com/$(word 2,$(subst |, ,$(p)))/archive/$(word 3,$(subst |, ,$(p))).tar.gz)

define BERGAMOT_TRANSLATOR_PLACE_PARTS
	$(foreach p,$(BERGAMOT_TRANSLATOR_PARTS),
		rm -rf $(@D)/$(word 1,$(subst |, ,$(p)))
		mkdir -p $(@D)/$(word 1,$(subst |, ,$(p)))
		$(TAR) -xzf $(BERGAMOT_TRANSLATOR_DL_DIR)/$(word 3,$(subst |, ,$(p))).tar.gz \
			--strip-components=1 -C $(@D)/$(word 1,$(subst |, ,$(p)))
	)
endef
BERGAMOT_TRANSLATOR_POST_EXTRACT_HOOKS += BERGAMOT_TRANSLATOR_PLACE_PARTS

# x86-64-v3, never 'native' (the build machine is not the laptop); no git submodule
# fetching at configure time; marian needs a BLAS (cblas_sgemm) or it aborts at the
# first translation; the old third-party CMakeLists need the policy floor on cmake 4
BERGAMOT_TRANSLATOR_CONF_OPTS = \
	-DBUILD_ARCH=x86-64-v3 \
	-DUSE_FBGEMM=ON \
	-DCOMPILE_CPU=ON \
	-DCOMPILE_CUDA=OFF \
	-DUSE_MKL=OFF \
	-DUSE_NCCL=OFF \
	-DUSE_DOXYGEN=OFF \
	-DUSE_STATIC_LIBS=ON \
	-DGIT_SUBMODULE=OFF \
	-DUSE_WASM_COMPATIBLE_SOURCE=OFF \
	-DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
	-DBLAS_LIBRARIES=$(STAGING_DIR)/usr/lib/libopenblas.so \
	-Dcblas_openblas_LIBRARY=$(STAGING_DIR)/usr/lib/libopenblas.so \
	-DCMAKE_C_STANDARD_LIBRARIES=-lm

# Only the command line program (the project has no install rule for it)
define BERGAMOT_TRANSLATOR_BUILD_CMDS
	$(TARGET_MAKE_ENV) $(BR2_CMAKE) --build $(BERGAMOT_TRANSLATOR_BUILDDIR) \
		-j$(PARALLEL_JOBS) --target translator-cli
endef

define BERGAMOT_TRANSLATOR_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(BERGAMOT_TRANSLATOR_BUILDDIR)/src/app/translator-cli \
		$(TARGET_DIR)/usr/bin/translator-cli
endef

$(eval $(cmake-package))
