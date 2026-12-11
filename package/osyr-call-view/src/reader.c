/* See reader.h. */
#include <string.h>

#include "reader.h"

void reader_init(struct reader *r, uint8_t *buf)
{
	memset(r, 0, sizeof *r);
	r->buf = buf;
}

static int check_header(struct reader *r)
{
	const uint8_t *p = r->hdr + 1;
	r->track = r->hdr[0];
	r->len = (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
	if (r->track != 1 && r->track != 2) {
		r->error = "bad track";
		return -1;
	}
	if (r->len > VIEW_MAX_FRAME) {
		r->error = "frame too long";
		return -1;
	}
	return 0;
}

int reader_feed(struct reader *r, const uint8_t *data, size_t len, size_t *used)
{
	size_t off = 0;
	*used = 0;
	if (r->error)
		return READER_ERROR;
	while (off < len || (r->in_body && r->got == r->len)) {
		if (!r->in_body) {
			size_t take = READER_HDR - r->hdr_have;
			if (take > len - off)
				take = len - off;
			memcpy(r->hdr + r->hdr_have, data + off, take);
			r->hdr_have += take;
			off += take;
			if (r->hdr_have < READER_HDR)
				break;
			if (check_header(r) < 0) {
				*used = off;
				return READER_ERROR;
			}
			r->got = 0;
			r->in_body = 1;
		}
		if (r->got < r->len) {
			size_t take = r->len - r->got;
			if (take > len - off)
				take = len - off;
			memcpy(r->buf + r->got, data + off, take);
			r->got += take;
			off += take;
		}
		if (r->got == r->len) {
			r->in_body = 0;
			r->hdr_have = 0;
			*used = off;
			return READER_FRAME;
		}
	}
	*used = off;
	return READER_MORE;
}

int reader_eof(const struct reader *r)
{
	return (r->hdr_have == 0 && !r->in_body) ? 0 : -1;
}
