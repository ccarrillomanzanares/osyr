#!/bin/bash
# OSYR Browser from Mozilla's Firefox ESR source. See README.md.
#   browser-build/build.sh <version|latest> <workdir>
# Environment: DOCKER ("docker"; e.g. "sudo docker"; without it OSYR_BROWSER_CONTAINER, e.g. "podman"), JOBS (14), MEMORY (40g), PGO=1 (PGO+LTO, much slower),
# KEEP_OBJ=1 (reuse source, objects and compilers of the previous run: for working on the recipe, not for releases),
# UPDATE_LOCK=1 (a new ESR: write its entry of toolchains.lock instead of comparing).
# RELEASE_AFTER=N: the number after the version is at least N+1 (the weekly build passes the packaged one).
# Releases land in <workdir>/out; KEEP_OBJ and UPDATE_LOCK results in <workdir>/out-dev.
set -euo pipefail
[ $# = 2 ] || { echo "usage: $0 <version|latest> <workdir>" >&2; exit 2; }
version=$1
mkdir -p "$2"
work=$(cd "$2" && pwd)
recipe=$(cd "$(dirname "$0")" && pwd)
read -ra docker <<< "${DOCKER:-${OSYR_BROWSER_CONTAINER:-docker}}"
jobs=${JOBS:-14}
commit=$(git -C "$recipe" rev-parse HEAD 2>/dev/null || echo unknown)
[ -z "$(git -C "$recipe" status --porcelain -- . 2>/dev/null)" ] || commit="$commit+changes"

dest=$work/out
[ -z "${KEEP_OBJ:-}${UPDATE_LOCK:-}" ] || dest=$work/out-dev
obj=obj
[ -z "${PGO:-}" ] || obj=obj-pgo
mkdir -p "$work/out" "$work/out-dev" "$work/cache" "$work/dl" "$work/src" "$work/$obj" "$work/logs" "$dest"
# The number after the version: one more than any package ever made in this work folder
n=$(find "$work/out" "$work/out-dev" -maxdepth 1 -name 'osyr-browser-*.tar.xz' \
      | sed -n 's/.*esr-\([0-9]*\)\(-pgo\)\?\.tar\.xz$/\1/p' | sort -n | tail -n1)
n=$(( 10#${n:-0} > ${RELEASE_AFTER:-0} ? 10#${n:-0} + 1 : ${RELEASE_AFTER:-0} + 1 ))
result=$(mktemp -d "$work/result.XXXXXX")

"${docker[@]}" build -t osyr-browser-build "$recipe"
# Earlier releases are not mounted: the container writes into an empty folder, moved to its place afterwards.
# The capabilities are what root in the container needs to write into the caller's folders, and apt to run.
status=0
"${docker[@]}" run --rm --init --name osyr-browser-build --cpus "$jobs" --memory "${MEMORY:-40g}" \
  --security-opt no-new-privileges --cap-drop ALL \
  --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add FOWNER --cap-add SETUID --cap-add SETGID \
  -v "$work/cache:/work/cache" -v "$work/dl:/work/dl" -v "$work/src:/work/src" -v "$work/$obj:/work/$obj" \
  -v "$work/logs:/work/logs" -v "$result:/work/result" -v "$recipe:/recipe:ro" \
  -e "JOBS=$jobs" -e "PGO=${PGO:-}" -e "KEEP_OBJ=${KEEP_OBJ:-}" -e "UPDATE_LOCK=${UPDATE_LOCK:-}" \
  -e "RELEASE_N=$n" -e "RECIPE_COMMIT=$commit" \
  osyr-browser-build bash /recipe/inside.sh "$version" || status=$?

if [ "$status" = 0 ] && [ -f "$result/toolchains.lock" ]; then
  cp "$result/toolchains.lock" "$recipe/toolchains.lock"
  rm "$result/toolchains.lock"
  echo "toolchains.lock updated: review it, commit it and build again (this result is in $dest)"
fi
find "$result" -mindepth 1 -maxdepth 1 -exec mv -t "$dest" {} +
rmdir "$result"
ls -l "$dest"
exit "$status"
