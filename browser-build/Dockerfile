# Base packages only. The compilers (clang, Rust, Node, sysroot...) are fetched by `mach bootstrap` into the cache
# directory of the work folder, as the source of each release asks for them.
# Pinned by digest (ubuntu:24.04 of December 2026): to update, put the digest of the new image here.
# The apt packages below are NOT pinned: they are what Ubuntu serves on the day the image is built.
FROM docker.io/library/ubuntu:24.04@sha256:b70dd3c4c01054b2d52f59986b17a9b070612a0a8eee1bc8a8dde885bd120e18
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential bzip2 ca-certificates curl file fonts-dejavu-core git gnupg locales m4 make procps \
    python3 python3-pip python3-venv unzip watchman xauth xvfb xz-utils zip zstd \
    libasound2t64 libdbus-glib-1-2 libgtk-3-0t64 libx11-xcb1 libxtst6 \
 && for l in en_US es_ES fr_FR ca_ES de_DE it_IT pt_PT; do echo "$l.UTF-8 UTF-8" >> /etc/locale.gen; done \
 && locale-gen
ENV LANG=en_US.UTF-8
