#!/bin/sh
# Fails if a tracked file holds a private name.
# One regular expression per line in local/private-names (local/ is not tracked; lines starting
# with # and empty lines are skipped). Case does not matter. Without the file: a warning, exit 0.
# The GitHub account name (ccarrillomanzanares) is public and is not counted.
# OSYR_CHECK_ROOT points it at another repository (the test uses that).
ROOT="${OSYR_CHECK_ROOT:-$(readlink -f "$(dirname "$0")/..")}"
LIST="$ROOT/local/private-names"
if [ ! -f "$LIST" ]; then
    echo "check-private-names: $LIST is missing, nothing checked" >&2
    exit 0
fi
PATTERNS=$(grep -vE '^[[:space:]]*(#|$)' "$LIST") || PATTERNS=""
[ -n "$PATTERNS" ] || exit 0
cd "$ROOT" || exit 1
PAT=$(mktemp) || exit 1
trap 'rm -f "$PAT"' EXIT
printf '%s\n' "$PATTERNS" > "$PAT"
other=$(git grep -nIiE -f "$PAT" -- .)
hits=$(printf '%s\n' "$other" | while IFS= read -r l; do
    [ -n "$l" ] || continue
    clean=$(printf '%s' "$l" | sed 's/ccarrillomanzanares//Ig')
    printf '%s\n' "$clean" | grep -qiE -f "$PAT" && printf '%s\n' "$l"
done)
if [ -n "$hits" ]; then
    echo "check-private-names: a private name is in a tracked file:" >&2
    printf '%s\n' "$hits" | cut -c1-200 >&2
    exit 1
fi
exit 0
