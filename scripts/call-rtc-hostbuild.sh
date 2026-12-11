#!/bin/sh
# Builds osyr-call-rtc (package/osyr-call-rtc/src) and its unit tests for THIS machine, for the tests
# tests/call_rtc_cases.py and tests/call_page/rtc.js. Everything goes under build/host/ (about 230 MB; delete it
# when done): libdatachannel v0.23.2 (git, with submodules; the commit Buildroot's package pins), Opus and
# libvpx 1.16.0 (VP8 only, static, plain C like the image's --target=generic-gnu) from Buildroot's download if
# present (else the release tarballs), and PulseAudio 17.0's headers, linked against the
# system's libpulse-simple.so.0 (a .pc file made here). Needs cmake, g++, git, libssl-dev, curl.
# Usage: scripts/call-rtc-hostbuild.sh           (OSYR_RTC_JOBS=N, 8 by default)
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
H=$ROOT/build/host
P=$H/prefix
J=${OSYR_RTC_JOBS:-8}
DL=$ROOT/build/buildroot/dl
[ -d "$DL" ] || DL=$(cd "$ROOT/../osyr/build/buildroot/dl" 2>/dev/null && pwd || echo /nonexistent)
mkdir -p "$H" "$P/lib/pkgconfig" "$P/include/pulse"
cd "$H"

if [ ! -f "$P/lib/libdatachannel.so" ]; then
  [ -d ldc ] || git clone -q --depth 1 -b v0.23.2 --recurse-submodules --shallow-submodules \
    https://github.com/paullouisageneau/libdatachannel.git ldc
  cmake -S ldc -B ldc-build -DCMAKE_BUILD_TYPE=Release -DNO_WEBSOCKET=ON -DNO_EXAMPLES=ON -DNO_TESTS=ON \
    -DUSE_GNUTLS=OFF -DUSE_NICE=OFF -DCMAKE_INSTALL_PREFIX="$P" >/dev/null
  cmake --build ldc-build -j"$J" >ldc.log 2>&1
  cmake --install ldc-build >>ldc.log 2>&1
fi

if [ ! -f "$P/lib/libopus.a" ]; then
  T=$DL/opus/opus-1.6.1.tar.gz
  [ -f "$T" ] || { curl -fsSLo opus-1.6.1.tar.gz https://downloads.xiph.org/releases/opus/opus-1.6.1.tar.gz; T=$H/opus-1.6.1.tar.gz; }
  tar xzf "$T"
  cmake -S opus-1.6.1 -B opus-build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$P" \
    -DOPUS_BUILD_SHARED_LIBRARY=OFF -DCMAKE_POSITION_INDEPENDENT_CODE=ON >/dev/null
  cmake --build opus-build -j"$J" >opus.log 2>&1
  cmake --install opus-build >>opus.log 2>&1
fi

if [ ! -f "$P/lib/libvpx.a" ]; then
  T=$DL/libvpx/libvpx-1.16.0.tar.gz
  [ -f "$T" ] || { curl -fsSLo libvpx-1.16.0.tar.gz https://github.com/webmproject/libvpx/archive/v1.16.0/libvpx-1.16.0.tar.gz; T=$H/libvpx-1.16.0.tar.gz; }
  rm -rf libvpx-1.16.0 && tar xzf "$T"
  (cd libvpx-1.16.0 && ./configure --target=generic-gnu --prefix="$P" --enable-pic --enable-static --disable-shared \
    --disable-examples --disable-docs --disable-unit-tests --disable-tools --disable-vp9 --enable-vp8 >"$H/vpx.log" 2>&1 &&
    make -j"$J" >>"$H/vpx.log" 2>&1 && make install >>"$H/vpx.log" 2>&1)
fi

if [ ! -f "$P/include/pulse/simple.h" ]; then
  T=$DL/pulseaudio/pulseaudio-17.0.tar.xz
  [ -f "$T" ] || { curl -fsSLo pulseaudio-17.0.tar.xz https://freedesktop.org/software/pulseaudio/releases/pulseaudio-17.0.tar.xz; T=$H/pulseaudio-17.0.tar.xz; }
  mkdir -p pa && tar xJf "$T" -C pa --wildcards 'pulseaudio-17.0/src/pulse/*.h' 'pulseaudio-17.0/src/pulse/version.h.in'
  sed -e 's/@PA_MAJORMINOR@/17.0/;s/@PACKAGE_VERSION@/17.0/;s/@PA_API_VERSION@/12/;s/@PA_PROTOCOL_VERSION@/35/' \
      -e 's/@PA_MAJOR@/17/;s/@PA_MINOR@/0/;s/@PA_MICRO@/0/' pa/pulseaudio-17.0/src/pulse/version.h.in > pa/pulseaudio-17.0/src/pulse/version.h
  cp pa/pulseaudio-17.0/src/pulse/*.h "$P/include/pulse/"
fi
SYS=$(dirname "$(ldconfig -p | awk '/libpulse-simple.so.0 /{print $NF; exit}')")
ln -sf "$SYS/libpulse-simple.so.0" "$P/lib/libpulse-simple.so"
ln -sf "$SYS/libpulse.so.0" "$P/lib/libpulse.so"
printf 'Name: libpulse-simple\nDescription: host shim for osyr-call-rtc tests\nVersion: 17.0\nLibs: -L%s/lib -lpulse-simple -lpulse\nCflags: -I%s/include\n' \
  "$P" "$P" > "$P/lib/pkgconfig/libpulse-simple.pc"

PKG_CONFIG_PATH=$P/lib/pkgconfig cmake -S "$ROOT/package/osyr-call-rtc/src" -B rtc-build \
  -DCMAKE_PREFIX_PATH="$P" -DNLOHMANN_JSON_INCLUDE="$H/ldc/deps/json/include" -DOSYR_RTC_TESTS=ON \
  -DCMAKE_BUILD_RPATH="$P/lib" >/dev/null
cmake --build rtc-build -j"$J"
echo "built: $H/rtc-build/osyr-call-rtc (tests: python3 tests/call_rtc_cases.py; node tests/call_page/rtc.js)"
