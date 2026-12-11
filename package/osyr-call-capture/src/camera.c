/* --camera: V4L2 capture, YUYV (or MJPEG when built with libjpeg, OSYR_MJPEG), cropped and scaled to 640x360 I420
 * at 15 fps. Never an infrared camera. The device is opened only after the gate (main.c), and closed at once on
 * stdin EOF or SIGTERM. PipeWire is not used on purpose (VIDEO-CALLS-PLAN 8.2, V-D6). */
#include <errno.h>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#ifdef OSYR_MJPEG
#include <jpeglib.h>
#include <setjmp.h>
#endif

#include "capture.h"

#define NBUF 4
#define SRC_MAX 4096
#define STALL_MS 5000

int camera_precheck(const char *dev)
{
	const char *base = strrchr(dev, '/');
	base = base ? base + 1 : dev;
	char path[256], name[128] = "";
	snprintf(path, sizeof path, "/sys/class/video4linux/%s/name", base);
	FILE *f = fopen(path, "re");
	if (f) {
		if (!fgets(name, sizeof name, f))
			name[0] = 0;
		fclose(f);
	}
	if (name_infrared(name)) {
		ev("{\"ev\":\"error\",\"why\":\"infrared\"}");
		return EXIT_SOURCE;
	}
	return 0;
}

static int xioctl(int fd, unsigned long req, void *arg)
{
	int r;
	do
		r = ioctl(fd, req, arg);
	while (r < 0 && errno == EINTR && !g_stop);
	return r;
}

static int grey_format(uint32_t f)
{
	return f == V4L2_PIX_FMT_GREY || f == V4L2_PIX_FMT_Y10 || f == V4L2_PIX_FMT_Y12 || f == V4L2_PIX_FMT_Y16 ||
	       f == V4L2_PIX_FMT_Y8I || f == V4L2_PIX_FMT_Y12I || f == V4L2_PIX_FMT_Z16 || f == V4L2_PIX_FMT_Y16_BE;
}

/* the size to ask for: 640x360 if offered, else the smallest that covers it (within 1920x1080 when possible),
 * else the largest offered */
static void pick_size(int fd, uint32_t fmt, uint32_t *w, uint32_t *h)
{
	struct v4l2_frmsizeenum fs;
	uint32_t bw = 0, bh = 0, lw = 0, lh = 0;
	*w = CAMERA_W;
	*h = CAMERA_H;
	for (uint32_t i = 0; i < 64; i++) {
		memset(&fs, 0, sizeof fs);
		fs.index = i;
		fs.pixel_format = fmt;
		if (xioctl(fd, VIDIOC_ENUM_FRAMESIZES, &fs) < 0)
			break;
		if (fs.type != V4L2_FRMSIZE_TYPE_DISCRETE)
			return; /* stepwise or continuous: ask for 640x360, the driver adjusts */
		uint32_t fw = fs.discrete.width, fh = fs.discrete.height;
		if (fw == CAMERA_W && fh == CAMERA_H)
			return;
		if (fw > SRC_MAX || fh > SRC_MAX)
			continue;
		if (fw >= CAMERA_W && fh >= CAMERA_H && fw <= FRAME_MAX_W && fh <= FRAME_MAX_H &&
		    (!bw || (uint64_t)fw * fh < (uint64_t)bw * bh)) {
			bw = fw;
			bh = fh;
		}
		if ((uint64_t)fw * fh > (uint64_t)lw * lh) {
			lw = fw;
			lh = fh;
		}
	}
	if (bw) {
		*w = bw;
		*h = bh;
	} else if (lw) {
		*w = lw;
		*h = lh;
	}
}

#ifdef OSYR_MJPEG
struct jerr {
	struct jpeg_error_mgr mgr;
	jmp_buf jb;
};

static void jerr_exit(j_common_ptr c)
{
	longjmp(((struct jerr *)c->err)->jb, 1);
}

static void jerr_quiet(j_common_ptr c, int level)
{
	(void)c;
	(void)level;
}

/* a MJPEG frame to packed YCbCr 4:4:4 of exactly w x h; 0, or -1 (a broken or unexpected frame: dropped) */
static int mjpeg_decode(const uint8_t *data, size_t len, uint8_t *out, uint32_t w, uint32_t h)
{
	struct jpeg_decompress_struct c;
	struct jerr e;
	c.err = jpeg_std_error(&e.mgr);
	e.mgr.error_exit = jerr_exit;
	e.mgr.emit_message = jerr_quiet;
	if (setjmp(e.jb)) {
		jpeg_destroy_decompress(&c);
		return -1;
	}
	jpeg_create_decompress(&c);
	jpeg_mem_src(&c, data, (unsigned long)len);
	if (jpeg_read_header(&c, TRUE) != JPEG_HEADER_OK || c.image_width != w || c.image_height != h ||
	    c.num_components != 3) {
		jpeg_destroy_decompress(&c);
		return -1;
	}
	c.out_color_space = JCS_YCbCr;
	c.dct_method = JDCT_IFAST;
	jpeg_start_decompress(&c);
	if (c.output_width != w || c.output_height != h || c.output_components != 3) {
		jpeg_abort_decompress(&c);
		jpeg_destroy_decompress(&c);
		return -1;
	}
	while (c.output_scanline < c.output_height) {
		JSAMPROW row = out + (size_t)c.output_scanline * w * 3;
		jpeg_read_scanlines(&c, &row, 1);
	}
	jpeg_finish_decompress(&c);
	jpeg_destroy_decompress(&c);
	return 0;
}
#endif

struct cam {
	int fd;
	struct { void *p; size_t len; } buf[NBUF];
	unsigned nbuf;
	int streaming;
};

static void cam_close(struct cam *c)
{
	if (c->fd < 0)
		return;
	if (c->streaming) {
		int t = V4L2_BUF_TYPE_VIDEO_CAPTURE;
		xioctl(c->fd, VIDIOC_STREAMOFF, &t);
	}
	for (unsigned i = 0; i < c->nbuf; i++)
		if (c->buf[i].p)
			munmap(c->buf[i].p, c->buf[i].len);
	close(c->fd);
	c->fd = -1;
}

static int fail(struct cam *c, const char *why)
{
	cam_close(c);
	ev("{\"ev\":\"error\",\"why\":\"%s\"}", why);
	return EXIT_SOURCE;
}

int camera_run(const char *dev)
{
	struct cam c = {.fd = -1};
	ev("{\"ev\":\"opening\",\"source\":\"camera\"}");
	c.fd = open(dev, O_RDWR | O_NONBLOCK | O_CLOEXEC);
	if (c.fd < 0)
		return fail(&c, errno == EBUSY ? "busy" : "open");
	struct stat st;
	if (fstat(c.fd, &st) < 0 || !S_ISCHR(st.st_mode) || major(st.st_rdev) != 81)
		return fail(&c, "not a camera");

	struct v4l2_capability cap = {0};
	if (xioctl(c.fd, VIDIOC_QUERYCAP, &cap) < 0)
		return fail(&c, "not a camera");
	uint32_t caps = (cap.capabilities & V4L2_CAP_DEVICE_CAPS) ? cap.device_caps : cap.capabilities;
	if (!(caps & V4L2_CAP_VIDEO_CAPTURE) || !(caps & V4L2_CAP_STREAMING))
		return fail(&c, "not a camera");
	char card[sizeof cap.card + 1];
	memcpy(card, cap.card, sizeof cap.card);
	card[sizeof cap.card] = 0;
	if (name_infrared(card))
		return fail(&c, "infrared");

	int yuyv = 0, mjpg = 0, grey = 0;
	for (uint32_t i = 0; i < 64; i++) {
		struct v4l2_fmtdesc fd = {.index = i, .type = V4L2_BUF_TYPE_VIDEO_CAPTURE};
		if (xioctl(c.fd, VIDIOC_ENUM_FMT, &fd) < 0)
			break;
		yuyv |= fd.pixelformat == V4L2_PIX_FMT_YUYV;
		mjpg |= fd.pixelformat == V4L2_PIX_FMT_MJPEG || fd.pixelformat == V4L2_PIX_FMT_JPEG;
		grey |= grey_format(fd.pixelformat);
	}
	if (grey)
		return fail(&c, "infrared"); /* a grey (infrared, depth) format: a face-login camera, never picked */
	uint32_t fmt;
	if (yuyv)
		fmt = V4L2_PIX_FMT_YUYV;
#ifdef OSYR_MJPEG
	else if (mjpg)
		fmt = V4L2_PIX_FMT_MJPEG;
#endif
	else
		return fail(&c, "no usable format");
	(void)mjpg;

	uint32_t want_w, want_h;
	pick_size(c.fd, fmt, &want_w, &want_h);
	struct v4l2_format f = {.type = V4L2_BUF_TYPE_VIDEO_CAPTURE};
	f.fmt.pix.width = want_w;
	f.fmt.pix.height = want_h;
	f.fmt.pix.pixelformat = fmt;
	f.fmt.pix.field = V4L2_FIELD_NONE;
	int sr = xioctl(c.fd, VIDIOC_S_FMT, &f);
	if (sr < 0 && fmt == V4L2_PIX_FMT_MJPEG) {
		f.fmt.pix.pixelformat = fmt = V4L2_PIX_FMT_JPEG;
		sr = xioctl(c.fd, VIDIOC_S_FMT, &f);
	}
	if (sr < 0 || f.fmt.pix.pixelformat != fmt)
		return fail(&c, "format");
	uint32_t sw = f.fmt.pix.width, sh = f.fmt.pix.height, stride = f.fmt.pix.bytesperline;
	if (sw < 16 || sh < 16 || sw > SRC_MAX || sh > SRC_MAX || f.fmt.pix.pixelformat != fmt)
		return fail(&c, "format");
	if (fmt == V4L2_PIX_FMT_YUYV) {
		if (stride < sw * 2)
			stride = sw * 2;
	}

	struct v4l2_streamparm parm = {.type = V4L2_BUF_TYPE_VIDEO_CAPTURE};
	parm.parm.capture.timeperframe.numerator = 1;
	parm.parm.capture.timeperframe.denominator = CAMERA_FPS;
	xioctl(c.fd, VIDIOC_S_PARM, &parm); /* a hint: the output is paced to 15 fps below anyway */

	struct v4l2_requestbuffers rb = {.count = NBUF, .type = V4L2_BUF_TYPE_VIDEO_CAPTURE, .memory = V4L2_MEMORY_MMAP};
	if (xioctl(c.fd, VIDIOC_REQBUFS, &rb) < 0 || rb.count < 2)
		return fail(&c, "buffers");
	c.nbuf = rb.count > NBUF ? NBUF : rb.count;
	for (unsigned i = 0; i < c.nbuf; i++) {
		struct v4l2_buffer b = {.index = i, .type = V4L2_BUF_TYPE_VIDEO_CAPTURE, .memory = V4L2_MEMORY_MMAP};
		if (xioctl(c.fd, VIDIOC_QUERYBUF, &b) < 0)
			return fail(&c, "buffers");
		void *p = mmap(NULL, b.length, PROT_READ | PROT_WRITE, MAP_SHARED, c.fd, b.m.offset);
		if (p == MAP_FAILED)
			return fail(&c, "buffers");
		c.buf[i].p = p;
		c.buf[i].len = b.length;
		if (xioctl(c.fd, VIDIOC_QBUF, &b) < 0)
			return fail(&c, "buffers");
	}
	if (fmt == V4L2_PIX_FMT_YUYV) {
		for (unsigned i = 0; i < c.nbuf; i++)
			if (c.buf[i].len < (size_t)stride * sh)
				return fail(&c, "buffers");
	}
	int type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
	if (xioctl(c.fd, VIDIOC_STREAMON, &type) < 0)
		return fail(&c, "stream");
	c.streaming = 1;

	int cx, cy, cw, ch;
	fit_crop((int)sw, (int)sh, CAMERA_W, CAMERA_H, &cx, &cy, &cw, &ch);
	struct i420 out = {.w = CAMERA_W, .h = CAMERA_H, .buf = malloc(i420_size(CAMERA_W, CAMERA_H))};
	struct i420 tmp = {.w = cw, .h = ch, .buf = malloc(i420_size(cw, ch))};
	struct i420 full = {.w = (int)sw & ~1, .h = (int)sh & ~1, .buf = NULL};
	uint8_t *ycc = NULL;
	if (fmt != V4L2_PIX_FMT_YUYV) {
		full.buf = malloc(i420_size(full.w, full.h));
		ycc = malloc((size_t)sw * sh * 3);
	}
	if (!out.buf || !tmp.buf || (fmt != V4L2_PIX_FMT_YUYV && (!full.buf || !ycc))) {
		free(out.buf); free(tmp.buf); free(full.buf); free(ycc);
		return fail(&c, "memory");
	}
	ev("{\"ev\":\"opened\",\"source\":\"camera\",\"format\":\"%s\",\"w\":%u,\"h\":%u}",
	   fmt == V4L2_PIX_FMT_YUYV ? "yuyv" : "mjpeg", sw, sh);

	int rc = EXIT_OK;
	unsigned frames = 0, dropped = 0;
	int64_t due = now_ms(), last = now_ms();
	while (!g_stop) {
		struct pollfd pf[2] = {{.fd = c.fd, .events = POLLIN}, {.fd = 0, .events = POLLIN}};
		int pr = poll(pf, 2, 1000);
		if (g_stop)
			break;
		if (pr < 0) {
			if (errno == EINTR)
				continue;
			rc = EXIT_SOURCE;
			break;
		}
		if ((pf[1].revents & (POLLIN | POLLHUP | POLLERR)) && stdin_closed(0))
			break;
		if (now_ms() - last > STALL_MS) {
			ev("{\"ev\":\"error\",\"why\":\"no frames\"}");
			rc = EXIT_SOURCE;
			break;
		}
		if (pf[0].revents & (POLLERR | POLLHUP)) {
			ev("{\"ev\":\"error\",\"why\":\"camera gone\"}");
			rc = EXIT_SOURCE;
			break;
		}
		if (!(pf[0].revents & POLLIN))
			continue;
		struct v4l2_buffer b = {.type = V4L2_BUF_TYPE_VIDEO_CAPTURE, .memory = V4L2_MEMORY_MMAP};
		if (xioctl(c.fd, VIDIOC_DQBUF, &b) < 0) {
			if (errno == EAGAIN)
				continue;
			ev("{\"ev\":\"error\",\"why\":\"camera gone\"}");
			rc = EXIT_SOURCE;
			break;
		}
		last = now_ms();
		int emit = last >= due && b.index < c.nbuf && !(b.flags & V4L2_BUF_FLAG_ERROR);
		if (emit) {
			const uint8_t *data = c.buf[b.index].p;
			size_t used = b.bytesused <= c.buf[b.index].len ? b.bytesused : 0;
			int good = 0;
			if (fmt == V4L2_PIX_FMT_YUYV) {
				if (used >= (size_t)stride * (sh - 1) + (size_t)sw * 2) {
					yuyv_to_i420(data, stride, cx, cy, cw, ch, &tmp);
					good = 1;
				}
			}
#ifdef OSYR_MJPEG
			else if (used > 0 && mjpeg_decode(data, used, ycc, sw, sh) == 0) {
				ycbcr444_to_i420(ycc, (size_t)sw * 3, full.w, full.h, &full);
				i420_scale_crop(&full, &tmp);
				good = 1;
			}
#endif
			if (good) {
				if (cw == CAMERA_W && ch == CAMERA_H)
					memcpy(out.buf, tmp.buf, i420_size(CAMERA_W, CAMERA_H));
				else
					i420_scale_crop(&tmp, &out);
				if (write_frame(&out) < 0) {
					xioctl(c.fd, VIDIOC_QBUF, &b);
					break;
				}
				frames++;
				due += 1000 / CAMERA_FPS;
				if (due < last - 200)
					due = last;
			} else
				dropped++;
		}
		if (xioctl(c.fd, VIDIOC_QBUF, &b) < 0 && errno != EINVAL) {
			rc = EXIT_SOURCE;
			break;
		}
	}
	cam_close(&c); /* at once: the light and ● CAM go off */
	ev("{\"ev\":\"closed\",\"source\":\"camera\",\"frames\":%u,\"dropped\":%u}", frames, dropped);
	free(out.buf); free(tmp.buf); free(full.buf); free(ycc);
	return rc;
}
