################################################################################
#
# ipp-usb — IPP over USB: driverless USB printers for CUPS (osyr print)
#
################################################################################

IPP_USB_VERSION = 0.9.34
IPP_USB_SITE = $(call github,OpenPrinting,ipp-usb,$(IPP_USB_VERSION))
IPP_USB_LICENSE = BSD-2-Clause (ipp-usb), BSD-2-Clause (vendored goipp)
IPP_USB_LICENSE_FILES = LICENSE vendor/github.com/OpenPrinting/goipp/LICENSE
IPP_USB_GOMOD = github.com/OpenPrinting/ipp-usb
IPP_USB_DEPENDENCIES = host-pkgconf avahi libusb
# (upstream's Makefile builds with the same tag: no HTTP/2 in the binary)
IPP_USB_TAGS = nethttpomithttp2
IPP_USB_LDFLAGS = -s -w

# The binary goes where the systemd unit of the overlay looks for it
# (board/osyr/rootfs-overlay/etc/systemd/system/ipp-usb.service); the udev
# rule and the unit are OSYR's own, not upstream's. The quirks (what each
# maker's printers get wrong) and the configuration are upstream's: OSYR's
# own ipp-usb.conf in the overlay replaces the example.
define IPP_USB_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/bin/ipp-usb $(TARGET_DIR)/usr/sbin/ipp-usb
	$(INSTALL) -d -m 0755 $(TARGET_DIR)/usr/share/ipp-usb/quirks
	$(INSTALL) -m 0644 $(@D)/ipp-usb-quirks/*.conf $(TARGET_DIR)/usr/share/ipp-usb/quirks/
endef

$(eval $(golang-package))
