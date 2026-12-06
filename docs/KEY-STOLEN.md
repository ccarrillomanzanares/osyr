# If the release key may be stolen

A runbook for the maintainer (Carlos). Written 6 Dec 2026 from the real scripts (`scripts/sign-release.sh`,
`scripts/publish.sh`, `update.py`, `image.py`). **Not rehearsed yet** (see section 6).

Read this first. A stolen key is not an emergency until someone can also deliver a file to laptops. A thief
needs the key **and** a way to put a file where laptops look: GitHub (code updates) or the server
`ccmai.org` (image updates, over https). So the first job is to cut those, then to withdraw the key.

## The two keys

| Name | Fingerprint | Where it is |
|---|---|---|
| `osyr-release-2026` (signs today) | `SHA256:2Ld5y1Onal49b2ueqUPRSegBu76BipXI006czJj81Ww` | the passphrase-protected file on Carlos's computer |
| `osyr-release-spare` | `SHA256:aQXQysc2u4EpgxxOPtzzcxkaeoWnaI0UfRKIORl7KyQ` | on paper and on a stick, offline |

Both public halves are in `board/osyr/rootfs-overlay/etc/osyr/update-signers`. Laptops that have v0.41.0 or
newer already trust both. The old build-server key is already withdrawn (`update-revoked`).

## 1. Is it stolen? And the first hour

**Signs that it may be.**
- The signing computer was lost, stolen, or had a program or a person on it that should not be there.
- The passphrase was typed on a machine you do not trust, or written somewhere.
- The private key file was copied, or you cannot tell if it was.
- A tag `v*` on GitHub or a manifest on `ccmai.org/osyr/releases/` that you did not sign (list the tags:
  `git ls-remote --tags https://github.com/ccarrillomanzanares/osyr`).
- Not sure? Act as if it is. Withdrawing a key that was safe costs one extra release. Waiting costs more.

**Do now, in this order.**
1. **Stop publishing.** No `publish.sh`, no `renew-manifest.sh`, no `sign-release.sh` with the suspect key.
2. **Cut the delivery.** Change the GitHub password and sign-in methods, and remove the tokens and deploy keys
   you do not need (`github_osyr`). Change the passwords and SSH keys for the server `ccmai@31.220.80.78`. If
   the stolen thing is the computer, its SSH key to the server is stolen too: remove it from
   `~/.ssh/authorized_keys` on the server.
3. **Look for a false release.** Check the GitHub tags (above) and the server: the manifest
   (`https://ccmai.org/osyr/releases/osyr.img.xz.manifest`) and its `VERSION=` and `COMMIT=` lines, and the
   sha256 of the published image against the one you know. If something is false, also do section 4.
4. **Write down the time** the key may have been taken, and the highest version number that exists.
5. **Get the spare.** Take the paper or the stick to a computer you trust. Do not type the spare anywhere else.
   If the spare is on paper, copy it into a file there (`chmod 600`) and check it:
   `ssh-keygen -lf <file>` must print `SHA256:aQXQysc2u4EpgxxOPtzzcxkaeoWnaI0UfRKIORl7KyQ`.
   (If the file has no passphrase, give it one now: `ssh-keygen -p -f <file>`.)

**What the thief can do until laptops have the withdrawing release.** Laptops still trust the stolen key.
Anything the thief signs and can deliver is taken, and the code updater takes the **highest** signed version
number (`update.py` `verified_tag`). So the withdrawing release must have a higher number than any false one.

## 2. The withdrawing release

Steps on a trusted computer, in a clean clone of the repository.

1. **Take the stolen key out of `update-signers`.** Delete its line. Keep the spare's line.
2. **Put it in `update-revoked`.** Add one line: the key itself, `ssh-ed25519 AAAA...` (the part after the
   name and `namespaces=` in `update-signers`; no name). For `osyr-release-2026` that is the line
   `ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAPB5rs3UJGOmzNJu/rgqT4v6KEdKGPE1uDb5eYp/wOG`. Add a comment line
   above it with the date and why.
3. **Make a new spare.** The spare is about to become the main key, so it is no longer offline. On a
   computer you trust: `ssh-keygen -t ed25519 -a 100 -C "OSYR release spare 2026-12"`, a passphrase of five
   or six random words. Put its public line in `update-signers` (namespaces `git,osyr-image`, as the others).
   Private half on paper and on a stick, as before (Appendix C of `docs/SECURITY-PLAN.md`). Do not skip this:
   without it you have one key again, and a second theft cannot be answered.
4. **Changelog entry.** In `web/changelog.html`, a clear "Security" entry: which key is withdrawn, from
   which date it may have been used, what people should do (section 3 and 4). `publish.sh` refuses a version
   without an entry.
5. **Version number.** Decide it with `docs/VERSIONING.md` and say it. It must be higher than every tag
   that exists, false ones included. Under the 0.x rule a trust change is at least a MINOR, as in v0.41.0.
6. Commit, push to `main`, build the image on the server as for any release (`make`), and publish:
   - On the server: `scripts/publish.sh img vX.Y.Z`. It writes the manifest unsigned and prints a
     `sign-release.sh` command.
   - On your trusted computer, with the **spare**:
     `OSYR_KEY=/path/to/spare sh sign-release.sh vX.Y.Z COMMIT SHA256`
     It checks the tag and the manifest against the `update-signers` and `update-revoked` **of that commit**
     (the new ones), so the spare passes and the stolen key would fail. It asks for the passphrase twice.
     Use the script from GitHub `main` or from your own copy, not one the thief could have changed.
   - On the server: `OSYR_FILE_UPDATE=1 scripts/publish.sh img vX.Y.Z`, then `scripts/publish.sh vbox`.
     `publish.sh` checks both signatures again with the same files (`verify_signature`).
7. Delete the old private key everywhere you can, and the spare's file from any machine in daily use once
   the new main key exists (see "Afterwards").

**What the laptops do.** A laptop verifies the new release with the `update-signers` it already has, which
contains the spare, so it accepts the release. It then installs the new `update-signers` and
`update-revoked` (both are replaced by every update: `NOT_KEPT` in `image.py`, so a locally edited copy
cannot keep the stolen key alive). From then on both updaters refuse anything the stolen key signed: tags
(`gpg.ssh.revocationFile` in `update.py`) and image manifests (`ssh-keygen -Y verify -r` in `image.py`).

**Afterwards.** Do the bridge-release idea of Appendix C again when you can: a new main key made on a
trusted computer, the spare back to offline. Renew the published manifest only with a good key
(`scripts/renew-manifest.sh`; a manifest lasts 90 days).

## 3. How installed systems are told

What exists today, checked in the code:
- **The daily update check** (`osyr-update-check`, `AUTO_CHECK=yes` by default) shows a desktop notice
  "New OSYR version available: type /update in the OSYR chat". It is the **same notice as for any
  release**. It does not say a key was withdrawn.
- **The changelog** on `https://ccmai.org/osyr/changelog.html` and the download page. This is where the
  security entry from step 4 is read. A person sees it only if they look.

That is all there is. There is no special alarm, no push message, no mailing list. A person who has turned
the check off (`AUTO_CHECK=no`), or who is offline, learns nothing until they update. Say it in the
changelog and anywhere you talk about OSYR (the GitHub page, `README.md`).

## 4. If the stolen key signed a false update and someone installed it

This is the bad case. The false release could replace `update-signers` and `update-revoked` on that
machine (they are not kept), for example to drop your spare. So **that machine can no longer be repaired
by an update**, and what ran on it may have been changed.

What the person does by hand:
1. Treat the machine as not trusted. Keep nothing from it that is a program. Documents can be copied
   with care. Change every password and key they used on it.
2. Download the image again from `https://ccmai.org/osyr/` (`osyr.img.xz` or `osyr.ova`) **on another
   computer**, and compare its sha256 with the hash published in **two places**:
   - the website (`osyr.img.xz.sha256`, and the page);
   - GitHub: the version's signed tag (from the version after v0.41.0) says `osyr.img.xz sha256 ...` inside. See it at
     `https://github.com/ccarrillomanzanares/osyr/releases/tag/vX.Y.Z`, or with
     `git cat-file tag vX.Y.Z` in a clone. Carlos chose GitHub (6 Dec 2026). The line is written by
     `sign-release.sh` on his computer, under his signature, not by the server: a thief on the server
     can push to GitHub with the server's key, but cannot sign a tag without a release key, and a
     version already published keeps its tag (protect `v*` tags on GitHub so they cannot be moved).
   - The `.ova` has its hash only on the website.
   Compare with `sha256sum osyr.img.xz`. If the two places differ, or either differs from the file, stop
   and do not install.
3. Install from that image (a clean install, not an update). Restore documents from a backup made before
   the false update.

Why two places: a thief who controls the server can change the image and the hash on the website
together. The second place must be somewhere the thief cannot reach with this key or this server. If the
thief has the key too, a new false version can carry a false hash in both places: compare with a version
published before the theft, or wait for the withdrawing release.

## 5. Things the scripts do not support (known gaps)

- **The notice is generic** (section 3). There is no way to push a "key withdrawn, act now" message.
- **A laptop that took a false release cannot be saved by an update**, because the false release can
  rewrite its own `update-signers`. Only a reinstall works.
- **Highest number wins.** Until a laptop has the withdrawing release, a false tag with a higher number
  beats it. The withdrawing release must be numbered above every false tag; there is no script check
  for that, you must look.
- **The date inside a tag is the signer's word (narrowed on 6 Dec 2026, ships in the next minor version).**
  A thief can sign a tag with a far-future date; a laptop that applied it would keep that date as its "floor"
  (`update.py` `record_release`) and then refuse every genuine release dated earlier. Now `verified_tag`
  refuses any tag dated more than one day (`CLOCK_MARGIN`) after the laptop's clock, so such a date never
  becomes the floor; the laptop says to check its date and time. What is left: the thief can still push the
  floor up to about one day ahead (only genuine releases signed within that day are refused), and a laptop
  whose clock is far ahead accepts a date up to its clock. A laptop that already recorded a floor later than
  its clock (one that took a false release before this change) is not healed: both `update code` and
  `update image` refuse and say "set the clock right, or if it is right, reinstall OSYR". That is the
  reinstall case of this runbook anyway.
  The image manifest has no date kept as a floor: its `EXPIRES` only ends it. A false manifest with a far
  `EXPIRES` stays good until a release puts the stolen key in `update-revoked`.
- `sign-release.sh` finds the commit in the last 200 commits of `main` on GitHub. The withdrawing release
  must be on `main` there.
- The spare "on paper" must be typed or scanned back into a file. That step has not been tried (section 6).
- `sign-release.sh renew` and `renew-manifest.sh` exist for the manifest only; they are not needed here.

## 6. Rehearsal (not rehearsed yet)

**Not rehearsed yet.** Do it once, in QEMU, with throwaway keys. Nothing here touches the real keys, the
real server or GitHub.

1. Make two test keys (`ssh-keygen -t ed25519 -N "" -f test-main`, same for `test-spare`).
2. A scratch clone of the repository whose `update-signers` lists both test keys, and an image built from
   it (as for the QEMU boot test before publishing). Put `test-main` as the signer of a tag `v9.0.0` and
   of a manifest, served from a local test server (`update.conf` pointing at it; `testing()` allows http).
3. Boot the image in QEMU. Check that it takes `v9.0.0`.
4. Pretend `test-main` is stolen: make `v9.0.1` with `test-main` removed from `update-signers` and put
   in `update-revoked`, a new `test-spare2` added, and sign tag and manifest with `test-spare`
   (`OSYR_KEY=test-spare`, `OSYR_HOST` and `OSYR_REPO` pointing at the local test server and repo).
5. In the QEMU machine: `osyr update` takes `v9.0.1`. Then serve a `v9.0.2` signed by `test-main`: the
   machine must refuse it ("none of ... tag(s) is signed by a key in ...").
6. Also try a machine that took a false release signed by `test-main` before `v9.0.1`, to see section 4
   and section 5 happen for real.
7. Write the result at the end of this page, with the date, and fix what failed.
