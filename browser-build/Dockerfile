# Base packages only. The compilers (clang, Rust, Node, sysroot...) are fetched by `mach bootstrap` into the cache
# directory of the work folder, as the source of each release asks for them.
FROM docker.io/library/ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential bzip2 ca-certificates curl file fonts-dejavu-core git gnupg locales m4 make procps \
    python3 python3-pip python3-venv unzip watchman xauth xvfb xz-utils zip zstd \
    libasound2t64 libdbus-glib-1-2 libgtk-3-0t64 libx11-xcb1 libxtst6 \
 && for l in en_US es_ES fr_FR ca_ES de_DE it_IT pt_PT; do echo "$l.UTF-8 UTF-8" >> /etc/locale.gen; done \
 && locale-gen
ENV LANG=en_US.UTF-8
