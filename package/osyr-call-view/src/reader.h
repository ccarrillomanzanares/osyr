/* The frame reader of osyr-call-view: what osyr-call-rtc writes on the viewer's stdin, checked byte by byte
 * (docs/VIDEO-CALLS-PLAN.md 8.2). Per frame: u8 track (1 camera, 2 screen), u32le width, u32le height, then
 * width*height*3/2 bytes of I420. Width and height even, 2..1920 x 2..1080; 0 x 0 = that track stopped.
 * Anything else is an error: the viewer exits (2). Pure code, fuzzed by tests/call_capture/fuzz_reader.c. */
#ifndef OSYR_READER_H
#define OSYR_READER_H
#include <stddef.h>
#include <stdint.h>

#define VIEW_MAX_W 1920
#define VIEW_MAX_H 1080
#define READER_HDR 9

struct reader {
	uint8_t hdr[READER_HDR];
	size_t hdr_have;
	uint8_t track;
	uint32_t w, h;
	uint8_t *buf;		/* VIEW_MAX_W * VIEW_MAX_H * 3 / 2 bytes, given by the caller */
	size_t need, got;	/* bytes of the frame's body: wanted, and read so far */
	int in_body;
	const char *error;
};

enum { READER_MORE = 0, READER_FRAME = 1, READER_ERROR = -1 };

void reader_init(struct reader *r, uint8_t *buf);

/* Consumes bytes from data (at most len; *used says how many). READER_FRAME when a frame is complete: r->track,
 * r->w, r->h and r->buf hold it (w = h = 0: the track stopped) until the next call. READER_MORE when all of data
 * was used without completing one. READER_ERROR (r->error says why) for a bad header. */
int reader_feed(struct reader *r, const uint8_t *data, size_t len, size_t *used);

/* At the end of the input: 0 at a frame boundary, -1 in the middle of one (a short read). */
int reader_eof(const struct reader *r);

#endif
