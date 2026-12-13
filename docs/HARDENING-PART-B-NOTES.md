# Hardening, part B: what was left out, changed, searched and is still to prove

13 Dec 2026, branch `hardening-system`. Companion of `docs/HARDENING-SPEC.md` (Part B, items 1 to 6; that file is
committed by the other branch, so its "Left out or changed" section is written here). Nothing here was built or booted:
every line was checked by reading the files, the kernel's Kconfig (6.18.10, under the main tree's `build/`), the
`.config` that build produced, Buildroot 2026.08.1's `Config.in` and the built image's root. The tests that read files
are `tests/hardening_cases.py` (and the firewall cases of `tests/security_cases.py`); the rest is `tests/vm-checks.sh`
section `[hardening]`.

## Left out, and why

- **Bluetooth `AutoEnable=false`** (item 4). `osyr bt scan`, `connect` and `on` do power the adapter when asked
  (`bt.py`, `power(path, True)`). But nothing powers it at boot: a paired keyboard, mouse or headset reconnects by
  itself only when the adapter is up, so with `AutoEnable=false` those people lose it until they run `osyr bt on`
  (and a person with a Bluetooth keyboard cannot type the command). The spec's condition ("turns it on when the person
  asks") is met, the cost is not small. Decision for the owner: leave it (as now), or apply it together with a
  line that powers the adapter at the start of the session when a device is paired. `osyr sys` self-test and
  `osyr-hwtest` would need no change. A case keeps the file out until that is decided.
- **`kernel.unprivileged_userns_clone`, `KEXEC`, `MODULE_SIG_FORCE`, lockdown**: untouched, as the spec says (tests check
  the fragment does not mention them).
- **`osyr-boot-ok` and `crond`: no directive at all.** boot-ok decides if a new system version is kept or the old one
  comes back; it waits for the login and runs `osyr update image confirm` (writes the boot slot). `crond` runs the
  person's own jobs as the person: any limit on the unit is inherited by every job (`ProtectHome` alone would break
  them, `NoNewPrivileges` would break a job that calls `sudo`).
- **`osyr-firewall`, `osyr-growroot`: only `NoNewPrivileges`, `RestrictRealtime`, `LockPersonality`.** These three add no
  mount and no path. Not `Protect*`, `Private*`, `RestrictAddressFamilies`, `IPAddressDeny` (firewall: early,
  `DefaultDependencies=no`, a failed unit is a computer with no firewall; growroot: rewrites the partition table of the
  disk it runs from and resizes the mounted root).
- **`osyr-zram`: no `Protect*`/`Private*` (and not `ProtectKernelModules`)**: it loads the module, writes `/sys`, and its own
  comment records the ordering cycle that dropped the `/tmp` mount. Only the seccomp-style directives and `IPAddressDeny`.
- **`osyr-automount@`: no directive that creates a mount namespace.** Its job is to mount a disk where the person's
  session sees it; `ProtectSystem`, `ProtectHome`, `PrivateTmp`, `PrivateDevices`, `ProtectKernel*` and
  `ProtectControlGroups` would keep that mount inside the unit. (This is also why the spec's "start from
  ProtectKernelModules, ProtectKernelLogs, ProtectControlGroups" does not apply to it.)
- **`osyr-power`: no `ProtectKernelTunables`** (it writes cpufreq and the backlight in `/sys`) and no `PrivateDevices`.
  **`osyr-version-sync`: no `ProtectSystem`** (it rewrites `/etc/os-release` and the build record through links).
- **Model units: only `IPAddressDeny`/`IPAddressAllow`.** The plan's `CapabilityBoundingSet=` and
  `SystemCallFilter=@system-service` for the model were not added: the GPU path (`DeviceAllow=char-drm`) uses ioctls
  and capabilities that were not certain from reading. The two socket-proxy units (`osyr-llama-vision-proxy`,
  `osyr-embed-proxy`) were not touched (the spec names "the model's units").
- **ICMP**: `nd-redirect` and `nd-router-solicit` are not accepted (redirects are off; a host is not a router);
  `echo-request` is limited to 5/second, burst 10, both families; `mld-listener-query` is accepted (not in the spec's list:
  without it a switch with multicast snooping stops forwarding what the computer joined, mDNS among it). No
  `ip6 hoplimit 255` on neighbour discovery (the kernel validates it). **`nft -c` could not be run**: on this build
  machine a non-root `nft` cannot even read the cache, and user namespaces are blocked, so the syntax was written from
  memory of nft's grammar (`icmp type { ... } accept`, `icmpv6 type { ... } accept`, `limit rate 5/second burst 10
  packets`). `systemctl start osyr-firewall` fails to load if it is wrong: check this first.
- **`FIREWIRE_NOSY`** was added to the four FireWire options (the spec's list): it is the old TI sniffer driver, it does
  not depend on `FIREWIRE`, and is the same hardware class. `IOMMU_DEFAULT_DMA_LAZY` is explicitly turned off because the
  choice has three members.
- **`kernel-hardening-checker`, `checksec`, `systemd-analyze security` ceilings**: not run (not on this machine / not in
  the image). `vm-checks.sh` prints the exposure score when `systemd-analyze` exists in the image (it does not today).
- **sysctl `net.*.use_tempaddr`**: applies to addresses the kernel makes; `systemd-networkd` does not set its own
  `IPv6PrivacyExtensions` in the image's network files (read), so no clash.

## Changed from the spec as written

- Item 3 lists ten units; `osyr-factory-check` and `osyr-version-sync` are not in the plan's 4.4 list but are in the spec's; all
  ten are in the table in `docs/SECURITY.md` section 14. `osyr-factory-check` and `osyr-power` write `/run/osyr`, a folder their
  programs create, so `ReadWritePaths=/run` is given (the folder may not exist when the unit starts, and
  `ReadWritePaths=/run/osyr` would fail the unit with 226/NAMESPACE). That is wider than "only known paths" but a
  known, tmpfs-only path.
- Item 6: the plan says "ten setuid programs come with the packages" and one of OSYR's; the build's permission table
  (`output/build/buildroot-fs/full_devices_table.txt`) also makes `busybox`, `sudo` and the D-Bus helper setuid, so
  the list has **14** files. `/usr/libexec/ssh-keysign` (4711) is there although SSH is off: a candidate to remove
  (not done: it is the openssh package's file). The inventory is compared with the build's table because the
  built `target/` folder alone shows modes without those entries. File capabilities: none (no `xattr` in the table).
- Item 5: Buildroot's defaults already gave PIE, full RELRO and strong SSP in the produced `.config`; only fortify
  moves (1 to 2). The change rebuilds all packages.

## Searched before `ptrace_scope=1` and `sysrq=0`

Searched: `board/`, `package/`, `scripts/`, `sandbox/`, `sfu/`, `web/`, `bench/tasks`, `tests/`, the help (`help.md`) and
the overlay's own programs and Falken's, for `ptrace`, `strace`, `gdb`, `process_vm_readv/writev`, `/proc/PID/mem`,
`sysrq`, `perf_event`, `perf`, `kexec`, `hibernat`, `/sys/kernel/debug`, `debugfs`, `/proc/kcore`.

| Found | What it is | Broken by the setting? |
|---|---|---|
| `shellguard.py:100` `"gdb"` | in the list of interactive programs the classifier will not run without a terminal | No (it is a word in a list; the image has no `gdb`, `strace` or `ltrace`: checked in `target/usr/bin`) |
| `sandbox/seccomp.py:21`, `tests/seccomp_cases.py`, `tests/sandbox_cases.py:166` | the box's seccomp filter denies `ptrace`, `process_vm_readv/writev` and `perf_event_open` | No (it denies more than yama does) |
| `passwords/secure.py`, `passwords/daemon.py` | the vault makes its own process non-dumpable (no ptrace, no `/proc/PID/mem`) | No: `ptrace_scope=1` agrees with it |
| `procname.py:49` | writes `/proc/self/mem` (a process renames itself) | No: its own memory |
| `zones.py:66` | `/proc/kcore`, `/dev/mem` in the places-never-touched pattern | No (it only refuses) |
| `shellguard.py:104,296,3171` | `kexec` in lists of commands that are refused or asked | No |
| `osyr-sleep-lock` (comment), `settings_cases.py:129` | the word "hibernation"; `osyr` refuses `lid hibernate` | No: `osyr` refuses `lid hibernate` (the settings tests), nothing sets hibernation |
| `scripts/image-manifest.py`, `scripts/publish.sh` | `debugfs` the e2fsprogs tool, on the build machine, on image files | No (not the kernel's debugfs) |

Nothing in the tree uses the SysRq key or `/proc/sysrq-trigger`, `/sys/kernel/debug`, `/proc/kcore`, perf, or a
tracer. In the built target's programs a search for `/sys/kernel/debug` and `/proc/kcore` found only systemd's
`sys-kernel-debug.mount` (conditional on the folder, which `DEBUG_FS_ALLOW_NONE` does not create: read in
`fs/debugfs/inode.c`). **Not searched:** the strings of third-party binaries (chromium, podman, pipewire...) beyond that
folder listing; a program of those that attached to a non-child would show as a failure of the program, not of OSYR's code.

## Kernel options: what was read

For each: 6.18.10 Kconfig, the produced `.config` value, what is set, why it is safe.

| Option | Produced `.config` | Set | Depends on / selected by | Why safe |
|---|---|---|---|---|
| `FIREWIRE`, `_OHCI`, `_SBP2`, `_NET` | `=m` | off | `SND_FIREWIRE` (bool, was `=y`) and `TARGET_SBP` depend on `FIREWIRE` and go with it; nothing selects it | no supported laptop has the port; a module that was never loaded |
| `FIREWIRE_NOSY` | `=m` | off | `depends on PCI`-style, not on `FIREWIRE` | same hardware class |
| `PROC_KCORE` | `=y` | off | selects `VMCORE_INFO`; nothing selects `PROC_KCORE` | nothing reads it (searched) |
| `HIBERNATION` | `=y` | **left on** (owner's decision, 13 Dec 2026: hibernation will be built encrypted with verified boot) | `HIBERNATION_SNAPSHOT_DEV` depends on it; nothing selects it | no resume target (no swap on disk, no `resume=`), `lid hibernate` is refused; suspend (`PM_SLEEP`) stays |
| `LEGACY_TIOCSTI` | not set | not set (written) | `default y` in Kconfig, so the base's line is what keeps it off | nothing |
| `X86_KERNEL_IBT` | not set | `=y` | `CC_HAS_IBT=y`, `HAVE_OBJTOOL=y`, selects `OBJTOOL` (already `=y`) and `X86_CET` (`=y`) | needs a kernel build; on a CPU without IBT the marks are no-ops |
| `BUG_ON_DATA_CORRUPTION` | not set | `=y` | selects `LIST_HARDENED` | a corruption already found by the checks stops the program that hit it |
| `LIST_HARDENED` | not set | `=y` | no dependencies | small cost |
| `IOMMU_DEFAULT_DMA_STRICT` | not set (`LAZY=y`) | `=y`, `LAZY` off | a `choice`; `INTEL_IOMMU_DEFAULT_ON=y` stays | costs speed on IOMMU systems; can be overridden on the kernel line |
| `DEBUG_FS_ALLOW_NONE` | not set (`ALLOW_ALL=y`) | `=y`, `ALLOW_ALL` off | a `choice` in `lib/Kconfig.debug`; `DEBUG_FS` stays `=y` (22 options select it) | no debugfs at all; the mount unit is skipped |

Nothing was found that forces an option back on; this is from reading (`select`/`depends on` greps), not from running
`olddefconfig`, which needs the kernel's build tools. If `olddefconfig` of the next build turns one back on, the build
log's merge warning names it.

## What nobody can know until the image boots

Everything in `tests/vm-checks.sh` `[hardening]`, and: whether `fs.protected_regular=2` breaks a program that creates
a file in `/tmp` that another account made; whether `ProtectHome=read-only` on `osyr-diskwatch` and `osyr-power` still
lets them reach `/run/user/1000/bus` (a connect on a read-only bind mount works on Linux, but this was not run); that
a real USB stick still shows up for the session; the boot has no ordering cycle; an A/B update and its rollback still work; that the
whole image builds with fortify level 2; that suspend works with IBT and strict IOMMU on both laptops.
