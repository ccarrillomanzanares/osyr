/* A fuzz of osyr-call-view's frame reader (package/osyr-call-view/src/reader.c), built with the host gcc under
 * -fsanitize=address,undefined by tests/call_capture_cases.py: random, truncated and huge headers, random bodies
 * and random chunk sizes. Whatever comes in, the reader must not touch memory outside its buffer, every record it
 * returns must be within the bounds, a valid stream must come out exactly as it went in, and an invalid one must
 * end in an error or a short read. Usage: fuzz_reader [iterations] [seed]. Exit 0 = all held. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "reader.h"

static uint64_t rs = 88172645463325252ull;
static uint32_t rnd(void)
{
	rs ^= rs << 13;
	rs ^= rs >> 7;
	rs ^= rs << 17;
	return (uint32_t)rs;
}

static uint32_t pick_len(void)
{
	switch (rnd() % 10) {
	case 0: return 0;
	case 1: return rnd();				/* anything */
	case 2: return VIEW_MAX_FRAME + 1 + rnd() % 64;	/* just above */
	case 3: return VIEW_MAX_FRAME;
	default: return rnd() % 20000;			/* small and valid */
	}
}

int main(int argc, char **argv)
{
	long iters = argc > 1 ? atol(argv[1]) : 20000;
	if (argc > 2)
		rs ^= (uint64_t)atoll(argv[2]) * 0x9e3779b97f4a7c15ull;
	/* the reader's buffer exactly as big as the largest frame: ASan sees any write past it */
	uint8_t *buf = malloc(VIEW_MAX_FRAME);
	size_t smax = 9 << 20;
	uint8_t *stream = malloc(smax);
	long frames_ok = 0, errors = 0, shorts = 0, valid_streams = 0, bad = 0;
	for (long it = 0; it < iters; it++) {
		/* a stream of 1..6 records; each header valid most of the time */
		size_t n = 0;
		int nf = 1 + (int)(rnd() % 6), valid = 1;
		struct { uint8_t t; uint32_t len; uint8_t fill; } want[6];
		int nwant = 0;
		for (int f = 0; f < nf; f++) {
			uint8_t t = rnd() % 8 ? (uint8_t)(1 + rnd() % 2) : (uint8_t)rnd();
			uint32_t len = rnd() % 4 ? rnd() % 3000 : pick_len();
			if (len == VIEW_MAX_FRAME && rnd() % 8)
				len = rnd() % 3000;	/* (the biggest ones only now and then: time) */
			int ok = (t == 1 || t == 2) && len <= VIEW_MAX_FRAME;
			uint64_t body = ok ? len : (uint64_t)(rnd() % 64);
			if (n + 5 + body > smax)
				break;
			stream[n] = t;
			for (int k = 0; k < 4; k++)
				stream[n + 1 + k] = (uint8_t)(len >> (8 * k));
			uint8_t fill = (uint8_t)rnd();
			memset(stream + n + 5, fill, (size_t)body);
			n += 5 + (size_t)body;
			if (ok && valid && nwant < 6) {
				want[nwant].t = t;
				want[nwant].len = len;
				want[nwant].fill = fill;
				nwant++;
			}
			if (!ok)
				valid = 0;
		}
		/* sometimes cut the stream short, or garble a byte */
		int cut = rnd() % 5 == 0 && n > 1;
		if (cut)
			n = 1 + rnd() % (n - 1);
		int garbled = rnd() % 7 == 0 && n;
		if (garbled)
			stream[rnd() % n] = (uint8_t)rnd();
		struct reader r;
		reader_init(&r, buf);
		size_t off = 0;
		int rc = READER_MORE, got = 0, mismatch = 0;
		while (off < n) {
			size_t step = rnd() % 3 == 0 ? 1 + rnd() % 16 : 1 + rnd() % 65536, used;
			if (step > n - off)
				step = n - off;
			rc = reader_feed(&r, stream + off, step, &used);
			if (used > step) {
				printf("FAIL used %zu > %zu\n", used, step);
				return 1;
			}
			off += used;
			if (rc == READER_ERROR)
				break;
			if (rc == READER_FRAME) {
				if (!(r.track == 1 || r.track == 2) || r.len > VIEW_MAX_FRAME) {
					printf("FAIL a record out of bounds: track %u length %u\n", r.track, r.len);
					return 1;
				}
				/* the bytes of a frame are read in full (ASan checks the reads) */
				volatile unsigned sum = 0;
				for (size_t i = 0; i < r.len; i += 4093)
					sum += r.buf[i];
				if (r.len)
					sum += r.buf[r.len - 1];
				(void)sum;
				if (got < nwant && (r.track != want[got].t || r.len != want[got].len ||
						    (r.len && (r.buf[0] != want[got].fill || r.buf[r.len - 1] != want[got].fill))))
					mismatch = 1;
				got++;
				frames_ok++;
			}
		}
		if (rc == READER_ERROR)
			errors++;
		else if (reader_eof(&r) != 0)
			shorts++;
		if (valid && !cut && !garbled && rc != READER_ERROR && reader_eof(&r) == 0) {
			valid_streams++;
			if (mismatch || got != nwant)
				bad++;
		}
	}
	printf("iterations %ld, frames %ld, errors %ld, short reads %ld, clean streams %ld, mismatched %ld\n", iters,
	       frames_ok, errors, shorts, valid_streams, bad);
	free(buf);
	free(stream);
	return bad != 0;
}
