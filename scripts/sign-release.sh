#!/bin/sh
# OSYR — signs a version on the owner's computer, where the release key is (osyr-release-2026).
# The build server has no key since v0.41.0: it builds the image, writes its manifest
# unsigned and prints the command to run here (scripts/publish.sh img vX.Y.Z).
#
#   sh sign-release.sh                         the version the server waits a signature for: it asks the
#                                              server which one (osyr/build/pending-release, written by
#                                              scripts/publish.sh img), then the same as the next line
#   sh sign-release.sh vX.Y.Z COMMIT SHA256    a new version: the tag and the image manifest
#   sh sign-release.sh renew SHA256            the published manifest, good for 90 more days
#                                              (scripts/renew-manifest.sh prints this one)
#
# A version: it fetches the commit from GitHub and shows it; with your yes it signs the tag
# vX.Y.Z on it ("OSYR vX.Y.Z" inside, what laptops check), fetches the manifest from the server,
# checks that it is the one the server printed (SHA256) and that it names this commit and
# version, signs it, checks both signatures against the update-signers of that very commit,
# and only then sends the tag and the signature to the server. Nothing is published from
# here: the server checks both again and publishes.
#
# Needs: git 2.34 or newer, OpenSSH (ssh, scp, ssh-keygen), and sha256sum or shasum (Linux,
# macOS, or Git Bash on Windows). The key asks for its passphrase twice (tag and manifest).
# Asking the server which version waits takes nothing away: those three values were always the server's
# (it printed them). What does not come from it stays: the commit must be on main on GitHub, you see it and
# its last changes before your yes, and both signatures are checked against that commit's update-signers.
#   OSYR_KEY   the private key (default: ~/.ssh/osyr-release-2026)
#   OSYR_HOST  the build server (default ccmai@31.220.80.78, the account you log in with)
set -eu
export GIT_PAGER=cat PAGER=cat
KEY="${OSYR_KEY:-}"
if [ -z "$KEY" ] && [ -f "$HOME/.ssh/osyr-release-2026" ]; then KEY="$HOME/.ssh/osyr-release-2026"; fi
HOST="${OSYR_HOST:-ccmai@31.220.80.78}"
REPO="${OSYR_REPO:-https://github.com/ccarrillomanzanares/osyr}"
SIGNERS_PATH="board/osyr/rootfs-overlay/etc/osyr/update-signers"
REVOKED_PATH="board/osyr/rootfs-overlay/etc/osyr/update-revoked"

say() { printf '%s\n' "$*"; }
die() { printf 'STOPPED: %s\nNothing was sent to the server.\n' "$*" >&2; exit 1; }
sum256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }
yes_or_stop() {
    printf '%s [y/N] ' "$1"
    read -r answer
    case "$answer" in y|Y|yes|s|S|si|sí) ;; *) die "you said no" ;; esac
}

if [ -z "$KEY" ] && [ -f "$HOME/osyr-keys/osyr-release-2026" ]; then
    die "the key is in ~/osyr-keys, where programs in the box can read it: move it to ~/.ssh with
    mkdir -p -m 700 ~/.ssh && mv -n ~/osyr-keys/osyr-release-2026 ~/.ssh/
or set OSYR_KEY to its path"
fi
[ -n "$KEY" ] || die "no key at $HOME/.ssh/osyr-release-2026 (OSYR_KEY=path to choose another)"
[ -f "$KEY" ] || die "no key at $KEY (OSYR_KEY=path to choose another)"
for c in git ssh scp ssh-keygen; do command -v "$c" >/dev/null 2>&1 || die "$c is missing"; done

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# fetch_manifest REMOTE_PATH SUM [COMMIT VERSION]: fetched and checked into $work/m
fetch_manifest() {
    scp -q "$HOST:$1" "$work/m" || die "could not fetch $1 from $HOST"
    [ "$(sum256 "$work/m")" = "$2" ] || die "the manifest on the server is not the one it printed (sha256 differs)"
    if [ -n "${3:-}" ]; then
        grep -qx "COMMIT=$3" "$work/m" || die "the manifest is for another commit"
        grep -qx "VERSION=$4" "$work/m" || die "the manifest is for another version"
    fi
    say ""
    say "The manifest:"
    grep -E '^(VERSION|COMMIT|IMAGE_SHA256|IMAGE_SIZE|EXPIRES)=' "$work/m" | sed 's/^/    /'
}

# sign_manifest: $work/m, with the user's yes, into $work/m.sig
sign_manifest() {
    yes_or_stop "Sign this manifest?"
    ssh-keygen -Y sign -q -f "$KEY" -n osyr-image "$work/m" </dev/tty || die "the manifest could not be signed"
}

# check_manifest: its signature is good for a key of the signers that is not withdrawn
check_manifest() {
    who=$(ssh-keygen -Y find-principals -f "$work/signers" -s "$work/m.sig" 2>/dev/null | head -1)
    [ -n "$who" ] && ssh-keygen -Y verify -f "$work/signers" -r "$work/revoked" -I "$who" -n osyr-image \
        -s "$work/m.sig" < "$work/m" >/dev/null 2>&1 || die "the manifest's signature does not verify: is $KEY the release key?"
    say "Manifest signed by $who."
}

if [ "${1:-}" = renew ]; then
    [ $# -eq 2 ] || die "usage: sh $0 renew SHA256"
    git -C "$work" init -q r
    git -C "$work/r" fetch -q --depth=1 "$REPO" main || die "could not fetch $REPO"
    git -C "$work/r" show "FETCH_HEAD:$SIGNERS_PATH" > "$work/signers"
    git -C "$work/r" show "FETCH_HEAD:$REVOKED_PATH" > "$work/revoked"
    fetch_manifest osyr/build/renew/osyr.img.xz.manifest "$2"
    sign_manifest
    check_manifest
    scp -q "$work/m.sig" "$HOST:osyr/build/renew/osyr.img.xz.manifest.sig" || die "could not send the signature"
    say "Sent. On the server: scripts/renew-manifest.sh (the same command again) publishes it."
    exit 0
fi

if [ $# -eq 0 ]; then
    # Which version waits: three lines the server wrote. Read as data, each by its exact shape; anything else stops.
    scp -q "$HOST:osyr/build/pending-release" "$work/p" 2>/dev/null \
        || die "no version waits for a signature on $HOST (or it could not be reached)"
    [ "$(wc -c < "$work/p")" -le 400 ] || die "the server's note of the waiting version is not what it should be"
    p_version=$(sed -n 's/^VERSION=\(v[0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*\)$/\1/p' "$work/p")
    p_commit=$(sed -n 's/^COMMIT=\([0-9a-f]\{40\}\)$/\1/p' "$work/p")
    p_sum=$(sed -n 's/^MANIFEST_SHA256=\([0-9a-f]\{64\}\)$/\1/p' "$work/p")
    [ "$(wc -l < "$work/p")" -eq 3 ] && [ -n "$p_version" ] && [ -n "$p_commit" ] && [ -n "$p_sum" ] \
        || die "the server's note of the waiting version is not what it should be"
    say "The server waits for a signature of $p_version."
    set -- "$p_version" "$p_commit" "$p_sum"
fi
[ $# -eq 3 ] || die "usage: sh $0 [vX.Y.Z COMMIT SHA256] (as the server printed it; alone: the version that waits)"
VERSION="$1"; COMMIT="$2"; SUM="$3"
case "$SUM" in *[!0-9a-f]*|"") die "the manifest's sha256 must be hexadecimal" ;; esac
[ ${#SUM} -eq 64 ] || die "the manifest's sha256 must be whole (64 characters)"
case "$VERSION" in v[0-9]*.[0-9]*.[0-9]*) ;; *) die "the version must be like v0.41.0" ;; esac
case "$COMMIT" in *[!0-9a-f]*|"") die "the commit must be the whole hexadecimal id" ;; esac
[ ${#COMMIT} -eq 40 ] || die "the commit must be the whole id (40 characters)"
short=$(printf '%s' "$COMMIT" | cut -c1-7)

# The commit, from GitHub (not from the server): it must be on main
git -C "$work" init -q r
git -C "$work/r" fetch -q --depth=200 "$REPO" main || die "could not fetch $REPO"
git -C "$work/r" cat-file -e "$COMMIT^{commit}" 2>/dev/null || die "$COMMIT is not in the last 200 commits of main on GitHub"
git -C "$work/r" ls-remote --tags "$REPO" "refs/tags/$VERSION" | grep -q . && die "GitHub already has a tag $VERSION"
git -C "$work/r" show "$COMMIT:$SIGNERS_PATH" > "$work/signers"
git -C "$work/r" show "$COMMIT:$REVOKED_PATH" > "$work/revoked"
say "OSYR $VERSION would be this commit:"
git -C "$work/r" log -1 --format='    %H%n    %s%n    %an, %ad' --date=format:'%Y-%m-%d %H:%M' "$COMMIT"
say "and the last changes up to it:"
git -C "$work/r" log --format='    %h %<(70,trunc)%s' "$COMMIT" | head -8
# The manifest first: the image's sha256 goes inside the tag too, so that GitHub keeps a copy of it
# that only this computer can write (docs/KEY-STOLEN.md: the hash in two places)
fetch_manifest "osyr/build/osyr-$short.img.xz.manifest" "$SUM" "$COMMIT" "$VERSION"
image_sum=$(sed -n 's/^IMAGE_SHA256=//p' "$work/m")
case "$image_sum" in *[!0-9a-f]*|"") die "the manifest has no IMAGE_SHA256" ;; esac
yes_or_stop "Sign the tag $VERSION on it?"

# The tag, signed as the commit's author (as scripts/release.sh did on the server)
GIT_COMMITTER_NAME=$(git -C "$work/r" log -1 --format=%an "$COMMIT")
GIT_COMMITTER_EMAIL=$(git -C "$work/r" log -1 --format=%ae "$COMMIT")
export GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
git -C "$work/r" -c gpg.format=ssh -c user.signingkey="$KEY" tag -s "$VERSION" -m "OSYR $VERSION" \
    -m "osyr.img.xz sha256 $image_sum (the same as on https://ccmai.org/osyr/: if they differ, do not install)" "$COMMIT" </dev/tty \
    || die "the tag could not be signed"
git -C "$work/r" -c gpg.format=ssh -c gpg.ssh.allowedSignersFile="$work/signers" \
    -c gpg.ssh.revocationFile="$work/revoked" verify-tag "$VERSION" >/dev/null 2>&1 \
    || die "the tag's signature does not verify against that commit's update-signers: is $KEY the release key?"
say "Tag $VERSION signed."

sign_manifest
check_manifest

# Both are good: to the server (the signature first; the tag says "ready")
scp -q "$work/m.sig" "$HOST:osyr/build/osyr-$short.img.xz.manifest.sig" || die "could not send the signature"
# (-f: a tag left there by an earlier try is replaced; GitHub has none, checked above)
git -C "$work/r" push -q -f "$HOST:osyr" "refs/tags/$VERSION" || {
    printf 'The signature was sent but the tag was not: run this command again.\n' >&2; exit 1; }
say ""
say "Sent: the tag $VERSION and the manifest's signature. On the server:"
say "    OSYR_FILE_UPDATE=1 scripts/publish.sh img $VERSION"
