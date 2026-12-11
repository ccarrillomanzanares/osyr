#!/bin/sh
# Builds osyr-call-capture and osyr-call-view (package/osyr-call-capture/src, package/osyr-call-view/src) with
# Buildroot's cross toolchain against its sysroot, READ-ONLY (nothing is written under the Buildroot tree), into
# build/view/ of this tree, for tests/call_capture_cases.py. They run on this machine through the target tree's
# own loader: <target>/lib/ld-linux-x86-64.so.2 --library-path <target>/lib:<target>/usr/lib build/view/...
# The viewer links the image's own libvpx (BR2_PACKAGE_LIBVPX, in the sysroot and the target tree): the same
# decoder it runs with on OSYR. Its build is also what the call tests decode with (OSYR_VIEW_BUILD, default build/view).
# Usage: scripts/call-view-hostbuild.sh       (OSYR_BR_OUTPUT: the Buildroot output dir, default ~/osyr/build/output)
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BR=${OSYR_BR_OUTPUT:-$HOME/osyr/build/output}
CCX=$BR/host/bin/x86_64-buildroot-linux-gnu-gcc
SYSROOT=$BR/host/x86_64-buildroot-linux-gnu/sysroot
SCANNER=$BR/host/bin/wayland-scanner
PROTO=$SYSROOT/usr/share/wayland-protocols
for f in "$CCX" "$SCANNER" "$PROTO/stable/xdg-shell/xdg-shell.xml" "$SYSROOT/usr/include/wayland-client.h" \
         "$SYSROOT/usr/include/vpx/vp8dx.h" "$SYSROOT/usr/lib/libvpx.so"; do
  [ -e "$f" ] || { echo "missing: $f (build the image first)" >&2; exit 1; }
done
MJPEG=0
[ -e "$SYSROOT/usr/include/jpeglib.h" ] && MJPEG=1
OUT=$ROOT/build/view
mkdir -p "$OUT/capture" "$OUT/view"
for p in capture view; do
  make -s -C "$ROOT/package/osyr-call-$p/src" O="$OUT/$p" CC="$CCX --sysroot=$SYSROOT" \
    CFLAGS="-O2 -g -fstack-protector-strong -D_FORTIFY_SOURCE=2" WAYLAND_SCANNER="$SCANNER" WL_PROTOCOLS="$PROTO" \
    WL_CFLAGS= WL_LIBS=-lwayland-client VPX_LIBS=-lvpx MJPEG=$MJPEG
  cp "$OUT/$p/osyr-call-$p" "$OUT/osyr-call-$p"
done
echo "built: $OUT/osyr-call-capture (MJPEG=$MJPEG) and $OUT/osyr-call-view (tests: python3 tests/call_capture_cases.py)"
