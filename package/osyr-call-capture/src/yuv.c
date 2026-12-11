/* Pixel conversions of osyr-call-capture: see yuv.h. */
#include <string.h>

#include "yuv.h"

static inline uint8_t clamp8(int x) { return x < 0 ? 0 : x > 255 ? 255 : (uint8_t)x; }

void rgb_to_yuv(int r, int g, int b, uint8_t *y, uint8_t *u, uint8_t *v)
{
	*y = clamp8(((66 * r + 129 * g + 25 * b + 128) >> 8) + 16);
	*u = clamp8(((-38 * r - 74 * g + 112 * b + 128) >> 8) + 128);
	*v = clamp8(((112 * r - 94 * g - 18 * b + 128) >> 8) + 128);
}

void i420_fill(struct i420 *p, uint8_t y, uint8_t u, uint8_t v)
{
	size_t n = (size_t)p->w * p->h, c = (size_t)(p->w / 2) * (p->h / 2);
	memset(i420_y(p), y, n);
	memset(i420_u(p), u, c);
	memset(i420_v(p), v, c);
}

void i420_black(struct i420 *p) { i420_fill(p, 16, 128, 128); }

void fit_crop(int sw, int sh, int dw, int dh, int *cx, int *cy, int *cw, int *ch)
{
	int w = sw, h = sh;
	/* the widest part of the source with the aspect dw:dh */
	if ((long long)sw * dh > (long long)sh * dw)
		w = (int)((long long)sh * dw / dh);
	else
		h = (int)((long long)sw * dh / dw);
	w &= ~1;
	h &= ~1;
	if (w < 2) w = 2 > sw ? sw : 2;
	if (h < 2) h = 2 > sh ? sh : 2;
	*cw = w;
	*ch = h;
	*cx = ((sw - w) / 2) & ~1;
	*cy = ((sh - h) / 2) & ~1;
}

void scale_plane(const uint8_t *s, int sw, int sh, size_t sstride, uint8_t *d, int dw, int dh, size_t dstride)
{
	for (int y = 0; y < dh; y++) {
		int y0 = (int)((long long)y * sh / dh), y1 = (int)((long long)(y + 1) * sh / dh);
		if (y1 <= y0) y1 = y0 + 1;
		if (y1 > sh) y1 = sh;
		uint8_t *drow = d + (size_t)y * dstride;
		for (int x = 0; x < dw; x++) {
			int x0 = (int)((long long)x * sw / dw), x1 = (int)((long long)(x + 1) * sw / dw);
			if (x1 <= x0) x1 = x0 + 1;
			if (x1 > sw) x1 = sw;
			if (x1 - x0 == 1 && y1 - y0 == 1) {
				drow[x] = s[(size_t)y0 * sstride + x0];
				continue;
			}
			unsigned sum = 0, n = (unsigned)((x1 - x0) * (y1 - y0));
			for (int yy = y0; yy < y1; yy++) {
				const uint8_t *r = s + (size_t)yy * sstride;
				for (int xx = x0; xx < x1; xx++)
					sum += r[xx];
			}
			drow[x] = (uint8_t)((sum + n / 2) / n);
		}
	}
}

void yuyv_to_i420(const uint8_t *src, size_t stride, int cx, int cy, int cw, int ch, struct i420 *out)
{
	uint8_t *Y = i420_y(out), *U = i420_u(out), *V = i420_v(out);
	int cw2 = cw / 2;
	for (int y = 0; y < ch; y += 2) {
		const uint8_t *r0 = src + (size_t)(cy + y) * stride + (size_t)cx * 2;
		const uint8_t *r1 = r0 + stride;
		uint8_t *y0 = Y + (size_t)y * cw, *y1 = y0 + cw;
		uint8_t *u = U + (size_t)(y / 2) * cw2, *v = V + (size_t)(y / 2) * cw2;
		for (int x = 0; x < cw2; x++) {
			/* one YUYV macropixel: Y0 U Y1 V, two pixels sharing U and V */
			y0[2 * x] = r0[4 * x];
			y0[2 * x + 1] = r0[4 * x + 2];
			y1[2 * x] = r1[4 * x];
			y1[2 * x + 1] = r1[4 * x + 2];
			u[x] = (uint8_t)((r0[4 * x + 1] + r1[4 * x + 1] + 1) / 2);
			v[x] = (uint8_t)((r0[4 * x + 3] + r1[4 * x + 3] + 1) / 2);
		}
	}
}

void i420_scale_crop(const struct i420 *src, struct i420 *dst)
{
	int cx, cy, cw, ch;
	fit_crop(src->w, src->h, dst->w, dst->h, &cx, &cy, &cw, &ch);
	size_t sw2 = (size_t)src->w / 2;
	scale_plane(i420_y(src) + (size_t)cy * src->w + cx, cw, ch, (size_t)src->w, i420_y(dst), dst->w, dst->h,
		    (size_t)dst->w);
	scale_plane(i420_u(src) + (size_t)(cy / 2) * sw2 + cx / 2, cw / 2, ch / 2, sw2, i420_u(dst), dst->w / 2,
		    dst->h / 2, (size_t)dst->w / 2);
	scale_plane(i420_v(src) + (size_t)(cy / 2) * sw2 + cx / 2, cw / 2, ch / 2, sw2, i420_v(dst), dst->w / 2,
		    dst->h / 2, (size_t)dst->w / 2);
}

int shrink_factor(int w, int h)
{
	int f = 1;
	while (w / f > FRAME_MAX_W || h / f > FRAME_MAX_H)
		f++;
	return f;
}

/* the average R, G, B of the factor x factor block whose top left is (x, y) in output pixels */
static void block_rgb(const uint8_t *src, size_t stride, int h, int rgb_order, int f, int y_invert, int x, int y,
		      int *r, int *g, int *b)
{
	unsigned sr = 0, sg = 0, sb = 0, n = (unsigned)(f * f);
	for (int j = 0; j < f; j++) {
		int row = y * f + j;
		if (y_invert)
			row = h - 1 - row;
		const uint8_t *p = src + (size_t)row * stride + (size_t)x * f * 4;
		for (int i = 0; i < f; i++, p += 4) {
			if (rgb_order) {
				sr += p[0]; sg += p[1]; sb += p[2];
			} else {
				sb += p[0]; sg += p[1]; sr += p[2];
			}
		}
	}
	*r = (int)((sr + n / 2) / n);
	*g = (int)((sg + n / 2) / n);
	*b = (int)((sb + n / 2) / n);
}

void xrgb_to_i420(const uint8_t *src, size_t stride, int w, int h, int rgb_order, int factor, int y_invert,
		  struct i420 *out)
{
	(void)w;
	uint8_t *Y = i420_y(out), *U = i420_u(out), *V = i420_v(out);
	int ow = out->w, oh = out->h;
	for (int y = 0; y < oh; y += 2) {
		for (int x = 0; x < ow; x += 2) {
			int rs = 0, gs = 0, bs = 0;
			for (int k = 0; k < 4; k++) {
				int px = x + (k & 1), py = y + (k >> 1), r, g, b;
				uint8_t yy, uu, vv;
				block_rgb(src, stride, h, rgb_order, factor, y_invert, px, py, &r, &g, &b);
				rgb_to_yuv(r, g, b, &yy, &uu, &vv);
				Y[(size_t)py * ow + px] = yy;
				rs += r; gs += g; bs += b;
			}
			uint8_t yy, uu, vv;
			rgb_to_yuv((rs + 2) / 4, (gs + 2) / 4, (bs + 2) / 4, &yy, &uu, &vv);
			U[(size_t)(y / 2) * (ow / 2) + x / 2] = uu;
			V[(size_t)(y / 2) * (ow / 2) + x / 2] = vv;
		}
	}
}

void ycbcr444_to_i420(const uint8_t *src, size_t stride, int w, int h, struct i420 *out)
{
	uint8_t *Y = i420_y(out), *U = i420_u(out), *V = i420_v(out);
	for (int y = 0; y < h; y += 2) {
		const uint8_t *r0 = src + (size_t)y * stride, *r1 = r0 + stride;
		for (int x = 0; x < w; x += 2) {
			const uint8_t *a = r0 + 3 * x, *b = a + 3, *c = r1 + 3 * x, *d = c + 3;
			Y[(size_t)y * w + x] = a[0];
			Y[(size_t)y * w + x + 1] = b[0];
			Y[(size_t)(y + 1) * w + x] = c[0];
			Y[(size_t)(y + 1) * w + x + 1] = d[0];
			U[(size_t)(y / 2) * (w / 2) + x / 2] = (uint8_t)((a[1] + b[1] + c[1] + d[1] + 2) / 4);
			V[(size_t)(y / 2) * (w / 2) + x / 2] = (uint8_t)((a[2] + b[2] + c[2] + d[2] + 2) / 4);
		}
	}
}

void test_pattern(struct i420 *p, int r, int g, int b, unsigned t)
{
	uint8_t y, u, v, sy, su, sv;
	rgb_to_yuv(r, g, b, &y, &u, &v);
	/* the square: white on a dark colour, black on a light one */
	if (y < 128)
		rgb_to_yuv(255, 255, 255, &sy, &su, &sv);
	else
		rgb_to_yuv(0, 0, 0, &sy, &su, &sv);
	i420_fill(p, y, u, v);
	int side = p->h / 6 & ~1, span = p->w - side;
	if (side < 2 || span <= 0)
		return;
	int x0 = (int)((t * 8u) % (unsigned)(2 * span));
	if (x0 > span)
		x0 = 2 * span - x0;
	x0 &= ~1;
	int y0 = (p->h - side) / 2 & ~1;
	for (int yy = y0; yy < y0 + side; yy++)
		memset(i420_y(p) + (size_t)yy * p->w + x0, sy, (size_t)side);
	for (int yy = y0 / 2; yy < (y0 + side) / 2; yy++) {
		memset(i420_u(p) + (size_t)yy * (p->w / 2) + x0 / 2, su, (size_t)side / 2);
		memset(i420_v(p) + (size_t)yy * (p->w / 2) + x0 / 2, sv, (size_t)side / 2);
	}
}
