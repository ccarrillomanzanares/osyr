#!/bin/sh
# OSYR — publishes the image at https://ccmai.org/osyr/releases/, in two phases:
#
#   scripts/publish.sh img [vX.Y.Z]
#                             osyr.img -> osyr.img.xz (+ .sha256): USB, BIOS and UEFI.
#                             The changelog (web/changelog.html) must have its entry.
#                             Since v0.41.0 the release key is not on this server: the first run
#                             writes the manifest unsigned and prints what the owner runs on his
#                             computer (scripts/sign-release.sh: it signs the tag vX.Y.Z on the
#                             image's commit and the manifest, and sends both here). The same
#                             command again, once both are here, checks them and publishes.
#                             OSYR_FILE_UPDATE=1 also publishes the list of files and the
#                             objects of the file-by-file update (see files_build below).
#                             The browser's pinned tarball and .json go to releases/browser/ first
#                             (where package/osyr-browser downloads them from).
#   scripts/publish.sh vbox   osyr.img -> osyr.ova (+ .sha256): VirtualBox VM ready to
#                             import; its disk is booted in QEMU before publishing
#   scripts/publish.sh hyperv osyr.img -> osyr.vhdx.zip (+ .sha256): Hyper-V disk (Generation 1 and 2), a dynamic
#                             VHDX in a zip (Windows opens zips natively); EXPERIMENTAL, not tested on Hyper-V
#                             by the project: its disk is booted in QEMU (BIOS and UEFI) before publishing
#   scripts/publish.sh web    the website (ccmai.org/osyr) from the web/ templates with
#                             what is published in releases/; "img", "vbox" and "hyperv" regenerate it at the end
#   scripts/publish.sh web preview   the same, but only into build/web-preview
#
# The two phases are separate: after "img" the user is told (and downloads the
# image to try it) and then "vbox" is done. Both start from
# build/output/images/osyr.img, which must come from a clean commit (DIRTY=no) and
# have passed 'make test'. The previously published version is kept in build/.
# Before publishing, main and the tag are pushed (without the tag on GitHub,
# 'osyr update code' on installed machines does not see it); if that fails, nothing is published.
# Needs sudo (releases/ belongs to root), VirtualBox for "vbox" and qemu-img for "hyperv".
set -e
ROOT="$(readlink -f "$(dirname "$0")/..")"
# no private name in a tracked file (list in local/private-names); a match stops the publish
"$ROOT/scripts/check-private-names.sh" || exit 1
# nothing is published from the build folder while the weekly build holds it (docs/WEEKLY-BUILD.md)
case "${1:-}" in
    img|vbox|hyperv) python3 -I "$ROOT/scripts/weekly-guard.py" "$ROOT" || exit 1 ;;
esac
IMG="$ROOT/build/output/images/osyr.img"
INFO="$ROOT/build/output/target/etc/osyr/build-info"
RELEASES="${OSYR_RELEASES:-/var/www/ccmai.org/osyr/releases}"
URL="https://ccmai.org/osyr/releases"
SIGNERS="$ROOT/board/osyr/rootfs-overlay/etc/osyr/update-signers"
REVOKED="$ROOT/board/osyr/rootfs-overlay/etc/osyr/update-revoked"
# what the owner runs on his computer, and the address it reaches this server by
SIGN_URL="https://raw.githubusercontent.com/ccarrillomanzanares/osyr/main/scripts/sign-release.sh"
SIGN_HOST="${OSYR_SIGN_HOST:-ccmai@31.220.80.78}"

WEB="$(dirname "$RELEASES")"

# OSYR_UPDATE_KEEP may name several folders, separated by commas (no spaces in them): each goes whole into the update
KEEP_ARGS=""
for k in $(printf %s "${OSYR_UPDATE_KEEP:-}" | tr ',' ' '); do KEEP_ARGS="$KEEP_ARGS --keep $k"; done

# web [preview]: web/ templates -> build/web-preview, and unless preview, to the website
# (copy of the previous pages in build/web-prev-DATE)
web() {
    out="$ROOT/build/web-preview"
    rm -rf "$out"
    python3 "$ROOT/scripts/render-web.py" "$RELEASES" "$out"
    [ "$1" = preview ] && { echo "Draft in $out"; return 0; }
    prev="$ROOT/build/web-prev-$(date +%Y%m%d-%H%M%S)"
    mkdir -p "$prev/releases"
    for page in index.html about.html results.html help.html changelog.html releases/index.html og.png; do
        [ -f "$WEB/$page" ] && cp "$WEB/$page" "$prev/$page"
        sudo install -m 0644 "$out/$page" "$WEB/$page"
    done
    # front page logos (web/assets, in git)
    sudo install -d -m 0755 "$WEB/assets"
    sudo install -m 0644 "$ROOT"/web/assets/* "$WEB/assets/"
    pub=$(sed -n 's/^COMMIT=//p' "$RELEASES/osyr.img.xz.info")
    # (with no version, grep -q "" would accept any page)
    shown=$(git -C "$ROOT" describe --tags --abbrev=0 --match 'v*' "$pub" 2>/dev/null) && [ -n "$shown" ] || \
        { echo "ERROR: cannot tell which version is published (commit '$pub' has no tag)" >&2; exit 1; }
    curl -fsS https://ccmai.org/osyr/ | grep -q "$shown" || \
        { echo "ERROR: the website does not show the new version" >&2; exit 1; }
    echo "WEBSITE UPDATED https://ccmai.org/osyr/ (previous in $prev)"
}

if [ "$1" = web ]; then
    web "$2"
    exit 0
fi

[ -f "$IMG" ] && [ -f "$INFO" ] || { echo "No image: run 'make'" >&2; exit 1; }
COMMIT=$(sed -n 's/^COMMIT=//p' "$INFO" | cut -c1-7)
if ! grep -q '^DIRTY=no' "$INFO" && [ "$FORCE" != 1 ]; then
    echo "The image comes from a tree with uncommitted changes (DIRTY=yes). FORCE=1 to publish it anyway." >&2
    exit 1
fi

# Version: signed v* tag on the image's commit, with a changelog entry
FULL=$(sed -n 's/^COMMIT=//p' "$INFO")
TAG=$(git -C "$ROOT" tag --points-at "$FULL" -l 'v*' --sort=-v:refname | head -1)
WANT="$2"
case "$1" in img|vbox|hyperv)
    if [ -n "$WANT" ] && [ -n "$TAG" ] && [ "$WANT" != "$TAG" ]; then
        echo "The image ($COMMIT) is already $TAG, not $WANT" >&2; exit 1
    fi
    if [ -z "$TAG" ] && [ -z "$WANT" ]; then
        last=$(git -C "$ROOT" describe --tags --abbrev=0 --match 'v*' "$FULL" 2>/dev/null)
        echo "The image ($COMMIT) has no version (the latest is ${last:-none}): $0 $1 vX.Y.Z" >&2; exit 1
    fi
    v="${TAG:-$WANT}"
    VERSION="$v"
    grep -q "<h2>$v " "$ROOT/web/changelog.html" || \
        { echo "web/changelog.html has no entry for $v: write it and commit" >&2; exit 1; }
    # the version the image says it is (build-info, os-release, osyr version) must be the one published
    [ "$(sed -n 's/^VERSION=//p' "$INFO")" = "${v#v}" ] || \
        { echo "The image says VERSION=$(sed -n 's/^VERSION=//p' "$INFO"), not ${v#v}: build it again from the tagged commit" >&2; exit 1; }
    if [ -n "$TAG" ]; then
        git -C "$ROOT" -c gpg.format=ssh -c gpg.ssh.allowedSignersFile="$SIGNERS" \
            -c gpg.ssh.revocationFile="$REVOKED" \
            verify-tag "$TAG" >/dev/null 2>&1 || { echo "Tag $TAG is not signed with an OSYR key" >&2; exit 1; }
        # the version's name inside the signed text (what laptops check, update.py tag_inside)
        git -C "$ROOT" cat-file tag "$TAG" | grep -qx "OSYR $TAG" || \
            { echo "Tag $TAG does not say 'OSYR $TAG' inside" >&2; exit 1; }
    elif [ "$1" != img ]; then
        echo "The image ($COMMIT) is not signed yet: '$0 img $WANT' first" >&2; exit 1
    fi
    ;;
esac

# Push main and the tag. The VPS has no ~/.gitconfig: credentials come from
# ~/.git-credentials (HTTPS) with credential.helper=store.
case "$1" in img|vbox|hyperv)
    [ "$(git -C "$ROOT" branch --show-current)" = main ] || { echo "Publish from the main branch" >&2; exit 1; }
    git -C "$ROOT" merge-base --is-ancestor "$FULL" main || \
        { echo "The image commit ($COMMIT) is not on main" >&2; exit 1; }
    # (main first, alone, while the tag is not signed: the signing script fetches the commit)
    git -C "$ROOT" -c credential.helper=store push origin main $TAG || \
        { echo "Pushing main${TAG:+ and $TAG} failed: nothing is published" >&2; exit 1; }
    ;;
esac

# publish FILE NAME: copies to releases/ with its .sha256, keeping the previous one first
publish() {
    src="$1"; name="$2"
    if [ -f "$RELEASES/$name" ]; then
        old=$(sed -n 's/^COMMIT=//p' "$RELEASES/$name.info" 2>/dev/null | cut -c1-7)
        keep="$ROOT/build/prev-${old:-unknown}-$name"
        [ -f "$keep" ] || sudo cat "$RELEASES/$name" > "$keep"
        echo "Previous one kept in $keep"
    fi
    # copy under another name and mv: a downloader never sees a half-written file
    # 0644: VBoxManage creates the .ova as 0600 and the website could not serve it
    sudo install -m 0644 "$src" "$RELEASES/.$name.new"
    sudo mv "$RELEASES/.$name.new" "$RELEASES/$name"
    (cd "$(dirname "$src")" && sha256sum "$(basename "$src")") | sed "s|  .*|  $name|" | \
        sudo tee "$RELEASES/$name.sha256" >/dev/null
    sudo install -m 0644 "$INFO" "$RELEASES/$name.info"
    # check from outside: what the website serves is what was published
    remote=$(curl -fsS "$URL/$name.sha256" | cut -d' ' -f1)
    local_sum=$(sha256sum "$src" | cut -d' ' -f1)
    [ "$remote" = "$local_sum" ] || { echo "ERROR: the website serves a different sha256 for $name" >&2; exit 1; }
    size=$(curl -fsSI "$URL/$name" | tr -d '\r' | sed -n 's/^content-length: //Ip')
    echo "PUBLISHED $URL/$name  ($size bytes, commit $COMMIT)"
    echo "sha256 $local_sum"
}

# files_build: the list of every file in the image's root and one object per content
# (scripts/image-files.py), so that machines download only the files that changed.
# Only with OSYR_FILE_UPDATE=1: without it nothing here is made and what is published is
# what it always was. The root is read from osyr.img itself, mounted read-only (as
# root: owners and unreadable files), so the list describes what machines get.
files_build() {
    FILES_LIST=""
    [ "$OSYR_FILE_UPDATE" = 1 ] || return 0
    fdir="$ROOT/build/files-$COMMIT"
    mnt="$fdir.mnt"
    # already made by the first run, the one that waited for the signature
    if [ -f "$fdir/osyr-$(echo "$FULL" | cut -c1-12).files.xz" ] && [ -d "$fdir/objects" ]; then
        FILES_LIST="$fdir/osyr-$(echo "$FULL" | cut -c1-12).files.xz"
        return 0
    fi
    # partition 2 of the MBR table: "offset size" in bytes
    geo=$(python3 -c 'import struct, sys
e = open(sys.argv[1], "rb").read(512)[446 + 16:446 + 32]
lba, n = struct.unpack("<II", e[8:16])
assert e[4] == 0x83
print(lba * 512, n * 512)' "$IMG")
    mkdir -p "$fdir" "$mnt"
    sudo mount -o "ro,loop,noload,offset=${geo% *},sizelimit=${geo#* }" "$IMG" "$mnt"
    sudo python3 -B "$ROOT/scripts/image-files.py" build "$mnt" "$fdir" --commit "$FULL" \
        --have "$RELEASES/objects" $KEEP_ARGS || \
        { sudo umount "$mnt"; echo "The list of files could not be made: nothing is published" >&2; exit 1; }
    sudo umount "$mnt"
    rmdir "$mnt"
    sudo chown -R "$(id -u):$(id -g)" "$fdir"
    FILES_LIST="$fdir/osyr-$(echo "$FULL" | cut -c1-12).files.xz"
    [ -f "$FILES_LIST" ] || { echo "Missing $FILES_LIST" >&2; exit 1; }
}

# The new objects and the list go to releases/ before the manifest that names them; the
# lists of versions before the previous one, and the objects only they used, are deleted.
files_publish() {
    [ -n "$FILES_LIST" ] || return 0
    sudo python3 -B "$ROOT/scripts/image-files.py" publish "$fdir" "$RELEASES" --commit "$FULL"
    name=$(basename "$FILES_LIST")
    curl -fsS -A OSYR/1.0 "$URL/$name" | cmp -s - "$FILES_LIST" || \
        { echo "ERROR: the website serves a different list of files" >&2; exit 1; }
    # one object, as a machine asks for it
    obj=$(cd "$fdir/objects" && find . -name '*.xz' | head -1 | sed 's|^\./||')
    if [ -n "$obj" ]; then
        curl -fsS -A OSYR/1.0 "$URL/objects/$obj" | cmp -s - "$fdir/objects/$obj" || \
            { echo "ERROR: the website does not serve objects/$obj" >&2; exit 1; }
    fi
    echo "PUBLISHED $URL/$name and objects/ (file-by-file update)"
}

# The browser's tarball and .json that package/osyr-browser downloads (OSYR_BROWSER_SITE), so that the published
# source builds: the very files the .hash of the image's commit pins (never the checkout's, which may have moved on).
# browser_check: they are here and are those, and nothing published under their names differs. Changes nothing; run
# before the owner is asked to sign, and again by browser_publish. Sets bfiles, dl and pins.
browser_check() {
    mk=$(git -C "$ROOT" show "$FULL:package/osyr-browser/osyr-browser.mk") && \
        pins=$(git -C "$ROOT" show "$FULL:package/osyr-browser/osyr-browser.hash") || \
        { echo "ERROR: the image's commit has no package/osyr-browser: nothing is published" >&2; exit 1; }
    bv="$(echo "$mk" | sed -n 's/^OSYR_BROWSER_MOZILLA_VERSION = //p')-$(echo "$mk" | sed -n 's/^OSYR_BROWSER_RELEASE = //p')"
    bfiles="osyr-browser-$bv.tar.xz osyr-browser-$bv.json"
    dl="${OSYR_BROWSER_DL:-$ROOT/build/buildroot/dl/osyr-browser}"
    for f in $bfiles; do
        want=$(browser_pin "$f")
        [ -n "$want" ] && [ -f "$dl/$f" ] && [ "$(sha256sum "$dl/$f" | cut -d' ' -f1)" = "$want" ] || \
            { echo "ERROR: $dl/$f is missing or is not the one osyr-browser.hash pins: nothing is published" >&2; exit 1; }
        [ ! -f "$RELEASES/browser/$f" ] || [ "$(sha256sum "$RELEASES/browser/$f" | cut -d' ' -f1)" = "$want" ] || \
            { echo "ERROR: $RELEASES/browser/$f is another file under the same name (raise OSYR_BROWSER_RELEASE)" >&2; exit 1; }
    done
}
browser_pin() {
    echo "$pins" | sed -n "s/^sha256  *\([0-9a-f]*\)  *$1\$/\1/p"
}
# browser_publish: both to releases/browser/. A published name never changes its content.
browser_publish() {
    browser_check
    sudo install -d -m 0755 "$RELEASES/browser"
    for f in $bfiles; do
        if [ ! -f "$RELEASES/browser/$f" ]; then
            sudo install -m 0644 "$dl/$f" "$RELEASES/browser/.$f.new"
            sudo mv "$RELEASES/browser/.$f.new" "$RELEASES/browser/$f"
        fi
        curl -fsS -A OSYR/1.0 "$URL/browser/$f" | cmp -s - "$dl/$f" || \
            { echo "ERROR: the website serves a different browser/$f" >&2; exit 1; }
        echo "PUBLISHED $URL/browser/$f"
    done
}

# manifest XZ: osyr.img.xz.manifest and .sig (checked by 'osyr update image') and
# osyr-update.img.xz: the root without the models (~400 MB), for machines that already
# have them. Generated, and the signature verified, BEFORE publishing anything: if it
# fails (no key, debugfs...), the website stays intact with the previous version.
manifest_build() {
    [ -n "$VERSION" ] || { echo "No version: no manifest" >&2; exit 1; }
    m="$ROOT/build/osyr-$COMMIT.img.xz.manifest"
    upd="$ROOT/build/osyr-$COMMIT-update.img.xz"
    # OSYR_UPDATE_KEEP: models new in this version (e.g. usr/share/osyr/models/piper)
    files_build
    # Written once, unsigned: the signature that comes back is for these very bytes. Made again
    # only if it is not this image's and version's, or if the image is newer.
    if ! { [ -f "$m" ] && [ -f "$upd" ] && [ "$m" -nt "$IMG" ] && grep -qx "COMMIT=$FULL" "$m" \
           && grep -qx "VERSION=$VERSION" "$m" && grep -qx "IMAGE_SHA256=$(sha256sum "$1" | cut -d' ' -f1)" "$m"; }; then
        rm -f "$m" "$m.sig"
        python3 "$ROOT/scripts/image-manifest.py" "$IMG" "$1" "$VERSION" "$FULL" "$m" --update "$upd" --key - \
            $KEEP_ARGS ${FILES_LIST:+--files "$FILES_LIST"} >/dev/null
    fi
    # A model the published version does not have (v0.51.0: models/embed) makes every
    # computer on it download the whole image (4 GB): it must go with OSYR_UPDATE_KEEP.
    if [ -f "$RELEASES/osyr.img.xz.manifest" ] && [ -z "${OSYR_NEW_MODELS_OK:-}" ]; then
        new=$(python3 - "$RELEASES/osyr.img.xz.manifest" "$m" <<'PY'
import sys
def paths(f):
    for l in open(f):
        if l.startswith("MODELS="):
            return {i.rsplit(":", 2)[0] for i in l.strip()[7:].split(",") if i}
    return set()
print(" ".join(sorted(paths(sys.argv[2]) - paths(sys.argv[1]))))
PY
)
        if [ -n "$new" ]; then
            rm -f "$m" "$m.sig"
            echo "Models not in the published version: $new" >&2
            echo "Computers on it would download the whole image. Publish with" >&2
            echo "OSYR_UPDATE_KEEP=<their folder> (or OSYR_NEW_MODELS_OK=1 if that is meant)." >&2
            exit 1
        fi
    fi
    if [ -z "$TAG" ] || [ ! -f "$m.sig" ]; then
        sum=$(sha256sum "$m" | cut -d' ' -f1)
        # (what `sh sign-release.sh` alone asks for: the version that waits, in three lines)
        printf 'VERSION=%s\nCOMMIT=%s\nMANIFEST_SHA256=%s\n' "$VERSION" "$FULL" "$sum" > "$(dirname "$m")/pending-release"
        cat <<EOT

WAITING FOR THE SIGNATURE: nothing is published yet.
On the owner's computer (where the key osyr-release-2026 is):

    osyr release sign                                  (on an OSYR computer)
    curl -fsSLo sign-release.sh $SIGN_URL && sh sign-release.sh     (elsewhere)

(it asks this server which version waits; the same with the values written out:
    osyr release sign $VERSION $FULL $sum
    sh sign-release.sh $VERSION $FULL $sum)

It signs the tag $VERSION and the manifest and sends both to $SIGN_HOST.
Then here, the same command again: $0 $ACTION $VERSION
EOT
        exit 0
    fi
    verify_signature "$m" || { echo "The manifest's signature is not good: nothing is published" >&2; exit 1; }
    rm -f "$(dirname "$m")/pending-release"   # (signed: nothing waits)
    # the tag carries the image's sha256 too, GitHub's copy of it (sign-release.sh): it must be this image's
    tag_sum=$(git -C "$ROOT" cat-file tag "$TAG" 2>/dev/null | sed -n 's/^osyr.img.xz sha256 \([0-9a-f]\{64\}\) .*/\1/p')
    [ -z "$tag_sum" ] || [ "$tag_sum" = "$(sed -n 's/^IMAGE_SHA256=//p' "$m")" ] || \
        { echo "Tag $TAG names another image (sha256 $tag_sum): nothing is published" >&2; exit 1; }
}

# verify_signature FILE: FILE.sig is good for a key of update-signers that is not withdrawn
verify_signature() {
    who=$(ssh-keygen -Y find-principals -f "$SIGNERS" -s "$1.sig" 2>/dev/null | head -1)
    [ -n "$who" ] && ssh-keygen -Y verify -f "$SIGNERS" -r "$REVOKED" -I "$who" -n osyr-image \
        -s "$1.sig" < "$1" >/dev/null 2>&1
}

# The manifest goes last: whoever reads it already finds both images it names
manifest_publish() {
    for f in "$m" "$m.sig"; do
        sudo install -m 0644 "$f" "$RELEASES/.new"
        sudo mv "$RELEASES/.new" "$RELEASES/osyr.img.xz.${f##*.img.xz.}"
    done
    curl -fsS "$URL/osyr.img.xz.manifest" | cmp -s - "$m" || { echo "ERROR: the website serves a different manifest" >&2; exit 1; }
    echo "PUBLISHED $URL/osyr.img.xz.manifest (+ .sig, $TAG)"
}

ACTION="$1"
case "$1" in
img)
    out="$ROOT/build/osyr-$COMMIT.img.xz"
    if [ ! -f "$out" ] || [ "$IMG" -nt "$out" ]; then
        echo "Compressing $IMG ..."
        xz -T0 -6 -k -c "$IMG" > "$out.tmp"
        mv "$out.tmp" "$out"
    fi
    xz -t "$out"
    browser_check      # (before the first run stops for the signature)
    manifest_build "$out"
    browser_publish
    publish "$upd" osyr-update.img.xz
    publish "$out" osyr.img.xz
    files_publish
    manifest_publish
    web
    ;;
manifest)
    # the manifest of the already published image (e.g. one from before 'osyr update image')
    out="$ROOT/build/osyr-$COMMIT.img.xz"
    [ -f "$out" ] || { echo "Missing $out" >&2; exit 1; }
    [ "$(sha256sum "$out" | cut -d' ' -f1)" = "$(cut -d' ' -f1 "$RELEASES/osyr.img.xz.sha256")" ] || \
        { echo "$out is not the published image" >&2; exit 1; }
    VERSION="$TAG"
    manifest_build "$out"
    publish "$upd" osyr-update.img.xz
    files_publish
    manifest_publish
    ;;
vbox)
    command -v VBoxManage >/dev/null || { echo "VirtualBox (VBoxManage) is missing" >&2; exit 1; }
    # The .ova must be from the same image as osyr.img.xz: first "img", then "vbox"
    pubc=$(sudo sed -n 's/^COMMIT=//p' "$RELEASES/osyr.img.xz.info" 2>/dev/null || true)
    [ "$pubc" = "$FULL" ] || \
        { echo "published osyr.img.xz is ${pubc:-none}, not $COMMIT: publish first with '$0 img'" >&2; exit 1; }
    out="$ROOT/build/osyr-$COMMIT.ova"
    work="$ROOT/build/vbox-$COMMIT"
    vm="osyr-export-$COMMIT"
    # already converted and booted (osyr-COMMIT.ova.ok): only publishing is left
    if [ -f "$out.ok" ] && [ "$out.ok" -nt "$IMG" ]; then
        publish "$out" osyr.ova
        web
        exit 0
    fi
    rm -f "$out.ok"
    rm -rf "$work"
    mkdir -p "$work"
    # remove any VM left from a previous attempt
    VBoxManage unregistervm "$vm" --delete >/dev/null 2>&1 || true
    echo "Converting to VDI ..."
    VBoxManage convertfromraw "$IMG" "$work/osyr.vdi" --format VDI
    # A 32 GiB disk, not the image's 7: the VDI is dynamic (it takes on the host only what is
    # written), and at the first start osyr-growroot grows the root, with the home and the box,
    # into the rest (8 Dec 2026: the 7 GiB root left the box under its 500 MB minimum)
    # (--resizebyte: --resize refuses a jump this large as a likely typo)
    VBoxManage modifymedium disk "$work/osyr.vdi" --resizebyte $((32 * 1024 * 1024 * 1024))
    VBoxManage createvm --name "$vm" --ostype Linux_64 --basefolder "$work" --register
    # 8 GB and 4 CPUs: OSYR's minimum profile (4B local model). BIOS: the image
    # boots on UEFI too, but this way the VM does not depend on VirtualBox's EFI firmware.
    VBoxManage modifyvm "$vm" --memory 8192 --cpus 4 --firmware bios \
        --graphicscontroller vmsvga --vram 128 --rtc-use-utc on \
        --nic1 nat --nic-type1 virtio --audio-enabled on --audio-controller hda \
        --audio-out on --audio-in on --usb-ohci on --mouse usbtablet
    VBoxManage storagectl "$vm" --name SATA --add sata --controller IntelAhci --portcount 1 --bootable on
    VBoxManage storageattach "$vm" --storagectl SATA --port 0 --device 0 --type hdd --medium "$work/osyr.vdi"
    rm -f "$out.tmp.ova"
    VBoxManage export "$vm" --output "$out.tmp.ova" --vsys 0 --product OSYR \
        --producturl https://ccmai.org/osyr --version "$COMMIT" \
        --description "OSYR: an operating system with its own local AI assistant. The first start makes you choose your own password; until then it is osyr / osyr."
    VBoxManage unregistervm "$vm" --delete
    mv "$out.tmp.ova" "$out"
    # Before publishing: the disk inside the .ova boots (QEMU reads its VMDK)
    vmdk=$(tar -tf "$out" | grep '\.vmdk$' | head -1)
    tar -xf "$out" -C "$work" "$vmdk"
    python3 "$ROOT/tests/run.py" boot "$work/$vmdk" vmdk
    rm -rf "$work"
    touch "$out.ok"
    publish "$out" osyr.ova
    web
    ;;
hyperv)
    command -v qemu-img >/dev/null || { echo "qemu-img is missing" >&2; exit 1; }
    # Same rule as the .ova: from the image of osyr.img.xz (first "img"). Experimental: not tried on Hyper-V.
    pubc=$(sudo sed -n 's/^COMMIT=//p' "$RELEASES/osyr.img.xz.info" 2>/dev/null || true)
    [ "$pubc" = "$FULL" ] || \
        { echo "published osyr.img.xz is ${pubc:-none}, not $COMMIT: publish first with '$0 img'" >&2; exit 1; }
    out="$ROOT/build/osyr-$COMMIT.vhdx.zip"
    work="$ROOT/build/hyperv-$COMMIT"
    # already converted and booted (osyr-COMMIT.vhdx.zip.ok): only publishing is left
    if [ -f "$out.ok" ] && [ "$out.ok" -nt "$IMG" ]; then
        publish "$out" osyr.vhdx.zip
        web
        exit 0
    fi
    rm -f "$out.ok"
    rm -rf "$work"
    mkdir -p "$work"
    # A 32 GiB disk like the .ova's (osyr-growroot grows the root into it at the first start). Made on a raw
    # copy: qemu cannot resize a VHDX. Dynamic VHDX with 1 MiB blocks (what Hyper-V itself makes for Linux:
    # the default 32 MiB wastes space with ext4).
    cp --sparse=always "$IMG" "$work/osyr.raw"
    qemu-img resize -f raw "$work/osyr.raw" 32G
    qemu-img convert -f raw -O vhdx -o subformat=dynamic,block_size=1M "$work/osyr.raw" "$work/osyr.vhdx"
    rm -f "$work/osyr.raw"
    qemu-img check "$work/osyr.vhdx"
    # Before publishing: the VHDX boots (QEMU reads it), in BIOS (Generation 1) and in UEFI (Generation 2)
    python3 "$ROOT/tests/run.py" boot "$work/osyr.vhdx" vhdx
    # In a zip: a dynamic VHDX is sparse and large when expanded; zip64 for the 4 GB limit. Windows 10 and 11
    # extract it from the File Explorer; the .vhdx inside is what Hyper-V Manager attaches.
    rm -f "$out.tmp"
    python3 - "$work/osyr.vhdx" "$out.tmp" <<'PY'
import sys
import zipfile
with zipfile.ZipFile(sys.argv[2], "w", zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
    z.write(sys.argv[1], "osyr.vhdx")
PY
    mv "$out.tmp" "$out"
    rm -rf "$work"
    touch "$out.ok"
    publish "$out" osyr.vhdx.zip
    web
    ;;
*)
    echo "Usage: $0 img [vX.Y.Z] | vbox | hyperv | web [preview]" >&2
    exit 2
    ;;
esac
