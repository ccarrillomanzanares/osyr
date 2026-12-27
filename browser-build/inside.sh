#!/bin/bash
# Runs inside the container (started by build.sh). /work is the work folder, /recipe this directory (read only).
set -euo pipefail
version=$1
recipe=/recipe
pinned=14F26682D0916CDD81E37B6D61B7B526D98F0353   # "Mozilla Software Releases", keys/mozilla-release-key.asc
releases=https://ftp.mozilla.org/pub/firefox/releases
locales="es-ES fr ca de it pt-PT"                 # besides en-US: the languages of OSYR
export HOME=/work/cache/home MOZBUILD_STATE_PATH=/work/cache/mozbuild MACH_NO_TERMINAL_FOOTER=1
export PATH=$HOME/.cargo/bin:$PATH
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$HOME" "$MOZBUILD_STATE_PATH" /work/dl /work/result /work/src /work/cache/l10n /work/logs
# The results belong to whoever owns the work folder (seen from here: that user with docker, root with rootless podman)
trap 'chown -R "$(stat -c %u:%g /work/logs)" /work/result /work/logs /work/dl 2>/dev/null || true' EXIT
started=$(date +%s)
step() { echo; echo "=== $* (+$(( $(date +%s) - started )) s)"; }
fetch() { curl --fail --silent --show-error --location --proto '=https' --retry 3 -o "$2" "$1"; }

step "version"
if [ "$version" = latest ]; then
  fetch https://product-details.mozilla.org/1.0/firefox_versions.json /tmp/versions.json
  version=$(python3 -I -c 'import json; print(json.load(open("/tmp/versions.json"))["FIREFOX_ESR"])')
fi
[[ $version =~ ^[0-9]+(\.[0-9]+){1,2}esr$ ]] || { echo "not an ESR version: $version" >&2; exit 1; }
echo "Firefox ESR $version"
[ -n "${UPDATE_LOCK:-}" ] || python3 -I -B "$recipe/lock.py" has "$recipe/toolchains.lock" "$version"

step "source: download and verify"
dl=/work/dl/$version
mkdir -p "$dl"
tarball=firefox-$version.source.tar.xz
fetch "$releases/$version/SHA512SUMS" "$dl/SHA512SUMS"
fetch "$releases/$version/SHA512SUMS.asc" "$dl/SHA512SUMS.asc"
fetch "$releases/$version/KEY" "$dl/KEY"     # only for new signing subkeys: trust comes from the pinned primary key
[ -f "$dl/$tarball" ] || { fetch "$releases/$version/source/$tarball" "$dl/$tarball.part"; mv "$dl/$tarball.part" "$dl/$tarball"; }
gnupg=$(mktemp -d)
g() { gpg --homedir "$gnupg" --batch --no-options --no-auto-key-retrieve "$@"; }
echo > "$gnupg/common.conf"
g --quiet --import "$recipe/keys/mozilla-release-key.asc"
[ "$(g --with-colons --list-keys | awk -F: '$1=="pub"{p=1} $1=="fpr"&&p{print $10; p=0}')" = "$pinned" ] \
  || { echo "keys/mozilla-release-key.asc is not the pinned key alone" >&2; exit 1; }
g --quiet --import "$dl/KEY" 2>/dev/null || true
status=$(g --status-fd 1 --verify "$dl/SHA512SUMS.asc" "$dl/SHA512SUMS" 2>"$dl/gpg.log" || true)
if grep -qE '^\[GNUPG:\] (BADSIG|ERRSIG|EXPSIG|EXPKEYSIG|REVKEYSIG|NO_PUBKEY)' <<< "$status" \
   || [ "$(awk '$2=="VALIDSIG"{print $NF}' <<< "$status")" != "$pinned" ]; then
  echo "BAD SIGNATURE on SHA512SUMS" >&2; echo "$status" >&2; exit 1
fi
signed=$(date -u -d "@$(awk '$2=="VALIDSIG"{print $5}' <<< "$status")" +%Y-%m-%dT%H:%M:%SZ)
echo "SHA512SUMS: good signature of $signed, certified by $pinned"
want=$(awk -v f="source/$tarball" '$2==f{print $1}' "$dl/SHA512SUMS")
have=$(sha512sum "$dl/$tarball" | cut -d' ' -f1)
[ -n "$want" ] && [ "$want" = "$have" ] || { echo "SHA-512 of $tarball does not match" >&2; rm -f "$dl/$tarball"; exit 1; }
echo "$tarball: SHA-512 matches"

step "source: unpack"
src=/work/src/$version
obj=/work/obj
[ -n "${PGO:-}" ] && obj=/work/obj-pgo
# What a prepared source depends on: written into it once it is complete, required to reuse it
prepared="recipe ${RECIPE_COMMIT:-unknown}
source $want
files $(cd "$recipe" && find patches branding debrand.py gen_branding.py artwork.txt inside.sh -type f -print0 \
         | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)"
incremental=false
if [ -n "${KEEP_OBJ:-}" ] && [ -f "$src/.prepared" ] && [ "$(cat "$src/.prepared")" = "$prepared" ]; then
  echo "reusing the prepared source"
  [ -e "$obj/config.status" ] && incremental=true
else
  # (also with KEEP_OBJ: objects built from other sources are not to be trusted; obj is a mount point)
  mkdir -p "$obj"
  find "$obj" -mindepth 1 -delete
  rm -rf "$src"
  mkdir -p "$src"
  tar -xJf "$dl/$tarball" -C "$src" --strip-components=1

  step "translations"
  l10n=/work/cache/l10n
  [ -d "$l10n/.git" ] || git init -q "$l10n"
  git config --global --add safe.directory "$l10n"
  revisions=$(python3 -I -c 'import json,sys
d = json.load(open(sys.argv[1]))
for l in sys.argv[2:]: print(l, d[l]["revision"])' "$src/browser/locales/l10n-changesets.json" $locales)
  echo "$revisions"
  rm -rf /work/src/l10n
  mkdir -p /work/src/l10n
  while read -r locale rev; do
    [[ $rev =~ ^[0-9a-f]{40}$ ]] || { echo "no pinned translation revision for $locale" >&2; exit 1; }
    # the commit id named by the signed source is what git checks the download against
    git -C "$l10n" cat-file -e "$rev^{commit}" 2>/dev/null \
      || git -C "$l10n" fetch -q --depth 1 https://github.com/mozilla-l10n/firefox-l10n.git "$rev"
    git -C "$l10n" archive "$rev" "$locale" | tar -x -C /work/src/l10n
  done <<< "$revisions"

  step "our branding and changes"
  cp -r "$recipe/branding/osyr" "$src/browser/branding/osyr"
  for p in "$recipe"/patches/*.patch; do
    echo "$p"
    patch -d "$src" -p1 --forward --fuzz=0 --no-backup-if-mismatch < "$p"
  done
  python3 -I -B "$recipe/debrand.py" "$src" /work/src/l10n $locales
  printf '%s' "$prepared" > "$src/.prepared"
fi
if [ -z "${KEEP_OBJ:-}" ]; then
  # A release compiles with nothing left from before: compilers downloaded again and compared with toolchains.lock
  mkdir -p "$obj"
  find "$obj" -mindepth 1 -delete
  rm -rf "$MOZBUILD_STATE_PATH" "$HOME/.cargo" "$HOME/.rustup"
  mkdir -p "$MOZBUILD_STATE_PATH"
fi
export MOZCONFIG=/work/src/mozconfig
{ cat "$recipe/mozconfig"
  echo "ac_add_options --with-l10n-base=/work/src/l10n"
  echo "mk_add_options MOZ_OBJDIR=$obj"
  echo "mk_add_options MOZ_PARALLEL_BUILD=${JOBS:-14}"
  if [ -n "${PGO:-}" ]; then
    echo "ac_add_options --enable-lto=cross"
    echo "ac_add_options MOZ_PGO=1"
  fi
} > "$MOZCONFIG"
cd "$src"

step "toolchains (mach bootstrap)"
t=$(date +%s)
apt-get update -qq
./mach --no-interactive bootstrap --application-choice browser > /work/logs/bootstrap.log 2>&1 \
  || { tail -40 /work/logs/bootstrap.log; exit 1; }
echo "TIME bootstrap $(( $(date +%s) - t ))"
# The Rust that Mozilla builds this release with, not the newest one: a newer Rust carries a newer LLVM than the
# release's clang, and the PGO+LTO link fails on it
rust=$(python3 -I -c 'import re,sys
blocks = re.split(r"(?m)^(?=\S)", open(sys.argv[1]).read())
found = [re.search(r"\x27--channel\x27,\s*\x27([0-9.]+)\x27", b) for b in blocks if "symbol: TL(rust)\n" in b]
print(found[0][1])' "$src/taskcluster/kinds/toolchain/rust.yml")
rustup toolchain install "$rust" --profile minimal --no-self-update > /work/logs/rust.log 2>&1 || { tail /work/logs/rust.log; exit 1; }
export RUSTUP_TOOLCHAIN=$rust
rust_version=$(rustc --version)
clang_version=$("$MOZBUILD_STATE_PATH/clang/bin/clang" --version | head -n1)
echo "$rust_version"
echo "$clang_version"
lock_args=("$recipe/toolchains.lock" "$version" "$MOZBUILD_STATE_PATH/toolchains"
           "${RUSTUP_HOME:-$HOME/.rustup}/toolchains/$rust-x86_64-unknown-linux-gnu" "$rust")
[ -n "${UPDATE_LOCK:-}" ] || python3 -I -B "$recipe/lock.py" check "${lock_args[@]}"

step "build"
export MOZ_BUILD_DATE=$(date -u +%Y%m%d%H%M%S)   # one build id in the program and in application.ini
t=$(date +%s)
run=(./mach --no-interactive build)
# PGO runs the instrumented browser, which refuses to start as root with somebody else's HOME
[ -n "${PGO:-}" ] && run=(env HOME=/root CARGO_HOME="$HOME/.cargo" RUSTUP_HOME="$HOME/.rustup"
                          xvfb-run -a -s "-screen 0 1280x1024x24" "${run[@]}")
"${run[@]}" > /work/logs/build.log 2>&1 || { grep -E -B5 -A20 'error(\[|:)' /work/logs/build.log | head -80; tail -30 /work/logs/build.log; exit 1; }
t_build=$(( $(date +%s) - t ))
echo "TIME build $t_build"

step "package with translations"
t=$(date +%s)
rm -f "$obj"/dist/osyr-browser-*.tar.*
./mach --no-interactive package-multi-locale --locales $locales > /work/logs/package.log 2>&1 \
  || { tail -60 /work/logs/package.log; exit 1; }
t_package=$(( $(date +%s) - t ))
echo "TIME package $t_package"
built=$(ls "$obj"/dist/osyr-browser-*linux-x86_64.tar.xz)
# again: the build can fetch more
if [ -n "${UPDATE_LOCK:-}" ]; then
  python3 -I -B "$recipe/lock.py" write "${lock_args[@]}" /work/result/toolchains.lock
else
  python3 -I -B "$recipe/lock.py" check "${lock_args[@]}"
fi

step "OSYR package"
n=${RELEASE_N:?}
suffix=""
[ -n "${PGO:-}" ] && suffix=-pgo
name=osyr-browser-$version-$n$suffix
stage=$(mktemp -d /work/src/stage.XXXXXX)
tar -xJf "$built" -C "$stage"
app=$stage/osyr-browser
# what only the updater and the telemetry sender use
rm -f "$app/pingsender" "$app/precomplete" "$app/removed-files"
# ClearKey: the one decryption module that --disable-eme leaves in
rm -rf "$app/gmp-clearkey"
mkdir -p "$app/distribution"
# Developer tools are off in OSYR. A system policies.json replaces this file: it has to say the same.
cat > "$app/distribution/policies.json" <<JSON
{"policies": {"DisableDeveloperTools": true}}
JSON
cat > "$app/distribution/distribution.ini" <<INI
[Global]
id=osyr
version=$version-$n
about=Built by OSYR
INI
tar --sort=name --owner=0 --group=0 --numeric-owner -C "$stage" -cf - osyr-browser | xz -T0 -6 > "$stage/$name.tar.xz"

step "checks"
checks=/work/result/$name.checks
rm -rf "$checks"
mkdir -p "$checks"
if ! python3 -I -B "$recipe/check/check.py" "$stage/$name.tar.xz" "$version" "$src" "$obj" "$checks" 2>&1 | tee "$checks/checks.txt"; then
  mv "$stage/$name.tar.xz" "$checks/$name.tar.xz.failed"
  rm -rf "$stage"
  echo "CHECKS FAILED: nothing released (see $checks)" >&2
  exit 1
fi
mv "$stage/$name.tar.xz" "/work/result/$name.tar.xz"
( cd /work/result && sha512sum "$name.tar.xz" > "$name.tar.xz.sha512" )
python3 -I - "$app/application.ini" "$version" "$have" "${RECIPE_COMMIT:-unknown}" "$name" "${PGO:-}" "$t_build" "$t_package" "$signed" \
  "$incremental" "$rust_version" "$clang_version" \
  > "/work/result/$name.json" <<'PY'
import configparser, datetime, json, sys
ini, version, source, commit, name, pgo, build, package, signed, incremental, rust, clang = sys.argv[1:]
c = configparser.ConfigParser(interpolation=None)
c.read(ini)
print(json.dumps({"name": "OSYR Browser", "file": name + ".tar.xz", "version": version, "mozilla_source_sha512": source, "mozilla_signature_date": signed,
                  "recipe_commit": commit, "build_date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "build_id": c["App"]["BuildID"], "pgo_lto": bool(pgo), "build_seconds": int(build),
                  "package_seconds": int(package),
                  "incremental": incremental == "true", "rust": rust, "clang": clang}, indent=1))
PY
rm -rf "$stage"
step "done"
ls -l "/work/result/$name".*
cat "/work/result/$name.json"
