#!/bin/bash
# OSYR Browser from Mozilla's Firefox ESR source. See README.md.
#   browser-build/build.sh <version|latest> <workdir>
# Environment: DOCKER ("docker"; e.g. "sudo docker"), JOBS (14), MEMORY (40g), PGO=1 (PGO+LTO, much slower),
# KEEP_OBJ=1 (reuse the object directory of a previous run: for working on the recipe, not for releases).
set -euo pipefail
[ $# = 2 ] || { echo "usage: $0 <version|latest> <workdir>" >&2; exit 2; }
version=$1
mkdir -p "$2"
work=$(cd "$2" && pwd)
recipe=$(cd "$(dirname "$0")" && pwd)
read -ra docker <<< "${DOCKER:-docker}"
jobs=${JOBS:-14}
commit=$(git -C "$recipe" rev-parse HEAD 2>/dev/null || echo unknown)
[ -z "$(git -C "$recipe" status --porcelain -- . 2>/dev/null)" ] || commit="$commit+changes"

"${docker[@]}" build -t osyr-browser-build "$recipe"
exec "${docker[@]}" run --rm --init --name osyr-browser-build --cpus "$jobs" --memory "${MEMORY:-40g}" \
  -v "$work:/work" -v "$recipe:/recipe:ro" \
  -e "JOBS=$jobs" -e "PGO=${PGO:-}" -e "KEEP_OBJ=${KEEP_OBJ:-}" -e "RECIPE_COMMIT=$commit" \
  osyr-browser-build bash /recipe/inside.sh "$version"
