/* --test-pattern: frames for tests without a camera, through the same gate and writer as the camera. */
#include <errno.h>
#include <poll.h>
#include <stdlib.h>

#include "capture.h"

int pattern_run(int r, int g, int b)
{
	struct i420 p = {.w = CAMERA_W, .h = CAMERA_H, .buf = malloc(i420_size(CAMERA_W, CAMERA_H))};
	if (!p.buf)
		return EXIT_SOURCE;
	ev("{\"ev\":\"opened\",\"source\":\"pattern\",\"w\":%d,\"h\":%d}", p.w, p.h);
	int64_t due = now_ms();
	unsigned t = 0;
	int rc = EXIT_OK;
	while (!g_stop) {
		int wait = (int)(due - now_ms());
		if (wait > 0) {
			struct pollfd pf = {.fd = 0, .events = POLLIN};
			int pr = poll(&pf, 1, wait);
			if (pr > 0 && stdin_closed(0))
				break;
			continue;
		}
		test_pattern(&p, r, g, b, t++);
		if (write_frame(&p) < 0)
			break;
		due += 1000 / CAMERA_FPS;
		if (due < now_ms() - 1000)
			due = now_ms();
	}
	free(p.buf);
	ev("{\"ev\":\"closed\",\"source\":\"pattern\",\"frames\":%u}", t);
	return rc;
}
