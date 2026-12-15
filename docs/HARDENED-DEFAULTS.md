# OSYR against a hardened-by-default system: a comparison

13 Dec 2026. What was compared: the image built from `78ae76b8` (v0.58.0), read file by file in
`build/output/target`, against Microsoft's announcement of "Hardened Server Core" for Windows Server Insiders
(17 Nov 2026, preview build 29706; the model announced for Windows Server 2028). The announcement was read once, whole;
what it says is taken as written, and nothing of it was run. Where this page says "not checked", it was not.

Why compare at all: the two systems are different things (a server with no desktop, managed by administrators,
against a personal laptop driven by an assistant), but the announcement is a clear statement of what one of the two
most used systems now calls a safe starting point. The useful question is not "who has more settings" but "which of
its ideas does OSYR lack".

## 1. What the announcement really is

Three ideas, and a list:

1. **Safe from the first start.** Hundreds of settings are on when the system is installed, so there is no time in
   which a new machine runs without them. The settings follow two public benchmarks (CIS and DISA STIG).
2. **The safe value is a policy, not a setting.** It lives where policy lives, and policy wins over local
   configuration: a script or an installer that writes the local setting does not weaken it, and an attempt to change
   it by hand is refused with a message that says why.
3. **It can be measured, and relaxed one piece at a time.** One tool gives a score per category (the example in the
   post: 191 of 237 policies, 80.59), puts a category back to the hardened values, or takes a category back to the
   ordinary behaviour; both changes can be previewed first. A management tool can then own the settings and correct
   any that drift.

The list, by layer: identity (Kerberos before NTLM, protection of the process that holds credentials, strong
passwords and lock-out, no consumer accounts); network (signed and encrypted file sharing, firewall on in every
profile, legacy name resolution off, unauthenticated RPC off); cryptography (modern TLS suites only, hybrid
post-quantum key exchange with ML-KEM, stronger protection of stored keys); privilege (elevation must be approved,
installers cannot elevate themselves, guests cannot sign in); platform (only vendor-signed code in the sign-in
process, stricter signature checks, the paging file encrypted); remote access and logging (remote desktop and remote
management only with authenticated, encrypted transports; audit with command lines; script logging; larger logs).

What it is not: it gives no figure for fewer patches or a smaller attack surface, it does not yet block NTLM, and
it does not yet require Secure Boot, DMA protection or kernel shadow stacks (all named as "later previews"). It is
a set of defaults over a platform that already has verified boot, code signing and disk encryption with a TPM.
That matters for the comparison: Windows is adding the settings on top of a verified base; OSYR has many of the
settings and not the verified base.

## 2. Layer by layer

"Has" means it is in the image and read there today. "Plan" gives the task in [SECURITY-PLAN.md](SECURITY-PLAN.md).

### Identity and passwords

| Their default | OSYR today | Gap |
|---|---|---|
| Strong passwords | First start refuses a password under 8 characters, the factory one, the user name or a keyboard row; an empty password is accepted nowhere | The rule is in the first start only: PAM has no password-quality module, so a later `passwd` is held to `pam_unix`'s own minimum. (From v0.60.0: at least 12 characters and not a common one, and `passwd` is OSYR's own program, which applies the same rule through the home-key helper.) |
| Account lock-out | `pam_faillock` on both logins: 10 wrong in 15 minutes lock for 5; root never locked | The lock screen and `sudo` have their own PAM services and are outside it |
| Credentials protected from other processes | The vault's process cannot be dumped or read; keys and passwords are places the assistant and the box never see; no secret on a command line (a test reads the whole tree) | `kernel.yama.ptrace_scope` is not set, so one program of the person can read another's memory (plan 4.2) |
| No guest, no consumer accounts | One person, root locked at the first start, no cloud account of any kind (from v0.60.0: the people of one household, each with their own encrypted home; still no guest account) | None |
| Password hashing | `pam_unix` with sha512 | Not yescrypt; `login.defs` says SHA256 for the tools that read it. Small, and in no plan |

### Network exposure

| Their default | OSYR today | Gap |
|---|---|---|
| Firewall on in every profile | nftables, input and forward dropped by default, nothing listening to the network; one port opened for minutes by `osyr share`, to the home subnet only | Every ICMP type accepted, no output rules (plan 4.5); never scanned from a second machine |
| Legacy name resolution off | LLMNR and resolved's mDNS off; Avahi announces nothing | None known |
| File sharing signed and encrypted | There is no file-sharing server in the image | Not applicable |
| Unauthenticated remote calls off | No RPC service; CUPS on a local socket only; the model and the browser driver on 127.0.0.1 | Local services that ask for no key (plan 1.6) |

OSYR is ahead here for a plain reason: a laptop needs to offer nothing, and it offers nothing. The server has to keep
its doors and harden them.

### Cryptography

| Their default | OSYR today | Gap |
|---|---|---|
| Modern TLS suites only | Not checked in the image: which protocol floor and suites OpenSSL, curl and the browser accept | To check, and to write down |
| Hybrid post-quantum key exchange (ML-KEM) | Calls and device sync seal their keys with X-Wing (X25519 with ML-KEM-768); the SSH server in the image knows `mlkem768x25519` | TLS to OSYR's own servers and to model providers: whether a post-quantum group is offered was not checked |
| Stored keys better protected | The vault (age, scrypt), the encrypted `/home` (AES-XTS 512-bit, Argon2id, a recovery key; from v0.60.0 also holding the wifi and Bluetooth keys, the journal, crontabs and the model's saved prompt), encrypted backups | The system part and `/etc/shadow` stay in clear until plan 5.1; no TPM, no hardware key (plan 5.2, 5.3) |

### Privilege

| Their default | OSYR today | Gap |
|---|---|---|
| Elevation must be approved | Every administrator command is shown and asked, the password goes to `sudo` only, "always" is never offered for it; a command not approved as administrator cannot use the remembered password | None in kind. This is OSYR's strongest layer |
| Installers cannot elevate themselves | What the person installs goes into a container run without administrator rights | The box has direct ways out to the session (plan 4.6); a box program reads the person's documents |
| Powerful rights stay with administrators | A handful of passwordless root helpers (`/etc/sudoers.d/zz-osyr-*`), each with a closed set of arguments | Ten setuid programs come with the packages and no test lists them (plan 4.8) |

### Platform and code integrity

This is where the distance is largest, and it is not about settings.

| Their base | OSYR today | Gap |
|---|---|---|
| Verified boot, signed code | Updates are signed with a key kept off the server, dated, with a floor against old versions and a list of withdrawn keys; every file is compared with signed hashes when installed | **Nothing checks the system when it starts.** The root is mounted writable, not encrypted, not verified. Secure Boot is not used. Whoever holds the laptop for minutes, or becomes root once, changes the system for good (plan 5.1, 4.1) |
| Kernel closed to its own administrator | The lockdown module is built in | Set to "none"; unsigned modules load (`MODULE_SIG_FORCE` off); `kexec`, `/proc/kcore`, debugfs and FireWire are on (plan 4.3, 5.4) |
| Memory protections | Stack protector, hardened usercopy, zeroed allocations and stack, kernel address randomisation, page-table isolation, user shadow stacks, unprivileged BPF off by build | No hardening sysctl file at all: `kptr_restrict`, `ptrace_scope`, `kexec_load_disabled`, `suid_dumpable`, redirects (plan 4.2); kernel IBT off; DMA protection not strict |
| Paging file encrypted | No swap on disk: swap is compressed RAM (zram) | None; hibernation is built and unused (plan 4.3) |
| Mandatory access control | AppArmor is the kernel's default module | No profiles and no loader in the image: it does nothing (plan 4.10) |
| Services confined | The model, the embedder, the update check and the printer notice are sandboxed units | Nine of OSYR's seventeen system units run as root with no confinement at all (plan 4.4) |
| Build protections | Buildroot's defaults | PIE, full RELRO, fortify not written in the configuration nor checked on the binaries (plan 4.7) |

### Remote access and logging

| Their default | OSYR today | Gap |
|---|---|---|
| Remote management only with strong transports | None exists. SSH is off; when turned on, keys only and never root | None |
| Audit with command lines, larger logs | Every command of the assistant is in `tools.log` with its result; the journal has logins and the root helpers | No audit daemon and no audit rules; the assistant's log can be rewritten by a program of the person (plan 1.7); no retention is set for the journal |

## 3. Where OSYR is ahead

Not to feel good: to know what not to trade away.

- **A second mind is treated as untrusted.** Nothing in the announcement covers a program that reads web pages and
  then runs commands. OSYR's classifier, the asked "yes", the places never read, the vault that never answers a
  password: Windows has no such layer because it has no such user.
- **Nothing to manage remotely.** Their list hardens remote desktop and remote management; OSYR has neither.
- **The update chain.** A signing key that is not on the build server, a manifest that expires, a floor against old
  releases, a list of withdrawn keys, a new system kept only if it starts and works. The announcement says nothing
  of servicing.
- **Post-quantum where data is stored by others** (sync and calls), end to end, not only in transport.

## 4. Where OSYR is behind, in order of weight

1. **No verified base.** Their settings sit on a system that is checked when it starts. OSYR's sit on a writable,
   unverified root. Until plan 5.1, every other default can be undone by whoever gets root once or holds the laptop.
   This is the one difference that is structural.
2. **Safe values are files, not policy.** In OSYR a hardened value is a line in `/etc` that root can edit and that
   nothing puts back; `osyr update code` and an image update restore some of them by accident, not by rule. The
   idea "policy wins over local configuration, and saying no has a reason attached" has no equivalent.
3. **Nothing measures it.** OSYR's defaults are tested in the build (`make test`), not on the laptop a year later.
   There is no command that says "this machine is as it shipped, except for these three things". The plan has
   `osyr security status` for the boot chain only (5.1).
4. **No public yardstick.** Their settings follow CIS and STIG, so anyone can check them. OSYR's list is its own;
   the plan names the tools that would give one (`kernel-hardening-checker`, `systemd-analyze security`, `checksec`)
   and none is in the tests yet.
5. **The cheap kernel and service settings are still undone** (plan 4.2 to 4.8): written on 4 Dec 2026, none applied.
6. **The record of what happened** can be rewritten, and there is no audit trail outside the assistant's own log.

## 5. What to take from it

Three things are new for OSYR; the rest is already in the plan and only needs doing.

**New 1 — `osyr security status`: a score by category, on the running laptop.** The same shape as theirs: a closed
list of checks, each with a name, a category, the value expected and the value found; a score per category and in
all; JSON output. Categories: boot and disk, kernel, accounts and login, administrator rights, network, services,
updates, the assistant, the box. Read-only, so the assistant runs it without asking and can answer "is my laptop
safe?" from facts. The list of checks is one file, used three times: by the command, by the image's tests (the
shipped image must score 100 on what does not depend on the hardware) and by the documentation.

**New 2 — safe values that come back.** Each check that has a fix gets one: `osyr security restore [category]` puts
the hardened value back, with `--dry-run` printing what would change. It runs by itself at start for the values
that must never drift (the firewall loaded, root locked, SSH without passwords, the sudo defaults, the sysctls),
and says so on the desktop when it changed something. Hardened values move out of the files a person edits into
files the system owns (`/usr/lib`, later the verified image), with the person's exceptions in one place.

**New 3 — relaxing is explicit, by category, with a reason.** `osyr security relax CATEGORY` asks for the
administrator password every time, never "always", records who relaxed what and when, and `status` shows it from
then on. A command that fails because of a hardened value says which one and how to relax it, so the assistant can
explain it instead of looking for a way round (their "controlled by policies" message).

**Already planned, to do now because it is cheap:** 4.2 (sysctl file), 4.3 (kernel options that cost nothing),
4.4 (confine the nine root units), 4.5 (ICMP, Bluetooth off until used, wifi address randomisation), 4.7 (build
protections), 4.8 (inventory of privileged programs). Each becomes a check of `status`, which is what makes them
stay done.

**Already planned, large:** verified boot with OSYR's own keys, a read-only verified root, the TPM, the closed
kernel (5.1, 5.2, 5.4). It is the item that closes the structural gap and the one that can leave a laptop that does
not start; it needs its own decision and its own tests on real machines.

**Not taken:** a domain-style management tool (one person, one laptop); a hard account lock-out on the lock screen (it
lets anyone at the keyboard shut the owner out; plan 4.9 prefers a growing delay); following CIS line by line (most of its
desktop Linux benchmark is about services OSYR does not have; use it as a checklist once, not as a target).

## 6. Order proposed

| Step | What | Size | Model sees it? |
|---|---|---|---|
| 1 | The check list and `osyr security status` (read-only), with the image test | M | Yes: one new query |
| 2 | The cheap hardening of 4.2–4.8, each with its check | M, tested on both laptops | No |
| 3 | `restore`, the restore at start, values moved to system-owned files | M | Yes: one command, one message |
| 4 | `relax` by category and the "this is why it failed" message | S–M | Yes |
| 5 | Verified boot (plan 5.1 on) | L, own decision | Messages only |

**Where it is built (decided 13 Dec 2026).** In a branch of its own, `hardening`, with its own test image that the
owner tries on his laptop; nothing of it reaches `main` or a published version until it has proven stable there.
Some of step 2 can leave a laptop that does not start or a service that fails, and the published version must not
be the place where that is found.

Steps 1 to 4 are one minor release when they are merged. Bench families in the seven languages for the new query and the new
messages, as for every new command.
