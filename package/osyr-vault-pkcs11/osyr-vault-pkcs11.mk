################################################################################
#
# osyr-vault-pkcs11 — the password vault as a PKCS#11 module for OSYR Browser (docs/FIREFOX-MAIN-PLAN.md, stage 4b)
#
################################################################################

# The source lives here (src/). Native tests: tests/certbridge_cases.py (built with the test's copy of p11-kit's
# header, tests/data/p11-kit/). Built against p11-kit's pkcs11.h; linked with nothing but the C library.
OSYR_VAULT_PKCS11_VERSION = 1.0.0
OSYR_VAULT_PKCS11_SITE = $(BR2_EXTERNAL_OSYR_PATH)/package/osyr-vault-pkcs11/src
OSYR_VAULT_PKCS11_SITE_METHOD = local
OSYR_VAULT_PKCS11_LICENSE = MIT
OSYR_VAULT_PKCS11_DEPENDENCIES = p11-kit

define OSYR_VAULT_PKCS11_BUILD_CMDS
	$(TARGET_CC) $(TARGET_CFLAGS) -fPIC -shared -fvisibility=hidden -Wall -Wextra -Werror \
		-Wl,-z,relro,-z,now -I$(STAGING_DIR)/usr/include/p11-kit-1 \
		-o $(@D)/libosyr-vault-pkcs11.so $(@D)/osyr-vault-pkcs11.c $(TARGET_LDFLAGS) -lpthread
endef

define OSYR_VAULT_PKCS11_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/libosyr-vault-pkcs11.so $(TARGET_DIR)/usr/lib/osyr/libosyr-vault-pkcs11.so
endef

$(eval $(generic-package))
