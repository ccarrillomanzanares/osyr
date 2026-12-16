---
id: desktop
title: The desktop: sway, the bar, the look and accessibility
short: Desktop & look
summary: The graphical session after login: sway and its configuration, the top bar, themes and accent colours, notifications, the clipboard history, screens, idle and accessibility.
order: 100
kind: piece
status: stub
files:
  - board/osyr/rootfs-overlay/etc/sway/
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/display.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screen.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/a11y.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-a11y-take
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-idle
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/notify.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-notices
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clipboard.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-clipboard-pick
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-menu
  - board/osyr/rootfs-overlay/usr/bin/osyr-term
  - board/osyr/rootfs-overlay/usr/bin/osyr-status
  - board/osyr/rootfs-overlay/usr/bin/osyr-screenshot
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fontcache.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-screenrec
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-recbar
  - board/osyr/rootfs-overlay/etc/osyr/theme/
  - board/osyr/rootfs-overlay/etc/xdg/
  - board/osyr/rootfs-overlay/etc/fonts/local.conf
  - board/osyr/rootfs-overlay/etc/osyr/inputrc
  - board/osyr/rootfs-overlay/usr/share/X11/
  - package/mako/
  - package/swayidle/
  - package/grim/
  - package/slurp/
  - package/wtype/
  - package/wl-clipboard/
  - package/wl-mirror/
  - package/wf-recorder/
  - package/inter-font/
  - package/jetbrains-mono-font/
  - package/noto-emoji/
  - scripts/look-preview.sh
  - scripts/look-preview/
commands: [ui, a11y, clipboard, screen]
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
