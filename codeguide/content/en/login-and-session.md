---
id: login-and-session
title: The login screen, the session and the lock screen
short: Login & session
summary: Who logs in and how: osyr-getty on tty1, the greetd login screen drawn in a terminal, the PAM stacks, osyr-session starting sway, and the lock screen.
order: 40
kind: piece
status: stub
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py
  - board/osyr/rootfs-overlay/etc/greetd/osyr.toml
  - board/osyr/rootfs-overlay/etc/pam.d/greetd
  - board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter
  - board/osyr/rootfs-overlay/etc/pam.d/login
  - board/osyr/rootfs-overlay/etc/pam.d/system-auth
  - board/osyr/rootfs-overlay/etc/security/faillock.conf
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-locked
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-sync
  - board/osyr/rootfs-overlay/usr/bin/osyr-session
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console
  - board/osyr/rootfs-overlay/etc/osyr/greeter/
  - board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/
  - board/osyr/rootfs-overlay/etc/systemd/system/user-970.slice.d/
  - board/osyr/rootfs-overlay/etc/systemd/logind.conf.d/osyr-greeter.conf
  - board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-greeter.conf
  - package/greetd/
  - scripts/login-preview.sh
  - scripts/login-preview/
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-lockimage
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-sleep-lock
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-sleep-lock.service
  - board/osyr/rootfs-overlay/etc/swaylock/config
  - package/swaylock/
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
