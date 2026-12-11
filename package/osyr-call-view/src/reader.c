/* See reader.h. */
#include <string.h>

#include "reader.h"

void reader_init(struct reader *r, uint8_t *buf)
{
	memset(r, 0, sizeof *r);
	r->buf = buf;
}

static uint32_t le32(const uint8_t *p)
{
	return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static int check_header(struct reader *r)
{
	r->track = r->hdr[0];
	r->w = le32(r->hdr + 1);
	r->h = le32(r->hdr + 5);
	if (r->track != 1 && r->track != 2) {
		r->error = "bad track";
		return -1;
	}
	if (r->w == 0 && r->h == 0)
		return 0;
	if (r->w == 0 || r->h == 0 || r->w > VIEW_MAX_W || r->h > VIEW_MAX_H) {
		r->error = "bad size";
		return -1;
	}
	if ((r->w | r->h) & 1) {
		r->error = "odd size";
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
	while (off < len || (r->in_body && r->got == r->need)) {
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
			r->need = (size_t)r->w * r->h * 3 / 2;
			r->got = 0;
			r->in_body = 1;
		}
		if (r->got < r->need) {
			size_t take = r->need - r->got;
			if (take > len - off)
				take = len - off;
			memcpy(r->buf + r->got, data + off, take);
			r->got += take;
			off += take;
		}
		if (r->got == r->need) {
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
