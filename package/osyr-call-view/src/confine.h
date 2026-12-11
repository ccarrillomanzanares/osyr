/* What else osyr-call-view gives up, besides sandbox.c's seccomp filter (docs/VIDEO-CALLS-PLAN.md 8.2,
 * SECURITY.md 11b). It decodes the other side's VP8, so it is the process that parses hostile video: it holds no key
 * and should reach nothing worth having if libvpx were ever exploited. Only in this package (sandbox.c is shared with
 * osyr-call-capture, which needs its camera). */
#ifndef OSYR_CONFINE_H
#define OSYR_CONFINE_H

#define CONFINE_AS_MAX (512UL << 20)	/* address space: frames, the decoder and two window buffers fit */
#define CONFINE_NOFILE 32		/* stdin/out/err, the Wayland socket, the buffers' memfds while made */

/* Resource limits, lowered only: no core dump (RLIMIT_CORE 0), CONFINE_NOFILE descriptors, CONFINE_AS_MAX bytes of
 * address space, no new process or thread (RLIMIT_NPROC 0; root is exempt from that one). 0 on success. */
int confine_limits(void);

/* A Landlock domain with no file system access at all (no read, write, exec, make or truncate of anything by path;
 * files already open stay usable), no TCP bind or connect (ABI 4+), and no abstract UNIX socket or signal outside
 * the process (ABI 6+). Call it after the Wayland socket is connected: then nothing in $HOME, /etc or /dev can be
 * opened. Needs no_new_privs (set by sandbox_seccomp). Returns the Landlock ABI enforced (>= 1), 0 when the kernel
 * has no Landlock (the caller logs it and goes on: seccomp still holds), -1 when it failed. */
int confine_landlock(void);

/* Test mode (--selftest-confine): installs everything as a running viewer does (seccomp, limits, Landlock), then
 * tries to open $HOME, /etc/passwd and /dev/null, to create a file in /tmp, and to fork; prints one JSON line
 * {"landlock":N,"no_new_privs":1,"home":"EACCES",...,"fork":"EAGAIN","core":0,"nofile":N,"as":N}. Exit 0 when all
 * held (with landlock 0 the file checks are not required). */
int confine_selftest(void);

#endif
