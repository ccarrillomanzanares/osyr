---
id: security-hardening
title: Hardening and osyr security status
short: Hardening & status
summary: The system's own protections (firewall, kernel settings, sudo rules, setuid programs, private folders) and the read-only check that says which of them hold.
order: 180
kind: piece
status: stub
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secchecks.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secstatus.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ownfolders.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/seat.py
  - board/osyr/rootfs-overlay/etc/nftables.conf
  - board/osyr/rootfs-overlay/etc/nftables.d/README
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-firewall.service
  - board/osyr/rootfs-overlay/etc/sysctl.d/80-osyr-hardening.conf
  - board/osyr/rootfs-overlay/etc/sudoers.d/
  - board/osyr/rootfs-overlay/etc/osyr/security.conf
  - board/osyr/rootfs-overlay/usr/share/osyr/privileged-programs.txt
  - board/osyr/rootfs-overlay/etc/udev/rules.d/71-osyr-uaccess.rules
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-settings-root
  - board/osyr/rootfs-overlay/etc/pam.d/sudo
  - board/osyr/rootfs-overlay/etc/pam.d/sshd
  - board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-avahi.conf
commands: [security]
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
