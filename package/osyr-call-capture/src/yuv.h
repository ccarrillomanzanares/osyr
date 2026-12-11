/* Pixel conversions of osyr-call-capture (docs/VIDEO-CALLS-PLAN.md 8.2): YUYV and XRGB to I420, cropping to an
 * aspect ratio and scaling planes. Pure functions on memory, no I/O: tests/call_capture/units.c tests them. */
#ifndef OSYR_YUV_H
#define OSYR_YUV_H
#include <stddef.h>
#include <stdint.h>

#define FRAME_MAX_W 1920
#define FRAME_MAX_H 1080

/* An I420 picture in one buffer: Y (w*h), then U and V ((w/2)*(h/2) each). w and h even. */
struct i420 {
	int w, h;
	uint8_t *buf;
};

static inline size_t i420_size(int w, int h) { return (size_t)w * h * 3 / 2; }
static inline uint8_t *i420_y(const struct i420 *p) { return p->buf; }
static inline uint8_t *i420_u(const struct i420 *p) { return p->buf + (size_t)p->w * p->h; }
static inline uint8_t *i420_v(const struct i420 *p) { return p->buf + (size_t)p->w * p->h + (size_t)(p->w / 2) * (p->h / 2); }

/* BT.601, limited range (what VP8 encoders and browsers assume) */
void rgb_to_yuv(int r, int g, int b, uint8_t *y, uint8_t *u, uint8_t *v);
void i420_fill(struct i420 *p, uint8_t y, uint8_t u, uint8_t v);
void i420_black(struct i420 *p);

/* The centred crop of a sw x sh picture with the aspect ratio of dw x dh; x, y, w, h even. */
void fit_crop(int sw, int sh, int dw, int dh, int *cx, int *cy, int *cw, int *ch);

/* Scales one plane: an area average when shrinking, the nearest sample when growing. */
void scale_plane(const uint8_t *s, int sw, int sh, size_t sstride, uint8_t *d, int dw, int dh, size_t dstride);

/* The crop (cx, cy, cw, ch: even) of a packed YUYV picture (stride in bytes) to I420 of cw x ch in out
 * (out->w == cw, out->h == ch). */
void yuyv_to_i420(const uint8_t *src, size_t stride, int cx, int cy, int cw, int ch, struct i420 *out);

/* Scales an I420 picture to another size (both even), cropping the source to the target's aspect ratio. */
void i420_scale_crop(const struct i420 *src, struct i420 *dst);

/* The integer factor that brings w x h within FRAME_MAX_W x FRAME_MAX_H (1 if it already fits). */
int shrink_factor(int w, int h);

/* A 32-bit packed RGB picture (wl_shm XRGB8888/ARGB8888: bytes B,G,R,X; rgb_order: bytes R,G,B,X as in
 * XBGR8888/ABGR8888) shrunk by an integer factor (area average) to I420 of out->w x out->h, which must be
 * (w / factor) & ~1 x (h / factor) & ~1. y_invert: the source rows are bottom to top. */
void xrgb_to_i420(const uint8_t *src, size_t stride, int w, int h, int rgb_order, int factor, int y_invert,
		  struct i420 *out);

/* Packed YCbCr 4:4:4 (3 bytes a pixel, what libjpeg gives with JCS_YCbCr) to I420 of the same size (even). */
void ycbcr444_to_i420(const uint8_t *src, size_t stride, int w, int h, struct i420 *out);

/* The test pattern: a flat colour with a square of the opposite brightness moving with t (frames). */
void test_pattern(struct i420 *p, int r, int g, int b, unsigned t);

#endif
