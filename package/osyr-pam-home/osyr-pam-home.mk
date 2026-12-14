################################################################################
#
# osyr-pam-home — pam_osyr_home.so, the per-person home's unlock at login (docs/MULTIUSER-PLAN.md 2.3.2)
#
################################################################################

# The source lives here (src/). Native tests: tests/pamhome_cases.py (package E).
OSYR_PAM_HOME_VERSION = 0.1.0
OSYR_PAM_HOME_SITE = $(BR2_EXTERNAL_OSYR_PATH)/package/osyr-pam-home/src
OSYR_PAM_HOME_SITE_METHOD = local
OSYR_PAM_HOME_LICENSE = MIT
OSYR_PAM_HOME_DEPENDENCIES = linux-pam

define OSYR_PAM_HOME_BUILD_CMDS
	$(TARGET_CC) $(TARGET_CFLAGS) -fPIC -shared -Wall -Wextra -Werror \
		-o $(@D)/pam_osyr_home.so $(@D)/pam_osyr_home.c $(TARGET_LDFLAGS) -lpam
endef

define OSYR_PAM_HOME_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/pam_osyr_home.so $(TARGET_DIR)/usr/lib/security/pam_osyr_home.so
endef

$(eval $(generic-package))
