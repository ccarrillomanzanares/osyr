---
id: build-and-image
title: The build: from this repository to an image
short: Build & image
summary: How Buildroot, the defconfig, our packages and the post-build scripts turn this repository into osyr.img and the VirtualBox appliance.
order: 10
kind: piece
status: stub
files:
  - Makefile
  - Config.in
  - external.desc
  - external.mk
  - configs/osyr_x86_64_defconfig
  - board/osyr/post-build.sh
  - board/osyr/post-image.sh
  - board/osyr/genimage.cfg
  - board/osyr/busybox.fragment
  - board/osyr/kernel/
  - board/osyr/users.txt
  - board/osyr/permissions.txt
  - package/
  - models/
  - scripts/download-model.sh
  - scripts/per-package-stale.py
  - scripts/disk-guard.sh
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
