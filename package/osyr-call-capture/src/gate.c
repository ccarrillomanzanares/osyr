/* The indicator gate of osyr-call-capture (capture.h). Mirrors `osyr camera photo` (osyr/camera.py): the call
 * process writes its state with a nonce, the bar draws ● CAM call and the notice and writes the nonce back, and
 * only then does the call process send "go <nonce>" here. Nothing is opened before. */
#include <errno.h>
#include <poll.h>
#include <string.h>
#include <unistd.h>

#include "capture.h"

#define LINE_MAX_LEN 128

struct lines {
	char buf[LINE_MAX_LEN * 2];
	size_t have;
};

/* the next line (without its newline) within ms milliseconds: 0, or -1 with why set */
static int next_line(int fd, struct lines *l, char *out, int ms, const char **why)
{
	int64_t end = now_ms() + ms;
	for (;;) {
		char *nl = memchr(l->buf, '\n', l->have);
		if (nl) {
			size_t n = (size_t)(nl - l->buf);
			if (n >= LINE_MAX_LEN) {
				*why = "line too long";
				return -1;
			}
			memcpy(out, l->buf, n);
			out[n] = 0;
			memmove(l->buf, nl + 1, l->have - n - 1);
			l->have -= n + 1;
			return 0;
		}
		if (l->have >= LINE_MAX_LEN) {
			*why = "line too long";
			return -1;
		}
		int left = (int)(end - now_ms());
		if (left <= 0) {
			*why = "timeout";
			return -1;
		}
		struct pollfd p = {.fd = fd, .events = POLLIN};
		int pr = poll(&p, 1, left);
		if (g_stop) {
			*why = "stopped";
			return -1;
		}
		if (pr < 0 && errno == EINTR)
			continue;
		if (pr <= 0)
			continue;
		ssize_t n = read(fd, l->buf + l->have, sizeof l->buf - l->have);
		if (n == 0) {
			*why = "stdin closed";
			return -1;
		}
		if (n < 0) {
			if (errno == EINTR)
				continue;
			*why = "read";
			return -1;
		}
		l->have += (size_t)n;
	}
}

int gate_wait(int fd, int first_ms, int go_ms, const char **why)
{
	struct lines l = {.have = 0};
	char nonce[LINE_MAX_LEN], go[LINE_MAX_LEN];
	if (next_line(fd, &l, nonce, first_ms, why) < 0)
		return -1;
	size_t n = strlen(nonce);
	if (n < 8 || n > 64 || strspn(nonce, "0123456789abcdef") != n) {
		*why = "bad nonce";
		return -1;
	}
	ev("{\"ev\":\"gate\",\"waiting\":true}");
	if (next_line(fd, &l, go, go_ms, why) < 0)
		return -1;
	if (strncmp(go, "go ", 3) || strcmp(go + 3, nonce)) {
		*why = "wrong go";
		return -1;
	}
	if (l.have) {
		*why = "data after go";
		return -1;
	}
	return 0;
}
