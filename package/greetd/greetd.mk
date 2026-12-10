################################################################################
#
# greetd — the login daemon behind OSYR's graphical login screen
#
################################################################################

GREETD_VERSION = 0.10.3
GREETD_SITE = https://git.sr.ht/~kennylevinsen/greetd
GREETD_SITE_METHOD = git
GREETD_LICENSE = GPL-3.0
GREETD_LICENSE_FILES = LICENSE
GREETD_DEPENDENCIES = linux-pam
# A workspace: only the daemon (greetd/), not agreety, fakegreet nor the ipc crate's examples
GREETD_SUBDIR = greetd

$(eval $(cargo-package))
