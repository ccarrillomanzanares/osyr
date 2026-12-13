/* Unit tests of osyr-call-capture's conversions and names and osyr-call-view's frame reader, built with the host
 * gcc under -fsanitize=address,undefined by tests/call_capture_cases.py. Prints "ok"/"FAIL" lines; exit 0 = all. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "capture.h"
#include "reader.h"
#include "yuv.h"

static int fails;
#define CHECK(c, ...) do { if (c) printf("  ok   "); else { printf("  FAIL "); fails++; } printf(__VA_ARGS__); printf("\n"); } while (0)

static struct i420 mk(int w, int h)
{
	struct i420 p = {.w = w, .h = h, .buf = calloc(1, i420_size(w, h))};
	return p;
}

static int near(int a, int b, int tol) { return abs(a - b) <= tol; }

static void t_rgb(void)
{
	uint8_t y, u, v;
	rgb_to_yuv(0, 0, 0, &y, &u, &v);
	CHECK(y == 16 && u == 128 && v == 128, "black is 16/128/128 (%d %d %d)", y, u, v);
	rgb_to_yuv(255, 255, 255, &y, &u, &v);
	CHECK(y == 235 && u == 128 && v == 128, "white is 235/128/128 (%d %d %d)", y, u, v);
	rgb_to_yuv(255, 0, 0, &y, &u, &v);
	CHECK(near(y, 82, 1) && near(u, 90, 1) && near(v, 240, 1), "red is ~82/90/240 (%d %d %d)", y, u, v);
}

static void t_yuyv(void)
{
	/* 4x2 YUYV: row 0 Y 10 20 30 40, U 100 V 200 / U 110 V 210; row 1 Y 50..80, U 102 V 202 / U 112 V 212 */
	uint8_t src[2][8] = {{10, 100, 20, 200, 30, 110, 40, 210}, {50, 102, 60, 202, 70, 112, 80, 212}};
	struct i420 o = mk(4, 2);
	yuyv_to_i420(&src[0][0], 8, 0, 0, 4, 2, &o);
	uint8_t *Y = i420_y(&o), *U = i420_u(&o), *V = i420_v(&o);
	CHECK(Y[0] == 10 && Y[1] == 20 && Y[2] == 30 && Y[3] == 40 && Y[4] == 50 && Y[7] == 80, "YUYV: luma in place");
	CHECK(U[0] == 101 && U[1] == 111 && V[0] == 201 && V[1] == 211, "YUYV: chroma averaged over two rows (%d %d %d %d)",
	      U[0], U[1], V[0], V[1]);
	free(o.buf);

	/* a crop: 8x4 source, crop (2,2) 4x2 */
	uint8_t big[4][16];
	for (int y = 0; y < 4; y++)
		for (int x = 0; x < 16; x++)
			big[y][x] = (uint8_t)(x % 2 == 0 ? y * 40 + x : 128);
	struct i420 c = mk(4, 2);
	yuyv_to_i420(&big[0][0], 16, 2, 2, 4, 2, &c);
	CHECK(i420_y(&c)[0] == big[2][4] && i420_y(&c)[3] == big[2][10] && i420_y(&c)[4] == big[3][4],
	      "YUYV: a crop starts at the right pixel");
	free(c.buf);
}

static void t_crop(void)
{
	int x, y, w, h;
	fit_crop(1280, 720, 640, 360, &x, &y, &w, &h);
	CHECK(x == 0 && y == 0 && w == 1280 && h == 720, "crop 1280x720 for 16:9: none");
	fit_crop(640, 480, 640, 360, &x, &y, &w, &h);
	CHECK(x == 0 && y == 60 && w == 640 && h == 360, "crop 640x480 for 16:9: 640x360 at y 60 (%d %d %d %d)", x, y, w, h);
	fit_crop(1080, 1080, 640, 360, &x, &y, &w, &h);
	CHECK(w == 1080 && h == 606 && (y & 1) == 0 && x == 0, "crop a square: centred, even (%d %d %d %d)", x, y, w, h);
	fit_crop(2560, 720, 640, 360, &x, &y, &w, &h);
	CHECK(w == 1280 && h == 720 && x == 640 && y == 0, "crop a wide one: centred horizontally");
}

static void t_scale(void)
{
	uint8_t s[16] = {0, 10, 100, 110, 20, 30, 120, 130, 200, 210, 50, 60, 220, 230, 70, 80};
	uint8_t d[4];
	scale_plane(s, 4, 4, 4, d, 2, 2, 2);
	CHECK(d[0] == 15 && d[1] == 115 && d[2] == 215 && d[3] == 65, "4x4 to 2x2: area average (%d %d %d %d)", d[0], d[1],
	      d[2], d[3]);
	uint8_t u[16];
	scale_plane(d, 2, 2, 2, u, 4, 4, 4);
	CHECK(u[0] == 15 && u[1] == 15 && u[2] == 115 && u[15] == 65, "2x2 to 4x4: nearest sample");

	struct i420 a = mk(1280, 720), b = mk(640, 360);
	i420_fill(&a, 81, 90, 240);
	i420_scale_crop(&a, &b);
	int ok = 1;
	for (size_t i = 0; i < i420_size(640, 360); i++) {
		uint8_t want = i < 640 * 360 ? 81 : i < 640 * 360 + 320 * 180 ? 90 : 240;
		if (b.buf[i] != want) {
			ok = 0;
			break;
		}
	}
	CHECK(ok, "1280x720 flat colour to 640x360: the same colour everywhere");
	/* a 4:3 source with a bright band at the top that the crop removes */
	struct i420 q = mk(640, 480), r = mk(640, 360);
	i420_fill(&q, 100, 128, 128);
	memset(i420_y(&q), 235, 640 * 50);
	i420_scale_crop(&q, &r);
	int band = 0;
	for (int i = 0; i < 640 * 360; i++)
		band += i420_y(&r)[i] != 100;
	CHECK(band == 0, "640x480 to 640x360: top and bottom cropped (%d pixels of the band left)", band);
	free(a.buf); free(b.buf); free(q.buf); free(r.buf);
}

static void t_shrink(void)
{
	CHECK(shrink_factor(1920, 1080) == 1 && shrink_factor(1366, 768) == 1, "shrink: fits, factor 1");
	CHECK(shrink_factor(3840, 2160) == 2 && shrink_factor(2560, 1440) == 2 && shrink_factor(1921, 1080) == 2,
	      "shrink: 4K, 1440p and 1921 wide by 2");
	CHECK(shrink_factor(5120, 2880) == 3 && shrink_factor(7680, 4320) == 4, "shrink: 5K by 3, 8K by 4");
}

static void t_xrgb(void)
{
	int w = 6, h = 4;
	uint8_t px[4 * 6 * 4];
	for (int i = 0; i < w * h; i++) {
		px[4 * i + 0] = 0; /* B */
		px[4 * i + 1] = 0; /* G */
		px[4 * i + 2] = 255; /* R */
		px[4 * i + 3] = 255;
	}
	struct i420 o = mk(6, 4);
	xrgb_to_i420(px, 24, w, h, 0, 1, 0, &o);
	CHECK(near(i420_y(&o)[5], 82, 1) && near(i420_u(&o)[0], 90, 1) && near(i420_v(&o)[2], 240, 1),
	      "XRGB red to I420 (%d %d %d)", i420_y(&o)[5], i420_u(&o)[0], i420_v(&o)[2]);
	struct i420 o2 = mk(6, 4);
	xrgb_to_i420(px, 24, w, h, 1, 1, 0, &o2); /* read as R,G,B: blue */
	CHECK(i420_u(&o2)[0] > 200, "XBGR order: the same bytes are blue (U %d)", i420_u(&o2)[0]);
	/* factor 2 of a 12x8 with the top half white and the bottom black; y_invert swaps them */
	uint8_t big[8][12 * 4];
	for (int y = 0; y < 8; y++)
		memset(big[y], y < 4 ? 255 : 0, sizeof big[y]);
	struct i420 s = mk(6, 4);
	xrgb_to_i420(&big[0][0], 48, 12, 8, 0, 2, 0, &s);
	CHECK(i420_y(&s)[0] == 235 && i420_y(&s)[18] == 16, "factor 2: top white, bottom black");
	xrgb_to_i420(&big[0][0], 48, 12, 8, 0, 2, 1, &s);
	CHECK(i420_y(&s)[0] == 16 && i420_y(&s)[18] == 235, "y_invert: rows read bottom to top");
	free(o.buf); free(o2.buf); free(s.buf);
}

static void t_ycbcr(void)
{
	uint8_t px[2 * 2 * 3] = {10, 100, 200, 20, 102, 202, 30, 104, 204, 40, 106, 206};
	struct i420 o = mk(2, 2);
	ycbcr444_to_i420(px, 6, 2, 2, &o);
	CHECK(i420_y(&o)[0] == 10 && i420_y(&o)[3] == 40 && i420_u(&o)[0] == 103 && i420_v(&o)[0] == 203,
	      "YCbCr 4:4:4 to I420: chroma averaged over 2x2");
	free(o.buf);
}

static void t_pattern(void)
{
	struct i420 a = mk(640, 360), b = mk(640, 360);
	test_pattern(&a, 0x33, 0x66, 0xcc, 0);
	test_pattern(&b, 0x33, 0x66, 0xcc, 5);
	CHECK(memcmp(a.buf, b.buf, i420_size(640, 360)) != 0, "test pattern: the square moves");
	uint8_t y, u, v;
	rgb_to_yuv(0x33, 0x66, 0xcc, &y, &u, &v);
	CHECK(i420_y(&a)[0] == y && i420_u(&a)[0] == u && i420_v(&a)[0] == v, "test pattern: the colour asked for");
	free(a.buf); free(b.buf);
}

static void t_names(void)
{
	CHECK(name_infrared("Integrated IR Camera") && name_infrared("HP IR camera") && name_infrared("ir") &&
	      name_infrared("Infrared Camera") && name_infrared("Some Infra-Red cam"), "infrared names refused");
	CHECK(!name_infrared("Integrated Camera") && !name_infrared("HP TrueVision HD Camera") &&
	      !name_infrared("Mirror cam") && !name_infrared("vivid") && !name_infrared(""), "ordinary names allowed");
	CHECK(app_id_private("osyr-secret") && app_id_private("falken-passwords") && app_id_private("osyr-call-video"),
	      "private app ids");
	CHECK(!app_id_private("foot") && !app_id_private("osyr-secret2") && !app_id_private("") && !app_id_private(NULL),
	      "other app ids");
	CHECK(app_id_blacks_screen("osyr-secret") && app_id_blacks_screen("falken-passwords") &&
	      !app_id_blacks_screen("osyr-call-video") && !app_id_blacks_screen("foot") && !app_id_blacks_screen(NULL),
	      "the secret windows black out a whole-screen share, the call's own video window does not");
	CHECK(app_id_private("osyr-call") && !app_id_blacks_screen("osyr-call"),
	      "the call's control window (check code) is never shared as a window, and does not black out the screen");
}

/* --private-markers: a live shown.<pid> marker blacks out; a dead one, other names, no folder do not; an unreadable
 * folder does (fail closed) */
static void t_markers(void)
{
	char dir[] = "/tmp/osyr-markers-XXXXXX", path[256];
	if (!mkdtemp(dir)) {
		CHECK(0, "a temporary folder");
		return;
	}
	CHECK(!markers_on(NULL) && !markers_on("/nonexistent/osyr-markers"), "no folder: nothing shown");
	CHECK(!markers_on(dir), "an empty folder: nothing shown");
	snprintf(path, sizeof path, "%s/shown.999999999", dir);
	fclose(fopen(path, "w"));
	snprintf(path, sizeof path, "%s/shown.abc", dir);
	fclose(fopen(path, "w"));
	snprintf(path, sizeof path, "%s/other.%d", dir, (int)getpid());
	fclose(fopen(path, "w"));
	CHECK(!markers_on(dir), "a dead or malformed marker, another name: nothing shown");
	snprintf(path, sizeof path, "%s/shown.%d", dir, (int)getpid());
	fclose(fopen(path, "w"));
	CHECK(markers_on(dir), "a live shown.<pid> marker: a password is shown");
	unlink(path);
	chmod(dir, 0);
	int unreadable = access(dir, R_OK) != 0;
	CHECK(!unreadable || markers_on(dir), "a folder that cannot be read counts as shown (fail closed)");
	chmod(dir, 0700);
	char cmd[300];
	snprintf(cmd, sizeof cmd, "rm -rf %s", dir);
	if (system(cmd) != 0)
		printf("  (could not remove %s)\n", dir);
}

static uint8_t *frame(uint8_t track, uint32_t body, size_t *len, uint8_t fill)
{
	uint8_t *p = malloc(5 + body);
	p[0] = track;
	for (int i = 0; i < 4; i++)
		p[1 + i] = (uint8_t)(body >> (8 * i));
	memset(p + 5, fill, body);
	*len = 5 + body;
	return p;
}

static int feed_all(struct reader *r, const uint8_t *d, size_t n, size_t step, int *frames)
{
	size_t off = 0;
	while (off < n) {
		size_t used, take = n - off < step ? n - off : step;
		int rc = reader_feed(r, d + off, take, &used);
		if (rc == READER_ERROR)
			return -1;
		if (rc == READER_FRAME)
			(*frames)++;
		off += used;
	}
	return 0;
}

static void t_reader(void)
{
	uint8_t *buf = malloc(VIEW_MAX_FRAME);
	struct reader r;
	size_t la, lb, lc, ld;
	uint8_t *a = frame(1, 3000, &la, 7), *b = frame(2, VIEW_MAX_FRAME, &lb, 9), *c = frame(1, 0, &lc, 0),
		*d = frame(2, 1, &ld, 5);
	size_t n = la + lb + lc + ld;
	uint8_t *all = malloc(n);
	memcpy(all, a, la);
	memcpy(all + la, b, lb);
	memcpy(all + la + lb, d, ld);
	memcpy(all + la + lb + ld, c, lc);
	size_t steps[] = {1, 4, 5, 6, 4096, n};
	for (size_t i = 0; i < sizeof steps / sizeof steps[0]; i++) {
		int frames = 0;
		reader_init(&r, buf);
		int rc = feed_all(&r, all, n, steps[i], &frames);
		CHECK(rc == 0 && frames == 4 && reader_eof(&r) == 0 && r.track == 1 && r.len == 0,
		      "reader: four records (one of 4 MiB) in chunks of %zu, ending on the stop of track 1", steps[i]);
	}
	reader_init(&r, buf);
	int frames = 0;
	feed_all(&r, a, la - 1, 4096, &frames);
	CHECK(frames == 0 && reader_eof(&r) == -1, "reader: a short frame is a short read at EOF");
	reader_init(&r, buf);
	feed_all(&r, a, 3, 4096, &frames);
	CHECK(reader_eof(&r) == -1, "reader: a short header is a short read at EOF");
	reader_init(&r, buf);
	frames = 0;
	feed_all(&r, a, la, 4096, &frames);
	CHECK(frames == 1 && r.len == 3000 && r.buf[0] == 7 && r.buf[2999] == 7, "reader: the frame's bytes as sent");

	struct { uint8_t t; uint32_t len; const char *why; } bad[] = {
		{0, 10, "track 0"}, {3, 10, "track 3"}, {255, 0, "track 255"}, {0, 0, "track 0, length 0"},
		{1, VIEW_MAX_FRAME + 1, "4 MiB + 1"}, {2, 0xffffffffu, "length 2^32-1"}, {1, 0x80000000u, "the top bit"},
		{2, 5u << 20, "5 MiB"}, {1, 0x00400001u, "just above 4 MiB"}, {128, 4, "track 128"},
		{1, 0x01000000u, "16 MiB"}, {2, 0x7fffffffu, "2^31-1"},
	};
	for (size_t i = 0; i < sizeof bad / sizeof bad[0]; i++) {
		uint8_t h[5] = {bad[i].t};
		for (int k = 0; k < 4; k++)
			h[1 + k] = (uint8_t)(bad[i].len >> (8 * k));
		reader_init(&r, buf);
		size_t used;
		int rc = reader_feed(&r, h, 5, &used);
		CHECK(rc == READER_ERROR && r.error, "reader refuses %s (%s)", bad[i].why, r.error ? r.error : "-");
		rc = reader_feed(&r, a, la, &used);
		CHECK(rc == READER_ERROR && used == 0, "reader stays refused after an error (%s)", bad[i].why);
	}
	free(a); free(b); free(c); free(d); free(all); free(buf);
}

int main(void)
{
	t_rgb();
	t_yuyv();
	t_crop();
	t_scale();
	t_shrink();
	t_xrgb();
	t_ycbcr();
	t_pattern();
	t_names();
	t_markers();
	t_reader();
	printf(fails ? "%d failed\n" : "all passed\n", fails);
	return fails != 0;
}
