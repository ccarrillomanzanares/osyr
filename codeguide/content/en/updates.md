---
id: updates
title: Updates: signed code and new system images
short: Updates
summary: How a new version reaches a laptop: signed git tags for the code, a signed manifest for the image, the file-by-file copy into the other slot, the trial start and the way back.
order: 170
kind: piece
status: stub
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/live.py
  - scripts/publish.sh
  - scripts/release.sh
  - scripts/sign-release.sh
  - scripts/image-manifest.py
  - scripts/image-files.py
  - scripts/renew-manifest.sh
  - scripts/render-web.py
  - scripts/make-og.py
  - board/osyr/rootfs-overlay/etc/osyr/update.conf
  - board/osyr/rootfs-overlay/etc/osyr/update-signers
  - board/osyr/rootfs-overlay/etc/osyr/update-revoked
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service
commands: [update]
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
