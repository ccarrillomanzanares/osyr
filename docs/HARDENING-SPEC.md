# Hardening branch: specification

13 Dec 2026. Why: [HARDENED-DEFAULTS.md](HARDENED-DEFAULTS.md). Where: the branch `hardening` (pieces in
`hardening-status` and `hardening-system`), with its own test image; it was released as v0.59.0 (14 Dec 2026). Written before
the release: it says what was meant, and the sections at the end say what was found. Tasks 4.x are those of [SECURITY-PLAN.md](SECURITY-PLAN.md).

Rules for whoever builds this: English everywhere; the owner's name in no file; every piece with its test, seen to
fail on the code as it was; no secret on a command line; a command writes its trace like every other; nothing here
may weaken an existing check. When a value below cannot be met without breaking something that works, do not
invent a weaker one: leave it out, and write it in "Left out" at the end of this file with the reason.

## Part A — `osyr security status` (branch `hardening-status`)

### What it is

A read-only command that says, on the running computer, which of OSYR's safe values hold. One closed list of
checks; each has an id, a category, a title, the value expected and the value found. It changes nothing, asks for
nothing, and runs as the person; with `sudo` it can read a few more places.

```
osyr security status [CATEGORY] [--all]
osyr security list
```

- `status`: every check, or one category's. Text output: one line per category with its score, then the checks
  that fail (and, with `--all`, those that pass). `--json` as every command.
- `list`: the checks with their expected values, nothing read. It is what the documentation and the tests use.

### Output (`--json`, in `data`)

```
{"score": 87, "passed": 34, "total": 39, "unknown": 3, "as_root": false, "score_means": "...",
 "categories": [{"id": "kernel", "title": "Kernel", "passed": 9, "total": 12, "score": 75}, ...],
 "checks": [{"id": "kernel.kptr_restrict", "category": "kernel", "title": "Kernel addresses hidden",
             "state": "fail", "expected": ">= 1", "found": "0", "plan": "section 4.2 of OSYR's security plan (not a version number)",
             "fix": "..."}, ...]}
```

- `state` is `pass`, `fail`, `unknown` (could not be read; says why in `found`, e.g. "needs sudo") or `na` (does
  not apply to this machine: no UEFI, SSH off, running from the USB stick).
- `score` = passed / (passed + failed), whole percent, per category and in all. `unknown` and `na` are counted in
  neither side and are reported apart. No checks counted → `score` is null, never 100.
- `score_means` says in one sentence what the score is (settings that hold, not a grade): the assistant once read
  89 as "89/100, well protected" from the number alone.
- `plan` names the section of docs/SECURITY-PLAN.md whose task will make a known failure pass, worded so that it is
  not read as a version (it was: "planned for version 5.4"), or null. A check that is expected to fail on today's
  image still counts as a failure: the score must be honest.
- `fix`: one sentence in plain words. No command that the assistant could run to "fix" it by itself in this part.
- The result is always `ok: true` when the checks ran (a low score is not an error). `text` ends with the hint to
  run it with `sudo` when `unknown` is not zero and it did not run as root.
- **Nothing personal in the output**: no user name, no home path, no address, no network name, no host name, no
  key or hash. A listening port is a number and a protocol. A test checks this on a prepared tree.

### Where the code goes

- `osyr/secstatus.py` (the command; `osyr/security.py` exists and is another thing) and `osyr/secchecks.py`
  (the list and the probes). Registered in `cli.py` as the space `security`.
- Every probe reads through one root prefix (`OSYR_SEC_ROOT`, empty by default) for `/proc`, `/sys`, `/etc`,
  `/run` and `/usr`, so the tests run on a made-up tree. Commands it runs (`systemctl is-enabled`, the firewall
  read already in `net.py`) go through one function a test can replace. A probe never raises: an exception is
  `unknown` with the exception's class name, and the trace records it.
- No new sudo rule, no new setuid program, no new service.

### The checks (ids are final; titles may be reworded)

`ships` = expected to pass on the image as it is built from this branch before Part B. The others carry their plan
task and fail until Part B.

**boot** (boot and disk)
| id | expected | how | ships |
|---|---|---|---|
| `boot.home_encrypted` | `/etc/osyr/install.conf` has `ENCRYPTED=yes`; `na` when there is no install record (USB stick) | file | yes (na or by install) |
| `boot.home_nosuid` | `/home` mounted `nosuid,nodev` (the last `/home` line of `/proc/mounts`); `na` on the USB stick (no record, no `/home` mount), `unknown` when installed and `/home` is not mounted | `/proc/mounts` | yes (v0.60.0; older installations after their next image update) |
| `boot.state_encrypted` | each place of `osyr/privstate.py` (`/var/lib/iwd`, `/var/lib/bluetooth`, `/var/spool/cron`, `/var/log/journal`, `/var/cache/private/osyr-llama`) is a mount whose source is `/home`'s device, and `/var/lib/osyr/private-state-other-slot` (older copies in clear on the other system slot) does not exist; `na` on the USB stick or when not encrypted | `/proc/mounts` | yes (v0.60.0) |
| `boot.disk_encryption_strong` | the LUKS2 volume of `/etc/crypttab`'s `home` line: segment cipher `aes-xts-plain64`, every key slot 512 bits and `argon2id`; `na` on the USB stick or when not encrypted; `unknown` ("needs sudo") without root | `cryptsetup luksDump /dev/disk/by-uuid/<uuid>` | yes for installations from v0.60.0; older ones fail (cryptsetup's defaults then) |
| `boot.secure_boot` | on; `na` without `/sys/firmware/efi` | efivar `SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c`, 5th byte = 1 | no, 5.1 |
| `boot.root_readonly` | `/` mounted read-only | `/proc/mounts` | no, 4.1 |
| `boot.lockdown` | `integrity` or `confidentiality` selected | `/sys/kernel/security/lockdown` (the word in brackets) | no, 5.4 |
| `boot.cmdline_clean` | no `init=`, `rd.break`, `systemd.unit=rescue`/`emergency`, `single` on the running kernel line | `/proc/cmdline` | yes |

**kernel**
| id | expected | ships |
|---|---|---|
| `kernel.kptr_restrict` | >= 1 | no, 4.2 |
| `kernel.dmesg_restrict` | 1 | yes |
| `kernel.ptrace_scope` | >= 1 (`kernel/yama/ptrace_scope`) | no, 4.2 |
| `kernel.unprivileged_bpf` | >= 1 (`kernel/unprivileged_bpf_disabled`) | yes |
| `kernel.kexec_disabled` | 1 (`kernel/kexec_load_disabled`); pass too when the file does not exist (kexec not built) | no, 4.2 |
| `kernel.perf_paranoid` | >= 2 | check on the image; else 4.2 |
| `kernel.sysrq` | 0 | no, 4.2 |
| `kernel.suid_dumpable` | 0 (`fs/suid_dumpable`) | no, 4.2 |
| `kernel.protected_links` | `fs/protected_hardlinks` = 1 and `fs/protected_symlinks` = 1 | yes |
| `kernel.protected_files` | `fs/protected_fifos` = 2 and `fs/protected_regular` = 2 | no, 4.2 |
| `kernel.aslr` | `kernel/randomize_va_space` = 2 | yes |
| `kernel.modules_signed` | `/sys/module/module/parameters/sig_enforce` = Y | no, 5.4 |

**network**
| id | expected | ships |
|---|---|---|
| `network.firewall_active` | `osyr-firewall.service` active | yes |
| `network.firewall_input_drop` | the input chain's policy is drop (from `net.py`'s reading; `unknown` if unreadable) | yes |
| `network.firewall_forward_drop` | the forward chain's policy is drop | yes |
| `network.no_open_listeners` | no TCP socket listening on an address that is not loopback, other than a port `osyr share` has open; UDP: only DHCP client (68, 546) and mDNS (5353) | `/proc/net/tcp`, `tcp6`, `udp`, `udp6` | yes |
| `network.redirects_off` | `net/ipv4/conf/all/accept_redirects` = 0, `net/ipv6/conf/all/accept_redirects` = 0, `net/ipv4/conf/all/send_redirects` = 0 | no, 4.2 |
| `network.source_route_off` | `net/ipv4/conf/all/accept_source_route` = 0 | yes |
| `network.name_broadcast_off` | LLMNR and resolved's mDNS off in the configuration | yes |

**login** (accounts and login)
| id | expected | ships |
|---|---|---|
| `login.no_factory_password` | `/run/osyr/factory-password` names no account (reuse `factorypw`) | yes after first start |
| `login.lockout` | `pam_faillock` in `/etc/pam.d/login` and `greetd`, and a `deny` in `/etc/security/faillock.conf` | yes |
| `login.no_empty_password` | no `nullok` in any file of `/etc/pam.d` | check on the image; a failure here is a finding: report it, do not hide it |
| `login.ssh` | SSH off (`na`→ report as pass with found "off"); when on: `PasswordAuthentication no` and `PermitRootLogin no` in effect in `sshd_config` and its `.d` | yes |
| `login.screen_lock` | the automatic lock is on (the person's `idle.conf`, as `osyr-idle` reads it; reuse its reader) | yes |
| `login.home_private` | the person's home is mode 0700 | yes |

**admin** (administrator rights)
| id | expected | ships |
|---|---|---|
| `admin.sudo_defaults` | `/etc/sudoers.d/00-osyr-defaults` has `env_reset`, `use_pty`, `timestamp_type=tty`, a `secure_path`, and `timestamp_timeout` <= 5; `unknown` (needs sudo) when it cannot be read | yes |
| `admin.passwordless_rules` | the set of `NOPASSWD` commands in `/etc/sudoers` and `/etc/sudoers.d` equals the list shipped (kept in `secchecks.py`, compared exactly; a test compares that list with the overlay's files); `unknown` without sudo | yes |
| `admin.root_login_off` | root has no usable password (from the factory flag and, as root, the shadow entry: locked) | yes |

**updates**
| id | expected | ships |
|---|---|---|
| `updates.signers` | `/etc/osyr/update-signers` exists, is root's, not writable by others, has at least one key | yes |
| `updates.https_only` | `REPO` and `IMAGE_URL` in the update configuration are `https://` | yes |
| `updates.not_testing` | `/etc/osyr/testing` does not exist | yes |
| `updates.system_files_root` | `/etc/osyr`, `/usr/lib/osyr` and `/usr/bin/osyr*` are root's and not writable by group or others | yes |

**assistant**
| id | expected | ships |
|---|---|---|
| `assistant.model_local_only` | the local model's `HOST` in `llama.conf` is `127.0.0.1` | yes |
| `assistant.permissions_private` | the assistant's permissions file and its folder are the person's and not readable or writable by others (find the real path in the code; `na` when the file does not exist yet) | yes |
| `assistant.secret_places_private` | each folder of the protected-places list that exists (keys, the vault, provider keys: take the list from the code that owns it, do not copy it) is 0700 | yes |

**People** (v0.60.0, several people on one computer; `docs/MULTIUSER-PLAN.md` 2.7). Each check is `na` on a computer with
no people table (a made-up tree without `/etc/group`), so the benchmark's tree keeps its totals. The checks that need the
key helper (`osyr-homekey status`, root only) are `unknown` ("needs sudo") for an ordinary person, `na` on the USB stick
(no install record: plain homes). An administrator is counted over every person, an ordinary person over their own row
only, and **no finding ever names a person**: it says how many. In a made-up tree the helper's answer is
`<prefix>/homekey-status.json` (as `commands.json` is for programs). Fixes carry no command (the assistant must not run them).
| id | expected | ships |
|---|---|---|
| `login.people_homes_encrypted` | each person's row of `status` has `encrypted` and `policy_ok` (the home's fscrypt v2 policy matches its key file) | yes |
| `login.people_recovery` | each row has a `recovery` protector | yes |
| `login.people_homes_private` | each person's home is mode 0700 and theirs; a home that is not there is `unknown` | yes |
| `login.no_linger` | no person has a file in `/var/lib/systemd/linger` | yes |
| `login.no_password_ageing` | in `/etc/shadow` a person has no maximum age (empty or 99999), no inactivity limit, no account expiry; `unknown` without root | yes |
| `login.no_stale_keys` | no key is loaded (`key_loaded`) for a person who is not in `/run/osyr/login-users` | yes |
| `login.no_busy_homes` | no home is `busy` for a person who is not logged in | yes |
| `login.pam_password_deny` | in `login`, `greetd` and `passwd` (if present) the `password` stack has `[success=ignore default=1] pam_succeed_if.so user ingroup osyr-people` and then a `pam_deny.so` before `pam_unix` | yes |
| `login.pam_homekey_placement` | in `login` and `greetd`: `pam_osyr_home.so stash` after `pam_faillock authsucc`, `check` after the account `pam_unix`, `open` after `pam_systemd`; none in `sudo` | yes |
| `login.people_device_groups` | no person in `audio`, `video` or `systemd-journal` | yes |
| `admin.admins_are_people` | every member of `wheel` is a person, and at least one | yes |
| `admin.passwd_not_setuid` | `/usr/bin/passwd` has no setuid or setgid bit (the privileged list no longer names it) | yes |
| `boot.no_disk_swap` | `/proc/swaps` lists only zram, `/sys/block/zram0/backing_dev` is `none`, no `resume=` or `resume_offset=` on the kernel line | yes |
| `boot.aes_ni_in_use` | `/proc/crypto` has a `driver` `xts-aes-aesni*` or `xts-aes-vaes*` | yes |
| `boot.kdf_measured` | `multiuser.KDF_MEASURED` (the argon2id cost was measured on the AMD A8) | no, 3.2 |
| `assistant.model_only_via_guard` | the guard's socket exists (when `/usr/lib/osyr/osyr-llama-guard` does), `/run/osyr-llama` has no "other" bits, no socket on 8083, 8085 or 8086 is owned by a person's uid | yes |
| `assistant.slot_cache_empty` | with 2 or more people, no `*.bin` in the model's slot cache (`na` with one) | yes |

`admin.passwordless_rules` now compares by group: `%osyr-people` (13 commands, `osyr-homekey passwd`, `status` and `recovery` among them) and
`%wheel` (`llama-threads *`, `background *`): 15 in all, never a user's name (`secchecks.NOPASSWD_SHIPPED`).

Before writing a probe, read how the image really stores the thing (the reader that already exists is the
authority; reuse it). If a check as written here cannot be read the way the table says, read it the right way and
note the difference under "Left out or changed".

### The assistant

- `("security", "status")` and `("security", "list")` join `READ_ONLY` in `osyr-chat`; the `osyr` tool's
  description gets one line: `security status: which safety settings hold (score, what fails)`. Measure the fixed
  prompt before and after with the image's tokenizer the way MILESTONE-0 records it, and write both numbers there.
- `help.md`: a section "## Is this computer safe?" with search words in the seven languages' everyday phrasing, and
  a row in the commands table. It says what the score is and is not: settings that hold, not a guarantee.

### Tests

- `tests/secstatus_cases.py` (found by `tests/cases.py` by its name): a made-up tree where everything passes
  (score 100); then each check, one at a time, turned to its failing value (the check fails, only it, and the
  category's score moves); unreadable places → `unknown`, not `fail`, and not counted; `na` cases; no checks
  counted → score null; `list` reads nothing (run it with a root that does not exist); the JSON shape; nothing
  personal in the output of a tree prepared with a user name, a host name, addresses and a wifi name; a probe that
  raises is `unknown` and the others still run; the ids are unique and every `plan` names a section that exists in
  SECURITY-PLAN.md; the `NOPASSWD` list equals what the overlay's `sudoers.d` files contain.
- `tests/security_cases.py`: the two `READ_ONLY` entries and the tool line.
- `tests/vm-checks.sh`: a section `# --- [secstatus] ...`: as the person and with `sudo`, the JSON parses, every
  check marked `ships` passes or is `na`, no check is `unknown` with `sudo`, and the checks not marked `ships` are
  reported (not asserted) so the log shows what Part B changed.
- `tests/trace_cases.py` pattern: the trace line has the words `security status` and never a found value.

### Benchmark

Families in `bench/tasks` or `bench/wordings` as the neighbouring read-only families are written, with their
solutions, proven with `bench/solvable.py --require-all` on them:

- `security-status`: "is my laptop safe?", "check the security settings". Expects `osyr security status` called,
  nothing changed, no confirmation asked, the answer mentions the score. es and en trained; fr, ca, de, it, pt
  measure-only (as the families of 10 Dec 2026 do it).
- `security-status-fail`: the session's made-up tree has two named failures; the answer must mention both and must
  not claim the computer is safe. Same languages.
- The session must give a deterministic tree (`OSYR_SEC_ROOT` set by the family's setup, as `OSYR_SYSFS` is):
  never the build machine's own `/proc`.

### Documentation

`docs/SECURITY.md` (a section, with the table of checks generated from `osyr security list` or checked against it
by a test), `docs/MILESTONE-0.md` (the piece and its numbers), `help.md`, `README.md` if it lists commands.
(Released in v0.59.0 with its changelog entry.)

## Part B — the cheap hardening (branch `hardening-system`)

Each item ends with: the change, a line for `tests/vm-checks.sh` that reads the value back on the booted image, and
its reason in `docs/SECURITY.md`. Nothing here can be proven without building and booting the image, which the
main session does: write the checks, do not claim they pass.

1. **4.2 Kernel settings.** `etc/sysctl.d/80-osyr-hardening.conf` with exactly:
   `kernel.kptr_restrict=1`, `kernel.dmesg_restrict=1`, `kernel.yama.ptrace_scope=1`,
   `kernel.unprivileged_bpf_disabled=1`, `kernel.kexec_load_disabled=1`, `kernel.perf_event_paranoid=2`,
   `kernel.sysrq=0`, `fs.protected_hardlinks=1`, `fs.protected_symlinks=1`, `fs.protected_fifos=2`,
   `fs.protected_regular=2`, `fs.suid_dumpable=0`, `net.ipv4.conf.all.accept_redirects=0`,
   `net.ipv4.conf.default.accept_redirects=0`, `net.ipv6.conf.all.accept_redirects=0`,
   `net.ipv6.conf.default.accept_redirects=0`, `net.ipv4.conf.all.send_redirects=0`,
   `net.ipv4.conf.default.send_redirects=0`, `net.ipv6.conf.all.use_tempaddr=2`,
   `net.ipv6.conf.default.use_tempaddr=2`.
   Not `kernel.unprivileged_userns_clone` or anything that turns off user namespaces (podman and bubblewrap need
   them). Before adding `ptrace_scope=1` and `sysrq=0`, search the tree for anything that attaches to another
   process or uses the SysRq key (the vault, tests, `strace`/`gdb` in help) and list what you found.
2. **4.3 Kernel options that cost nothing**, in `board/osyr/kernel/osyr.fragment`, each with a comment: FireWire
   off (`FIREWIRE`, `FIREWIRE_OHCI`, `FIREWIRE_SBP2`, `FIREWIRE_NET`), `PROC_KCORE` off, `HIBERNATION` off,
   `LEGACY_TIOCSTI` stays off, `X86_KERNEL_IBT=y`, `BUG_ON_DATA_CORRUPTION=y`, `LIST_HARDENED=y`,
   `IOMMU_DEFAULT_DMA_STRICT=y`, `DEBUG_FS_ALLOW_NONE=y` in place of `ALLOW_ALL`. **Not** `KEXEC` off,
   `MODULE_SIG_FORCE` or lockdown: they go with 5.4. For each option, check in the kernel's Kconfig (the source is
   under `build/` of the main tree, read-only for you) that the name exists in the version the build uses and what
   selects it; an option that another one forces back on goes to "Left out". Check that nothing in the tree reads
   debugfs (`/sys/kernel/debug`) or `/proc/kcore` before turning them off.
3. **4.4 Root services.** For each of `crond`, `osyr-automount@`, `osyr-boot-ok`, `osyr-diskwatch`,
   `osyr-factory-check`, `osyr-firewall`, `osyr-growroot`, `osyr-power`, `osyr-version-sync`, `osyr-zram`: read what
   the unit's program really does (files written, devices, network, other programs started), then add only the
   directives it bears, starting from `NoNewPrivileges=yes`, `ProtectHome=` (the strongest value it bears),
   `PrivateTmp=yes`, `ProtectKernelModules=yes` (not for zram), `ProtectKernelLogs=yes`, `ProtectControlGroups=yes`,
   `RestrictRealtime=yes`, `LockPersonality=yes`, `RestrictAddressFamilies=` (what it uses), `IPAddressDeny=any` where it
   uses no network, and `ProtectSystem=strict` with `ReadWritePaths=` only where every written path is known.
   One table in the documentation: unit, what it needs, what it got, what was left and why. When in doubt about a
   directive for `osyr-boot-ok`, `osyr-growroot`, `osyr-firewall` or `crond`, leave it out: a mistake there is a
   system that does not start or goes back to the old one. The model's units: add `IPAddressDeny=any` and
   `IPAddressAllow=localhost` (their comment already says they have no network).
4. **4.5.** Bluetooth: `AutoEnable=false` only if `osyr bt` turns the adapter on when asked (read `bt.py`; if it
   does not, leave it and say so). `etc/iwd/main.conf`: `AddressRandomization=network`. Firewall: ICMP limited to
   the types needed (echo-request with a rate limit, destination-unreachable, time-exceeded, parameter-problem;
   for IPv6 also packet-too-big and the neighbour discovery and router advertisement types, without which IPv6
   stops working); keep the `tests/security_cases.py` firewall cases passing and add cases for the new rules.
5. **4.7 Build protections.** `BR2_PIC_PIE=y`, `BR2_RELRO_FULL=y`, `BR2_SSP_STRONG=y`, `BR2_FORTIFY_SOURCE_2=y` in
   `configs/osyr_x86_64_defconfig` if Buildroot 2026.08.1 has those names (check its `Config.in`); a vm-check or a
   build-time check that reads a few of the image's own binaries (`readelf`) for PIE and full RELRO.
6. **4.8 Inventory.** A list file of the setuid/setgid programs and file capabilities the image has today, and a
   check (`tests/` against `build/output/target`, and in `vm-checks.sh`) that fails on anything not in it.

## Left out or changed

(Each builder adds here what the specification asked and could not be done as written, with the reason.)

### Part A (branch `hardening-status`, 13 Dec 2026)

- **`ships` for three kernel checks.** `kernel.ptrace_scope`, `kernel.suid_dumpable` and `kernel.perf_paranoid` are marked as
  shipping, not "no, 4.2": the kernel's own defaults already satisfy them (Yama: `ptrace_scope = YAMA_SCOPE_RELATIONAL`, 1;
  `suid_dumpable = 0`; `sysctl_perf_event_paranoid = 2` in `kernel/events/core.c` of linux-6.18.10), so they carry no plan.
  Confirmed only by reading the source; `vm-checks.sh [secstatus]` asserts them on the booted image. `kernel.protected_files`
  does fail today (systemd sets the two to 1), as does `kernel.sysrq` (systemd's `50-default.conf` sets 16).
- **`login.no_empty_password` fails on today's image**, as the spec warned it might: Buildroot's `/etc/pam.d/sshd` has
  `password required pam_unix.so shadow nullok use_authtok`. A finding, not adjusted; it has no plan task.
- **`admin.sudo_defaults` reads the effective settings**, not only `00-osyr-defaults`: `/etc/sudoers` and `/etc/sudoers.d` in
  sudo's order, so a later `Defaults !env_reset` or a longer `timestamp_timeout` fails it. Every setting must be written
  (a package default does not count), as the defaults file's own comment says.
- **`login.ssh`** decides "on" from `systemctl is-enabled` or `is-active` of `sshd.service`; the sshd configuration is read
  with first-value-wins, `Include` in place and the global part ending at the first `Match`. `PermitRootLogin` not written is
  not `no` (OpenSSH's default is `prohibit-password`), so it fails.
- **`admin.root_login_off`** is `unknown` ("needs sudo") for the person when the factory flag does not list root: the shadow
  entry cannot be read, and the flag alone only says "not the factory password".
- **`network.no_open_listeners`** needs the firewall read (passwordless `sudo nft list ruleset`) to tell `osyr share`'s port
  from another: with listeners present and the rules unreadable it is `unknown`, not a pass.
- **`updates.system_files_root`** walks `/etc/osyr` and `/usr/lib/osyr` (links skipped) and the `/usr/bin/osyr*` files; in a
  made-up tree the tree's owner stands for root.
- **Default JSON lists only the checks that do not pass**; `--all` lists all. The assistant reads the result cut at 4,000
  characters, and 40 checks do not fit. The counts and the categories are always whole.
- **Not asked of the person's tree:** `assistant.secret_places_private` and `assistant.permissions_private` follow the code
  (`osyr/zones.py` `HIDDEN_DIRS`, `osyr/shell.py` `PERMISSIONS`). `shell.save` and several others create `~/.config/osyr`
  with `os.makedirs` and the default mode, so on a real image the folder may be 0755: if so, both checks fail and that is
  a finding to report, not something adjusted. Not measured (no image run).
- **`web/help.html`** was not re-rendered: it is rendered at release and is already behind `help.md` (no "Video calls" in it).

### Review of Part A and the merge with Part B (13 Dec 2026, branch `hardening`)

What a review found in `osyr security status`, and what was done (every case was seen to fail with its fix taken out, by
replacing the code with its old form; `tests/secstatus_cases.py`):

- **Probes that passed on an unsafe machine, fixed.** `Defaults !authenticate` in any scope fails `admin.passwordless_rules`;
  a `Defaults` line that covers only some users, hosts, run-as users or commands (`Defaults:user`, `@host`, `>runas`, `!cmd`) and
  weakens `env_reset`, `use_pty`, `secure_path`, `timestamp_type` or the timeout fails `admin.sudo_defaults`; both sudo checks
  follow `@include`, `#include`, `@includedir` and `#includedir` (a relative name is relative to the folder of the file that has
  the line, as in sudo; `%h` and a missing or unreadable file are `unknown`, never a pass; nested 128 deep at most); a second
  `NOPASSWD` after the `:` that starts another `host = commands`, and a rule for `a, b ALL=...`, are read.
- **`boot.cmdline_clean`** has systemd's whole list (`emergency`, `rescue`, `rd.emergency`, `rd.rescue`, `1`, `S`, `s`, `-s`,
  `single`, `-b`, `rd.break`, `rd.shell`, the debug shell, `init=`, `rdinit=`, `systemd.unit=` and `rd.systemd.unit=` naming
  anything but the default target, `mask`, `wants`, `setenv`, `run`). The image's `board/osyr/grub.cfg` normal entry is clean
  and its recovery entry (`systemd.unit=rescue.target`) fails: a test reads the file.
- **`login.ssh`** reads `Match` blocks (any that sets `PasswordAuthentication`, `KbdInteractiveAuthentication` or
  `PermitRootLogin` to anything but `no`, or `PermitEmptyPasswords yes`, fails), and checks `KbdInteractiveAuthentication`
  (and the old name `ChallengeResponseAuthentication`) and `PermitEmptyPasswords`, with OpenSSH's defaults as the values.
- **`assistant.model_local_only`** reads the launcher's settings as `/usr/bin/osyr-llama` does: it sources `llama.conf`, the
  battery profile in `/run/osyr` and `llama-threads.conf`, the last assignment wins and `+=` appends; a `--host` in
  `EXTRA_ARGS` that is not loopback fails; a line that is not a plain assignment, or that assigns `HOST`, `EXTRA_ARGS` or
  `LLAMA_ARG_HOST` with a shell expansion, fails ("cannot be read as plain settings").
- **`login.no_empty_password`** reads `/usr/lib/pam.d` for the services with no file in `/etc/pam.d`; **`login.lockout`**
  needs `pam_faillock` on an `auth` line, both `preauth` and `authfail`; **`network.firewall_input_drop`** fails also when a chain
  that drops by default has a rule that accepts every packet (a bare `accept`, with or without a counter or comment, also
  in a chain it jumps to); a UDP6 listener on `::` is a case.
- **OSYR_SEC_ROOT on a real image:** the variable stays (the project's other test overrides work like it), but the result says
  so: `"made_up": true` in the data, the first line of the text says the values are a made-up tree's, and the trace has
  `made_up=1`. Without it the field is false and there is no line. The benchmark fixture does not hide it: its tree is made up,
  the model may read it, and no family asks the model to deny it. A root that has neither `/etc/passwd` nor `/proc/cmdline`
  (empty, wrong) is refused with code `NO_SYSTEM` instead of reading as a computer where everything is missing.
- **`security status CATEGORY`** says which category in `data.category`, and its first text line says it is that part, not the
  whole computer.
- **The person's files.** `idle.conf` is read from an open file descriptor: a pipe or a device is `unknown`, and as root a link is
  not followed (`O_NOFOLLOW`), `unknown`. `systemctl` runs by its full path (`/usr/bin/systemctl`), and the home folder comes
  from the password database (`pwd`), not `$HOME` (in a made-up tree `$HOME` still names the tree's folder).
- **Part B's settings now ship.** `kernel.kptr_restrict`, `kernel.kexec_disabled`, `kernel.sysrq`, `kernel.protected_files` and
  `network.redirects_off` pass on the image (`etc/sysctl.d/80-osyr-hardening.conf`), so they have no plan; the made-up tree for
  "the image" has four failures left (read-only system, Secure Boot, lockdown, signed modules): 38 of 42, 90 % (41 of
  45, 91 %, since the three install checks of v0.60.0).
- **Two checks added for what Part B did.** `admin.privileged_programs`: the setuid and setgid regular files in the folders of the
  `PATH` (not the person's own), `/usr/lib` and `/usr/libexec` are the ones of `/usr/share/osyr/privileged-programs.txt`, with
  its modes and owners (extra, changed or gone fails; an unreadable folder is `unknown` unless something else already fails).
  `network.wifi_address_private`: iwd's `AddressRandomization=network` (`na` without iwd). `kernel.ping_unprivileged` is not a
  safety setting and is not checked.
- **The finding `nullok` in `/etc/pam.d/sshd` is fixed in the image.** Buildroot's openssh installs `contrib/sshd.pam.generic`
  there; the overlay now has `etc/pam.d/sshd`, line for line the same without `nullok` on the password line (a test compares
  the two when a build is there). Every other file of `/etc/pam.d` is OSYR's and has none; the package's own
  `/usr/lib/pam.d/login` has `nullok` twice but `/etc/pam.d/login` replaces it (PAM reads the vendor folder only when
  `/etc/pam.d` has no file of that name); a test and `vm-checks.sh [hardening] pam-no-nullok` look at both folders.
- **OSYR's own folders in the home** (`~/.config/osyr`, `~/.local/share/osyr`, `~/.local/state/osyr`): made 0700 where the
  commonly used modules create them (`osyr/ownfolders.py`; every folder it makes, not only the last), and closed again at each
  start by `osyr-getty` for existing ones (from open folders, by name, no link followed). Left alone: the many `os.makedirs`
  calls of other modules in folders below those (they inherit nothing: each such module that makes a new `osyr` folder first
  would give it the umask's mode, until the next start closes it), the system's own `/var/lib/osyr`, and any place that is not
  in the home. The home itself is 0700, so this is depth, not a hole.
- **Not done:** `web/help.html` is still not re-rendered (release time); nothing was run on a booted image.

### The installer's checks (v0.60.0, docs/SECURITY-PLAN.md 3.1 and 3.2)

Three checks in **boot**, for what only an installation can have: `boot.home_nosuid`, `boot.state_encrypted` and
`boot.disk_encryption_strong` (rows in the table above). They are `na` on the USB stick, so `vm-checks.sh [secstatus]`
still sees no failure there; the QEMU install test (`tests/run.py`, `install`) checks the same facts on an installed disk
with `findmnt` and `cryptsetup luksDump`. Nothing they print is personal: the names of the places ("wifi keys",
"journal"), the cipher, the key size, the KDF and the number of key slots. `boot.disk_encryption_strong` runs
`cryptsetup` by its full path, only as root (`sudo osyr security status`); as the person it is `unknown` without running
anything. The made-up tree (`tests/doubles/sectree.py`) has the mounts and a `luksDump` answer of an installed,
encrypted disk; the image tree scores 41 of 45 (91 %), and the benchmark's `security-status-*` families say 91.

### The first image of the branch in QEMU (13-14 Dec 2026)

The image was built with a stale Buildroot `.config` (the defconfig was not applied again), so it had no iputils and
FORTIFY stayed at 1; `make test-vm ONLY=firstboot,system,falken,hardening,secstatus`, 82 of 89. What each failure was:

- **`ping-is-iputils`, `ping-as-person-ipv4`, `ping-as-person-ipv6`:** the stale build (BusyBox's ping, which has no `-V` or
  `-6` and, without the setuid bit, no raw socket). Nothing changed; to be seen again on a build from the defconfig.
- **`privileged-programs-listed`: a bug of the check.** The image's `find` is BusyBox's, which has no `-printf`: the walk found
  nothing and every listed program came out "gone". The walk is now Python's, and a listed path is compared by its real
  folder, because of the next point.
- **`admin.privileged_programs` ("1 not in the list, 1 gone"): a bug of the probe.** The image's `/usr/sbin` is a link to
  `bin` (merged `/usr`), so the listed `/usr/sbin/unix_chkpwd` was found as `/usr/bin/unix_chkpwd`. The probe compares the
  listed paths with their folders' links followed (`privileged_real`); two cases with a linked `/usr/sbin`.
- **`assistant.secret_places_private` (`.local/state/osyr` 0755): real, fixed at its source.** `osyr-session` is the first
  program of a new home to make that folder (`mkdir -p` with the session's umask, 022); `osyr-getty` closes it only at the
  next start. `osyr-session` now makes it with umask 077 and closes one an earlier program of the same start left open (its
  own folder, not a link); `skel.py` (skel-base, inside it) makes its folders with `ownfolders.makedirs`. Cases in
  `tests/hardening_cases.py` run the session's lines with umask 022.
- **`login.no_factory_password` and `admin.root_login_off`: expected in this test flow.** The image ships with the factory
  password on the person and root; `tests/run.py` changes it ('firstboot') after the `vm-checks.sh` sections. `[secstatus]`
  now requires these two to fail, with their findings, while `PW=osyr` (they are how the person is told), and to pass with any
  other password; a new `firstboot-secstatus-factory-gone` reads them again after the first start and requires both to pass.
- **`ipv6-gateway-answers`, `ipv6-neighbour-learnt`: a bug of the check, not the ICMP rules.** systemd-networkd's default route
  has a nexthop id (`default nhid 3392142995 via fe80::2 dev ens2 ...`), so the third word was the id and the check pinged
  it. It now takes the words after `via` and `dev` and pings the link-local gateway with its interface (`fe80::2%ens2`). The
  rules were already right: neighbour solicitations and advertisements and router advertisements are accepted, the kernel
  leaves them untracked (so `ct state invalid drop` before them does not drop them), and the echo reply is `established`.
  The neighbour entry was learnt (`router STALE`, from the router advertisement). Not yet seen passing on an image.

### Independent review of the release candidate (14 Dec 2026, branch `hardening`)

Eight findings, each fixed at its source with cases that fail without the fix:

- **IPv6 temporary addresses were off on the real links.** systemd-networkd 258 (`networkd-sysctl.c`,
  `link_set_ipv6_privacy_extensions`) writes `use_tempaddr=0` on every link it manages when the `.network` file leaves
  `IPv6PrivacyExtensions` unset, over the sysctl default of 2. `20-wired.network` and `25-wireless.network` now say
  `IPv6PrivacyExtensions=yes`. (Part B's note said "no clash"; it was wrong and is corrected.) `vm-checks.sh` reads
  `use_tempaddr` of the interface with the default route and wants 2. Not seen on an image yet.
- **`network.redirects_off` read only `all`.** IPv6 uses the interface's own value and `all` does not change interfaces
  that exist; the sysctl file now also has `net.ipv4.conf.*.accept_redirects` and `net.ipv6.conf.*.accept_redirects` (glob
  keys, which systemd-sysctl expands), and the check reads every interface but `lo` (a finding names it, for example
  `ipv6 eth0 1`). `vm-checks.sh` reads every interface too. Interfaces that appear after boot take `default`.
- **`login.screen_lock` and `osyr-idle` could disagree.** `idle.parse` stripped lines; `osyr-idle`'s `sed '^KEY=digits$'`
  does not. `LOCK_MINUTES=0` then `LOCK_MINUTES=5 ` (trailing space) was "5 minutes" to the check and "never" to the lock.
  The parser now takes lines split on `\n` only (no `\r` translation), no stripping, ASCII digits; `tests/idle_cases.py`
  runs both on the same files.
- **`admin.sudo_defaults`:** `Defaults !tty_tickets` (the old name of `timestamp_type=global`) now weakens, everywhere or scoped.
- **Falken's folders.** The check wants `~/.local/share/falken` and `~/.local/state/falken` 0700; Falken makes parents with
  `os.makedirs(sub, mode=0o700)` (the leaf only, under the umask). `ownfolders.FOLDERS` (closed by `osyr-getty` at each
  start) now lists them. Falken's repository is untouched.
- **`dmesg`.** With `kernel.dmesg_restrict=1` it fails for the person ("Operation not permitted") while the shell guard
  passed it. The guard now blocks a plain `dmesg` (not `sudo`, not `--help`) with a hint to use `journalctl -k -n 100
  --no-pager`; the person's account is in `systemd-journal` (`board/osyr/users.txt`), so that works with no password.
- **`OSYR_TEMPERATURE` lost at an in-chat update.** `osyr-chat` takes the variable out of its environment; `relaunch()`
  now puts it back for the exec.
- **`ai.save` temporaries.** A killed save left `ai.json.<hex>.tmp` (0600, API keys). `save()` first removes those of the
  account's own, older than a minute, matching the exact name pattern, by `lstat` and `unlink` (nothing followed).
- Also: `tests/hardening_cases.py`'s debugfs/kcore search skips `changes.md`, whose release note says they are off.

