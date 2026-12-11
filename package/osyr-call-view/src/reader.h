/* The frame reader of osyr-call-view: what osyr-call-rtc writes on its view fd (through OSYR's Python, to the viewer's
 * stdin), checked byte by byte (docs/VIDEO-CALLS-PLAN.md 8.2). Per record: u8 track (1 camera, 2 screen), u32le
 * length, then that many bytes of one opened VP8 frame, still encoded (the key-holding helper never decodes it: the
 * viewer does, in its sandbox). Length at most 4 MiB; 0 = that track stopped. A bad track or a longer length is a
 * framing error: the viewer exits (2). What is inside a frame is libvpx's to judge (a frame it refuses is dropped).
 * Pure code, fuzzed by tests/call_capture/fuzz_reader.c. */
#ifndef OSYR_READER_H
#define OSYR_READER_H
#include <stddef.h>
#include <stdint.h>

#define VIEW_MAX_W 1920
#define VIEW_MAX_H 1080
#define VIEW_MAX_FRAME (4u << 20)
#define READER_HDR 5

struct reader {
	uint8_t hdr[READER_HDR];
	size_t hdr_have;
	uint8_t track;
	uint32_t len;
	uint8_t *buf;		/* VIEW_MAX_FRAME bytes, given by the caller */
	size_t got;		/* bytes of the frame read so far */
	int in_body;
	const char *error;
};

enum { READER_MORE = 0, READER_FRAME = 1, READER_ERROR = -1 };

void reader_init(struct reader *r, uint8_t *buf);

/* Consumes bytes from data (at most len; *used says how many). READER_FRAME when a record is complete: r->track,
 * r->len and r->buf hold it (len = 0: the track stopped) until the next call. READER_MORE when all of data was used
 * without completing one. READER_ERROR (r->error says why) for a bad header. */
int reader_feed(struct reader *r, const uint8_t *data, size_t len, size_t *used);

/* At the end of the input: 0 at a record boundary, -1 in the middle of one (a short read). */
int reader_eof(const struct reader *r);

#endif
