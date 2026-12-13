/* osyr-call-capture: shared pieces of the capture process (docs/VIDEO-CALLS-PLAN.md 8.2). */
#ifndef OSYR_CAPTURE_H
#define OSYR_CAPTURE_H
#include <signal.h>
#include <stdint.h>

#include "yuv.h"

/* Exit codes (the Python side maps them to trace codes) */
enum {
	EXIT_OK = 0,		/* stdin closed, SIGTERM, the reader of the frames gone, or the shared window closed */
	EXIT_USAGE = 2,
	EXIT_PRIVATE = 3,	/* a private window (osyr-secret, the password vault, the call's own video) */
	EXIT_GATE = 4,		/* no "go <nonce>" in time: the indicator was not shown, no camera opened */
	EXIT_SOURCE = 5,	/* no such camera, an infrared one, no usable format, no such window */
	EXIT_WAYLAND = 6,	/* no compositor, or it lacks the protocols needed */
	EXIT_SANDBOX = 7,	/* the seccomp filter could not be installed: nothing is captured */
};

#define CAMERA_W 640
#define CAMERA_H 360
#define CAMERA_FPS 15
#define SCREEN_FPS 5

extern volatile sig_atomic_t g_stop;
extern int g_out_fd;
extern int g_force_screencopy;
extern const char *g_markers_dir;

/* One JSON event line on stderr, e.g. ev("{\"ev\":\"opened\",\"source\":\"camera\"}"). */
void ev(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

/* Writes one frame (u32le width, u32le height, I420) to g_out_fd. 0, or -1 when the reader is gone. */
int write_frame(const struct i420 *p);

/* Reads and discards what arrived on stdin: 1 when it is closed (the call process ended or asked to stop). */
int stdin_closed(int fd);

/* Monotonic time in milliseconds */
int64_t now_ms(void);

/* The indicator gate (as `osyr camera photo`, osyr/camera.py): a nonce line on stdin, then "go <nonce>" once the
 * bar shows ● CAM call and the notice is up. 0 when the right "go" came, else -1 (why: a short reason). */
int gate_wait(int fd, int first_ms, int go_ms, const char **why);

int camera_precheck(const char *dev);
int camera_run(const char *dev);
int pattern_run(int r, int g, int b);
int screen_list(void);
int screen_run(const char *spec);

/* app ids whose windows are never captured (window: refused, output: black while one is mapped) */
int app_id_private(const char *app_id);
int app_id_blacks_screen(const char *app_id);
/* a live shown.<pid> marker in the vault's runtime folder (or one that cannot be read): 1 */
int markers_on(const char *dir);

/* a camera name with "IR", "infrared" or "infra-red" as a word (osyr/camera.py's INFRARED) */
int name_infrared(const char *name);

#endif
