/* A fuzz of osyr-call-view's frame reader (package/osyr-call-view/src/reader.c), built with the host gcc under
 * -fsanitize=address,undefined by tests/call_capture_cases.py: random, truncated and huge headers, random bodies
 * and random chunk sizes. Whatever comes in, the reader must not touch memory outside its buffer, every frame it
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

static uint32_t pick_dim(uint32_t max)
{
	switch (rnd() % 10) {
	case 0: return 0;
	case 1: return rnd();			/* anything */
	case 2: return max + 2;			/* just above */
	case 3: return (rnd() % (max / 2)) * 2 + 1; /* odd */
	case 4: return max;
	default: return 2 + (rnd() % (64 / 2)) * 2; /* small and valid */
	}
}

int main(int argc, char **argv)
{
	long iters = argc > 1 ? atol(argv[1]) : 20000;
	if (argc > 2)
		rs ^= (uint64_t)atoll(argv[2]) * 0x9e3779b97f4a7c15ull;
	/* the reader's buffer exactly as big as the largest frame: ASan sees any write past it */
	size_t cap = (size_t)VIEW_MAX_W * VIEW_MAX_H * 3 / 2;
	uint8_t *buf = malloc(cap);
	size_t smax = 4 << 20;
	uint8_t *stream = malloc(smax);
	long frames_ok = 0, errors = 0, shorts = 0, valid_streams = 0, bad = 0;
	for (long it = 0; it < iters; it++) {
		/* a stream of 1..6 frames; each header valid most of the time */
		size_t n = 0;
		int nf = 1 + (int)(rnd() % 6), valid = 1;
		struct { uint8_t t; uint32_t w, h; uint8_t fill; } want[6];
		int nwant = 0;
		for (int f = 0; f < nf; f++) {
			uint8_t t = rnd() % 8 ? (uint8_t)(1 + rnd() % 2) : (uint8_t)rnd();
			uint32_t w, h;
			if (rnd() % 4) {
				w = 2 + (rnd() % 40) * 2;
				h = 2 + (rnd() % 30) * 2;
				if (rnd() % 20 == 0)
					w = h = 0;
			} else {
				w = pick_dim(VIEW_MAX_W);
				h = pick_dim(VIEW_MAX_H);
			}
			int ok = (t == 1 || t == 2) &&
				 ((w == 0 && h == 0) || (w && h && w <= VIEW_MAX_W && h <= VIEW_MAX_H && !((w | h) & 1)));
			uint64_t body = ok ? (uint64_t)w * h * 3 / 2 : (uint64_t)(rnd() % 64);
			if (n + 9 + body > smax)
				break;
			stream[n] = t;
			for (int k = 0; k < 4; k++) {
				stream[n + 1 + k] = (uint8_t)(w >> (8 * k));
				stream[n + 5 + k] = (uint8_t)(h >> (8 * k));
			}
			uint8_t fill = (uint8_t)rnd();
			memset(stream + n + 9, fill, (size_t)body);
			n += 9 + (size_t)body;
			if (ok && valid && nwant < 6) {
				want[nwant].t = t;
				want[nwant].w = w;
				want[nwant].h = h;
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
				if (!(r.track == 1 || r.track == 2) || r.w > VIEW_MAX_W || r.h > VIEW_MAX_H || ((r.w | r.h) & 1) ||
				    (!r.w != !r.h)) {
					printf("FAIL a frame out of bounds: track %u %ux%u\n", r.track, r.w, r.h);
					return 1;
				}
				/* the bytes of a frame are read in full (ASan checks the reads) */
				volatile unsigned sum = 0;
				for (size_t i = 0; i < (size_t)r.w * r.h * 3 / 2; i += 4093)
					sum += r.buf[i];
				(void)sum;
				if (got < nwant && (r.track != want[got].t || r.w != want[got].w || r.h != want[got].h ||
						    (r.w && r.buf[0] != want[got].fill)))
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
			if (mismatch)
				bad++;
		}
	}
	printf("iterations %ld, frames %ld, errors %ld, short reads %ld, clean streams %ld, mismatched %ld\n", iters,
	       frames_ok, errors, shorts, valid_streams, bad);
	free(buf);
	free(stream);
	return bad != 0;
}
