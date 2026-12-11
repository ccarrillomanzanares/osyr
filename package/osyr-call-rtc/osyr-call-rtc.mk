################################################################################
#
# osyr-call-rtc — media helper of OSYR's private calls (docs/CALLS-PLAN.md 4.3.1)
#
################################################################################

# The source lives here (src/); the host build and its tests:
# scripts/call-rtc-hostbuild.sh, tests/call_rtc_cases.py, tests/call_rtc_video_cases.py, tests/call_page/rtc.js.
OSYR_CALL_RTC_VERSION = 0.3.0
OSYR_CALL_RTC_SITE = $(BR2_EXTERNAL_OSYR_PATH)/package/osyr-call-rtc/src
OSYR_CALL_RTC_SITE_METHOD = local
OSYR_CALL_RTC_LICENSE = MIT
OSYR_CALL_RTC_DEPENDENCIES = host-pkgconf libdatachannel openssl opus libvpx json-for-modern-cpp
OSYR_CALL_RTC_CONF_OPTS = -DOSYR_RTC_VERSION=$(OSYR_CALL_RTC_VERSION) -DOSYR_RTC_TESTS=OFF

ifeq ($(BR2_PACKAGE_PULSEAUDIO),y)
OSYR_CALL_RTC_DEPENDENCIES += pulseaudio
OSYR_CALL_RTC_CONF_OPTS += -DOSYR_RTC_PULSE=ON
else
OSYR_CALL_RTC_CONF_OPTS += -DOSYR_RTC_PULSE=OFF
endif

$(eval $(cmake-package))
