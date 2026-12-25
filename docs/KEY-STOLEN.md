# If the release key may be stolen

A runbook for the maintainer (the owner). Written 6 Dec 2026 from the real scripts (`scripts/sign-release.sh`,
`scripts/publish.sh`, `update.py`, `image.py`). Rehearsed in QEMU with throwaway keys on 7 Dec 2026 and
corrected where the rehearsal showed it was wrong (section 6).

Read this first. A stolen key is not an emergency until someone can also deliver a file to laptops. A thief
needs the key **and** a way to put a file where laptops look: GitHub (code updates) or the server
`ccmai.org` (image updates, over https). So the first job is to cut those, then to withdraw the key.

## The two keys

| Name | Fingerprint | Where it is |
|---|---|---|
| `osyr-release-2026` (signs today) | `SHA256:2Ld5y1Onal49b2ueqUPRSegBu76BipXI006czJj81Ww` | the passphrase-protected file on the owner's computer |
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
   **Check it**: `ssh-keygen -lf board/osyr/rootfs-overlay/etc/osyr/update-revoked` must print one line per
   withdrawn key, and one of them must be the stolen key's fingerprint from the table above
   (`SHA256:2Ld5y1Onal49b2ueqUPRSegBu76BipXI006czJj81Ww` for `osyr-release-2026`). Two mistakes the rehearsal
   found:
   - **A wrong character in the key** still reads as a key, another one: the stolen key is *not* withdrawn and
     nothing complains. Only the fingerprint check catches it.
   - **Anything but the bare key** on a line (the whole `update-signers` line with its name and `namespaces=`,
     the name in front, the base64 alone, a Windows editor's byte-order mark) makes `ssh-keygen` refuse
     **every** signature, the spare's too. `sign-release.sh` then stops with "the tag's signature does not
     verify against that commit's update-signers: is ... the release key?" (it is the file, not the key);
     nothing is published. If such a file were ever published, every laptop that took it could never
     update again. `ssh-keygen -lf` says "is not a public key file". `tests/update_cases.py` checks the
     shipped file (`shipped-revoked-*`): run it before committing.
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
     (without the three values, `sign-release.sh` asks the server which version waits; here, write them out).
     It checks the tag and the manifest against the `update-signers` and `update-revoked` **of that commit**
     (the new ones), so the spare passes and the stolen key would fail. It asks for the passphrase twice.
     Use the script from GitHub `main` or from your own copy, not one the thief could have changed.
     (Rehearsed: with the stolen key it stops before sending anything, "the tag's signature does not verify
     against that commit's update-signers"; with the spare it signs both and sends them. If it says "The
     signature was sent but the tag was not", run the same command again; it replaces the earlier try.)
   - On the server: `OSYR_FILE_UPDATE=1 scripts/publish.sh img vX.Y.Z`, then `scripts/publish.sh vbox`.
     `publish.sh` checks both signatures again with the same files (`verify_signature`).
7. Delete the old private key everywhere you can, and the spare's file from any machine in daily use once
   the new main key exists (see "Afterwards").

**What the laptops do.** A laptop verifies the new release with the `update-signers` it already has, which
contains the spare, so it accepts the release. It then installs the new `update-signers` and
`update-revoked`. An image update always takes the new version's (`NOT_KEPT` in `image.py`). A code update
took them only if nobody had changed them on that laptop: a locally edited copy was kept and the new one
left beside it as `.osyr-new`, so the stolen key stayed trusted (found in the rehearsal). Since the change
of 7 Dec 2026 (`TRUST` in `update.py`) a code update replaces them too, with a backup; laptops still on an
older updater keep the old behaviour for the withdrawing release itself, which matters only where root
edited those files by hand. From then on both updaters refuse anything the stolen key signed: tags
(`gpg.ssh.revocationFile` in `update.py`) and image manifests (`ssh-keygen -Y verify -r` in `image.py`).
What the person sees afterwards when a false release is offered: **nothing**. A tag signed by the stolen
key is passed over without a word (`osyr update code check` says "OSYR code is up to date.", the laptop
stays on the withdrawing release); a manifest signed by it is refused with "Could not check for a new OSYR
version: the image manifest is not signed by an OSYR release key".

**Do not undo it.** `/update undo` (or `osyr update code rollback`) after the withdrawing code update puts
the old `update-signers` and `update-revoked` back, and with them the trust in the stolen key, until the
next update. Say so in the changelog entry.

**Afterwards.** Do the bridge-release idea of Appendix C again when you can: a new main key made on a
trusted computer, the spare back to offline. Renew the published manifest only with a good key
(`scripts/renew-manifest.sh`; a manifest lasts 90 days).

## 3. How installed systems are told

What exists today, checked in the code:
- **The daily update check** (`osyr-update-check`, `AUTO_CHECK=yes` by default) shows a desktop notice,
  once per version: on an installed OSYR with a new image, "New OSYR version available" / "OSYR vX.Y.Z:
  type /update in the OSYR chat. Help: Super+F1"; for a code update, "OSYR update available" / "N file(s)
  to update. Type /update in the OSYR chat. Help: Super+F1" (rehearsed: the withdrawing release is
  announced like this). It is the **same notice as for any release**. It does not say a key was
  withdrawn.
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
     `git cat-file tag vX.Y.Z` in a clone. The owner chose GitHub (6 Dec 2026). The line is written by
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
  rewrite its own `update-signers`. Only a reinstall works. (Rehearsed: after a false v9.0.2 that dropped
  the spare, the genuine withdrawing v9.0.3 is passed over in silence; the laptop says it is up to date.)
- **Undoing the withdrawing update** brings the stolen key back (section 2, "Do not undo it"). Nothing
  stops it.
- **A mistake in `update-revoked`** either withdraws nothing (a wrong character) or blocks every update
  (a malformed line); see section 2 step 2.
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
- The spare "on paper" must be typed or scanned back into a file. Typing about 400 characters of base64 by
  hand has not been tried; the check after it has (`ssh-keygen -lf` prints the fingerprint of a private
  key file, with or without a passphrase, without asking for it).
- `sign-release.sh renew` and `renew-manifest.sh` exist for the manifest only; they are not needed here.


## 6. Rehearsal, 7 Dec 2026

Done once, entirely on the build server, with throwaway keys (`test-main` as the key that signs,
`test-spare` as the spare, `test-spare2` as the new spare). Nothing touched the real keys, the website,
`build/output` or GitHub: a scratch bare repository served by `python3 -m http.server` on localhost stood in
for GitHub, a scratch folder for the build server, and a copy of `osyr.img` (commit `8ae5de1`) booted in QEMU
with `snapshot=on` (no KVM on the server; it reached the login in about 40 s).

**How it differs from the plan the page had.** No image was built from a scratch clone (a build takes hours
and `build/output` is shared). Instead the booted image was given the test trust as a test system is
(`tests/run.py` does the same for its image-update test): `/etc/osyr/update-signers` with the two test keys,
`/etc/osyr/testing` (allows http), and `update.conf` pointing at the local server. The release `v9.0.0`
carried that same `update-signers`, so after taking it the laptop was exactly one built from `v9.0.0`.
`sign-release.sh` ran unchanged, with `OSYR_KEY`, `OSYR_REPO=file://...` and `OSYR_HOST` pointing at a fake
server (small `ssh` and `scp` stand-ins that map `HOST:path` to the scratch folder). `publish.sh` was not run
(it writes to the website): its two checks, `verify-tag` and `verify_signature`, were run with its own code
on the scratch server. The image manifests were checked in the VM with `image.latest()`, the same check
`osyr update image check` makes; `image apply` was not run (the booted USB image has no A/B slots; the
replacement of the trust files by an image update is covered by `tests/image_cases.py`,
`signers-not-carried-over`). The scripts and transcripts are in the session's scratch folder, not kept.

**What was tried, and what happened.**

| Step | Expected (this page) | Seen |
|---|---|---|
| Fingerprints of the real keys in the table | as `update-signers` | the same |
| Laptop trusting `test-main` + `test-spare`: tag `v9.0.0` and its manifest signed by `test-main` | taken | taken: "Source: v9.0.0 (signed)", manifest accepted |
| Section 2 steps 1-3 on a clone: `v9.0.1` drops `test-main`, revokes it, adds `test-spare2` | `ssh-keygen -lf update-revoked` shows it | it shows the stolen key's fingerprint |
| `sign-release.sh v9.0.1` with `OSYR_KEY=test-main` (the stolen key) | stops | stops, nothing sent: "the tag's signature does not verify against that commit's update-signers" |
| The same with `OSYR_KEY=test-spare` | signs and sends | signs tag and manifest, sends both ("Manifest signed by test-spare@...") |
| `publish.sh`'s checks on the server | pass | tag OK, name inside OK, manifest signature OK |
| Daily check on the laptop | the generic notice | "OSYR update available", notified once; nothing about a key |
| Laptop takes `v9.0.1` | takes it, new trust files | "Updated to d7d8d33e6c: 3 files." `update-signers` = spare + new spare, `update-revoked` has `test-main` |
| A false `v9.0.2` tag and manifest signed by `test-main` | refused with "none of ... tag(s) is signed" | tag: **passed over in silence**, "OSYR code is up to date." (the page was wrong; corrected in section 2). Manifest: "the image manifest is not signed by an OSYR release key" |
| The genuine `v9.0.0` manifest, signed by `test-main` before the theft | refused now | refused, the same message |
| Second laptop: takes `v9.0.0`, then the false `v9.0.2` that drops the spare from `update-signers` | it is lost (section 4) | it takes it ("Source: v9.0.2 (signed)", "[update] /etc/osyr/update-signers"), and then passes over the genuine withdrawing `v9.0.3`, signed by the spare, in silence ("up to date"); its manifest is refused. Only a reinstall helps, as section 4 says |

**What failed or was missing, and what was done.**
1. **A code update kept a locally changed `update-signers` / `update-revoked`** (three-way merge: local kept, the
   new one left as `.osyr-new`), so on a laptop where root had edited them the withdrawal did not happen, against
   what section 2 said. Appendix C of `docs/SECURITY-PLAN.md` asked for this ("a locally changed
   `update-signers` must not block the new one"); 2.2 did it for image updates only. **Changed:** `update.py`
   `plan()` now updates the two files when the release changed them, as `image.NOT_KEPT` does (with backup;
   a test system with `/etc/osyr/testing` keeps its own, as for image updates). Why it touches a signing path:
   it is the only way a withdrawal reaches such a laptop by a code update. The verification itself is
   unchanged. Laptops get it with the next release; until then the old behaviour applies. Tests:
   `trust-files-*` in `tests/update_cases.py`.
2. **`update-revoked` is fragile** (section 2 step 2): a malformed line blocks every update, a typo withdraws
   nothing. The page now asks for the fingerprint check; `tests/update_cases.py` checks the shipped file
   (`shipped-revoked-*`) and the behaviour (`withdraw-malformed-revoked-refuses-all`,
   `withdraw-typo-withdraws-nothing`).
3. **The expected message for a false tag after the withdrawal was wrong**: it is skipped silently, not
   reported. Corrected in section 2; test `withdraw-stolen-higher-tag-passed-over`.
4. **Undoing the withdrawing code update restores trust in the stolen key.** Written in section 2 and 5; not
   changed in the code.
5. **The notice texts** in section 3 were not the real ones; corrected.
6. `sign-release.sh` pushes the tag to the server's own clone, which must already have the commit (it does
   on the real server, which built it; the fake one at first did not: "shallow update not allowed", then
   "run this command again" worked). Nothing to change.

**Not rehearsed.** Typing the spare back from paper; a real image built from the withdrawing commit and
installed with `osyr update image apply`; the real GitHub and website steps (sections 1 and 2, step 6:
pushing, publishing, the changelog check of `publish.sh`). Rehearse again after any change to
`sign-release.sh`, `publish.sh`, `update.py` `verified_tag` or `image.py` `verify`.
