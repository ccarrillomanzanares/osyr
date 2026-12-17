################################################################################
#
# llama-cpp-asr — local speech recognition (Cohere Transcribe 2.0 Nano)
#
################################################################################

# A second llama.cpp, newer than the one that runs the assistant's model (Buildroot's llama-cpp, b8117):
# Cohere Transcribe 2.0 (an encoder-decoder speech model, tools/mtmd/models/cohere-asr-v2.cpp) is only in
# llama.cpp from v1.2.0 (16 Dec 2026). The assistant's llama.cpp is not moved to it in the same release: its
# model, the bench and the Vulkan path were all measured on b8117.
LLAMA_CPP_ASR_VERSION = 1.2.0
LLAMA_CPP_ASR_SOURCE = v$(LLAMA_CPP_ASR_VERSION).tar.gz
LLAMA_CPP_ASR_SITE = https://github.com/ggml-org/llama.cpp/archive/refs/tags
LLAMA_CPP_ASR_LICENSE = MIT
LLAMA_CPP_ASR_LICENSE_FILES = LICENSE

# Like the assistant's llama.cpp: baseline x86-64 and ggml picks the CPU variant at startup (AVX1 on the
# 2014 AMD A8 ... AVX-512), so one image is fast everywhere without SIGILL. Its own prefix, /opt/asr: its
# ggml is not the assistant's and the libggml*.so would clash in /usr/lib. CPU only (no Vulkan: the speech
# model is small and the graphics card, when there is one, is the assistant's). No HTTPS, no downloads, no
# web page, no subprocesses (the server's tools and router mode): only the server, on a Unix socket.
LLAMA_CPP_ASR_CONF_OPTS = \
	-DCMAKE_INSTALL_PREFIX=/opt/asr \
	-DCMAKE_INSTALL_RPATH=/opt/asr/lib \
	-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON \
	-DBUILD_SHARED_LIBS=ON \
	-DGGML_NATIVE=OFF \
	-DGGML_BACKEND_DL=ON \
	-DGGML_CPU_ALL_VARIANTS=ON \
	-DGGML_BACKEND_DIR=/opt/asr/lib \
	-DGGML_OPENMP=OFF \
	-DGGML_VULKAN=OFF \
	-DGGML_BLAS=OFF \
	-DLLAMA_FATAL_WARNINGS=OFF \
	-DLLAMA_BUILD_TESTS=OFF \
	-DLLAMA_BUILD_EXAMPLES=OFF \
	-DLLAMA_BUILD_TOOLS=ON \
	-DLLAMA_BUILD_SERVER=ON \
	-DLLAMA_BUILD_APP=OFF \
	-DLLAMA_BUILD_UI=OFF \
	-DLLAMA_USE_PREBUILT_UI=OFF \
	-DLLAMA_CONNECT=OFF \
	-DLLAMA_OPENSSL=OFF \
	-DLLAMA_SUBPROCESS=OFF

# Only the server (and, through ggml, the CPU variants it loads): the ~40 other tools are not built
LLAMA_CPP_ASR_BUILD_OPTS = --target llama-server

# (CMAKE_BUILD_WITH_INSTALL_RPATH above: the built server already looks for its libraries in /opt/asr/lib)
# Installed by hand: the server as asr-server (its own name, so that nothing takes it for the assistant's
# llama-server: osyr/slow.py, osyr-llama), its libraries and the CPU variants, all in /opt/asr/lib
define LLAMA_CPP_ASR_INSTALL_TARGET_CMDS
	rm -rf $(TARGET_DIR)/opt/asr
	$(INSTALL) -D -m 0755 $(LLAMA_CPP_ASR_BUILDDIR)/bin/llama-server $(TARGET_DIR)/opt/asr/bin/asr-server
	mkdir -p $(TARGET_DIR)/opt/asr/lib
	cp -a $(LLAMA_CPP_ASR_BUILDDIR)/bin/*.so* $(TARGET_DIR)/opt/asr/lib/
endef

$(eval $(cmake-package))
