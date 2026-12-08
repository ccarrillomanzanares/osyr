################################################################################
#
# wf-recorder — screen recording for Wayland (osyr screen record)
#
################################################################################

WF_RECORDER_VERSION = 0.6.0
WF_RECORDER_SOURCE = v$(WF_RECORDER_VERSION).tar.gz
WF_RECORDER_SITE = https://github.com/ammen99/wf-recorder/archive/refs/tags
WF_RECORDER_LICENSE = MIT
WF_RECORDER_LICENSE_FILES = LICENSE
WF_RECORDER_DEPENDENCIES = host-pkgconf host-wayland wayland wayland-protocols ffmpeg libdrm libgbm libvpx opus
# One audio backend is enough: pulse, which pipewire-pulse answers (the native PipeWire one is not built)
WF_RECORDER_CONF_OPTS = -Dpipewire=disabled
ifeq ($(BR2_PACKAGE_PULSEAUDIO),y)
WF_RECORDER_DEPENDENCIES += pulseaudio
WF_RECORDER_CONF_OPTS += -Dpulse=enabled -Ddefault_audio_backend=pulse
else
WF_RECORDER_CONF_OPTS += -Dpulse=disabled
endif

$(eval $(meson-package))
