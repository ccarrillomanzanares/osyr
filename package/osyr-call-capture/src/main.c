/* osyr-call-capture — the camera and the screen of OSYR's private calls, as raw frames
 * (docs/VIDEO-CALLS-PLAN.md 8.2, 7.2; decisions V-D6 and V-D8).
 *
 *   osyr-call-capture --camera /dev/videoN      V4L2, 640x360 at 15 fps (YUYV, or MJPEG when built with libjpeg)
 *   osyr-call-capture --screen output           the screen (first output), at most 1920x1080, 5 fps
 *   osyr-call-capture --screen window:<id>      one window (ext-foreign-toplevel-list identifier), 5 fps
 *   osyr-call-capture --list-windows            one JSON line per window: {"id","title","app_id"}
 *   osyr-call-capture --test-pattern RRGGBB     a flat colour with a moving square, 640x360 at 15 fps
 *   osyr-call-capture --selftest-sandbox        installs the filter, tries the sockets, prints the result
 * Options: --fd N (frames to fd N instead of stdout), --gate (the indicator gate for --screen and --test-pattern
 * too; --camera always has it), --gate-timeout S (seconds to wait for "go", default 10), --screencopy (the
 * whole screen through wlr-screencopy even when ext-image-copy-capture is offered: tests the fallback),
 * --private-markers DIR (a screen or window share sends black while a live shown.<pid> marker is in DIR: a password
 * shown in a terminal by `osyr passwords show`; a DIR that exists but cannot be read counts as one).
 *
 * Frames (to osyr-call-rtc): u32le width, u32le height, width*height*3/2 bytes of I420; sizes even, at most
 * 1920x1080. Events: JSON lines on stderr. The gate: stdin gives a nonce line, then "go <nonce>" once the bar
 * shows ● CAM call; nothing is opened before. Stops on stdin EOF or SIGTERM, closing the device at once.
 *
 * No network: an empty network namespace when allowed, and in any case a seccomp filter that refuses socket()
 * for every family but AF_UNIX, installed before anything is read. It never holds a key: it only makes frames. */
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "capture.h"
#include "sandbox.h"

volatile sig_atomic_t g_stop;
int g_out_fd = 1;
int g_force_screencopy;
const char *g_markers_dir;

static void on_signal(int sig)
{
	(void)sig;
	g_stop = 1;
}

void ev(const char *fmt, ...)
{
	char line[512];
	va_list ap;
	va_start(ap, fmt);
	int n = vsnprintf(line, sizeof line - 1, fmt, ap);
	va_end(ap);
	if (n < 0)
		return;
	if (n > (int)sizeof line - 2)
		n = (int)sizeof line - 2;
	line[n++] = '\n';
	ssize_t w = write(2, line, (size_t)n);
	(void)w;
}

int64_t now_ms(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static int write_all(int fd, const uint8_t *p, size_t n)
{
	while (n) {
		ssize_t w = write(fd, p, n);
		if (w < 0) {
			if (errno == EINTR) {
				if (g_stop)
					return -1;
				continue;
			}
			return -1;
		}
		p += w;
		n -= (size_t)w;
	}
	return 0;
}

int write_frame(const struct i420 *p)
{
	uint8_t hdr[8];
	uint32_t w = (uint32_t)p->w, h = (uint32_t)p->h;
	for (int i = 0; i < 4; i++) {
		hdr[i] = (uint8_t)(w >> (8 * i));
		hdr[4 + i] = (uint8_t)(h >> (8 * i));
	}
	if (write_all(g_out_fd, hdr, sizeof hdr) < 0)
		return -1;
	return write_all(g_out_fd, p->buf, i420_size(p->w, p->h));
}

int stdin_closed(int fd)
{
	char buf[256];
	ssize_t n = read(fd, buf, sizeof buf);
	if (n == 0)
		return 1;
	if (n < 0 && errno != EINTR && errno != EAGAIN)
		return 1;
	return 0;
}

static int hexcolour(const char *s, int *r, int *g, int *b)
{
	if (strlen(s) != 6 || strspn(s, "0123456789abcdefABCDEF") != 6)
		return -1;
	unsigned long v = strtoul(s, NULL, 16);
	*r = (int)(v >> 16 & 255);
	*g = (int)(v >> 8 & 255);
	*b = (int)(v & 255);
	return 0;
}

static int usage(void)
{
	fprintf(stderr, "usage: osyr-call-capture (--camera /dev/videoN | --screen output|window:<id> | --list-windows |"
			" --test-pattern RRGGBB | --selftest-sandbox) [--fd N] [--gate] [--gate-timeout S] [--private-markers DIR]\n");
	return EXIT_USAGE;
}

int main(int argc, char **argv)
{
	const char *camera = NULL, *screen = NULL, *pattern = NULL;
	int list = 0, gate = 0, selftest = 0, gate_s = 10;
	for (int i = 1; i < argc; i++) {
		const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : NULL;
		if (!strcmp(a, "--camera") && v)
			camera = argv[++i];
		else if (!strcmp(a, "--screen") && v)
			screen = argv[++i];
		else if (!strcmp(a, "--test-pattern") && v)
			pattern = argv[++i];
		else if (!strcmp(a, "--list-windows"))
			list = 1;
		else if (!strcmp(a, "--gate"))
			gate = 1;
		else if (!strcmp(a, "--screencopy"))
			g_force_screencopy = 1;
		else if (!strcmp(a, "--private-markers") && v)
			g_markers_dir = argv[++i];
		else if (!strcmp(a, "--selftest-sandbox"))
			selftest = 1;
		else if (!strcmp(a, "--fd") && v) {
			char *end;
			long fd = strtol(argv[++i], &end, 10);
			if (*end || fd < 1 || fd > 1023 || fd == 2)
				return usage();
			g_out_fd = (int)fd;
		} else if (!strcmp(a, "--gate-timeout") && v) {
			gate_s = atoi(argv[++i]);
			if (gate_s < 1 || gate_s > 120)
				return usage();
		} else
			return usage();
	}
	if (selftest)
		return sandbox_selftest();
	if (!!camera + !!screen + !!pattern + list != 1)
		return usage();
	int r = 0, g = 0, b = 0;
	if (pattern && hexcolour(pattern, &r, &g, &b) < 0)
		return usage();
	if (screen && strcmp(screen, "output") && strncmp(screen, "window:", 7))
		return usage();

	struct sigaction sa = {0};
	sa.sa_handler = on_signal; /* no SA_RESTART: a blocked read or write returns at once */
	sigaction(SIGTERM, &sa, NULL);
	sigaction(SIGINT, &sa, NULL);
	sa.sa_handler = SIG_IGN;
	sigaction(SIGPIPE, &sa, NULL);

	/* the sandbox first: nothing has been read or opened yet */
	int ns = sandbox_netns();
	if (sandbox_seccomp() != 0) {
		ev("{\"ev\":\"error\",\"why\":\"sandbox\"}");
		return EXIT_SANDBOX;
	}
	ev("{\"ev\":\"sandbox\",\"netns\":%s,\"seccomp\":true}", ns ? "true" : "false");

	if (list)
		return screen_list();
	if (camera) {
		int rc = camera_precheck(camera); /* sysfs only: the device is not opened */
		if (rc)
			return rc;
	}
	if (camera || gate) {
		const char *why = "";
		if (gate_wait(0, 30000, gate_s * 1000, &why) != 0) {
			ev("{\"ev\":\"error\",\"why\":\"gate\",\"detail\":\"%s\"}", why);
			return EXIT_GATE;
		}
	}
	if (g_stop)
		return EXIT_OK;
	if (camera)
		return camera_run(camera);
	if (pattern)
		return pattern_run(r, g, b);
	return screen_run(screen);
}
